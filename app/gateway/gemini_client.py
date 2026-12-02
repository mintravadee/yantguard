import asyncio
import logging
import math
import os
import random

import httpx
from google import genai
from google.genai import errors, types

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 2
CONNECT_TIMEOUT_SECONDS = 4.0
DEFAULT_ATTEMPT_TIMEOUT_SECONDS = 20.0
GATEWAY_DEADLINE_SECONDS = 45.0
CLEANUP_MARGIN_SECONDS = 3.0
RETRY_DELAY_MIN_SECONDS = 1.0
RETRY_DELAY_MAX_SECONDS = 2.0
MIN_RETRY_ATTEMPT_SECONDS = 5.0   
MAX_OUTPUT_TOKENS = 1024
RETRYABLE_STATUS_CODES = {500, 502, 503}

_client: genai.Client | None = None
_client_key: tuple | None = None


def get_timeout_seconds() -> float:
    raw = os.getenv("GEMINI_TIMEOUT_SECONDS") or str(DEFAULT_ATTEMPT_TIMEOUT_SECONDS)
    timeout = float(raw)
    max_allowed = GATEWAY_DEADLINE_SECONDS - CLEANUP_MARGIN_SECONDS
    if not math.isfinite(timeout) or not 0 < timeout <= max_allowed:
        raise ValueError(
            f"GEMINI_TIMEOUT_SECONDS must be greater than 0 and at most {max_allowed}"
        )
    return timeout


def get_gateway_timeout_seconds() -> float:
    return GATEWAY_DEADLINE_SECONDS


def _get_client(api_key: str, timeout_seconds: float) -> genai.Client:
    """Create the client once and reuse it (keeps connections alive)."""
    global _client, _client_key
    key = (api_key, timeout_seconds)
    if _client is None or _client_key != key:
        _client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                async_client_args={
                    "timeout": httpx.Timeout(
                        timeout_seconds,
                        connect=min(CONNECT_TIMEOUT_SECONDS, timeout_seconds),
                    ),
                },
                retry_options=types.HttpRetryOptions(attempts=1),  # we retry ourselves
            ),
        )
        _client_key = key
    return _client


async def close_client() -> None:
    """Call once at app shutdown (e.g. FastAPI lifespan)."""
    global _client, _client_key
    if _client is not None:
        await _client.aio.aclose()
        _client = None
        _client_key = None


def _empty_answer_reason(response) -> str:
    reason = []
    feedback = getattr(response, "prompt_feedback", None)
    if feedback and getattr(feedback, "block_reason", None):
        reason.append(f"blocked: {feedback.block_reason}")
    candidates = getattr(response, "candidates", None) or []
    if candidates and getattr(candidates[0], "finish_reason", None):
        reason.append(f"finish_reason: {candidates[0].finish_reason}")
    return ", ".join(reason) or "unknown reason"


async def generate(prompt: str, *, deadline: float | None = None) -> dict:
    """deadline must be based on asyncio.get_running_loop().time()."""
    loop = asyncio.get_running_loop()
    if deadline is None:
        deadline = loop.time() + get_gateway_timeout_seconds()

    api_key = os.getenv("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash"
    if not api_key:
        raise RuntimeError("Gemini API key is missing")

    timeout_seconds = get_timeout_seconds()
    async_client = _get_client(api_key, timeout_seconds).aio
    config = types.GenerateContentConfig(max_output_tokens=MAX_OUTPUT_TOKENS)

    response = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        remaining = deadline - loop.time() - CLEANUP_MARGIN_SECONDS
        if remaining <= 0:
            raise asyncio.TimeoutError("Gemini request deadline exhausted")

        try:
            response = await asyncio.wait_for(
                async_client.models.generate_content(
                    model=model, contents=prompt, config=config
                ),
                timeout=min(timeout_seconds, remaining),
            )
            break

        except (httpx.ConnectError, httpx.ConnectTimeout, errors.APIError) as exc:
            retryable = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)) or (
                exc.code in RETRYABLE_STATUS_CODES
            )
            if not retryable or attempt == MAX_ATTEMPTS:
                raise

            delay = random.uniform(RETRY_DELAY_MIN_SECONDS, RETRY_DELAY_MAX_SECONDS)
            remaining = deadline - loop.time() - CLEANUP_MARGIN_SECONDS
            if remaining < delay + MIN_RETRY_ATTEMPT_SECONDS:
                raise

            failure = exc.code if isinstance(exc, errors.APIError) else type(exc).__name__
            logger.warning(
                "Gemini attempt %s/%s failed (%s). Retrying in %.2f seconds.",
                attempt, MAX_ATTEMPTS, failure, delay,
            )
            await asyncio.sleep(delay)

        except httpx.TimeoutException as exc:
            # Read/write/pool timeout: do NOT retry (the call may still be billed).
            raise asyncio.TimeoutError("Gemini request timed out") from exc

    answer = response.text if response is not None else None
    if not isinstance(answer, str) or not answer:
        raise ValueError(f"Gemini returned no text ({_empty_answer_reason(response)})")

    usage = response.usage_metadata
    return {
        "provider": "gemini",
        "model": model,
        "answer": answer,
        "usage": {
            "prompt_tokens": usage.prompt_token_count if usage else 0,
            "completion_tokens": usage.candidates_token_count if usage else 0,
            "total_tokens": usage.total_token_count if usage else 0,
        },
    }