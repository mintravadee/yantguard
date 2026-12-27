import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.gateway import gemini_client, groq_client, openai_compat


@pytest.mark.parametrize("provider", ["gemini", "groq", "compatible"])
@pytest.mark.parametrize(("raw", "expected"), [
    (None, (None, None, None)),
    ((0, 12, 12), (0, 12, 12)),
    ((None, 12, None), (None, 12, None)),
    ((8, 12, None), (8, 12, None)),
    ((8, 12, 0), (8, 12, 0)),
    ((-1, 1.5, True), (None, None, None)),
    (("8", False, 2**63), (None, None, None)),
])
def test_provider_reports_only_valid_counts(provider, raw, expected, monkeypatch):
    keys = ("prompt_tokens", "completion_tokens", "total_tokens")
    fields = ("prompt_token_count", "candidates_token_count", "total_token_count") if provider == "gemini" else keys
    usage = dict(zip(fields, raw, strict=True)) if raw is not None else None
    sdk_usage = SimpleNamespace(**usage) if usage is not None else None

    if provider == "gemini":
        response = SimpleNamespace(text="hi", usage_metadata=sdk_usage)
        models = SimpleNamespace(generate_content=AsyncMock(return_value=response))
        result = asyncio.run(gemini_client._generate(SimpleNamespace(models=models), "test-model", "hi",
                                                     float("inf"), 10))
    elif provider == "groq":
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="hi"))], usage=sdk_usage)
        sdk = MagicMock()
        sdk.__aenter__.return_value.chat.completions.create = AsyncMock(return_value=response)
        monkeypatch.setenv("GROQ_API_KEY", "test-only")
        monkeypatch.setattr(groq_client, "AsyncGroq", lambda **kwargs: sdk)
        result = asyncio.run(groq_client.generate("hi"))
    else:
        body = {"choices": [{"message": {"content": "hi"}}], "usage": usage}
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
        config = {"base_url": "https://example.test/v1", "name": "test", "model": "test-model"}
        result = asyncio.run(openai_compat.generate(config, "hi", transport=transport))
    assert result["usage"] == dict(zip(keys, expected, strict=True))
