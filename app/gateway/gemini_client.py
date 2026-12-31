import asyncio
import math
import os

import httpx
from google import genai
from google.genai import types

from app.gateway import retry
from app.gateway.usage import normalize_usage

MAX_OUTPUT_TOKENS = 1024
# model_list.py uses it too: some models exist in one version only, so listing another one offers models that fail.
API_VERSION = "v1"

_client: genai.Client | None = None
_client_key: tuple | None = None


def get_timeout_seconds() -> float:
    raw = os.getenv("GEMINI_TIMEOUT_SECONDS") or str(retry.DEFAULT_ATTEMPT_TIMEOUT_SECONDS)
    timeout = float(raw)
    max_allowed = retry.GATEWAY_DEADLINE_SECONDS - retry.CLEANUP_MARGIN_SECONDS
    if not math.isfinite(timeout) or not 0 < timeout <= max_allowed:
        raise ValueError(
            f"GEMINI_TIMEOUT_SECONDS must be greater than 0 and at most {max_allowed}"
        )
    return timeout


def get_gateway_timeout_seconds() -> float:
    return retry.GATEWAY_DEADLINE_SECONDS


_active: dict[genai.Client, int] = {}


async def _close(client):
    try:
        await client.aio.aclose()
    finally:
        client.close()


def _set_timeouts(timeout_seconds: float):
    """The SDK sends timeout=None with every request, which overrides the client's own timeout (#62)."""
    # Connecting must fail before retry.run() ends the attempt, or a stall looks like a slow answer.
    connect = min(retry.CONNECT_TIMEOUT_SECONDS, timeout_seconds * 0.9)
    timeout = httpx.Timeout(timeout_seconds, connect=connect).as_dict()

    async def hook(request: httpx.Request) -> None:
        request.extensions["timeout"] = dict(timeout)

    return hook


def _get_client(api_key: str, timeout_seconds: float) -> genai.Client:
    """Create the client once and reuse it (keeps connections alive)."""
    global _client, _client_key
    key = (api_key, timeout_seconds)
    if _client is None or _client_key != key:
        # groq renames httpx.Timeout's module, so the SDK would wrongly pick httpx2 (#60).
        # retry.py and routes.py also only handle httpx errors.
        os.environ["GOOGLE_GENAI_HTTP_CLIENT"] = "httpx"
        _client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                api_version=API_VERSION,
                async_client_args={"event_hooks": {"request": [_set_timeouts(timeout_seconds)]}},
                retry_options=types.HttpRetryOptions(attempts=1),  # we retry ourselves
            ),
        )
        _client_key = key
    return _client


async def close_client() -> None:
    """Call once at app shutdown (e.g. FastAPI lifespan)."""
    global _client, _client_key
    if _client is not None:
        old = _client
        _client = _client_key = None
        if old not in _active:
            await _close(old)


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
    old = _client
    client = _get_client(api_key, timeout_seconds)
    _active[client] = _active.get(client, 0) + 1
    try:
        if old is not None and old is not client and old not in _active:
            await _close(old)
        return await _generate(client.aio, model, prompt, deadline, timeout_seconds)
    finally:
        _active[client] -= 1
        if not _active[client]:
            del _active[client]
            if client is not _client:
                await _close(client)


async def _generate(async_client, model, prompt, deadline, timeout_seconds):
    config = types.GenerateContentConfig(max_output_tokens=MAX_OUTPUT_TOKENS)
    response = await retry.run(
        lambda: async_client.models.generate_content(model=model, contents=prompt, config=config),
        deadline, timeout_seconds,
    )

    answer = response.text if response is not None else None
    if not isinstance(answer, str) or not answer:
        raise ValueError(f"Gemini returned no text ({_empty_answer_reason(response)})")

    usage = getattr(response, "usage_metadata", None)
    return {
        "provider": "gemini",
        "model": model,
        "answer": answer,
        "usage": normalize_usage(
            getattr(usage, "prompt_token_count", None),
            getattr(usage, "candidates_token_count", None),
            getattr(usage, "total_token_count", None),
        ),
    }