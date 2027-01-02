import sqlite3
from contextlib import closing
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.gateway import groq_client, openai_compat
from app.governance import pricing, pricing_versions, providers
from app.governance.db import db_path, init_db
from app.main import app

client = TestClient(app)


def test_one_token_keeps_six_decimal_rate_through_storage():
    from app.governance.db import log_request

    version = pricing_versions.create_version("local", "test-model", "0.123456", "0.0375",
                                              effective_from=pricing_versions.now())
    cost, version_id = pricing.quote_cost("test-model", 1, 0, provider="local")
    assert cost == Decimal("0.000000123456")
    assert version_id == version["id"]
    log_request(user_name=None, provider="local", model="test-model", total_tokens=1,
                cost_usd=cost, status_code=200, success=True, price_version_id=version_id)
    assert _logged() == [("0.000000123456", version_id)]


def test_round_once_after_combining_input_and_output():
    pricing_versions.create_version("local", "small", "0.0000004", "0.0000004",
                                     effective_from=pricing_versions.now())
    assert pricing.calculate_cost("small", 1, 1, provider="local") == Decimal("0.000000000001")


def test_calculate_cost_known_model():
    # 1M in + 1M out on gpt-oss-20b = 0.075 + 0.30
    assert pricing.calculate_cost("openai/gpt-oss-20b", 1_000_000, 1_000_000) == 0.375
    assert pricing.calculate_cost("openai/gpt-oss-20b", 1000, 500) == Decimal("0.000225")


def test_prefix_match_and_unknown_model():
    assert pricing.calculate_cost("gemini-3.8-flash-001", 1_000_000, 0) is None
    pricing_versions.create_version("local", "test-model", "1", "2", effective_from=pricing_versions.now())
    assert pricing.calculate_cost("test-model-001", 1_000_000, 0, provider="local") is None
    exact = pricing_versions.create_version("local", "test-model-001", "3", "4",
                                            effective_from=pricing_versions.now())
    assert pricing.quote_cost("test-model-001", 1_000_000, 0, provider="local") == (Decimal("3"), exact["id"])
    # Each exact model retains its own rate, even when one name starts with the other.
    assert pricing.calculate_cost("gemini-3.5-flash-lite", 1_000_000, 0) == Decimal("0.30")
    assert pricing.calculate_cost("gemini-3.5-flash", 1_000_000, 0) == 1.50
    assert pricing.calculate_cost("mystery-model", 10, 10) is None
    assert pricing.calculate_cost(None, 10, 10) is None
    assert pricing.calculate_cost("openai/gpt-oss-20b", None, 10) is None


@pytest.fixture
def old_price_file(tmp_path, monkeypatch):
    """A data/prices.json from an older version. Changing prices this way is retired (issue #18)."""
    path = tmp_path / "data" / "prices.json"
    path.parent.mkdir()
    path.write_text('{"groq": {"test-model": [1, 2]}, "test-model": [1, 2]}', encoding="utf-8")
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path))
    # Older code looked up the path once, at import, so the setting above is not enough to make it read this file.
    monkeypatch.setattr(pricing, "OVERRIDE_FILE", path, raising=False)
    return path


def test_a_price_file_does_not_set_a_price(old_price_file):
    assert not pricing.has_price("groq", "test-model")
    assert pricing.quote_cost("test-model", 1_000_000, 0, provider="groq") == (None, None)


def test_a_price_file_does_not_replace_the_price_of_an_administrator(old_price_file):
    providers.save_provider("groq", model="test-model", api_key="fake-key", price_in="8", price_out="9")
    assert pricing.calculate_cost("test-model", 1_000_000, 0, provider="groq") == 8
    assert [v["source"] for v in pricing_versions.list_versions("groq", "test-model")] == ["manual"]


def test_a_price_imported_earlier_stays_in_use(old_price_file):
    imported = pricing_versions.create_version("groq", "test-model", "3", "4", source="prices_json",
                                               effective_from=pricing_versions.now())
    assert pricing.quote_cost("test-model", 1_000_000, 0, provider="groq") == (Decimal("3"), imported["id"])


def test_cost_is_logged(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "false")

    async def fake(prompt):
        return {"provider": "groq", "model": "openai/gpt-oss-20b", "answer": "x",
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500}}

    monkeypatch.setattr(groq_client, "generate", fake)
    assert client.post("/api/gateway/request", json={"provider": "groq", "prompt": "hi"}).status_code == 200
    init_db()
    with closing(sqlite3.connect(db_path())) as conn:
        (cost,) = conn.execute("SELECT cost_usd FROM requests").fetchone()
    assert cost == "0.000225000000"


def test_gateway_logs_provider_specific_costs_for_shared_model(monkeypatch):
    async def fake_generate(config, prompt):
        return {
            "provider": config["name"],
            "model": config["model"],
            "answer": "OK",
            "usage": {"prompt_tokens": 500_000, "completion_tokens": 250_000, "total_tokens": 750_000},
        }

    monkeypatch.setattr(openai_compat, "generate", fake_generate)
    for provider, input_price, output_price in (("provider-a", 1, 2), ("provider-b", 3, 4)):
        providers.save_provider(
            provider, base_url="http://localhost/v1", model="shared",
            price_in=input_price, price_out=output_price,
        )
        response = client.post("/api/gateway/request", json={"provider": provider, "prompt": "hi"})
        assert response.status_code == 200

    with closing(sqlite3.connect(db_path())) as conn:
        rows = conn.execute("SELECT provider, model, cost_usd FROM requests ORDER BY provider").fetchall()
    assert rows == [("provider-a", "shared", "1.000000000000"), ("provider-b", "shared", "2.500000000000")]


def _gpt_oss_request(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")

    async def fake(prompt):
        return {"provider": "groq", "model": "openai/gpt-oss-20b", "answer": "x",
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500}}

    monkeypatch.setattr(groq_client, "generate", fake)
    assert client.post("/api/gateway/request", json={"provider": "groq", "prompt": "hi"}).status_code == 200


def _logged():
    with closing(sqlite3.connect(db_path())) as conn:
        return conn.execute("SELECT cost_usd, price_version_id FROM requests ORDER BY id").fetchall()


def test_request_records_the_price_version_used(monkeypatch):
    _gpt_oss_request(monkeypatch)
    used = pricing_versions.get_price("groq", "openai/gpt-oss-20b")
    assert _logged() == [("0.000225000000", used["id"])]


def test_price_change_keeps_old_request_cost_and_version(monkeypatch):
    _gpt_oss_request(monkeypatch)
    old = pricing_versions.get_price("groq", "openai/gpt-oss-20b")
    new = pricing_versions.create_version("groq", "openai/gpt-oss-20b", "1", "2",
                                          effective_from=pricing_versions.now())
    _gpt_oss_request(monkeypatch)
    # 1000 * $1/1M + 500 * $2/1M = $0.002; the first row keeps its cost and version
    assert _logged() == [("0.000225000000", old["id"]), ("0.002000000000", new["id"])]


def test_unknown_price_records_no_version():
    assert pricing.quote_cost("mystery-model", 10, 10, provider="groq") == (None, None)
    assert pricing.quote_cost("openai/gpt-oss-20b", None, 10, provider="groq") == (None, None)


def _local_provider_without_price(monkeypatch, model="llama3"):
    calls = []

    async def fake_generate(config, prompt):
        calls.append(config["name"])
        return {"provider": config["name"], "model": config["model"], "answer": "OK",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}

    monkeypatch.setattr(openai_compat, "generate", fake_generate)
    providers.save_provider("ollama", base_url="http://localhost:11434/v1", model=model)
    return calls


def test_model_without_price_is_blocked_before_the_provider_is_called(monkeypatch):
    calls = _local_provider_without_price(monkeypatch)
    r = client.post("/api/gateway/request", json={"provider": "ollama", "prompt": "hi"})
    assert r.status_code == 403 and "price" in r.json()["detail"]
    assert calls == []
    with closing(sqlite3.connect(db_path())) as conn:
        (row,) = conn.execute("SELECT status_code, cost_usd, price_version_id, error FROM requests").fetchall()
    assert row[:3] == (403, None, None) and "No price" in row[3]   # never logged as $0


def test_similar_model_price_cannot_authorize_a_gateway_request(monkeypatch):
    calls = _local_provider_without_price(monkeypatch, model="test-model-001")
    pricing_versions.create_version("ollama", "test-model", "1", "2", effective_from=pricing_versions.now())
    pricing_versions.create_version("other", "test-model-001", "3", "4", effective_from=pricing_versions.now())

    response = client.post("/api/gateway/request", json={"provider": "ollama", "prompt": "hi"})
    assert response.status_code == 403 and "price" in response.json()["detail"]
    assert calls == []
    assert _logged() == [(None, None)]


def test_model_without_price_is_blocked_with_api_keys_on(monkeypatch):
    from app.governance import users

    calls = _local_provider_without_price(monkeypatch)
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    users.create_department("Engineering")
    users.create_user("alice", "Engineering")
    users.grant_provider("Engineering", "ollama")
    r = client.post("/api/gateway/request", json={"provider": "ollama", "prompt": "hi"},
                    headers={"X-API-Key": users.create_api_key("alice")})
    assert r.status_code == 403 and calls == []


def test_unpriced_model_is_blocked_with_budget_remaining(monkeypatch):
    from app.governance import budgets, users

    calls = _local_provider_without_price(monkeypatch)
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    users.create_department("Engineering")
    users.create_user("alice", "Engineering")
    users.grant_provider("Engineering", "ollama")
    budgets.set_budget("Engineering", 10)
    assert budgets.budget_status("Engineering")["remaining"] == 10

    response = client.post(
        "/api/gateway/request",
        json={"provider": "ollama", "prompt": "hi"},
        headers={"X-API-Key": users.create_api_key("alice")},
    )
    assert response.status_code == 403
    assert "price" in response.json()["detail"].lower()
    assert calls == []
    assert _logged() == [(None, None)]


def test_admin_price_of_zero_allows_a_free_local_model(monkeypatch):
    calls = _local_provider_without_price(monkeypatch)
    providers.save_provider("ollama", base_url="http://localhost:11434/v1", model="llama3",
                            price_in=0, price_out=0)
    assert client.post("/api/gateway/request", json={"provider": "ollama", "prompt": "hi"}).status_code == 200
    assert calls == ["ollama"]
    used = pricing_versions.get_price("ollama", "llama3")
    assert _logged() == [("0.000000000000", used["id"])]


def test_price_check_error_blocks_the_request_with_503(monkeypatch):
    calls = _local_provider_without_price(monkeypatch)
    providers.save_provider("ollama", base_url="http://localhost:11434/v1", model="llama3",
                            price_in=0, price_out=0)   # priced, so only the failing check can stop it

    def broken(provider, model, at):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(pricing, "_resolve_price", broken)
    r = client.post("/api/gateway/request", json={"provider": "ollama", "prompt": "hi"})
    assert r.status_code == 503 and "price could not be checked" in r.json()["detail"]
    assert calls == []
    with closing(sqlite3.connect(db_path())) as conn:
        (row,) = conn.execute("SELECT status_code, cost_usd, price_version_id, error FROM requests").fetchall()
    assert row == (503, None, None, "Price check error")
