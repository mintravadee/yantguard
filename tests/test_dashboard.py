import json
import re
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.dashboard import routes
from app.governance import accounts, admins, budgets, pricing_litellm, pricing_staging, providers, security, users
from app.governance import pricing_versions as versions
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
    for page in ("overview", "usage", "security", "log", "people", "providers", "prices", "settings"):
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


# ---------------------------------------------------------------- synced prices (issue #18)
PRICES = "/dashboard/api/prices"


@pytest.fixture
def price_file(clean, monkeypatch):
    """Serve a made-up price file instead of downloading one. Change the returned dict to change the file."""
    content = {}
    monkeypatch.setattr(pricing_litellm, "download", lambda transport=None: json.dumps(content).encode())
    providers.add_provider("gemini", model="test-model", api_key="fake-key-1")

    def put(model, cost_in, cost_out):
        content[f"gemini/{model}"] = {"litellm_provider": "gemini", "input_cost_per_token": cost_in / 1_000_000,
                                      "output_cost_per_token": cost_out / 1_000_000}
    return put


def synced(client, model="test-model"):
    return next(item for item in client.get(PRICES).json()["items"] if item["model"] == model)


def admin_actions(client):
    return [a["action"] for a in client.get("/dashboard/api/manage").json()["actions"]]


def test_price_pages_need_a_signed_in_admin(client):
    stranger = TestClient(app, client=("127.0.0.1", 50001))
    assert stranger.get(PRICES).status_code == 401
    for path in ("sync", "1/approve", "1/reject", "1/cancel", "1/keep"):
        assert stranger.post(f"{PRICES}/{path}", json={"live_version_id": None}).status_code == 401
        assert client.post(f"{PRICES}/{path}", json={"live_version_id": None},
                           headers={"origin": "https://evil.example"}).status_code == 403


def test_sync_review_and_approve_a_price(client, price_file):
    assert client.get(PRICES).json()["synced_at"] is None
    versions.create_version("gemini", "test-model", "0.75", "4", effective_from=versions.now(), source="fallback")
    price_file("test-model", 1.5, 4)
    assert client.post(f"{PRICES}/sync").status_code == 200
    page = client.get(PRICES).json()
    assert page["synced_by"] == "boss" and page["stale"] is False and page["source_url"].startswith("https://")
    item = synced(client)
    assert (item["state"], item["in_use"], item["live"]["in"], item["live"]["source"]) == ("waiting", True, "0.75", "fallback")
    assert item["changes"] == {
        "input": {"current": "0.75", "new": "1.5", "status": "changed", "flagged": True, "level": "medium", "percent": "+100.0"},
        "output": {"current": "4", "new": "4", "status": "unchanged", "flagged": False, "level": None, "percent": "+0.0"}}

    answer = {"live_version_id": item["live"]["version_id"]}
    assert client.post(f"{PRICES}/{item['id']}/approve", json=answer).status_code == 200
    assert versions.get_price("gemini", "test-model")["input_price"] == Decimal("1.5")
    assert versions.get_price("gemini", "test-model")["created_by"] == "boss"
    assert client.post(f"{PRICES}/{item['id']}/approve", json=answer).status_code == 400
    assert admin_actions(client).count("approved synced price") == 1   # one change, one log entry


def test_the_page_must_say_which_price_it_showed(client, price_file):
    price_file("test-model", 3, 4)
    client.post(f"{PRICES}/sync")
    item = synced(client)
    assert item["live"] is None and item["changes"]["input"]["percent"] is None
    assert client.post(f"{PRICES}/{item['id']}/approve", json={}).status_code == 422
    versions.create_version("gemini", "test-model", "9", "9", effective_from=versions.now(), source="fallback")
    late = client.post(f"{PRICES}/{item['id']}/approve", json={"live_version_id": None})
    assert late.status_code == 400 and "changed since" in late.json()["detail"]


def test_reject_and_keep_using_from_the_dashboard(client, price_file):
    versions.create_version("gemini", "test-model", "1", "2", effective_from=versions.now(), source="fallback")
    price_file("test-model", 3, 4)
    client.post(f"{PRICES}/sync")
    assert client.post(f"{PRICES}/{synced(client)['id']}/reject").status_code == 200
    assert synced(client)["state"] == "rejected"
    price_file("test-model", 0, 0)
    client.post(f"{PRICES}/sync")
    item = synced(client)
    assert (item["state"], item["skipped"], item["kept"], item["changes"]) == ("no_price", "zero", False, {})
    assert client.post(f"{PRICES}/{item['id']}/keep").status_code == 200
    assert synced(client)["kept"] is True and versions.get_price("gemini", "test-model")["input_price"] == 1
    assert {"rejected synced price", "kept the price of a model", "synced prices"} <= set(admin_actions(client))


def test_an_own_price_is_replaced_only_with_a_second_confirmation(client, price_file):
    providers.save_provider("gemini", model="test-model", price_in="3", price_out="3")
    price_file("test-model", 1, 2)
    client.post(f"{PRICES}/sync")
    item = synced(client)
    assert item["state"] == "admin_price"
    answer = {"live_version_id": item["live"]["version_id"]}
    assert client.post(f"{PRICES}/{item['id']}/approve", json=answer).status_code == 400
    assert versions.get_price("gemini", "test-model")["source"] == "manual"
    assert client.post(f"{PRICES}/{item['id']}/approve", json={**answer, "replace_admin_price": True}).status_code == 200
    assert versions.get_price("gemini", "test-model")["source"] == "reference"


def test_cancel_goes_back_to_the_own_price(client, price_file):
    providers.save_provider("gemini", model="test-model", price_in="3", price_out="3")
    price_file("test-model", 1, 2)
    client.post(f"{PRICES}/sync")
    item = synced(client)
    assert item["before"] is None
    url = f"{PRICES}/{item['id']}"
    client.post(f"{url}/approve", json={"live_version_id": item["live"]["version_id"], "replace_admin_price": True})
    item = synced(client)
    assert item["live"]["source"] == "reference" and item["before"] == {"source": "manual", "in": "3", "out": "3"}
    assert client.post(f"{url}/cancel", json={}).status_code == 422   # the page must say which price it showed
    assert client.post(f"{url}/cancel", json={"live_version_id": None}).status_code == 400
    assert client.post(f"{url}/cancel", json={"live_version_id": item["live"]["version_id"]}).status_code == 200
    price = versions.get_price("gemini", "test-model")
    assert (price["input_price"], price["source"], price["created_by"]) == (3, "manual", "boss")
    assert synced(client)["state"] == "admin_price" and admin_actions(client).count("cancelled synced price") == 1


def test_price_history_shows_each_change_once_and_cannot_be_edited(client, price_file):
    url = "/dashboard/api/price-history"
    assert TestClient(app, client=("127.0.0.1", 50001)).get(url).status_code == 401
    assert client.get(url).json() == {"total": 0, "changes": []}   # the built-in prices of a new install are not changes
    providers.save_provider("gemini", model="test-model", price_in="0.30", price_out="3", created_by="boss")
    price_file("test-model", 1, 2)
    client.post(f"{PRICES}/sync")
    item = synced(client)
    client.post(f"{PRICES}/{item['id']}/approve", json={"live_version_id": item["live"]["version_id"], "replace_admin_price": True})
    page = client.get(url).json()
    newest, first = page["changes"]
    own = {"source": "manual", "in": "0.30", "out": "3"}
    assert page["total"] == 2 and (first["old"], first["new"], first["by"]) == (None, own, "boss")
    assert (newest["provider"], newest["model"], newest["old"], newest["by"]) == ("gemini", "test-model", own, "boss")
    assert newest["new"] == {"source": "reference", "in": "1", "out": "2"} and newest["at"] > first["at"]
    for method in ("post", "put", "delete"):
        assert getattr(client, method)(url).status_code == 405


def test_price_history_page_lists_only_the_newest_changes(client, price_file, monkeypatch):
    monkeypatch.setattr(routes, "PRICE_CHANGE_LIMIT", 2)
    for price in ("1", "2", "3"):
        providers.save_provider("gemini", model="test-model", price_in=price, price_out="9", created_by="boss")
    page = client.get("/dashboard/api/price-history").json()
    assert page["total"] == 3 and [c["new"]["in"] for c in page["changes"]] == ["3", "2"]


def test_price_history_has_its_own_page(client):
    html = client.get("/dashboard").text
    js = client.get("/dashboard/static/dashboard.js").text
    page = html[html.index('id="tab-prices"'):html.index('id="tab-settings"')]
    assert 'id="history-search"' in page and "<button" not in page and html.index('data-tab="providers"') < html.index('data-tab="prices"')
    assert 'if (name === "prices") loadPriceHistory();' in script_part(js, "function showTab(", "\n}\n")
    assert "renderPriceHistory()" in script_part(js, "async function loadManage()", "\n}\n")   # the provider names arrive there
    columns = script_part(js, "const HISTORY = [", "];\n")
    assert re.findall(r'^  \["([^"]+)"', columns, re.M) == ["When", "Model", "Old price", "New price", "Type", "By"]
    kinds = script_part(js, "const priceType", ";\n")
    assert all(kind in kinds for kind in ('"Your price"', '"Synced price"', '"Built-in price"'))
    drawn = script_part(js, "function renderPriceHistory(", "\n}\n")
    assert "aria-sort" in drawn and '"Show more"' in drawn and "toLowerCase().includes(q)" in drawn
    assert "post(" not in drawn


def test_price_history_can_be_filtered_by_period_and_sorted_by_date(client):
    html = client.get("/dashboard").text
    js = client.get("/dashboard/static/dashboard.js").text
    page = html[html.index('id="tab-prices"'):html.index('id="tab-settings"')]
    period = script_part(page, '<select id="history-period"', "</select>")
    assert re.findall(r'<option value="([^"]*)">([^<]+)', period) == [   # the first one is the default and hides nothing
        ("", "All time"), ("today", "Today"), ("7", "Last 7 days"), ("30", "Last 30 days"), ("365", "Last 365 days")]
    order = script_part(page, '<select id="history-sort"', "</select>")
    assert re.findall(r'<option value="([^"]+)">([^<]+)', order) == [("newest", "Newest first"), ("oldest", "Oldest first")]
    drawn = script_part(js, "function renderPriceHistory(", "\n}\n")
    assert "Date.parse(c.at) >= since" in drawn
    assert '$("history-sort").value = ' in drawn                         # a click on a column title changes the list too
    assert '$("history-period").value = ""' in drawn                     # "Clear" also brings back every period
    assert '$("history-period").addEventListener("change"' in js and '$("history-sort").addEventListener("change"' in js


def test_a_failed_sync_says_why_and_keeps_the_last_list(client, price_file, monkeypatch):
    price_file("test-model", 3, 4)
    client.post(f"{PRICES}/sync")
    before = client.get(PRICES).json()

    def offline(transport=None):
        raise pricing_litellm.PriceDownloadError("The price file could not be downloaded. Check the internet connection.")

    monkeypatch.setattr(pricing_litellm, "download", offline)
    failed = client.post(f"{PRICES}/sync")
    assert failed.status_code == 400 and "internet connection" in failed.json()["detail"]
    assert client.get(PRICES).json() == before and admin_actions(client).count("synced prices") == 1


def script_part(js, start, end):
    js = js.replace("\r\n", "\n")   # Git checks the file out with CRLF on Windows
    return js[js.index(start):js.index(end, js.index(start))]


def test_model_prices_are_on_the_providers_page_and_load_with_it(client):
    html = client.get("/dashboard").text
    js = client.get("/dashboard/static/dashboard.js").text
    page = html[html.index('id="tab-providers"'):html.index('id="tab-settings"')]
    assert page.index('id="m-providers"') < page.index('id="sync-prices"') < page.index('id="m-prices"')
    assert "not official" in page and "until you choose a synced price" in page
    loading = script_part(js, "async function loadManage()", "\n}\n")
    assert "/dashboard/api/prices" in loading and "renderPrices()" in loading
    assert "prices.ok ?" in loading   # a problem with the prices must not empty the other lists


def test_model_prices_list_only_the_model_each_provider_uses(client):
    js = client.get("/dashboard/static/dashboard.js").text
    page = script_part(js, "function renderPrices(", "\n}\n")
    assert "providerData.map(priceRow)" in page   # one line for each provider, also before the first sync
    assert "priceData.items.filter((i) => i.in_use)" in script_part(js, "const syncedItems", ";\n")
    assert js.count("priceData.items") == 1       # nothing on the page reads the models that are not in use
    row = script_part(js, "function priceRow(", "\n}\n")
    assert "priceText(p)" in row and '" (your price)"' in row and "i.provider === p.name" in row
    for grouped in ("Waiting for review", "No change", "Your own prices", "price-group"):
        assert grouped not in js


def test_see_other_models_opens_the_litellm_site_in_a_new_tab(client):
    js = client.get("/dashboard/static/dashboard.js").text
    assert 'OTHER_MODELS = "https://models.litellm.ai/"' in js
    link = script_part(js, "href: OTHER_MODELS", ")")
    assert 'target: "_blank"' in link and 'rel: "noopener noreferrer"' in link and '"See other models"' in link


def test_a_synced_price_can_be_used_rejected_or_cancelled_on_screen(client):
    js = client.get("/dashboard/static/dashboard.js").text
    controls = script_part(js, "function priceButtons(", "\n}\n")
    assert "shown = item.live ? item.live.version_id : null" in controls   # the price that was on screen
    assert controls.count("live_version_id: shown") == 2 and "replace_admin_price: own" in controls
    assert 'if (!synced || waiting || item.state === "rejected") buttons.push(button("Apply LiteLLM price"' in controls
    assert 'if (waiting) buttons.push(button("Reject"' in controls
    assert 'else if (synced) buttons.push(button("Stop using LiteLLM price"' in controls
    assert "if (!waiting && !await sure(" in controls and "Stop using your own price" in controls
    assert 'if (await sure("Stop using the LiteLLM price' in controls and "sourceNote(back)" in controls
    assert controls.count('"Apply LiteLLM price"') == 2
    assert controls.count('"Stop using LiteLLM price"') == 2
    assert "its requests will be blocked" in controls and "checkbox" not in controls
    assert 'item.live ? " keeps its price." : " still has no price, so its requests are blocked."' in controls
    assert "if (item && item.changes.input) row.append(...priceButtons(" in script_part(js, "function priceRow(", "\n}\n")


def test_an_own_price_is_shown_without_the_synced_one(client):
    js = client.get("/dashboard/static/dashboard.js").text
    controls = script_part(js, "function priceButtons(", "\n}\n")
    compared = script_part(controls, "if (waiting) {", "\n  }\n")
    assert '"New " + rates(next)' in compared and "flagged" in compared
    assert controls.count("flagged") == compared.count("flagged")   # only a price waiting for review is compared
    assert 'waiting = item.state === "waiting"' in controls and '"Sync "' not in js


def test_a_changed_price_shows_its_percentage_in_a_colour_for_its_size(client):
    js, css = (client.get(f"/dashboard/static/dashboard.{kind}").text for kind in ("js", "css"))
    compared = script_part(script_part(js, "function priceButtons(", "\n}\n"), "if (waiting) {", "\n  }\n")
    assert '[["input", "in"], ["output", "out"]]' in compared and "changeTag(item.changes[kind], side)" in compared
    tag = script_part(js, "function changeTag(", "\n}\n")
    assert '"price-change " + c.level' in tag and 'c.percent + "%"' in tag
    assert 'c.percent[0] + "<0.1%"' in tag          # a change that rounds to 0.0 is still shown, with its sign
    assert "Over 50%" not in js
    for level in ("small", "medium", "large", "extreme"):
        assert f".price-change.{level} {{" in css


def test_a_very_small_change_keeps_its_sign(client, price_file):
    versions.create_version("gemini", "test-model", "1", "1", effective_from=versions.now(), source="fallback")
    price_file("test-model", 1.0001, 0.9999)
    client.post(f"{PRICES}/sync")
    changes = synced(client)["changes"]
    assert [(changes[kind]["percent"], changes[kind]["level"]) for kind in ("input", "output")] == [
        ("+0.0", "small"), ("-0.0", "small")]


def test_own_price_sources_match_the_server(client):
    js = client.get("/dashboard/static/dashboard.js").text
    assert set(re.findall(r'"(\w+)"', script_part(js, "OWN_PRICE = [", "]"))) == pricing_staging.ADMIN_SOURCES


def test_a_built_in_price_says_that_it_may_be_outdated(client, price_file):
    """SPEC PR-12. Without the note, a removed price looks as if it was not removed."""
    versions.create_version("gemini", "test-model", "1", "2", effective_from=versions.now(), source="fallback")
    row = next(p for p in client.get("/dashboard/api/providers").json()["providers"] if p["name"] == "gemini")
    assert (row["price_source"], row["price_in"]) == ("fallback", "1")
    js = client.get("/dashboard/static/dashboard.js").text
    assert 'BUILT_IN_NOTE = " (built-in price, may be outdated)"' in js
    for text in (script_part(js, "const priceText = ", ";\n"), script_part(js, "const sourceNote = ", ";\n")):
        assert re.search(r'source === "fallback" \? BUILT_IN_NOTE', text)
    assert "priceText(p)" in script_part(js, "function priceRow(", "\n}\n")
    assert 'detailLine("Price", priceText(p))' in js


def test_changing_a_key_sends_an_own_price_back_so_it_is_not_cleared(client):
    js = client.get("/dashboard/static/dashboard.js").text
    saving = script_part(js, '$("form-provider-edit").addEventListener("submit"', "\n});\n")
    untouched = script_part(saving, "const untouched = ", ";\n")
    assert "!OWN_PRICE.includes(p.price_source)" in untouched          # the same list as the server, see the test above
    assert "price_in: untouched ? null : priceIn" in saving


def test_a_model_missing_from_the_price_list_offers_two_choices(client):
    js = client.get("/dashboard/static/dashboard.js").text
    row = script_part(js, "function missingPrice(", "\n}\n")
    assert '"Change model or price"' in row and 'openProviderEdit(p, "model")' in row
    assert '"Keep using"' in row and "await sure(" in row and "reminded in 30 days" in row
    assert row.index("if (!item.live) return") < row.index('"Keep using"')   # without a price there is nothing to keep
    skipped = script_part(js, "const SKIPPED = {", "};")
    for reason in (pricing_litellm.NOT_FOUND, pricing_litellm.INCOMPLETE, pricing_litellm.ZERO, pricing_litellm.CONFLICT):
        assert f"  {reason}: " in skipped


def test_needs_attention_never_questions_an_own_price(client):
    js = client.get("/dashboard/static/dashboard.js").text
    todo = script_part(js, "function priceTodo(", "\n}\n")
    assert '"waiting"' in todo and "isMissing" in todo and "priceData.stale" in todo and "syncedItems()" in todo
    assert "admin_price" not in todo
    assert "rows.push(...prices)" in script_part(js, "function renderTodo(", "\n}\n")


def test_saving_without_a_price_asks_first(client):
    js = client.get("/dashboard/static/dashboard.js").text
    assert js.count('"Save without a price")') == 2   # add and edit windows
    assert js.count("requests are blocked until you set one.") == 2
