"""One adapter for every provider that speaks the OpenAI-style /chat/completions API.

OpenAI, Mistral, DeepSeek, Together, OpenRouter, a local Ollama or LM Studio, and many others
accept the same request, so a new provider is only settings (base URL, key, model), no new code.
"""
import re

import httpx

from app.governance.providers import normalize_base_url

CONNECT_TIMEOUT_SECONDS = 5.0
TOTAL_TIMEOUT_SECONDS = 30.0


class ProviderStatusError(Exception):
    """The provider answered with an HTTP error. Only the status code is kept (messages can hold secrets)."""

    def __init__(self, status_code: int, reason: str | None = None):
        super().__init__(f"provider returned HTTP {status_code}")
        self.status_code = status_code
        self.reason = reason   # a short code such as "insufficient_quota", never free text


_REASON = re.compile(r"^[a-z][a-z0-9_]{2,40}$")


def _reason(response) -> str | None:
    """The provider's own error code (OpenAI style: error.code / error.type), only if it looks like a code."""
    try:
        err = response.json().get("error")
        for field in ("code", "type"):
            value = err.get(field) if isinstance(err, dict) else None
            if isinstance(value, str) and _REASON.match(value):
                return value
    except Exception:
        pass
    return None


def chat_url(base_url: str) -> str:
    return normalize_base_url(base_url) + "/chat/completions"


def _count(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


async def generate(cfg: dict, prompt: str, *, transport=None) -> dict:
    """cfg comes from providers.get_custom(). Returns the same shape as the Gemini and Groq clients."""
    headers = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        headers["Authorization"] = "Bearer " + cfg["api_key"]
    body = {"model": cfg["model"], "messages": [{"role": "user", "content": prompt}]}

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(TOTAL_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS),
        transport=transport, follow_redirects=False,
    ) as client:
        response = await client.post(chat_url(cfg["base_url"]), headers=headers, json=body)

    if response.status_code >= 400:
        raise ProviderStatusError(response.status_code, _reason(response))
    try:
        data = response.json()
        answer = data["choices"][0]["message"]["content"]
    except Exception:
        raise ValueError(f"{cfg['name']} returned a response that could not be read") from None
    if not isinstance(answer, str) or not answer:
        raise ValueError(f"{cfg['name']} returned no text")

    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    prompt_tokens, completion_tokens = _count(usage.get("prompt_tokens")), _count(usage.get("completion_tokens"))
    return {
        "provider": cfg["name"],
        "model": cfg["model"],
        "answer": answer,
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": _count(usage.get("total_tokens")) or prompt_tokens + completion_tokens,
        },
    }
