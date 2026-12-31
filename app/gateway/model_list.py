"""Ask a provider which models an API key can use, so the admin picks from a list instead of typing.

The key is only sent to the provider it belongs to and is never stored or logged by this module.
"""
import httpx

from app.gateway.gemini_client import API_VERSION
from app.gateway.openai_compat import ProviderStatusError
from app.governance.providers import normalize_base_url

GEMINI_URL = f"https://generativelanguage.googleapis.com/{API_VERSION}/models?pageSize=200"
GROQ_BASE = "https://api.groq.com/openai/v1"
SKIP = ("tts", "live", "image", "audio", "embedding", "transcribe", "veo", "imagen", "aqa", "robotics")
LIMIT = 200


def _timeout():
    return httpx.Timeout(15.0, connect=5.0)


async def list_models(*, name: str, base_url: str | None, api_key: str, transport=None) -> list:
    """Return model names, best guesses first. Raises ProviderStatusError, httpx errors or ValueError."""
    if name == "gemini":
        url, headers = GEMINI_URL, {"x-goog-api-key": api_key}
    else:
        base = GROQ_BASE if name == "groq" else normalize_base_url(base_url)
        url, headers = base + "/models", ({"Authorization": "Bearer " + api_key} if api_key else {})

    async with httpx.AsyncClient(timeout=_timeout(), transport=transport, follow_redirects=False) as client:
        response = await client.get(url, headers=headers)
    if response.status_code >= 400:
        raise ProviderStatusError(response.status_code)
    try:
        data = response.json()
        if name == "gemini":
            names = [m["name"].split("/")[-1] for m in data["models"]
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
        else:
            names = [str(m["id"]).removeprefix("models/") for m in data["data"]]
    except Exception:
        raise ValueError("the model list could not be read") from None

    names = [n for n in dict.fromkeys(names) if isinstance(n, str) and n and not any(s in n.lower() for s in SKIP)]
    return names[:LIMIT]
