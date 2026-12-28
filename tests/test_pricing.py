import sqlite3
from contextlib import closing

from fastapi.testclient import TestClient

from app.gateway import groq_client, openai_compat
from app.governance import pricing, pricing_versions, providers
from app.governance.db import db_path, init_db
from app.main import app

client = TestClient(app)


def test_calculate_cost_known_model():
    # 1M in + 1M out on gpt-oss-20b = 0.075 + 0.30
    assert pricing.calculate_cost("openai/gpt-oss-20b", 1_000_000, 1_000_000) == 0.375
    assert pricing.calculate_cost("openai/gpt-oss-20b", 1000, 500) == 0.000225


def test_prefix_match_and_unknown_model():
    assert pricing.calculate_cost("gemini-3.8-flash-001", 1_000_000, 0) == 0.75
    # the longer name wins: flash-lite is not priced as flash
    assert pricing.calculate_cost("gemini-3.5-flash-lite", 1_000_000, 0) == 0.30
    assert pricing.calculate_cost("gemini-3.5-flash", 1_000_000, 0) == 1.50
    assert pricing.calculate_cost("mystery-model", 10, 10) is None
    assert pricing.calculate_cost(None, 10, 10) is None
    assert pricing.calculate_cost("openai/gpt-oss-20b", None, 10) is None


def test_override_file(tmp_path, monkeypatch):
    f = tmp_path / "prices.json"
    f.write_text('{"my-model": [1.0, 2.0]}', encoding="utf-8")
    monkeypatch.setattr(pricing, "OVERRIDE_FILE", f)
    assert pricing.calculate_cost("my-model", 1_000_000, 1_000_000) == 3.0
    f.write_text("not json", encoding="utf-8")  # broken file must not crash
    assert pricing.calculate_cost("openai/gpt-oss-20b", 1_000_000, 0) == 0.075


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
    assert cost == 0.000225


def test_gateway_logs_provider_specific_costs_for_shared_model(monkeypatch, tmp_path):
    monkeypatch.setattr(pricing, "OVERRIDE_FILE", tmp_path / "prices.json")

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
    assert rows == [("provider-a", "shared", 1.00), ("provider-b", "shared", 2.50)]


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
    assert _logged() == [(0.000225, used["id"])]


def test_price_change_keeps_old_request_cost_and_version(monkeypatch):
    _gpt_oss_request(monkeypatch)
    old = pricing_versions.get_price("groq", "openai/gpt-oss-20b")
    new = pricing_versions.create_version("groq", "openai/gpt-oss-20b", "1", "2",
                                          effective_from=pricing_versions.now())
    _gpt_oss_request(monkeypatch)
    # 1000 * $1/1M + 500 * $2/1M = $0.002; the first row keeps its cost and version
    assert _logged() == [(0.000225, old["id"]), (0.002, new["id"])]


def test_unknown_price_records_no_version():
    assert pricing.quote_cost("mystery-model", 10, 10, provider="groq") == (None, None)
    assert pricing.quote_cost("openai/gpt-oss-20b", None, 10, provider="groq") == (None, None)


def _local_provider_without_price(monkeypatch, tmp_path):
    monkeypatch.setattr(pricing, "OVERRIDE_FILE", tmp_path / "prices.json")
    calls = []

    async def fake_generate(config, prompt):
        calls.append(config["name"])
        return {"provider": config["name"], "model": config["model"], "answer": "OK",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}

    monkeypatch.setattr(openai_compat, "generate", fake_generate)
    providers.save_provider("ollama", base_url="http://localhost:11434/v1", model="llama3")
    return calls


def test_model_without_price_is_blocked_before_the_provider_is_called(monkeypatch, tmp_path):
    calls = _local_provider_without_price(monkeypatch, tmp_path)
    r = client.post("/api/gateway/request", json={"provider": "ollama", "prompt": "hi"})
    assert r.status_code == 403 and "price" in r.json()["detail"]
    assert calls == []
    with closing(sqlite3.connect(db_path())) as conn:
        (row,) = conn.execute("SELECT status_code, cost_usd, price_version_id, error FROM requests").fetchall()
    assert row[:3] == (403, None, None) and "No price" in row[3]   # never logged as $0


def test_model_without_price_is_blocked_with_api_keys_on(monkeypatch, tmp_path):
    from app.governance import users

    calls = _local_provider_without_price(monkeypatch, tmp_path)
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    users.create_department("Engineering")
    users.create_user("alice", "Engineering")
    users.grant_provider("Engineering", "ollama")
    r = client.post("/api/gateway/request", json={"provider": "ollama", "prompt": "hi"},
                    headers={"X-API-Key": users.create_api_key("alice")})
    assert r.status_code == 403 and calls == []


def test_unpriced_model_is_blocked_with_budget_remaining(monkeypatch, tmp_path):
    from app.governance import budgets, users

    calls = _local_provider_without_price(monkeypatch, tmp_path)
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


def test_admin_price_of_zero_allows_a_free_local_model(monkeypatch, tmp_path):
    calls = _local_provider_without_price(monkeypatch, tmp_path)
    providers.save_provider("ollama", base_url="http://localhost:11434/v1", model="llama3",
                            price_in=0, price_out=0)
    assert client.post("/api/gateway/request", json={"provider": "ollama", "prompt": "hi"}).status_code == 200
    assert calls == ["ollama"]
    used = pricing_versions.get_price("ollama", "llama3")
    assert _logged() == [(0.0, used["id"])]


def test_price_check_error_blocks_the_request_with_503(monkeypatch, tmp_path):
    calls = _local_provider_without_price(monkeypatch, tmp_path)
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
