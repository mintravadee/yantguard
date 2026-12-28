"""v0.2: AI providers added by the company in the dashboard."""
import asyncio
import json
import os
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from app.gateway import groq_client, model_list, openai_compat
from app.governance import db, pricing, providers, users
from app.governance.users import GovernanceError
from app.main import app
from tests.provider_helpers import API, SECRET, Fake

pytestmark = pytest.mark.usefixtures("clean")


def gateway(provider="acme", prompt="hello", key=None):
    return TestClient(app).post("/api/gateway/request", json={"provider": provider, "prompt": prompt},
                                headers={"X-API-Key": key} if key else {})


def add_acme(url, **extra):
    base = dict(name="acme", label="Acme AI", base_url=url, model="acme-1", api_key=SECRET)
    base.update(extra)
    return providers.save_provider(**base)


# ------------------------------------------------------------ encryption and masking
def test_keys_are_encrypted_in_the_database(fake):
    add_acme(fake)
    with db.get_conn() as conn:
        stored = conn.execute("SELECT api_key_enc FROM providers WHERE name='acme'").fetchone()[0]
    assert SECRET not in stored and stored.startswith("gAAAA")
    assert providers.get_custom("acme")["api_key"] == SECRET
    assert (db.db_path().parent / "secret.key").exists()


def test_a_lost_key_file_means_no_key_not_a_crash(fake, tmp_path):
    add_acme(fake)
    (db.db_path().parent / "secret.key").unlink()
    providers._fernets.clear()
    assert providers.get_custom("acme")["api_key"] == ""


def test_listing_never_contains_the_full_key(fake):
    add_acme(fake)
    text = json.dumps(providers.list_providers())
    assert SECRET not in text and "7890" in text  # only the last 4 characters
    assert providers.mask("") == "" and providers.mask("short") == "…"


# ------------------------------------------------------------ validation
@pytest.mark.parametrize("kwargs", [
    dict(base_url="ftp://x.com/v1"),                       # wrong scheme
    dict(base_url="http://example.com/v1"),                # plain http to another computer
    dict(base_url="https://user:pw@example.com/v1"),       # credentials inside the URL
    dict(base_url="not a url"),
    dict(model=""),                                        # model required
    dict(api_key="has a space"),
    dict(api_key=""),                                      # key required for a remote provider
    dict(price_in=1.0),                                    # one price without the other
    dict(name="Bad Name"), dict(name="a"),
])
def test_bad_provider_settings_are_refused(kwargs):
    args = dict(name="acme", label="Acme", base_url="https://api.example.com/v1", model="m", api_key="k" * 12)
    args.update(kwargs)
    with pytest.raises(GovernanceError):
        providers.save_provider(**args)


def test_local_model_needs_no_key_and_http_is_allowed():
    providers.save_provider("ollama", base_url="http://localhost:11434/v1", model="llama3")
    pv = {p["name"]: p for p in providers.list_providers()}["ollama"]
    assert pv["configured"] and pv["key_hint"] == ""


def test_builtin_name_cannot_be_hijacked_and_needs_a_key():
    with pytest.raises(GovernanceError):
        providers.save_provider("gemini", api_key="")          # no key anywhere
    providers.save_provider("gemini", api_key="g" * 20, base_url="https://evil.example")
    row = {p["name"]: p for p in providers.list_providers()}["gemini"]
    assert row["base_url"] is None and row["kind"] == "builtin"


def test_blank_key_on_update_keeps_the_saved_key(fake):
    add_acme(fake)
    providers.save_provider("acme", base_url=fake, model="acme-2", api_key="")
    got = providers.get_custom("acme")
    assert got["api_key"] == SECRET and got["model"] == "acme-2"


# ------------------------------------------------------------ the adapter
def test_adapter_builds_the_request_and_reads_the_answer():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers["authorization"], json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 4}})

    cfg = {"name": "acme", "base_url": "https://api.example.com/v1/", "model": "m1", "api_key": "k"}
    out = asyncio.run(openai_compat.generate(cfg, "hello", transport=httpx.MockTransport(handler)))
    assert seen["url"] == "https://api.example.com/v1/chat/completions" and seen["auth"] == "Bearer k"
    assert seen["body"] == {"model": "m1", "messages": [{"role": "user", "content": "hello"}]}
    assert out == {"provider": "acme", "model": "m1", "answer": "hi",
                   "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": None}}


@pytest.mark.parametrize("pasted, base", [
    ("https://api.meta.ai/v1/responses", "https://api.meta.ai/v1"),
    ("https://api.meta.ai/v1/chat/completions/", "https://api.meta.ai/v1"),
    ("https://api.meta.ai/v1/messages", "https://api.meta.ai/v1"),
    ("https://api.openai.com/v1/", "https://api.openai.com/v1"),
    ("https://api.deepseek.com", "https://api.deepseek.com"),
])
def test_a_pasted_endpoint_url_is_reduced_to_the_base_url(pasted, base):
    assert providers.normalize_base_url(pasted) == base
    assert openai_compat.chat_url(pasted) == base + "/chat/completions"
    providers.save_provider("meta", base_url=pasted, model="muse-spark-1.1", api_key="k" * 12)
    assert providers.get_custom("meta")["base_url"] == base


@pytest.mark.parametrize("payload", [{}, {"choices": []}, {"choices": [{"message": {"content": ""}}]}, "garbage"])
def test_adapter_rejects_unusable_answers(payload):
    cfg = {"name": "acme", "base_url": "https://x.example", "model": "m", "api_key": "k"}
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json=payload) if payload != "garbage" else httpx.Response(200, text="<html>"))
    with pytest.raises(ValueError):
        asyncio.run(openai_compat.generate(cfg, "x", transport=transport))


def test_adapter_keeps_only_the_status_of_a_provider_error():
    cfg = {"name": "acme", "base_url": "https://x.example", "model": "m", "api_key": "k"}
    transport = httpx.MockTransport(lambda r: httpx.Response(429, json={"error": SECRET}))
    with pytest.raises(openai_compat.ProviderStatusError) as exc:
        asyncio.run(openai_compat.generate(cfg, "x", transport=transport))
    assert exc.value.status_code == 429 and SECRET not in str(exc.value)


# ------------------------------------------------------------ through the real gateway
def test_gateway_uses_a_custom_provider_end_to_end(fake):
    add_acme(fake, price_in=2.0, price_out=4.0)
    r = gateway()
    assert r.status_code == 200 and r.json()["answer"] == "OK from fake" and r.json()["model"] == "acme-1"
    assert Fake.seen[0]["auth"] == f"Bearer {SECRET}" and Fake.seen[0]["path"] == "/v1/chat/completions"
    assert pricing.calculate_cost("acme-1", 1000, 500, provider="acme") == Decimal("0.004")  # price typed by the admin
    with db.get_conn() as conn:
        row = conn.execute("SELECT provider, model, cost_usd FROM requests").fetchone()
    assert (row["provider"], row["model"]) == ("acme", "acme-1") and row["cost_usd"] == "0.004000000000"


def test_unknown_or_removed_provider_is_422(fake):
    assert gateway("openai").status_code == 422
    add_acme(fake, price_in=1, price_out=2)  # deny by default: the model needs a price
    assert gateway().status_code == 200
    providers.delete_provider("acme")
    assert gateway().status_code == 422


@pytest.mark.parametrize("status, expected", [(401, 503), (402, 503), (404, 503), (429, 429), (500, 502), (503, 503)])
def test_provider_errors_map_like_the_built_in_ones_and_leak_nothing(fake, status, expected):
    add_acme(fake, price_in=1, price_out=2)  # deny by default: the model needs a price
    Fake.status = status
    r = gateway()
    assert r.status_code == expected and SECRET not in r.text


def test_payment_required_says_so_in_plain_words(fake):
    add_acme(fake, price_in=1, price_out=2)  # deny by default: the model needs a price
    Fake.status = 402
    r = gateway()
    assert r.status_code == 503 and "no credit" in r.json()["detail"]


def test_provider_that_is_down_gives_502(fake):
    add_acme("http://127.0.0.1:9/v1", price_in=1, price_out=2)  # deny by default: the model needs a price
    assert gateway().status_code == 502


def test_departments_need_permission_for_custom_providers_too(fake, monkeypatch):
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    add_acme(fake, price_in=1, price_out=2)  # deny by default: the model needs a price
    users.create_department("Eng")
    users.create_user("alice", "Eng")
    key = users.create_api_key("alice")
    assert gateway(key=key).status_code == 403
    users.grant_provider("Eng", "acme")
    assert gateway(key=key).status_code == 200


def test_removing_a_provider_removes_department_access(fake):
    add_acme(fake)
    users.create_department("Eng")
    users.grant_provider("Eng", "acme")
    providers.delete_provider("acme")
    assert users.allowed_providers("Eng") == []
    with pytest.raises(GovernanceError):
        users.grant_provider("Eng", "acme")


# ------------------------------------------------------------ built-in providers use the dashboard key
def test_key_saved_in_the_dashboard_reaches_the_builtin_client(monkeypatch):
    seen = {}

    async def fake_generate(prompt):
        seen["key"], seen["model"] = os.getenv("GROQ_API_KEY"), os.getenv("GROQ_MODEL")
        return {"provider": "groq", "model": "m", "answer": "hi", "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
    monkeypatch.setattr(groq_client, "generate", fake_generate)

    assert gateway("groq").status_code == 503                        # nothing configured
    providers.save_provider("groq", api_key="gsk-dashboard-key-1234", model="my-model",
                            price_in=1, price_out=2)  # deny by default: the model needs a price
    assert gateway("groq").status_code == 200
    assert seen == {"key": "gsk-dashboard-key-1234", "model": "my-model"}
    providers.delete_provider("groq")                                # back to nothing
    assert os.getenv("GROQ_API_KEY") is None and gateway("groq").status_code == 503


def test_dashboard_key_wins_over_env_and_removal_restores_it(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "from-env-key-0000")
    providers.save_provider("groq", api_key="from-dashboard-1111")
    assert os.environ["GROQ_API_KEY"] == "from-dashboard-1111"
    assert {p["name"]: p for p in providers.list_providers()}["groq"]["key_source"] == "dashboard"
    providers.delete_provider("groq")
    assert os.environ["GROQ_API_KEY"] == "from-env-key-0000"
    assert {p["name"]: p for p in providers.list_providers()}["groq"]["key_source"] == ".env"


# ------------------------------------------------------------ the dashboard API
def test_dashboard_requires_sign_in_for_providers():
    c = TestClient(app)
    assert c.get(f"{API}/providers").status_code == 401
    assert c.post(f"{API}/providers", json={"name": "acme"}).status_code == 401
    assert c.post(f"{API}/providers/acme/delete", json={}).status_code == 401
    assert c.post(f"{API}/providers/acme/test", json={}).status_code == 401


def test_add_test_list_and_remove_from_the_dashboard(admin, fake):
    body = {"name": "acme", "label": "Acme AI", "base_url": fake, "model": "acme-1", "api_key": SECRET}
    assert admin.post(f"{API}/providers", json=body).status_code == 200

    listed = admin.get(f"{API}/providers")
    assert SECRET not in listed.text
    acme = next(p for p in listed.json()["providers"] if p["name"] == "acme")
    assert acme["configured"] and acme["key_hint"].endswith("7890") and "api_key" not in acme

    ok = admin.post(f"{API}/providers/acme/test", json={}).json()
    assert ok["ok"] and "acme-1" in ok["message"]

    Fake.status = 401
    bad = admin.post(f"{API}/providers/acme/test", json={}).json()
    assert not bad["ok"] and bad["status"] == 503 and SECRET not in json.dumps(bad)

    log = json.dumps(admin.get(f"{API}/manage").json()["actions"])
    assert "saved provider" in log and "tested provider" in log and SECRET not in log

    assert admin.get(f"{API}/manage").json()["providers"][-1] == "acme"      # appears in the access checkboxes
    assert admin.post(f"{API}/providers/acme/delete", json={}).status_code == 200
    assert admin.post(f"{API}/providers/acme/delete", json={}).status_code == 400
    assert "acme" not in admin.get(f"{API}/manage").json()["providers"]


def test_dashboard_reports_friendly_errors(admin):
    r = admin.post(f"{API}/providers", json={"name": "acme", "base_url": "http://example.com", "model": "m", "api_key": "k" * 12})
    assert r.status_code == 400 and "https" in r.json()["detail"]
    t = admin.post(f"{API}/providers/nothing/test", json={}).json()
    assert not t["ok"] and "not set up" in t["message"]
    assert not admin.post(f"{API}/providers/Bad Name!/test", json={}).json()["ok"]


def test_cross_site_post_is_refused(admin):
    r = admin.post(f"{API}/providers", json={"name": "acme"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


# ------------------------------------------------------------ same provider, different key = new entry
def add(admin, name, key, **kw):
    body = {"name": name, "model": "m", "api_key": key, "new": True, **kw}
    return admin.post(f"{API}/providers", json=body)


def test_same_provider_with_another_key_is_a_new_entry(admin, fake):
    first = add(admin, "openai", "sk-first-key-1111", base_url=fake, label="OpenAI").json()
    second = add(admin, "openai", "sk-second-key-2222", base_url=fake, label="OpenAI").json()
    third = add(admin, "openai", "sk-third-key-3333", base_url=fake, label="OpenAI").json()
    assert (first["name"], second["name"], third["name"]) == ("openai", "openai-2", "openai-3")
    rows = {p["name"]: p for p in providers.list_providers()}
    assert rows["openai-2"]["label"] == "OpenAI (2)" and rows["openai"]["key_hint"] != rows["openai-2"]["key_hint"]


def test_same_key_twice_is_refused_and_nothing_is_overwritten(admin, fake):
    add(admin, "openai", "sk-first-key-1111", base_url=fake)
    r = add(admin, "openai", "sk-first-key-1111", base_url=fake)
    assert r.status_code == 400 and "already saved as 'openai'" in r.json()["detail"]
    assert "sk-first-key-1111" not in r.text and [p["name"] for p in providers.list_providers()].count("openai-2") == 0


def test_second_gemini_account_uses_the_openai_style_address(admin):
    providers.save_provider("gemini", model="gemini-3.5-flash-lite", api_key="AIza-key-one-1111")
    r = add(admin, "gemini", "AIza-key-two-2222", model="gemini-3.5-flash-lite").json()
    assert r["name"] == "gemini-2"
    c = providers.get_custom("gemini-2")
    assert c["base_url"].endswith("/v1beta/openai") and c["api_key"] == "AIza-key-two-2222"


def test_editing_still_updates_the_same_entry(admin, fake):
    add(admin, "openai", "sk-first-key-1111", base_url=fake)
    r = admin.post(f"{API}/providers", json={"name": "openai", "base_url": fake, "model": "m2"})   # new defaults to false
    assert r.status_code == 200 and r.json()["name"] == "openai"
    assert [p for p in providers.list_providers() if p["name"] == "openai"][0]["model"] == "m2"


# ------------------------------------------------------------ keys in .env are not used
def test_env_keys_are_ignored_by_default(admin, monkeypatch):
    monkeypatch.delenv("YANTGUARD_ALLOW_ENV_KEYS")
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-from-env-0000")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_from-env-0000")
    assert providers.list_providers() == []          # a fresh install starts with no providers
    assert "from-env" not in json.dumps(providers.list_providers())
    providers.apply_to_environment()
    import os
    assert os.environ["GEMINI_API_KEY"] == "" and os.environ["GROQ_API_KEY"] == ""


def test_gateway_says_not_configured_even_if_env_has_a_key(admin, monkeypatch):
    monkeypatch.delenv("YANTGUARD_ALLOW_ENV_KEYS")
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-from-env-0000")
    r = TestClient(app).post("/api/gateway/request", json={"provider": "gemini", "prompt": "hi"})
    assert r.status_code == 503 and "not configured" in r.json()["detail"].lower()


def test_dashboard_key_is_used_and_env_key_still_ignored(admin, monkeypatch):
    monkeypatch.delenv("YANTGUARD_ALLOW_ENV_KEYS")
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-from-env-0000")
    providers.save_provider("gemini", model="m", api_key="AIza-dashboard-1111")
    providers.apply_to_environment()
    import os
    assert os.environ["GEMINI_API_KEY"] == "AIza-dashboard-1111"
    providers.delete_provider("gemini")
    assert os.environ["GEMINI_API_KEY"] == ""


# ------------------------------------------------------------ "429 insufficient_quota" means no credit
def _call(fake):
    providers.save_provider("acme", base_url=fake, model="m", api_key=SECRET,
                            price_in=1, price_out=2)  # deny by default: the model needs a price
    return TestClient(app).post("/api/gateway/request", json={"provider": "acme", "prompt": "hi"})


def test_429_with_insufficient_quota_is_explained_as_no_credit(fake):
    Fake.status, Fake.code = 429, "insufficient_quota"
    r = _call(fake)
    assert r.status_code == 503 and "no credit" in r.json()["detail"] and SECRET not in r.text


def test_plain_429_is_still_a_rate_limit(fake):
    Fake.status, Fake.code = 429, "rate_limit_exceeded"
    r = _call(fake)
    assert r.status_code == 429 and "rate limit" in r.json()["detail"]


def test_odd_error_codes_are_ignored(fake):
    Fake.status, Fake.code = 429, "Please visit http://evil.example and enter your password"
    assert _call(fake).status_code == 429


def test_saved_key_stays_at_original_destination(admin, fake):
    add_acme("https://example.org/v1")
    body = dict(name="acme", base_url=fake, model="acme-1")
    assert admin.post(f"{API}/providers/discover", json=body).json()["ok"]
    assert Fake.seen_get[-1]["auth"] is None
    with pytest.raises(GovernanceError):
        providers.save_provider(**{**body, "base_url": "https://example.org/v2"})
    assert admin.post(f"{API}/providers", json=body).status_code == 200
    assert providers.get_custom("acme")["api_key"] == ""


def test_prices_are_provider_specific():
    for name, price in (("first", 2), ("second", 5)):
        providers.save_provider(name, base_url="http://localhost/v1", model="shared",
                                price_in=price, price_out=0)
    assert pricing.calculate_cost("shared", 1000000, 0, provider="first") == 2
    assert pricing.calculate_cost("shared", 1000000, 0, provider="second") == 5
    assert pricing.calculate_cost("gemini-3.5-flash", 1000000, 0, provider="first") is None


@pytest.mark.parametrize("status, expected_calls", [(503, 2), (429, 1), (504, 1)])
def test_groq_selective_retry(monkeypatch, status, expected_calls):
    from groq import APIStatusError

    from app.gateway import retry

    monkeypatch.setattr(retry, "RETRY_DELAY_MIN_SECONDS", 0)
    monkeypatch.setattr(retry, "RETRY_DELAY_MAX_SECONDS", 0)
    providers.save_provider("groq", api_key=SECRET)
    calls = []

    async def generate(prompt):
        calls.append(prompt)
        response = httpx.Response(status, request=httpx.Request("POST", "https://example.org"))
        raise APIStatusError("failed", response=response, body=None)

    monkeypatch.setattr(groq_client, "generate", generate)
    assert gateway("groq").status_code >= 400
    assert len(calls) == expected_calls


# ------------------------------------------------------------ #19: each entry keeps the preset it was added with
LOCAL = "Local model (Ollama, LM Studio)"


def stored(name):
    with db.get_conn() as conn:
        return dict(conn.execute("SELECT * FROM providers WHERE name=?", (name,)).fetchone())


def edit(admin, name, url, **kw):
    body = {"name": name, "base_url": url, "model": "shared-model", **kw}   # new=False, no label: like the Edit form
    return admin.post(f"{API}/providers", json=body)


def test_duplicate_local_providers_keep_their_preset(admin, fake):
    first = add(admin, "ollama", None, base_url=fake, model="shared-model", label=LOCAL).json()
    second = add(admin, "ollama", None, base_url=fake, model="shared-model", label=LOCAL).json()
    assert (first["name"], second["name"]) == ("ollama", "ollama-2")
    rows = {p["name"]: p for p in providers.list_providers()}
    assert rows["ollama"]["preset"] == rows["ollama-2"]["preset"] == "ollama"
    assert rows["ollama-2"]["configured"] and rows["ollama-2"]["label"] == LOCAL + " (2)"
    assert stored("ollama")["preset"] == stored("ollama-2")["preset"] == "ollama"


def test_second_gemini_account_keeps_the_gemini_preset(admin):
    providers.save_provider("gemini", model="gemini-3.5-flash-lite", api_key="AIza-key-one-1111")
    add(admin, "gemini", "AIza-key-two-2222", model="gemini-3.5-flash-lite")
    rows = {p["name"]: p for p in providers.list_providers()}
    assert rows["gemini"]["preset"] == rows["gemini-2"]["preset"] == "gemini"


def test_editing_a_duplicate_keeps_label_preset_and_key(admin, fake):
    add(admin, "openai", "sk-first-key-1111", base_url=fake, model="shared-model", label="OpenAI")
    add(admin, "openai", "sk-second-key-2222", base_url=fake, model="shared-model", label="OpenAI")
    before = stored("openai-2")
    r = edit(admin, "openai-2", fake, price_in=1.5, price_out=2.5)
    assert r.status_code == 200 and r.json()["name"] == "openai-2"
    after = stored("openai-2")
    for col in ("name", "label", "kind", "preset", "base_url", "model", "api_key_enc"):
        assert after[col] == before[col], col
    assert after["label"] == "OpenAI (2)" and providers.get_custom("openai-2")["api_key"] == "sk-second-key-2222"


def test_price_edit_on_one_entry_does_not_touch_the_other(admin, fake):
    add(admin, "ollama", None, base_url=fake, model="shared-model", label=LOCAL, price_in=1, price_out=2)
    add(admin, "ollama", None, base_url=fake, model="shared-model", label=LOCAL, price_in=1, price_out=2)
    first_before = stored("ollama")
    second_before = stored("ollama-2")
    assert edit(admin, "ollama-2", fake, price_in=7, price_out=9).status_code == 200
    second_after = stored("ollama-2")
    for col in ("name", "label", "kind", "base_url", "model", "api_key_enc"):   # the edited entry keeps its settings
        assert second_after[col] == second_before[col], col
    assert second_after["preset"] == "ollama"
    rows = {p["name"]: p for p in providers.list_providers()}
    assert (rows["ollama-2"]["price_in"], rows["ollama-2"]["price_out"]) == (7, 9)
    assert (rows["ollama"]["price_in"], rows["ollama"]["price_out"]) == (1, 2)
    assert stored("ollama") == first_before


def test_null_preset_is_guessed_for_display_only(admin, fake):
    add(admin, "ollama", None, base_url=fake, model="shared-model", label=LOCAL)
    add(admin, "ollama", None, base_url=fake, model="shared-model", label=LOCAL)
    with db.get_conn() as conn:                       # an entry saved before the preset column existed
        conn.execute("UPDATE providers SET preset=NULL WHERE name='ollama-2'")
    view = [p for p in providers.list_providers() if p["name"] == "ollama-2"][0]
    assert view["preset"] == "ollama-2"               # display fallback: the ID, as before
    assert edit(admin, "ollama-2", fake, price_in=3, price_out=4).status_code == 200
    after = stored("ollama-2")
    assert after["preset"] is None and after["label"] == LOCAL + " (2)"   # nothing guessed is written back


def test_old_database_gets_the_preset_column_without_losing_rows(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    monkeypatch.setenv("YANTGUARD_DB", str(path))
    import sqlite3
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE providers (name TEXT PRIMARY KEY, label TEXT NOT NULL, kind TEXT NOT NULL,
                    base_url TEXT, model TEXT, api_key_enc TEXT, price_in REAL, price_out REAL,
                    updated_at TEXT NOT NULL DEFAULT 'x')""")
    conn.execute("INSERT INTO providers (name, label, kind, base_url, model) "
                 "VALUES ('ollama-2', 'Local (2)', 'openai', 'http://127.0.0.1:1/v1', 'shared-model')")
    conn.commit()
    conn.close()
    db.init_db()
    db.init_db()                                      # running it again is harmless
    row = stored("ollama-2")
    assert row["preset"] is None and (row["label"], row["model"]) == ("Local (2)", "shared-model")


# ------------------------------------------------------------ #19: upgrading a database made before the preset column
OLD_PROVIDERS = """CREATE TABLE providers (
    name        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('builtin', 'openai')),
    base_url    TEXT,
    model       TEXT,
    api_key_enc TEXT,
    price_in    REAL,
    price_out   REAL,
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
)"""
DUMMY_KEYS = {"openai": "sk-dummy-first-1111", "openai-2": "sk-dummy-second-2222"}


def old_database(tmp_path, monkeypatch):
    """Old schema with four dummy entries: two local without a key, two with an encrypted dummy key."""
    import sqlite3
    path = tmp_path / "old.db"
    monkeypatch.setenv("YANTGUARD_DB", str(path))   # its secret.key is a temporary one next to old.db
    rows = [("ollama", LOCAL, "http://127.0.0.1:9101/v1", None, 1.0, 2.0),
            ("ollama-2", LOCAL + " (2)", "http://127.0.0.1:9102/v1", None, 1.0, 2.0),
            ("openai", "OpenAI", "https://api.openai.com/v1", providers.encrypt(DUMMY_KEYS["openai"]), 3.0, 4.0),
            ("openai-2", "OpenAI (2)", "https://api.openai.com/v1", providers.encrypt(DUMMY_KEYS["openai-2"]),
             3.0, 4.0)]
    conn = sqlite3.connect(path)
    conn.execute(OLD_PROVIDERS)
    conn.executemany("INSERT INTO providers (name, label, kind, base_url, model, api_key_enc, price_in, price_out) "
                     "VALUES (?, ?, 'openai', ?, 'shared-model', ?, ?, ?)", rows)
    conn.commit()
    before = {r[0]: r for r in conn.execute("SELECT * FROM providers")}
    conn.close()
    return before


def test_upgrade_keeps_every_old_value_and_the_dummy_keys_still_decrypt(tmp_path, monkeypatch):
    before = old_database(tmp_path, monkeypatch)
    db.init_db()
    db.init_db()                                      # running it again is harmless
    with db.get_conn() as conn:
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(providers)")]
        after = {r["name"]: r for r in conn.execute("SELECT * FROM providers")}
    assert cols.count("preset") == 1 and cols[-1] == "preset"
    assert set(after) == set(before)
    for name, old in before.items():
        actual = dict(after[name])
        for field in ("price_in", "price_out"):
            if actual[field] is not None:
                actual[field] = Decimal(actual[field])
        assert tuple(actual.values())[:-1] == old, name   # every old value preserved
        assert after[name]["preset"] is None, name    # nothing guessed is written
    for name, key in DUMMY_KEYS.items():
        assert providers.get_custom(name)["api_key"] == key


def test_running_init_db_again_keeps_a_saved_preset(tmp_path, monkeypatch):
    old_database(tmp_path, monkeypatch)
    db.init_db()
    with db.get_conn() as conn:
        conn.execute("UPDATE providers SET preset='ollama' WHERE name='ollama-2'")
    db.init_db()
    assert stored("ollama-2")["preset"] == "ollama" and stored("ollama")["preset"] is None


def test_price_edit_after_upgrade_changes_only_that_entry(tmp_path, monkeypatch):
    old_database(tmp_path, monkeypatch)
    db.init_db()
    untouched = {n: stored(n) for n in ("ollama", "openai")}
    for name, url in (("ollama-2", "http://127.0.0.1:9102/v1"), ("openai-2", "https://api.openai.com/v1")):
        before = stored(name)
        providers.save_provider(name, base_url=url, model="shared-model", price_in=8, price_out=9)  # Edit form
        after = stored(name)
        for col in ("name", "label", "kind", "preset", "base_url", "model", "api_key_enc"):
            assert after[col] == before[col], (name, col)
    assert providers.get_custom("openai-2")["api_key"] == DUMMY_KEYS["openai-2"]
    rows = {p["name"]: p for p in providers.list_providers()}
    assert (rows["ollama-2"]["price_in"], rows["openai-2"]["price_in"]) == (8, 8)
    assert (rows["ollama"]["price_in"], rows["openai"]["price_in"]) == (1, 3)
    assert {n: stored(n) for n in ("ollama", "openai")} == untouched


# ------------------------------------------------------------ saved test results

def listed(admin, name):
    return next(p for p in admin.get(f"{API}/providers").json()["providers"] if p["name"] == name)


def add_fake(admin, fake, **extra):
    body = {"name": "fakeai", "label": "Fake AI", "base_url": fake, "model": "m1", "api_key": SECRET, "new": True, **extra}
    assert admin.post(f"{API}/providers", json=body).status_code == 200


def test_the_last_test_result_is_kept_until_the_settings_change(admin, fake):
    add_fake(admin, fake)
    assert listed(admin, "fakeai")["test"] is None
    admin.post(f"{API}/providers/fakeai/test")
    saved = listed(admin, "fakeai")["test"]
    assert saved["ok"] is True and saved["result"] == "Working" and saved["at"]
    Fake.status = 401
    admin.post(f"{API}/providers/fakeai/test")
    saved = listed(admin, "fakeai")["test"]
    assert saved["ok"] is False and saved["result"] == "Key rejected"
    assert SECRET not in str(saved)
    add_fake(admin, fake, new=False, api_key="another-key-1234")
    assert listed(admin, "fakeai")["test"] is None


@pytest.mark.parametrize(("status", "code", "result"), [
    (401, None, "Key rejected"), (402, None, "No credit left"), (429, "insufficient_quota", "No credit left"),
    (429, None, "Busy or out of quota"), (404, None, "Model not found"), (418, None, "Not working")])
def test_failed_tests_are_named_in_plain_words(admin, fake, status, code, result):
    add_fake(admin, fake)
    Fake.status, Fake.code = status, code
    admin.post(f"{API}/providers/fakeai/test")
    assert listed(admin, "fakeai")["test"]["result"] == result


def test_a_provider_that_is_down_and_a_removed_one(admin, fake):
    add_fake(admin, fake, base_url="http://127.0.0.1:9/v1")
    admin.post(f"{API}/providers/fakeai/test")
    assert listed(admin, "fakeai")["test"]["result"] == "Cannot be reached"
    admin.post(f"{API}/providers/fakeai/delete")
    assert "fakeai" not in providers.last_tests()


def test_cost_this_month_and_where_a_price_came_from(admin, fake):
    add_fake(admin, fake)
    row = listed(admin, "fakeai")
    assert row["price_in"] is None and row["price_source"] is None
    assert row["month"] == {"cost_usd": 0, "requests": 0, "last_answer": None}
    add_fake(admin, fake, new=False, price_in=1, price_out=2)
    assert listed(admin, "fakeai")["price_source"] == "manual"
    assert gateway("fakeai").status_code == 200
    month = listed(admin, "fakeai")["month"]
    assert month["requests"] == 1 and month["cost_usd"] == pytest.approx(0.002) and month["last_answer"]


def test_checking_a_key_also_tells_known_prices(admin, fake, monkeypatch):
    monkeypatch.setattr(model_list, "GROQ_BASE", fake)
    r = admin.post(f"{API}/providers/discover", json={"name": "groq", "api_key": "gsk-test-1234567"}).json()
    assert r["ok"] and r["prices"]["openai/gpt-oss-20b"] == {"in": "0.075", "out": "0.3"}
