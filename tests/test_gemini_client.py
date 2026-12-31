import asyncio
import os

import httpx
import pytest
from fastapi.testclient import TestClient

from app.gateway import gemini_client, model_list
from app.main import app

SUCCESS = {
    "candidates": [{
        "content": {"role": "model", "parts": [{"text": "OK"}]},
        "finishReason": "STOP",
    }],
    "usageMetadata": {
        "promptTokenCount": 5,
        "candidatesTokenCount": 2,
        "totalTokenCount": 7,
    },
}
URL = "/api/gateway/request"


class TrackingTransport(httpx.MockTransport):
    is_closed = False

    async def aclose(self):
        self.is_closed = True
        await super().aclose()


@pytest.fixture
def mock_gemini_http(monkeypatch):
    """Run the real SDK and gateway against an in-memory HTTP transport."""
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET_TEST_API_KEY")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash")
    monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", "20")
    monkeypatch.setattr(gemini_client.retry, "RETRY_DELAY_MIN_SECONDS", 0)
    monkeypatch.setattr(gemini_client.retry, "RETRY_DELAY_MAX_SECONDS", 0)
    original_client = gemini_client.genai.Client
    sdk_clients = []

    def install(handler):
        http_clients = []

        def create_client(*, api_key, http_options):
            transport = TrackingTransport(handler)
            http_clients.append(transport)
            http_options.async_client_args["transport"] = transport
            client = original_client(api_key=api_key, http_options=http_options)
            sdk_clients.append(client)
            return client

        monkeypatch.setattr(gemini_client.genai, "Client", create_client)
        return http_clients

    yield install
    for client in sdk_clients:
        client.close()


@pytest.mark.parametrize("upstream_status", [500, 502, 503])
def test_gemini_recovers_from_temporary_server_error(mock_gemini_http, caplog, upstream_status):
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(upstream_status, json={
                "error": {"message": "Private prompt SECRET_TEST_API_KEY"},
            })
        return httpx.Response(200, json=SUCCESS)

    http_clients = mock_gemini_http(handler)
    with TestClient(app) as client:
        response = client.post(URL, json={"provider": "gemini", "prompt": "Hello"})

    assert response.status_code == 200
    assert response.json()["answer"] == "OK"
    assert len(requests) == 2
    assert all(client.is_closed for client in http_clients)
    assert "SECRET_TEST_API_KEY" not in caplog.text + response.text
    assert "Private prompt" not in caplog.text + response.text


@pytest.mark.parametrize("error_class", [httpx.ConnectTimeout, httpx.ConnectError])
def test_gemini_recovers_from_transport_error(mock_gemini_http, error_class, caplog):
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            raise error_class("Private prompt SECRET_TEST_API_KEY", request=request)
        return httpx.Response(200, json=SUCCESS)

    http_clients = mock_gemini_http(handler)
    with TestClient(app) as client:
        response = client.post(URL, json={"provider": "gemini", "prompt": "Hello"})

    assert response.status_code == 200
    assert response.json()["answer"] == "OK"
    assert len(requests) == 2
    assert all(client.is_closed for client in http_clients)
    assert "SECRET_TEST_API_KEY" not in caplog.text
    assert "Private prompt" not in caplog.text


@pytest.mark.parametrize("setting, connect, read", [("20", 4.0, 20.0), ("42", 4.0, 42.0), ("2", 1.8, 2.0)])
def test_gemini_sends_its_timeouts_with_every_request(mock_gemini_http, monkeypatch, setting, connect, read):
    """Issue #62: the SDK sends timeout=None with each request, which switched our limits off."""
    seen = []

    def handler(request):
        seen.append(dict(request.extensions["timeout"]))
        return httpx.Response(503 if len(seen) == 1 else 200, json=SUCCESS)

    mock_gemini_http(handler)
    monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", setting)
    with TestClient(app) as client:
        response = client.post(URL, json={"provider": "gemini", "prompt": "Hello"})

    assert response.status_code == 200
    assert len(seen) == 2   # the retry has the same limits
    for timeout in seen:
        assert timeout == pytest.approx({"connect": connect, "read": read, "write": read, "pool": read})


def test_gemini_stalled_connection_is_retried_when_the_timeout_is_short(mock_gemini_http, monkeypatch):
    """The connect limit must end before the whole attempt does, or the stall looks like a slow answer."""
    requests = []

    async def handler(request):
        requests.append(request)
        limit = request.extensions["timeout"]["connect"]
        await (asyncio.Future() if limit is None else asyncio.sleep(limit))
        raise httpx.ConnectTimeout("stalled", request=request)

    mock_gemini_http(handler)
    monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", "2")
    with TestClient(app) as client:
        response = client.post(URL, json={"provider": "gemini", "prompt": "Hello"})

    assert response.status_code == 502
    assert response.json()["detail"] == "Could not reach Gemini. Check your internet, VPN, proxy or firewall."
    assert len(requests) == 2


@pytest.mark.parametrize("upstream_status", [408, 504, None], ids=["408", "504", "read-timeout"])
def test_gemini_does_not_retry_upstream_timeouts(mock_gemini_http, upstream_status):
    requests = []

    def handler(request):
        requests.append(request)
        if upstream_status is None:
            raise httpx.ReadTimeout("Read timed out", request=request)
        return httpx.Response(upstream_status, json={"error": {"status": "DEADLINE_EXCEEDED"}})

    http_clients = mock_gemini_http(handler)
    with TestClient(app) as client:
        response = client.post(URL, json={"provider": "gemini", "prompt": "Hello"})

    assert response.status_code == 504
    assert response.json()["detail"] == "Gemini took too long to answer. Try again."
    assert len(requests) == 1
    assert all(client.is_closed for client in http_clients)


@pytest.mark.parametrize("upstream_status, expected_status", [(400, 502), (403, 503), (404, 503), (429, 429)])
def test_gemini_does_not_retry_configuration_or_quota_errors(
    mock_gemini_http, upstream_status, expected_status
):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(upstream_status, json={"error": {"message": "Failed"}})

    http_clients = mock_gemini_http(handler)
    with TestClient(app) as client:
        response = client.post(URL, json={"provider": "gemini", "prompt": "Hello"})

    assert response.status_code == expected_status
    assert len(requests) == 1
    assert all(client.is_closed for client in http_clients)


def test_gemini_cancels_attempt_timeout_without_retry(mock_gemini_http, monkeypatch):
    requests = []
    cancelled = []

    async def handler(request):
        requests.append(request)
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            cancelled.append(request)
            raise

    http_clients = mock_gemini_http(handler)
    monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", "1")
    with TestClient(app) as client:
        response = client.post(URL, json={"provider": "gemini", "prompt": "Hello"})

    assert response.status_code == 504
    assert len(requests) == len(cancelled) == 1
    assert all(client.is_closed for client in http_clients)


def test_gateway_cancellation_closes_gemini_without_retry(mock_gemini_http, monkeypatch):
    requests = []
    cancelled = []

    async def handler(request):
        requests.append(request)
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            cancelled.append(request)
            raise

    http_clients = mock_gemini_http(handler)
    # Give the SDK time to start the request before the gateway cancels it.
    monkeypatch.setattr(gemini_client, "get_gateway_timeout_seconds", lambda: 1.0)
    monkeypatch.setattr(gemini_client.retry, "CLEANUP_MARGIN_SECONDS", 0)
    with TestClient(app) as client:
        response = client.post(URL, json={"provider": "gemini", "prompt": "Hello"})

    assert response.status_code == 504
    assert len(requests) == len(cancelled) == 1
    assert all(client.is_closed for client in http_clients)


@pytest.mark.parametrize("value", ["invalid", "0", "-1", "301", "nan", "inf"])
def test_invalid_gemini_timeout_is_a_configuration_error(monkeypatch, value):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET_TEST_API_KEY")
    monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", value)
    with TestClient(app) as client:
        response = client.post(URL, json={"provider": "gemini", "prompt": "Hello"})

    assert response.status_code == 503
    assert "Invalid GEMINI_TIMEOUT_SECONDS" in response.json()["detail"]


def test_dashboard_rotates_gemini_without_restart(mock_gemini_http, monkeypatch):
    monkeypatch.setenv("YANTGUARD_ALLOW_ENV_KEYS", "false")
    seen = []

    def handler(request):
        seen.append((request.headers["x-goog-api-key"], request.url.path))
        return httpx.Response(200, json=SUCCESS)

    transports = mock_gemini_http(handler)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.post("/dashboard/api/setup", json={
            "username": "boss", "password": "correct horse"}).status_code == 200
        for key, model in [("test-key-A12345", "gemini-3.5-flash"),
                           ("test-key-B12345", "gemini-2.5-flash")]:
            assert client.post("/dashboard/api/providers", json={
                "name": "gemini", "api_key": key, "model": model}).status_code == 200
            result = client.post(URL, json={"provider": "gemini", "prompt": "hello"})
            assert result.status_code == 200 and result.json()["model"] == model
            assert seen[-1][0] == key and model in seen[-1][1]
        assert transports[0].is_closed and not transports[1].is_closed
    assert transports[1].is_closed


@pytest.mark.parametrize("backend", [None, "auto", "httpx2"])
def test_gemini_client_always_uses_httpx(monkeypatch, backend):
    """Issue #60: no mock transport here, because it would hide the bug."""
    monkeypatch.setenv("GOOGLE_GENAI_HTTP_CLIENT", backend or "auto")
    if backend is None:
        monkeypatch.delenv("GOOGLE_GENAI_HTTP_CLIENT")
    monkeypatch.setattr(gemini_client, "_client", None)
    monkeypatch.setattr(gemini_client, "_client_key", None)

    client = gemini_client._get_client("test-key", 20.0)
    try:
        assert os.environ["GOOGLE_GENAI_HTTP_CLIENT"] == "httpx"
        assert isinstance(client._api_client._async_httpx_client, httpx.AsyncClient)
    finally:
        asyncio.run(gemini_client._close(client))


@pytest.mark.parametrize("sdk_version", [None, "v1alpha"])
def test_model_list_uses_the_same_api_version_as_the_gateway(mock_gemini_http, monkeypatch, sdk_version):
    """A model that only another version serves can be listed and chosen, but every request to it returns 404."""
    monkeypatch.delenv("GOOGLE_GENAI_API_VERSION", raising=False)
    if sdk_version:
        monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", sdk_version)
    monkeypatch.setattr(gemini_client, "_client", None)
    monkeypatch.setattr(gemini_client, "_client_key", None)
    called, listed = [], []

    def answer(request):
        called.append(request.url)
        return httpx.Response(200, json=SUCCESS)

    def models(request):
        listed.append(request.url)
        return httpx.Response(200, json={"models": []})

    mock_gemini_http(answer)
    asyncio.run(gemini_client.generate("hello"))
    asyncio.run(model_list.list_models(name="gemini", base_url=None, api_key="test-key",
                                       transport=httpx.MockTransport(models)))

    assert listed[0].host == called[0].host
    assert listed[0].path.split("/")[1] == called[0].path.split("/")[1]
