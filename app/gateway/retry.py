"""Bound generation attempts and retry only connection setup or transient server failures."""
import asyncio
import logging
import random

import httpx
from google.genai.errors import APIError
from groq import APIConnectionError, APIStatusError

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 2
CONNECT_TIMEOUT_SECONDS = 4.0
DEFAULT_ATTEMPT_TIMEOUT_SECONDS = 20.0
GATEWAY_DEADLINE_SECONDS = 45.0
CLEANUP_MARGIN_SECONDS = 3.0
RETRY_DELAY_MIN_SECONDS = 1.0
RETRY_DELAY_MAX_SECONDS = 2.0
MIN_RETRY_ATTEMPT_SECONDS = 5.0
RETRYABLE_STATUS_CODES = {500, 502, 503}


class ProviderStatusError(Exception):
    """The provider answered with an HTTP error. Only the status code is kept (messages can hold secrets)."""

    def __init__(self, status_code: int, reason: str | None = None):
        super().__init__(f"provider returned HTTP {status_code}")
        self.status_code = status_code
        self.reason = reason   # a short code such as "insufficient_quota", never free text


async def run(call, deadline, timeout_seconds=DEFAULT_ATTEMPT_TIMEOUT_SECONDS):
    loop = asyncio.get_running_loop()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        remaining = deadline - loop.time() - CLEANUP_MARGIN_SECONDS
        if remaining <= 0:
            raise asyncio.TimeoutError("Provider deadline exhausted")
        try:
            return await asyncio.wait_for(call(), timeout=min(timeout_seconds, remaining))
        except (httpx.ConnectError, httpx.ConnectTimeout, APIConnectionError,
                APIError, APIStatusError, ProviderStatusError) as exc:
            cause = exc.__cause__ if isinstance(exc, APIConnectionError) else exc
            status = exc.code if isinstance(exc, APIError) else getattr(exc, "status_code", None)
            if not isinstance(cause, (httpx.ConnectError, httpx.ConnectTimeout)) and status not in RETRYABLE_STATUS_CODES:
                raise
            delay = random.uniform(RETRY_DELAY_MIN_SECONDS, RETRY_DELAY_MAX_SECONDS)
            remaining = deadline - loop.time() - CLEANUP_MARGIN_SECONDS
            if attempt == MAX_ATTEMPTS or remaining < delay + MIN_RETRY_ATTEMPT_SECONDS:
                raise
            logger.warning("Retrying provider request after %s in %.2fs", status or type(exc).__name__, delay)
            await asyncio.sleep(delay)
