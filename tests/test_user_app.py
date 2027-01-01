"""v0.3.0: the user page (/app) - sign in with an API key, ask, see your own usage."""
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.gateway import gemini_client, groq_client
from app.governance import budgets, providers, users
from app.main import app

client = TestClient(app)
ME, USAGE, ASK = "/app/api/me", "/app/api/usage", "/api/gateway/request"


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    from app.userapp import routes
    routes._fails.clear()

    def fake(name):
        async def generate(prompt, *, deadline=None):
            return {"provider": name, "model": "m", "answer": "hi there",
                    "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}}
        return generate

    monkeypatch.setattr(groq_client, "generate", fake("groq"))
    monkeypatch.setattr(gemini_client, "generate", fake("gemini"))
    providers.save_provider("groq", model="openai/gpt-oss-20b", api_key="gsk_secret_key_1111")
    providers.save_provider("gemini", model="gemini-flash-lite-latest", api_key="AIza_secret_key_2222",
                            price_in=1, price_out=2)  # deny by default: the model needs a price
    providers.save_provider("acme", base_url="https://api.acme.example/v1", model="acme-1", api_key="acme_secret_3333")
    for dept, user in (("Engineering", "alice"), ("Interns", "ivy")):
        users.create_department(dept)
        users.create_user(user, dept)
    users.grant_provider("Engineering", "groq")
    users.grant_provider("Engineering", "acme")
    users.grant_provider("Interns", "gemini")


def key(user):
    return {"X-API-Key": users.create_api_key(user)}


def test_page_and_files_are_served_with_the_strict_policy():
    page = client.get("/app")
    assert page.status_code == 200 and "script-src 'self'" in page.headers["content-security-policy"]
    assert "<script>" not in page.text and "style=" not in page.text          # nothing inline
    assert 'id="form-login"' in page.text and 'id="form-signup"' in page.text and 'id="form-key"' not in page.text
    for name in ("app.js", "app.css", "dashboard.css"):
        assert client.get(f"/app/static/{name}").status_code == 200
    assert client.get("/app/static/../routes.py").status_code in (404, 422)
    assert client.get("/app/static/secret.key").status_code == 404


@pytest.mark.parametrize("path", [ME, USAGE])
def test_needs_a_valid_key(path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"X-API-Key": "wrong"}).status_code == 401


def test_revoked_or_disabled_key_is_refused():
    headers = key("alice")
    assert client.get(ME, headers=headers).status_code == 200
    users.set_user_active("alice", False)
    assert client.get(ME, headers=headers).status_code == 401


def test_me_lists_only_providers_the_department_may_use():
    me = client.get(ME, headers=key("alice")).json()
    assert me["user"] == "alice" and me["department"] == "Engineering"
    assert sorted(p["name"] for p in me["providers"]) == ["acme", "groq"]
    assert [p["name"] for p in client.get(ME, headers=key("ivy")).json()["providers"]] == ["gemini"]


def test_me_never_shows_keys_or_addresses():
    text = client.get(ME, headers=key("alice")).text
    for secret in ("gsk_secret", "AIza_secret", "acme_secret", "api.acme.example", "base_url", "key_hint"):
        assert secret not in text


def test_me_hides_a_provider_that_was_removed():
    providers.delete_provider("acme")
    assert [p["name"] for p in client.get(ME, headers=key("alice")).json()["providers"]] == ["groq"]


def test_me_budget_exact_fields_and_legacy_numbers():
    budgets.set_budget("Engineering", Decimal("123456.123456789123"))
    b = client.get(ME, headers=key("alice")).json()["budget"]
    assert b["limit_exact"] == b["remaining_exact"] == "123456.123456789123"
    assert b["spent_exact"] == "0.000000000000"
    assert all(isinstance(b[k], (int, float)) for k in ("limit", "spent", "remaining"))
    unlimited = client.get(ME, headers=key("ivy")).json()["budget"]
    assert unlimited["limit_exact"] is unlimited["remaining_exact"] is None
    assert unlimited["spent_exact"] == "0.000000000000"


def test_budget_display_prefers_exact_fields():
    js = client.get("/app/static/app.js").text
    assert "money(b.limit_exact ?? b.limit)" in js
    assert "money(b.remaining_exact ?? b.remaining)" in js


def test_budget_is_the_users_own_department():
    budgets.set_budget("Engineering", 10)
    b = client.get(ME, headers=key("alice")).json()["budget"]
    assert b["limit"] == 10 and b["state"] == "ok"
    assert client.get(ME, headers=key("ivy")).json()["budget"]["state"] == "no_budget"


def test_usage_counts_only_my_own_requests():
    a, i = key("alice"), key("ivy")
    for _ in range(2):
        assert client.post(ASK, json={"provider": "groq", "prompt": "hello"}, headers=a).status_code == 200
    assert client.post(ASK, json={"provider": "gemini", "prompt": "hello"}, headers=i).status_code == 200
    mine = client.get(USAGE, headers=a).json()
    assert mine["month"]["cost_usd_exact"] == "0.000000000000"
    assert mine["month"]["requests"] == 2 and mine["month"]["tokens"] == 14
    assert {r["provider"] for r in mine["recent"]} == {"groq"} and len(mine["recent"]) == 2
    assert client.get(USAGE, headers=i).json()["month"]["requests"] == 1


def test_usage_shows_blocked_requests_without_the_prompt():
    h = key("alice")
    r = client.post(ASK, json={"provider": "groq", "prompt": "my card 4111 1111 1111 1111"}, headers=h)
    assert r.status_code == 400
    u = client.get(USAGE, headers=h)
    assert u.json()["month"]["blocked"] == 1 and "4111" not in u.text
    assert "security filter" in u.json()["recent"][0]["error"].lower()


def test_asking_from_the_page_uses_the_same_checks():
    h = key("alice")
    assert client.post(ASK, json={"provider": "gemini", "prompt": "hi"}, headers=h).status_code == 403   # not allowed
    budgets.set_budget("Engineering", 0.0001)
    from app.governance.db import log_request
    log_request(user_name="alice", department="Engineering", provider="groq", model="m", prompt_tokens=1, completion_tokens=1,
                total_tokens=2, cost_usd=1.0, status_code=200, success=True, latency_ms=1, error=None)
    r = client.post(ASK, json={"provider": "groq", "prompt": "hi"}, headers=h)
    assert r.status_code == 429 and "budget" in r.json()["detail"]


def test_wrong_keys_are_rate_limited():
    codes = [client.get(ME, headers={"X-API-Key": f"bad{n}"}).status_code for n in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429, 429]
    assert client.get(ME, headers=key("alice")).status_code == 429          # same address stays blocked for a while


# ---------------------------------------------------------------- shared with the network
def test_when_shared_the_admin_dashboard_answers_only_this_computer(monkeypatch):
    monkeypatch.setenv("YANTGUARD_SHARE", "1")
    other = TestClient(app, client=("192.168.1.50", 5555))
    assert other.get("/dashboard/login").status_code == 403
    assert other.post("/dashboard/api/login", json={"username": "a", "password": "b"}).status_code == 403
    assert other.get("/app").status_code == 200                       # the user page and gateway still work
    assert other.get("/health").status_code == 200
    local = TestClient(app, client=("127.0.0.1", 5555))
    assert local.get("/dashboard/login").status_code == 200


def test_not_shared_nothing_changes():
    other = TestClient(app, client=("192.168.1.50", 5555))
    assert other.get("/dashboard/login").status_code == 200


# ------------------------------------------------------------ the page opens only in the desktop app
APP = {"User-Agent": "Mozilla/5.0 YantGuardDesktop/0.3.0"}
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/130 Safari/537.36"}


@pytest.fixture
def app_only(monkeypatch):
    monkeypatch.setenv("YANTGUARD_APP_ONLY", "true")


def test_browser_gets_a_friendly_page_not_the_chat(app_only):
    r = client.get("/app", headers=BROWSER)
    assert r.status_code == 403 and "YantChat app" in r.text and "form-ask" not in r.text
    assert client.get("/app").status_code == 403                                  # no User-Agent at all


def test_browser_cannot_load_the_files_or_the_data(app_only):
    for path in ("/app/static/app.js", "/app/static/app.css", ME, USAGE):
        r = client.get(path, headers={**BROWSER, **key("alice")})
        assert r.status_code == 403, path


def test_desktop_app_gets_everything(app_only):
    assert client.get("/app", headers=APP).status_code == 200
    assert client.get("/app/static/app.js", headers=APP).status_code == 200
    h = {**APP, **key("alice")}
    assert client.get(ME, headers=h).status_code == 200 and client.get(USAGE, headers=h).status_code == 200


def test_the_gate_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("YANTGUARD_APP_ONLY", "false")
    assert client.get("/app", headers=BROWSER).status_code == 200


def test_the_gate_is_on_by_default(monkeypatch):
    monkeypatch.delenv("YANTGUARD_APP_ONLY")
    assert client.get("/app", headers=BROWSER).status_code == 403


def test_the_not_app_page_loads_its_style_from_a_public_file(app_only):
    page = client.get("/app", headers=BROWSER).text
    assert "/dashboard/static/dashboard.css" in page
    assert client.get("/dashboard/static/dashboard.css", headers=BROWSER).status_code == 200


def test_the_desktop_app_sends_the_word_the_server_looks_for():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
    import yantguard_desktop

    from app.userapp.routes import APP_MARKER
    assert APP_MARKER in yantguard_desktop.USER_AGENT


# ---------------------------------------------------------------- chat layout (v0.3.x)
def test_chat_page_has_the_chat_layout_pieces():
    html = client.get("/app", headers=APP).text
    for ident in ("sidebar", "new-chat", "provider", "model", "theme", "signout", "welcome", "messages",
                  "form-ask", "prompt", "ask", "count", "view-usage", "kpis", "recent", "budget", "chat-title"):
        assert f'id="{ident}"' in html, ident


def test_answers_are_built_from_text_nodes_never_html():
    """Formatted answers must not be able to inject markup: the script may not use innerHTML and friends."""
    js = (Path(__file__).resolve().parent.parent / "app" / "userapp" / "static" / "app.js").read_text(encoding="utf-8")
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert banned not in js, banned


def test_regenerate_never_replaces_an_older_answer_after_a_failed_save():
    """CI has no browser, so this only checks that the page sends replace_last when its last answer was saved."""
    js = (Path(__file__).resolve().parent.parent / "app" / "userapp" / "static" / "app.js").read_text(encoding="utf-8")
    save = js.split("async function saveExchange", 1)[1].split("\n}", 1)[0]
    assert "replace_last: !!(replace && currentChatId && lastSaved)" in save
    done, failed = save.split("catch (e)", 1)
    assert "lastSaved = true" in done and "lastSaved = false" in failed


def test_me_tells_the_page_the_prompt_limits():
    from app.gateway.schemas import MAX_PROMPT_CHARS
    limits = client.get(ME, headers=key("alice")).json()["limits"]
    assert limits == {"prompt_chars": MAX_PROMPT_CHARS, "message_chars": 4000}
