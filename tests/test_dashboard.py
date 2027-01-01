import re
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.governance import accounts, admins, budgets, security, users
from app.governance.db import log_request
from app.main import app


@pytest.fixture
def client():
    c = TestClient(app, client=("127.0.0.1", 50000))
    admins.create_admin("boss", "correct horse")
    assert c.post("/dashboard/api/login", json={"username": "boss", "password": "correct horse"}).status_code == 200
    return c


@pytest.fixture(autouse=True)
def seed():
    users.create_department("Eng")
    users.create_user("alice", "Eng")
    budgets.set_budget("Eng", 1.0)
    log_request(user_name="alice", department="Eng", provider="groq", model="m", total_tokens=15, cost_usd=0.9,
                status_code=200, success=True, latency_ms=100)
    security.write_audit("alice", "Eng", "groq", [{"rule": "email", "action": "mask", "count": 1}])


def test_monthly_cost_visibility_uses_exact_units(client):
    js = client.get("/dashboard/static/dashboard.js").text
    assert "usdUnits(p.month.cost_usd_exact ?? p.month.cost_usd) > 0n" in js
    assert "Number(p.month.cost_usd)" not in js


def test_pages_and_files_are_served(client):
    r = client.get("/dashboard")
    assert r.status_code == 200 and "Yant Guard" in r.text
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert client.get("/dashboard/").status_code == 200
    for name, kind in (("dashboard.css", "text/css"), ("dashboard.js", "javascript"), ("login.js", "javascript")):
        r = client.get(f"/dashboard/static/{name}")
        assert r.status_code == 200 and kind in r.headers["content-type"]


def test_pages_have_no_inline_script_style_or_external_downloads(client):
    for html in (client.get("/dashboard").text, client.get("/dashboard/login").text):
        assert not re.search(r"<script(?![^>]*\bsrc=)", html)
        assert "style=" not in html and "onclick=" not in html
        assert not re.search(r'(src|href)="https?://', html)


def test_static_only_serves_the_known_files(client):
    assert client.get("/dashboard/static/index.html").status_code == 404
    assert client.get("/dashboard/static/..%2F..%2Fmain.py").status_code == 404


def test_summary_numbers(client):
    d = client.get("/dashboard/api/summary?days=30").json()
    assert d["kpis"]["cost_usd_exact"] == "0.900000000000"
    assert d["budgets"][0]["spent_exact"] == "0.900000000000"
    assert d["budgets"][0]["limit_exact"] == "1.000000000000"
    assert d["kpis"]["requests"] == 1 and d["kpis"]["cost_usd"] == 0.9
    assert d["kpis"]["filter_masked"] == 1
    assert d["budgets"][0]["state"] == "warning" and d["budgets"][0]["percent"] == 90.0
    assert d["rules"]["email"] == "mask" and d["audit"][0]["rule"] == "email"
    assert client.get("/dashboard/api/summary?days=0").status_code == 422
    assert client.get("/dashboard/api/summary?days=9999").status_code == 422


def test_dashboard_is_not_listed_in_api_docs():
    assert not any(p.startswith("/dashboard") for p in app.openapi()["paths"])


def test_dashboard_page_has_the_sidebar_pages_and_the_ids_the_script_needs(client):
    html = client.get("/dashboard").text
    js = client.get("/dashboard/static/dashboard.js").text
    for page in ("overview", "usage", "security", "log", "people", "providers", "settings"):
        assert f'data-tab="{page}"' in html and f'id="tab-{page}"' in html
    # every element the script looks up by id must exist in the page
    ids = set(re.findall(r'id="([^"]+)"', html))
    wanted = set(re.findall(r'\$\("([a-z0-9-]+)"\)', js))
    assert wanted - ids == set(), wanted - ids
    for tile_source in ("tiles", "todo", "budgets", "badge-people"):
        assert tile_source in ids


def test_dashboard_script_never_uses_innerhtml(client):
    js = client.get("/dashboard/static/dashboard.js").text
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert banned not in js


def test_overview_keeps_only_what_an_admin_needs_first(client):
    html = client.get("/dashboard").text
    overview = html[html.index('id="tab-overview"'):html.index('id="tab-usage"')]
    order = [overview.index(f'id="{x}"') for x in ("todo", "tiles", "chart-cost", "budgets")]
    assert order == sorted(order)
    usage = html[html.index('id="tab-usage"'):html.index('id="tab-security"')]
    for moved in ("kpis", "usage-results", "usage-models"):
        assert f'id="{moved}"' in usage and f'id="{moved}"' not in overview
    assert html.count('id="days"') == 1  # one period picker, moved between the pages


def test_every_icon_in_the_page_is_drawn_by_the_script(client):
    html = client.get("/dashboard").text
    js = client.get("/dashboard/static/dashboard.js").text
    icons = js[js.index("const ICONS = {"):js.index("function icon(")]
    names = set(re.findall(r'data-icon="(\w+)"', html))
    assert names and all(f"  {name}: " in icons for name in names)


def test_summary_says_whether_the_filter_is_on(client, monkeypatch):
    assert client.get("/dashboard/api/summary").json()["filter_on"] is True
    monkeypatch.setenv("YANTGUARD_FILTER", "false")
    assert client.get("/dashboard/api/summary").json()["filter_on"] is False


def test_the_real_budget_refusal_is_counted_as_budget(client, monkeypatch):
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    budgets.set_budget("Eng", 0.5)  # alice already spent 0.9
    key = users.create_api_key("alice")
    users.grant_provider("Eng", "groq")
    r = client.post("/api/gateway/request", json={"provider": "groq", "prompt": "hi"}, headers={"X-API-Key": key})
    assert r.status_code == 429
    names = [o["outcome"] for o in client.get("/dashboard/api/summary").json()["outcomes"]]
    assert "Budget used up" in names and "AI provider busy or out of quota" not in names


def test_every_filter_rule_has_a_plain_name(client):
    js = client.get("/dashboard/static/dashboard.js").text
    names = js[js.index("const RULE_TEXT = {"):js.index("const ruleText")]
    assert all(f"  {rule}: [" in names for rule in security.DEFAULTS)


def test_own_filter_rules_through_the_dashboard(client):
    api = "/dashboard/api/rules/custom"
    rule = {"name": "Client names", "words": ["Siam Steel", ""], "action": "mask"}
    rule_id = client.post(api, json=rule).json()["id"]
    saved = client.get("/dashboard/api/summary").json()["custom_rules"]
    assert saved == [{"id": rule_id, "name": "Client names", "words": ["Siam Steel"], "action": "mask"}]
    assert client.post(f"{api}/{rule_id}", json={**rule, "words": ["ABC Bank"]}).status_code == 200
    assert client.post(f"{api}/{rule_id}/action", json={"action": "block"}).status_code == 200
    assert client.post(api, json=rule).status_code == 400  # the name is taken
    assert client.post(f"{api}/{rule_id}/delete").status_code == 200
    assert client.post(f"{api}/{rule_id}/delete").status_code == 400
    log = client.get("/dashboard/api/manage").json()["actions"]
    assert sum("security rule" in a["action"] for a in log) == 4
    assert not any("Steel" in str(a) or "ABC" in str(a) for a in log)  # the words can be confidential


def test_try_it_uses_the_draft_and_keeps_nothing(client):
    draft = {"name": "", "words": ["Project Lotus"], "action": "mask"}
    before = client.get("/dashboard/api/summary").json()
    r = client.post("/dashboard/api/rules/try", json={"text": "Project Lotus, bob@corp.com", "draft": draft}).json()
    assert r["text"] == "[YOUR RULE], [EMAIL]" and r["blocked"] == []
    assert client.post("/dashboard/api/rules/try", json={"text": "Project Lotus"}).json()["findings"] == []
    after = client.get("/dashboard/api/summary").json()
    assert after["custom_rules"] == [] and after["audit"] == before["audit"] and after["kpis"] == before["kpis"]
    assert client.post("/dashboard/api/rules/try", json={"text": "x", "draft": {**draft, "words": ["a"]}}).status_code == 400


def test_filter_rules_need_an_admin():
    c = TestClient(app, client=("127.0.0.1", 50001))
    for path in ("rules/custom", "rules/custom/1", "rules/custom/1/action", "rules/custom/1/delete", "rules/try"):
        assert c.post(f"/dashboard/api/{path}", json={}).status_code == 401, path


def test_request_log_endpoint(client):
    for _ in range(3):
        log_request(user_name="alice", department="Eng", provider="groq", status_code=400, success=False, latency_ms=1, error="x")
    d = client.get("/dashboard/api/requests?limit=2").json()
    assert len(d["requests"]) == 2 and d["more"] is True and d["users"] == ["alice"] and d["providers"] == ["groq"]
    assert d["departments"] == ["Eng"] and d["has_no_department"] is False
    last = d["requests"][-1]
    older = client.get("/dashboard/api/requests", params={"before_time": last["time"], "before_id": last["id"]}).json()
    assert len(older["requests"]) == 2 and older["more"] is False and "users" not in older
    assert [r["outcome"] for r in client.get("/dashboard/api/requests?outcome=answered").json()["requests"]] == ["Answered"]
    for bad in ("limit=0", "limit=501", "days=0", "before_id=-1", "outcome=" + "x" * 21, "department=" + "x" * 61):
        assert client.get("/dashboard/api/requests?" + bad).status_code == 422, bad
    assert TestClient(app, client=("127.0.0.1", 50001)).get("/dashboard/api/requests").status_code == 401


# ------------------------------------------------------------ people

USERS = "/dashboard/api/users"


def user_row(client, name):
    return next((u for u in client.get("/dashboard/api/manage").json()["users"] if u["user"] == name), None)


def test_adding_a_person_makes_a_password_and_no_key(client):
    r = client.post(USERS, json={"name": " Bea Chan ", "department": "Eng", "email": "Bea@Corp.com"}).json()
    assert r["user"] == "Bea Chan" and r["email"] == "bea@corp.com" and "key" not in r
    row = user_row(client, "Bea Chan")
    assert row["email"] == "bea@corp.com" and row["active_keys"] == 0 and row["last_used"] is None
    assert accounts.login("bea@corp.com", r["password"])["department"] == "Eng"
    assert r["password"] not in str(client.get("/dashboard/api/manage").json())  # shown once, not kept or logged
    again = client.post(f"{USERS}/Bea Chan/login", json={"email": "bea@corp.com"}).json()
    assert again["password"] != r["password"]
    with pytest.raises(accounts.LoginError):
        accounts.login("bea@corp.com", r["password"])
    assert accounts.login("bea@corp.com", again["password"])


def test_adding_a_person_leaves_nothing_behind_when_the_email_cannot_be_used(client):
    client.post(USERS, json={"name": "Bea", "department": "Eng", "email": "bea@corp.com"})
    accounts.signup("Fon", "fon@corp.com", "correct horse battery")
    for email in ("bea@corp.com", "fon@corp.com", "not an email", ""):
        assert client.post(USERS, json={"name": "New", "department": "Eng", "email": email}).status_code == 400, email
        assert user_row(client, "New") is None
    assert client.post(USERS, json={"name": "Bea", "department": "Eng", "email": "x@corp.com"}).status_code == 400
    assert user_row(client, "Bea")["email"] == "bea@corp.com"  # the person who has that name is untouched


def test_a_rejected_email_can_still_be_added_by_the_admin(client):
    accounts.signup("Fon", "fon@corp.com", "correct horse battery")
    accounts.reject_signup(accounts.list_signups()[0]["id"])
    assert client.post(USERS, json={"name": "Fon", "department": "Eng", "email": "fon@corp.com"}).status_code == 200


def test_moving_a_user_to_another_department(client):
    users.create_department("Ops")
    assert client.post(f"{USERS}/alice/department", json={"department": "Ops"}).status_code == 200
    assert user_row(client, "alice")["department"] == "Ops"
    assert budgets.budget_status("Eng")["spent"] == Decimal("0.9") and budgets.budget_status("Ops")["spent"] == 0
    assert client.post(f"{USERS}/alice/department", json={"department": "Nope"}).status_code == 400
    assert client.post(f"{USERS}/ghost/department", json={"department": "Eng"}).status_code == 400
    assert user_row(client, "alice")["department"] == "Ops" and user_row(client, "alice")["last_used"]


def test_made_up_passwords_are_long_random_and_accepted():
    many = {admins.new_password() for _ in range(200)}
    assert len(many) == 200 and all(re.fullmatch(r"([a-z]{4}-){3}\d{2}", p) for p in many)


def test_missing_price_messages_say_requests_are_blocked(client):
    """A model without a price is refused (SPEC PR-14), so the page must not say it only goes uncounted."""
    js = client.get("/dashboard/static/dashboard.js").text
    assert "cost is not counted" not in js
    assert "has no price, so its requests are blocked" in js
    assert "Not set, so requests are blocked" in js
    assert js.count("Without a price, requests to this model are blocked.") == 2   # add and edit windows
    assert "I do not know the price yet (requests stay blocked until you set one)" in client.get("/dashboard").text


def test_dashboard_department_filter_move_note_and_usage_users_api(client):
    html = client.get("/dashboard").text
    assert 'id="log-department"' in html
    assert "Past spending stays with the previous department." in html
    assert "counts for the new department too" not in html

    users.create_department("Sales")
    users.create_department("HR")
    users.create_department("(no user)")
    users.create_user("Ann", "Sales")
    users.create_user("Literal", "(no user)")
    log_request(user_name="Ann", department="Sales", provider="groq", model="m", total_tokens=100, cost_usd="80",
                status_code=200, success=True, latency_ms=10)
    users.move_user("Ann", "HR")
    log_request(user_name="Ann", department="HR", provider="groq", model="m", total_tokens=20, cost_usd="5",
                status_code=200, success=True, latency_ms=10)
    log_request(user_name="Literal", department="(no user)", provider="groq", model="m", total_tokens=5, cost_usd="2",
                status_code=200, success=True, latency_ms=10)
    log_request(user_name=None, department=None, provider="groq", status_code=401, success=False, latency_ms=5, error="bad")

    # Summary returns Ann once with total + per-department breakdown.
    summary = client.get("/dashboard/api/summary?days=30").json()
    ann = next(u for u in summary["by_user"] if u["user"] == "Ann")
    assert ann["cost_usd_exact"] == "85.000000000000"
    assert [(d["department"], d["cost_usd_exact"]) for d in ann["departments"]] == [
        ("Sales", "80.000000000000"),
        ("HR", "5.000000000000"),
    ]

    # Department-specific employee API filters before USER_LIMIT (>100 global users).
    users.create_department("Bulk")
    for i in range(105):
        log_request(user_name=f"bulk-{i:03d}", department="Bulk", provider="groq", model="m",
                    total_tokens=10, cost_usd=str(200 + i), status_code=200, success=True, latency_ms=10)
    sales_api = client.get("/dashboard/api/usage/users", params={"days": 30, "department": "Sales"}).json()
    assert [(u["user"], u["cost_usd_exact"]) for u in sales_api["users"]] == [("Ann", "80.000000000000")]
    assert sales_api["user_limit"] == 100
    assert TestClient(app, client=("127.0.0.1", 50001)).get("/dashboard/api/usage/users").status_code == 401

    # Request log API filters by department, user, both, no_department, and literal "(no user)".
    sales_ann = client.get("/dashboard/api/requests", params={"user": "Ann", "department": "Sales"}).json()
    assert len(sales_ann["requests"]) == 1 and sales_ann["requests"][0]["cost_usd_exact"] == "80.000000000000"
    assert sales_ann["has_no_department"] is True and "(no user)" in sales_ann["departments"]

    only_null = client.get("/dashboard/api/requests", params={"no_department": "true"}).json()["requests"]
    assert len(only_null) == 1 and only_null[0]["department"] is None and only_null[0]["status_code"] == 401

    only_literal = client.get("/dashboard/api/requests", params={"department": "(no user)"}).json()["requests"]
    assert len(only_literal) == 1 and only_literal[0]["user"] == "Literal" and only_literal[0]["department"] == "(no user)"
