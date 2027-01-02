from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.gateway import groq_client
from app.governance import analytics, budgets, pricing_staging, providers, users
from app.governance.db import get_conn
from app.main import app
from tests.provider_helpers import API
from tests.test_pricing_staging import price_file, serve


def test_billing_controls_and_validation(admin, fake):
    page = admin.get("/dashboard").text
    for prefix in ("pv", "pe"):
        assert f'id="{prefix}-free"' in page
        assert f'id="{prefix}-metered"' in page
    url = API + "/providers"
    body = dict(name="test-local", model="test-model", base_url=fake, new=True)
    assert admin.post(url, json={**body, "billing_mode": "invalid"}).status_code == 422
    body["billing_mode"] = "free"
    assert admin.post(url, json={**body, "price_in": "1", "price_out": "2"}).is_error
    assert admin.post(url, json=body).status_code == 200
    assert admin.get(url).json()["providers"][0]["billing_mode"] == "free"


def test_admin_log_records_the_billing_mode(admin, fake):
    body = dict(name="test-local", model="test-model", base_url=fake)
    assert admin.post(API + "/providers", json={**body, "new": True, "billing_mode": "free"}).status_code == 200
    assert admin.post(API + "/providers", json={**body, "new": False, "price_in": "1", "price_out": "2"}).status_code == 200
    saved = [a for a in admin.get(API + "/manage").json()["actions"] if a["action"] == "saved provider"]
    assert [a["detail"] for a in saved] == ["test-local (Metered)", "test-local (Free tier)"]
    assert all(a["admin_name"] for a in saved)


def test_free_requests_keep_tokens_and_history(clean, monkeypatch):
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    monkeypatch.setenv("GROQ_API_KEY", "fake")
    providers.save_provider("groq", model="test-model", price_in="1", price_out="2")
    users.create_department("Engineering")
    users.create_user("alice", "Engineering")
    key = users.create_api_key("alice")
    calls = []

    async def generate(prompt):
        calls.append(True)
        return dict(provider="groq", model="test-model", answer="ok",
                    usage=dict(prompt_tokens=1000, completion_tokens=500, total_tokens=1500))

    monkeypatch.setattr(groq_client, "generate", generate)
    client = TestClient(app)

    def send():
        return client.post("/api/gateway/request", headers={"X-API-Key": key},
                           json={"provider": "groq", "prompt": "test"}).status_code

    users.grant_provider("Engineering", "groq")
    assert send() == 200
    budgets.set_budget("Engineering", Decimal("0.002"))
    assert send() == 429
    providers.save_provider("groq", model="test-model", billing_mode="free")
    assert send() == 200
    users.revoke_provider("Engineering", "groq")
    assert send() == 403
    users.grant_provider("Engineering", "groq")
    providers.save_provider("groq", model="test-model", billing_mode="metered",
                            price_in="1", price_out="2")
    assert send() == 429
    assert len(calls) == 2
    assert budgets.budget_status("Engineering")["spent"] == Decimal("0.002")
    with get_conn() as conn:
        paid, free = conn.execute("SELECT * FROM requests WHERE success=1 ORDER BY id").fetchall()
    assert paid["price_version_id"] and paid["cost_usd"] == "0.002000000000"
    assert free["price_version_id"] is free["cost_usd"] is None
    assert free["total_tokens"] == 1500
    assert [r["billing_mode"] for r in analytics.user_recent("alice") if r["success"]] == ["free", "metered"]


def test_free_without_price_and_model_change(clean, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fake")
    providers.save_provider("groq", model="test-model", billing_mode="free")

    async def generate(prompt):
        return dict(provider="groq", model="test-model", answer="ok", usage={})

    monkeypatch.setattr(groq_client, "generate", generate)
    client = TestClient(app)
    body = dict(provider="groq", prompt="test")
    assert client.post("/api/gateway/request", json=body).status_code == 200
    providers.save_provider("groq", model="test-other")
    assert client.post("/api/gateway/request", json=body).status_code == 403


def test_stale_sync_cannot_apply_to_free_model(clean):
    providers.add_provider("gemini", model="test-model", api_key="fake")
    pricing_staging.run_sync("boss", transport=serve(price_file(test_model=(3, 2))))
    item = next(i for i in pricing_staging.latest_review().items if i.model_name == "test-model")
    providers.save_provider("gemini", model="test-model", billing_mode="free")
    with pytest.raises(users.GovernanceError):
        pricing_staging.approve(item.id, "boss", live_version_id=None)
    assert all(i.model_name != "test-model" for i in pricing_staging.latest_review().items)
