"""v0.3.0: employees sign up, an admin approves, they sign in with email + password."""
import pytest
from fastapi.testclient import TestClient

from app.gateway import groq_client
from app.governance import accounts, providers, users
from app.main import app

client = TestClient(app)
SIGNUP, LOGIN, LOGOUT, ME, USAGE, ASK = ("/app/api/signup", "/app/api/login", "/app/api/logout",
                                          "/app/api/me", "/app/api/usage", "/api/gateway/request")
PW = "correct horse battery"


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    from app.userapp import routes
    for table in (routes._fails, routes._login_fails, routes._signups):
        table.clear()

    async def generate(prompt):
        return {"provider": "groq", "model": "m", "answer": "hi",
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}

    monkeypatch.setattr(groq_client, "generate", generate)
    providers.save_provider("groq", model="m", api_key="gsk_secret_key_1111", price_in=1, price_out=2)  # deny by default: the model needs a price
    users.create_department("Engineering")
    users.grant_provider("Engineering", "groq")


def signup(name="Ann Lee", email="ann@corp.com", password=PW):
    return client.post(SIGNUP, json={"name": name, "email": email, "password": password})


def approved(email="ann@corp.com", name="Ann Lee"):
    assert signup(name, email).status_code == 200
    sid = accounts.list_signups()[-1]["id"]
    return accounts.approve_signup(sid, "Engineering")


def sign_in(email="ann@corp.com", password=PW):
    return client.post(LOGIN, json={"email": email, "password": password})


# ---------------------------------------------------------------- sign up
def test_signup_waits_for_approval_and_cannot_sign_in_yet():
    assert signup().status_code == 200
    pending = accounts.list_signups()
    assert [(p["name"], p["email"]) for p in pending] == [("Ann Lee", "ann@corp.com")]
    assert "password" not in str(pending)
    r = sign_in()
    assert r.status_code == 403 and "waiting for administrator approval" in r.json()["detail"]
    assert users.list_users() == []                                         # no user exists yet


def test_wrong_password_does_not_reveal_the_pending_state():
    signup()
    r = sign_in(password="not the password")
    assert r.status_code == 401 and "approval" not in r.json()["detail"]


@pytest.mark.parametrize("body, words", [
    ({"name": "A", "email": "ann@corp.com", "password": PW}, "name"),
    ({"name": "Ann", "email": "not-an-email", "password": PW}, "email"),
    ({"name": "Ann", "email": "ann@corp.com", "password": "short"}, "at least"),
])
def test_signup_checks_the_input(body, words):
    r = client.post(SIGNUP, json=body)
    assert r.status_code == 400 and words in r.json()["detail"]


def test_same_email_twice_is_refused_in_any_case():
    assert signup().status_code == 200
    r = signup(email="ANN@corp.com")
    assert r.status_code == 400 and "already waiting" in r.json()["detail"]
    approved(email="bob@corp.com", name="Bob")
    assert "already has an account" in signup(email="bob@corp.com").json()["detail"]


def test_company_email_domain_can_be_required(monkeypatch):
    monkeypatch.setenv("YANTGUARD_SIGNUP_DOMAIN", "corp.com")
    assert signup(email="ann@gmail.com").status_code == 400
    assert signup(email="ann@corp.com").status_code == 200


def test_signup_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("YANTGUARD_SIGNUP", "false")
    r = signup()
    assert r.status_code == 400 and "switched off" in r.json()["detail"]


def test_signup_is_rate_limited_per_computer():
    codes = [signup(email=f"u{n}@corp.com").status_code for n in range(12)]
    assert codes[:10] == [200] * 10 and codes[10:] == [429, 429]


def test_rejected_request_can_ask_again():
    signup()
    accounts.reject_signup(accounts.list_signups()[0]["id"])
    assert accounts.list_signups() == []
    assert "not approved" in sign_in().json()["detail"]
    assert signup(name="Ann Again").status_code == 200 and len(accounts.list_signups()) == 1


# ---------------------------------------------------------------- approval and sign in
def test_approval_creates_the_user_in_the_chosen_department():
    name = approved()
    assert name == "Ann Lee"
    row = [u for u in users.list_users() if u["user"] == "Ann Lee"][0]
    assert row["department"] == "Engineering" and row["email"] == "ann@corp.com" and row["active_keys"] == 0
    assert accounts.list_signups() == []


def test_two_people_with_the_same_name_get_different_users():
    assert approved(email="a1@corp.com", name="Sam Roe") == "Sam Roe"
    assert approved(email="a2@corp.com", name="Sam Roe") == "Sam Roe 2"


def test_approval_needs_a_real_department():
    signup()
    with pytest.raises(accounts.GovernanceError):
        accounts.approve_signup(accounts.list_signups()[0]["id"], "Nowhere")
    assert len(accounts.list_signups()) == 1


def test_sign_in_gives_a_token_that_works_like_a_key():
    approved()
    r = sign_in(email="  ANN@corp.com ")
    assert r.status_code == 200 and r.json()["user"] == "Ann Lee" and r.json()["token"].startswith("ygs_")
    h = {"X-API-Key": r.json()["token"]}
    me = client.get(ME, headers=h).json()
    assert me["user"] == "Ann Lee" and [p["name"] for p in me["providers"]] == ["groq"]
    assert client.post(ASK, json={"provider": "groq", "prompt": "hello"}, headers=h).status_code == 200
    assert client.get(USAGE, headers=h).json()["month"]["requests"] == 1       # logged under the user


def test_wrong_password_and_unknown_email_look_the_same():
    approved()
    a, b = sign_in(password="nope nope nope"), sign_in(email="who@corp.com")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_tokens_are_not_stored_in_clear_and_passwords_are_hashed():
    import sqlite3
    from contextlib import closing

    from app.governance.db import db_path
    approved()
    token = sign_in().json()["token"]
    with closing(sqlite3.connect(db_path())) as conn:
        dump = " ".join(str(v) for t in ("user_sessions", "user_logins", "signups")
                        for row in conn.execute(f"select * from {t}") for v in row)
    assert token not in dump and PW not in dump and "pbkdf2" in dump.lower()


def test_logout_ends_the_session():
    approved()
    h = {"X-API-Key": sign_in().json()["token"]}
    assert client.post(LOGOUT, headers=h).status_code == 200
    assert client.get(ME, headers=h).status_code == 401


def test_expired_session_is_refused():
    import sqlite3
    from contextlib import closing

    from app.governance.db import db_path
    approved()
    h = {"X-API-Key": sign_in().json()["token"]}
    with closing(sqlite3.connect(db_path())) as conn, conn:
        conn.execute("UPDATE user_sessions SET expires_at = '2000-01-01T00:00:00.000Z'")
    assert client.get(ME, headers=h).status_code == 401


def test_disabled_user_loses_access_at_once_and_cannot_sign_in():
    approved()
    h = {"X-API-Key": sign_in().json()["token"]}
    users.set_user_active("Ann Lee", False)
    assert client.get(ME, headers=h).status_code == 401
    r = sign_in()
    assert r.status_code == 403 and "disabled" in r.json()["detail"]


def test_wrong_passwords_are_rate_limited_per_email():
    approved()
    codes = [sign_in(password=f"wrong password {n}").status_code for n in range(7)]
    assert codes[:5] == [401] * 5 and codes[5:] == [429, 429]
    assert sign_in().status_code == 429                                        # even the right one waits


def test_session_tokens_cannot_be_forged_with_the_key_prefix():
    assert client.get(ME, headers={"X-API-Key": "ygs_" + "a" * 40}).status_code == 401


# ---------------------------------------------------------------- admin gives an existing user a login
def test_admin_can_set_and_reset_a_login_for_an_existing_user():
    users.create_user("Old Timer", "Engineering")
    accounts.set_login("Old Timer", "old@corp.com", PW)
    assert sign_in("old@corp.com").status_code == 200
    token = sign_in("old@corp.com").json()["token"]
    accounts.set_login("Old Timer", "old@corp.com", "a brand new password")       # reset ends open sessions
    assert client.get(ME, headers={"X-API-Key": token}).status_code == 401
    assert sign_in("old@corp.com").status_code == 401
    assert sign_in("old@corp.com", "a brand new password").status_code == 200


def test_admin_cannot_use_an_email_that_belongs_to_someone_else():
    approved()
    users.create_user("Other", "Engineering")
    with pytest.raises(accounts.GovernanceError):
        accounts.set_login("Other", "ann@corp.com", PW)


def test_removing_a_login_ends_password_sign_in():
    approved()
    token = sign_in().json()["token"]
    accounts.remove_login("Ann Lee")
    assert client.get(ME, headers={"X-API-Key": token}).status_code == 401
    assert sign_in().status_code == 401


def test_api_keys_still_work_for_scripts():
    approved()
    key = users.create_api_key("Ann Lee")
    assert client.post(ASK, json={"provider": "groq", "prompt": "hello"}, headers={"X-API-Key": key}).status_code == 200


# ---------------------------------------------------------------- the desktop-app gate covers the new endpoints
def test_browsers_cannot_sign_up_or_sign_in(monkeypatch):
    monkeypatch.setenv("YANTGUARD_APP_ONLY", "true")
    ua = {"User-Agent": "Mozilla/5.0 Chrome/130"}
    assert client.post(SIGNUP, json={"name": "Ann Lee", "email": "a@corp.com", "password": PW}, headers=ua).status_code == 403
    assert client.post(LOGIN, json={"email": "a@corp.com", "password": PW}, headers=ua).status_code == 403
    app_ua = {"User-Agent": "YantGuardDesktop/0.3.0"}
    assert client.post(SIGNUP, json={"name": "Ann Lee", "email": "a@corp.com", "password": PW}, headers=app_ua).status_code == 200


def test_cross_site_posts_are_refused():
    r = client.post(SIGNUP, json={"name": "Ann Lee", "email": "a@corp.com", "password": PW},
                    headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


# ---------------------------------------------------------------- Round 3: employees change their own password
PASSWORD = "/app/api/password"


def test_change_password_needs_the_current_one_and_ends_other_sessions():
    approved()
    here, other = sign_in().json()["token"], sign_in().json()["token"]
    h = {"X-API-Key": here}
    new = "another long phrase 9"
    assert client.post(PASSWORD, headers=h, json={"current": "wrong wrong wrong", "new": new}).status_code == 400
    assert client.post(PASSWORD, headers=h, json={"current": PW, "new": PW}).status_code == 400          # must differ
    assert client.post(PASSWORD, headers=h, json={"current": PW, "new": "short"}).status_code == 400      # too short
    r = client.post(PASSWORD, headers=h, json={"current": PW, "new": new})
    assert r.status_code == 200 and "changed" in r.json()["message"]
    assert client.get(ME, headers=h).status_code == 200                                                   # this window stays signed in
    assert client.get(ME, headers={"X-API-Key": other}).status_code == 401                                # other sign-ins ended
    assert sign_in(password=PW).status_code == 401 and sign_in(password=new).status_code == 200


def test_change_password_is_rate_limited_and_needs_a_sign_in():
    approved()
    h = {"X-API-Key": sign_in().json()["token"]}
    for _ in range(5):
        assert client.post(PASSWORD, headers=h, json={"current": "nope nope nope", "new": "another long phrase 9"}).status_code == 400
    assert client.post(PASSWORD, headers=h, json={"current": PW, "new": "another long phrase 9"}).status_code == 429
    assert client.post(PASSWORD, json={"current": PW, "new": "x" * 12}).status_code == 401


def test_api_key_only_accounts_cannot_change_a_password():
    users.create_user("Old Timer", "Engineering")
    key = users.create_api_key("Old Timer")
    r = client.post(PASSWORD, headers={"X-API-Key": key}, json={"current": PW, "new": "another long phrase 9"})
    assert r.status_code == 400 and "API key" in r.json()["detail"]
