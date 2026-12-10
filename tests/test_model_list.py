"""v0.2: load the list of models a key can use (the 'Check key and load models' button)."""
import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.gateway import model_list
from app.gateway.openai_compat import ProviderStatusError
from app.governance import providers
from app.main import app

from tests.test_providers import API, SECRET, admin, clean, fake  # noqa: F401  (shared fixtures)


def run(name, base_url, payload, status=200, key="k"):
    seen = {}

    def handler(request: httpx.Request):
        seen["url"], seen["headers"] = str(request.url), request.headers
        return httpx.Response(status, json=payload)

    out = asyncio.run(model_list.list_models(name=name, base_url=base_url, api_key=key,
                                             transport=httpx.MockTransport(handler)))
    return out, seen


def test_openai_style_list_is_read_and_cleaned():
    payload = {"data": [{"id": "m-1"}, {"id": "m-1"}, {"id": "text-embedding-3"}, {"id": "tts-1"}, {"id": "m-2"}]}
    out, seen = run("acme", "https://api.example.com/v1/responses", payload)
    assert out == ["m-1", "m-2"]                                      # duplicates and non-chat models dropped
    assert seen["url"] == "https://api.example.com/v1/models" and seen["headers"]["authorization"] == "Bearer k"


def test_groq_uses_its_own_address():
    _, seen = run("groq", None, {"data": [{"id": "openai/gpt-oss-20b"}]})
    assert seen["url"] == "https://api.groq.com/openai/v1/models"


def test_gemini_list_keeps_only_models_that_can_generate_text():
    payload = {"models": [
        {"name": "models/gemini-3.5-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]},
        {"name": "models/gemini-3.5-flash-tts", "supportedGenerationMethods": ["generateContent"]}]}
    out, seen = run("gemini", None, payload)
    assert out == ["gemini-3.5-flash"] and seen["headers"]["x-goog-api-key"] == "k"
    assert "key=" not in seen["url"]                                  # the key never goes in the URL


@pytest.mark.parametrize("status", [401, 402, 404, 429, 500])
def test_http_errors_keep_only_the_status(status):
    with pytest.raises(ProviderStatusError) as exc:
        run("acme", "https://api.example.com/v1", {"error": SECRET}, status=status)
    assert exc.value.status_code == status and SECRET not in str(exc.value)


def test_unreadable_list_is_a_value_error():
    with pytest.raises(ValueError):
        run("acme", "https://api.example.com/v1", {"unexpected": True})


# ------------------------------------------------------------ through the dashboard
def discover(admin, **body):
    return admin.post(f"{API}/providers/discover", json=body)


def test_discover_needs_sign_in():
    assert TestClient(app).post(f"{API}/providers/discover", json={"name": "acme"}).status_code == 401


def test_discover_against_a_real_http_server(admin, fake):
    r = discover(admin, name="acme", base_url=fake, api_key=SECRET).json()
    assert r["ok"] and r["models"] == ["fake-model-1", "fake-model-2"] and "2 models" in r["message"]
    assert SECRET not in json.dumps(r)


def test_discover_uses_the_saved_key_when_the_box_is_empty(admin, fake):
    providers.save_provider("acme", base_url=fake, model="m", api_key=SECRET)
    from tests.test_providers import Fake
    Fake.seen.clear()
    assert discover(admin, name="acme", api_key="").json()["ok"]
    assert Fake.seen_get[-1]["auth"] == f"Bearer {SECRET}"


@pytest.mark.parametrize("status, words", [(401, "rejected"), (402, "no credit"), (429, "quota"), (500, "type the model")])
def test_discover_explains_errors_in_plain_words(admin, fake, status, words):
    from tests.test_providers import Fake
    Fake.list_status = status
    r = discover(admin, name="acme", base_url=fake, api_key=SECRET).json()
    assert not r["ok"] and words in r["message"] and SECRET not in json.dumps(r)


def test_discover_input_problems(admin):
    assert "Paste the API key" in discover(admin, name="groq", api_key="").json()["message"]
    assert "https" in discover(admin, name="acme", base_url="http://example.com/v1", api_key="k" * 12).json()["message"]
    down = discover(admin, name="acme", base_url="http://127.0.0.1:9/v1", api_key="k" * 12).json()
    assert not down["ok"] and "Could not reach" in down["message"]


def test_local_model_needs_no_key_to_list_models(admin, fake):
    assert discover(admin, name="ollama", base_url=fake, api_key="").json()["ok"]
