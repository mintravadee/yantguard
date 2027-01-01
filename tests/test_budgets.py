import sqlite3
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.gateway import groq_client
from app.governance import budgets, request_log, users
from app.governance.db import get_conn, init_db
from app.governance.users import GovernanceError
from app.main import app

client = TestClient(app)
URL = "/api/gateway/request"


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    monkeypatch.setenv("GROQ_API_KEY", "k")

    async def generate(prompt):
        return {"provider": "groq", "model": "openai/gpt-oss-20b", "answer": "hi",
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500}}

    monkeypatch.setattr(groq_client, "generate", generate)
    users.create_department("Engineering")
    users.create_user("alice", "Engineering")
    users.grant_provider("Engineering", "groq")


def spend(user, usd, when="now", department="Engineering"):
    init_db()
    with get_conn() as conn:
        created = "strftime('%Y-%m-%dT%H:%M:%fZ','now')" if when == "now" else f"'{when}'"
        conn.execute(
            f"INSERT INTO requests (created_at, user_name, department, provider, cost_usd, status_code, success) "
            f"VALUES ({created}, ?, ?, 'groq', ?, 200, 1)", (user, department, usd))


def post(key):
    return client.post(URL, json={"provider": "groq", "prompt": "Hello"}, headers={"X-API-Key": key})


def test_no_budget_means_no_limit():
    spend("alice", 999)
    assert budgets.budget_status("Engineering")["state"] == "no_budget"
    assert post(users.create_api_key("alice")).status_code == 200


def test_states_ok_warning_exceeded():
    budgets.set_budget("Engineering", 10)
    assert budgets.budget_status("Engineering")["state"] == "ok"
    spend("alice", 8)
    s = budgets.budget_status("Engineering")
    assert s["state"] == "warning" and s["percent"] == 80.0 and s["remaining"] == 2
    spend("alice", 2)
    assert budgets.budget_status("Engineering")["state"] == "exceeded"


def test_warning_header_then_block_with_429():
    key = users.create_api_key("alice")
    budgets.set_budget("Engineering", 10)
    assert "x-budget-warning" not in post(key).headers
    spend("alice", 8.5)
    r = post(key)
    assert r.status_code == 200 and "85" in r.headers["x-budget-warning"]
    spend("alice", 5)
    r = post(key)
    assert r.status_code == 429 and "budget" in r.json()["detail"]


def test_blocked_request_is_logged_and_costs_nothing():
    key = users.create_api_key("alice")
    budgets.set_budget("Engineering", 1)
    spend("alice", 1)
    assert post(key).status_code == 429
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM requests ORDER BY id DESC LIMIT 1").fetchone()
    assert row["status_code"] == 429 and row["cost_usd"] is None and "monthly budget" in row["error"]


def test_only_this_month_and_this_department_count():
    users.create_department("Interns")
    users.create_user("ivy", "Interns")
    budgets.set_budget("Engineering", 10)
    spend("alice", 50, when="2020-01-15T10:00:00.000Z")  # old month
    spend("ivy", 50, department="Interns")                # other department
    assert budgets.budget_status("Engineering")["spent"] == 0


def test_raising_or_clearing_budget_unblocks():
    key = users.create_api_key("alice")
    budgets.set_budget("Engineering", 1)
    spend("alice", 2)
    assert post(key).status_code == 429
    budgets.set_budget("Engineering", 100)
    assert post(key).status_code == 200
    assert budgets.clear_budget("Engineering") == 1


def test_spending_exactly_the_limit_blocks_the_next_request():
    key = users.create_api_key("alice")
    budgets.set_budget("Engineering", 0.14)
    for usd in (0.01, 0.01, 0.12):   # adds up to 0.13999999999999999 as floats
        spend("alice", usd)
    s = budgets.budget_status("Engineering")
    assert (s["state"], s["spent"], s["remaining"]) == ("exceeded", Decimal("0.14"), 0)
    assert post(key).status_code == 429


def test_warning_starts_at_exactly_80_percent():
    budgets.set_budget("Engineering", 1)
    spend("alice", 0.7)
    spend("alice", 0.1)              # adds up to 0.7999999999999999 as floats
    assert budgets.budget_status("Engineering")["state"] == "warning"


def test_last_trillionth_of_a_dollar_counts_toward_the_budget():
    budgets.set_budget("Engineering", 1)
    spend("alice", "0.999999999999")
    status = budgets.budget_status("Engineering")
    assert status["state"] == "warning"
    assert status["remaining"] == Decimal("0.000000000001")
    spend("alice", "0.000000000001")
    assert budgets.budget_status("Engineering")["state"] == "exceeded"


def test_eight_decimal_amount_below_the_limit_is_not_blocked():
    budgets.set_budget("Engineering", 1)
    spend("alice", 0.99999999)
    assert budgets.budget_status("Engineering")["state"] == "warning"
    spend("alice", 0.00000001)
    assert budgets.budget_status("Engineering")["state"] == "exceeded"


def test_a_nine_decimal_limit_still_works():
    budgets.set_budget("Engineering", 0.000000001)
    assert budgets.budget_status("Engineering")["state"] == "ok"
    spend("alice", 0.00000001)
    assert budgets.budget_status("Engineering")["state"] == "exceeded"


def test_bad_input():
    with pytest.raises(GovernanceError):
        budgets.set_budget("Engineering", 0)
    with pytest.raises(GovernanceError):
        budgets.set_budget("Engineering", float("inf"))
    with pytest.raises(GovernanceError):
        budgets.set_budget("Nope", 5)


def _budget_check_fails(monkeypatch):
    def broken(department):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(request_log, "budget_status", broken)


def test_budget_check_error_blocks_department_with_budget_with_503(monkeypatch):
    key = users.create_api_key("alice")
    budgets.set_budget("Engineering", 10)
    _budget_check_fails(monkeypatch)
    r = post(key)
    assert r.status_code == 503 and "budget" in r.json()["detail"]
    with get_conn() as conn:
        (row,) = conn.execute("SELECT * FROM requests").fetchall()
    assert row["status_code"] == 503 and row["cost_usd"] is None and "Budget check error" in row["error"]


def test_budget_check_error_does_not_affect_department_without_budget(monkeypatch):
    key = users.create_api_key("alice")
    _budget_check_fails(monkeypatch)
    assert post(key).status_code == 200


def test_budget_check_error_fails_closed_when_budget_lookup_also_fails(monkeypatch):
    key = users.create_api_key("alice")
    _budget_check_fails(monkeypatch)

    def broken(department):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(request_log, "has_budget", broken)
    assert post(key).status_code == 503


def test_moving_employee_preserves_department_spend_and_keeps_old_department_blocked(monkeypatch):
    from app.governance import analytics, pricing_versions

    pricing_versions.create_version("groq", "test-transfer-model", "80", "0", effective_from=pricing_versions.now())
    monkeypatch.setenv("GROQ_MODEL", "test-transfer-model")
    usage_queue = iter([
        {"prompt_tokens": 1_000_000, "completion_tokens": 0, "total_tokens": 1_000_000},   # $80
        {"prompt_tokens": 62_500, "completion_tokens": 0, "total_tokens": 62_500},         # $5
    ])

    async def generate(prompt):
        return {"provider": "groq", "model": "test-transfer-model", "answer": "hi", "usage": next(usage_queue)}

    monkeypatch.setattr(groq_client, "generate", generate)

    users.create_department("Sales")
    users.create_department("HR")
    users.grant_provider("Sales", "groq")
    users.grant_provider("HR", "groq")
    users.create_user("Ann", "Sales")
    users.create_user("Ben", "Sales")
    ann_key = users.create_api_key("Ann")
    ben_key = users.create_api_key("Ben")
    budgets.set_budget("Sales", 80)
    budgets.set_budget("HR", 10)

    # Ann spends $80 in Sales, hitting Sales' limit.
    assert post(ann_key).status_code == 200
    assert budgets.budget_status("Sales")["spent"] == Decimal("80")
    assert budgets.budget_status("Sales")["state"] == "exceeded"

    # Moving Ann to HR must not move her past spending or unblock Sales.
    users.move_user("Ann", "HR")
    assert budgets.budget_status("Sales")["spent"] == Decimal("80")
    assert budgets.budget_status("HR")["spent"] == Decimal("0")
    assert post(ben_key).status_code == 429

    # Ann's next request ($5) uses HR's budget; Sales stays $80 and HR becomes $5.
    budgets.set_budget("HR", 5)
    assert post(ann_key).status_code == 200
    assert budgets.budget_status("Sales")["spent"] == Decimal("80")
    assert budgets.budget_status("HR")["spent"] == Decimal("5")
    assert budgets.budget_status("HR")["state"] == "exceeded"
    # Ann is now blocked by HR's budget, confirming her subsequent requests check HR.
    assert post(ann_key).status_code == 429

    deps = {row["department"]: row["cost_usd"] for row in analytics.by_department(30)}
    assert deps["Sales"] == Decimal("80") and deps["HR"] == Decimal("5")
    ann = next(row for row in analytics.by_user(30) if row["user"] == "Ann")
    assert ann["cost_usd"] == Decimal("85")
    assert [(d["department"], d["cost_usd"]) for d in ann["departments"]] == [
        ("Sales", Decimal("80")),
        ("HR", Decimal("5")),
    ]
