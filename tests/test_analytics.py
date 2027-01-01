from decimal import Decimal

import pytest

from app.governance import analytics, security, users
from app.governance.db import get_conn, init_db

_UNSET = object()


def add(user, provider="groq", model="m", cost=0.5, tokens=100, status=200, latency=100, when="now", error=None,
        department=_UNSET):
    init_db()
    if department is _UNSET:
        department = {"alice": "Eng", "bob": "Ops"}.get(user)
    created = "strftime('%Y-%m-%dT%H:%M:%fZ','now')" if when == "now" else f"'{when}'"
    with get_conn() as conn:
        conn.execute(
            f"INSERT INTO requests (created_at, user_name, department, provider, model, total_tokens, cost_usd, "
            f"status_code, success, latency_ms, error) VALUES ({created}, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user, department, provider, model, tokens, cost, status, int(status == 200), latency, error))


@pytest.fixture(autouse=True)
def data():
    users.create_department("Eng")
    users.create_department("Ops")
    users.create_user("alice", "Eng")
    users.create_user("bob", "Ops")
    add("alice", cost=1.0, tokens=200, latency=100)
    add("alice", cost=0.5, tokens=100, latency=300)
    add("bob", cost=2.0, tokens=50)
    add("bob", status=429, cost=None, tokens=None, error="Department 'Ops' used its monthly budget ($1.00)")
    add(None, status=401, cost=None, tokens=None)
    add("alice", cost=99, when="2020-01-01T00:00:00.000Z")  # outside the window


def test_totals_use_stored_costs_before_display_rounding():
    for _ in range(3):
        add("precision", cost="0.000016666667")
    total = Decimal("0.000050000001")
    assert analytics.user_month("precision")["cost_usd"] == total
    assert analytics.kpis()["cost_usd"] == Decimal("3.5") + total
    assert format(total, ".4f") == "0.0001"


def test_rank_uses_numeric_cost_order_and_preserves_large_totals():
    add("large", cost="10000000.000000000001")
    add("other", cost="9.999999999999")
    assert analytics.by_user(limit=1)[0]["user"] == "large"
    assert analytics.user_month("large")["cost_usd_exact"] == "10000000.000000000001"
    assert analytics.kpis()["cost_usd"] == Decimal("10000013.500000000000")


def test_kpis():
    k = analytics.kpis(30)
    assert k["requests"] == 5 and k["successful"] == 3
    assert k["cost_usd"] == 3.5 and k["tokens"] == 350
    assert k["success_rate"] == 60.0 and k["avg_latency_ms"] == pytest.approx((100 + 300 + 100) / 3)


def test_kpis_empty_window():
    k = analytics.kpis(0)
    assert k["requests"] == 0 and k["success_rate"] is None


def test_by_department_and_user():
    dep = {r["department"]: r for r in analytics.by_department(30)}
    assert dep["Eng"]["cost_usd"] == 1.5 and dep["Ops"]["cost_usd"] == 2.0
    assert dep["(no user)"]["requests"] == 1
    top = analytics.by_user(30, limit=1)
    assert top[0]["user"] == "bob"


def test_daily_groups_by_day_and_department():
    rows = analytics.daily(30)
    assert {r["department"] for r in rows} == {"Eng", "Ops", "(no user)"}
    assert sum(r["cost_usd"] for r in rows) == 3.5


def test_outcomes_have_readable_labels():
    labels = {r["outcome"]: r["requests"] for r in analytics.outcomes(30)}
    assert labels["Answered"] == 3 and labels["Budget used up"] == 1 and labels["Wrong or missing key"] == 1


def test_a_provider_limit_is_not_called_budget_used_up():
    add("bob", status=429, cost=None, tokens=None, error="Groq rate limit or quota exceeded.")
    add("bob", status=429, cost=None, tokens=None)  # no reason stored: never blame the budget
    rows = {r["outcome"]: r for r in analytics.outcomes(30)}
    assert rows["Budget used up"]["requests"] == 1 and rows["Budget used up"]["over_budget"] is True
    assert rows["AI provider busy or out of quota"]["requests"] == 2


def test_security_summary_and_kpis():
    security.write_audit("alice", "Eng", "groq", [{"rule": "email", "action": "mask", "count": 2},
                                                   {"rule": "credit_card", "action": "block", "count": 1}])
    s = {(r["rule"], r["action"]): r["matches"] for r in analytics.security_summary(30)}
    assert s[("email", "masked")] == 2 and s[("credit_card", "blocked")] == 1
    k = analytics.kpis(30)
    assert (k["filter_masked"], k["filter_blocked"]) == (2, 1)


def test_by_model_and_recent():
    assert analytics.by_model(30)[0]["requests"] == 3
    first, second = analytics.request_page(30, limit=2)["requests"]
    assert (first["time"], first["id"]) > (second["time"], second["id"])


# ---------------------------------------------------------------- request log

def ids(**filters):
    return [r["id"] for r in analytics.request_page(30, **filters)["requests"]]


def test_request_log_filters():
    add("bob", provider="gemini", status=429, cost=None, tokens=None, error="Gemini rate limit or quota exceeded.")
    everything = analytics.request_page(30)["requests"]
    assert len(everything) == 6  # the request from 2020 is outside the period
    assert len(ids(outcome="answered")) == 3 and len(ids(outcome="problems")) == 3
    for r in everything:  # the key of a result finds exactly the requests that ended that way
        assert set(ids(outcome=r["outcome_key"])) == {x["id"] for x in everything if x["outcome"] == r["outcome"]}
    assert len(ids(outcome="429-budget")) == 1 and len(ids(outcome="429")) == 1
    assert ids(outcome="nonsense") == [] and ids(outcome="429' OR 1=1 --") == []
    assert len(ids(user="bob")) == 3 and len(ids(user="bob", provider="gemini")) == 1
    assert len(ids(user=analytics.NO_USER)) == 1 and ids(user="nobody") == []
    assert analytics.log_choices(30) == {
        "users": ["(no key)", "alice", "bob"],
        "departments": ["Eng", "Ops"],
        "has_no_department": True,
        "providers": ["gemini", "groq"],
    }


def test_request_log_pages_do_not_shift_or_repeat():
    same = "2099-01-01T00:00:00.000Z"
    for _ in range(5):  # same millisecond: the id decides
        add("alice", when=same)
    whole, seen, before = ids(), [], None
    while True:
        page = analytics.request_page(30, before=before, limit=3)
        seen += [r["id"] for r in page["requests"]]
        if before is None:
            add("alice", when="2099-01-02T00:00:00.000Z")  # arrives while someone is paging
        if not page["more"]:
            break
        before = (page["requests"][-1]["time"], page["requests"][-1]["id"])
    assert seen == whole


def test_employee_move_keeps_historical_department_and_builds_breakdown():
    users.create_department("Sales")
    users.create_department("HR")
    users.create_user("Ann", "Sales")
    add("Ann", department="Sales", cost="80.000000000000", tokens=1000)
    users.move_user("Ann", "HR")
    add("Ann", department="HR", cost="5.000000000000", tokens=200)

    deps = {r["department"]: r for r in analytics.by_department(30)}
    assert deps["Sales"]["cost_usd"] == Decimal("80") and deps["HR"]["cost_usd"] == Decimal("5")

    daily_totals = {}
    for row in analytics.daily(30):
        daily_totals[row["department"]] = daily_totals.get(row["department"], Decimal(0)) + row["cost_usd"]
    assert daily_totals["Sales"] == Decimal("80") and daily_totals["HR"] == Decimal("5")

    all_users = analytics.by_user(30, limit=10)
    ann = next(r for r in all_users if r["user"] == "Ann")
    assert ann["requests"] == 2 and ann["tokens"] == 1200
    assert ann["cost_usd"] == Decimal("85") and ann["cost_usd_exact"] == "85.000000000000"
    assert [(d["department"], d["cost_usd_exact"], d["requests"]) for d in ann["departments"]] == [
        ("Sales", "80.000000000000", 1),
        ("HR", "5.000000000000", 1),
    ]

    sales_users = analytics.by_user(30, limit=10, department="Sales")
    assert len(sales_users) == 1 and sales_users[0]["user"] == "Ann"
    assert sales_users[0]["cost_usd_exact"] == "80.000000000000" and sales_users[0]["requests"] == 1


def test_by_user_limit_counts_employees_and_filters_department_before_limit():
    users.create_department("Sales")
    users.create_department("Bulk")
    add("Ann", department="Sales", cost="1.000000000000")
    add("Ann", department="HR", cost="0.500000000000")
    # Limit counts employees, not employee-department pairs: Ann + bob = 2 rows.
    top_two = analytics.by_user(30, limit=2)
    assert len(top_two) == 2

    # 105 users in Bulk spend more than Ann in Sales; filtering Sales must still include Ann.
    for i in range(105):
        add(f"bulk-{i:03d}", department="Bulk", cost=f"{100 + i}.000000000000")
    global_top = analytics.by_user(30, limit=100)
    assert "Ann" not in {r["user"] for r in global_top}
    sales_top = analytics.by_user(30, limit=100, department="Sales")
    assert [(r["user"], r["cost_usd_exact"]) for r in sales_top] == [("Ann", "1.000000000000")]


def test_employee_total_and_breakdown_sum_exact_costs_before_rounding():
    for _ in range(3):
        add("Frac", department="Sales", cost="0.000016666667")
        add("Frac", department="HR", cost="0.000016666667")
    frac = next(r for r in analytics.by_user(30, limit=20) if r["user"] == "Frac")
    # Each department is 0.000050000001 ($0.0001 rounded), but the exact sum is 0.000100000002 ($0.0001, not $0.0002).
    assert frac["cost_usd"] == Decimal("0.000100000002")
    assert frac["cost_usd_exact"] == "0.000100000002"
    assert format(frac["cost_usd"], ".4f") == "0.0001"
    by_dep = {d["department"]: d["cost_usd_exact"] for d in frac["departments"]}
    assert by_dep == {"Sales": "0.000050000001", "HR": "0.000050000001"}


def test_request_log_department_filters_null_and_literal_no_user_department():
    users.create_department("(no user)")
    users.create_user("literal_user", "(no user)")
    add("alice", department="Eng", provider="gemini", status=400, cost=None, error="Blocked by security filter: email")
    add("alice", department="Ops", provider="groq", cost="3.000000000000")
    add("literal_user", department="(no user)", provider="groq", cost="4.000000000000")

    # Department only
    eng_rows = analytics.request_page(30, department="Eng")["requests"]
    assert len(eng_rows) == 3 and all(r["department"] == "Eng" for r in eng_rows)

    # Employee only vs both employee + department
    assert len(analytics.request_page(30, user="alice")["requests"]) == 4
    assert len(analytics.request_page(30, user="alice", department="Ops")["requests"]) == 1
    assert len(analytics.request_page(30, user="alice", department="Eng", outcome="400", provider="gemini")["requests"]) == 1

    # NULL department vs literal department named "(no user)" never collide.
    null_rows = analytics.request_page(30, no_department=True)["requests"]
    assert len(null_rows) == 1 and null_rows[0]["department"] is None
    literal_rows = analytics.request_page(30, department="(no user)")["requests"]
    assert len(literal_rows) == 1 and literal_rows[0]["user"] == "literal_user" and literal_rows[0]["department"] == "(no user)"

    # by_department and by_user keep NULL and literal "(no user)" separate.
    dep_rows = analytics.by_department(30)
    assert any(r["department"] == "(no user)" and r["no_department"] is False and r["cost_usd"] == Decimal("4") for r in dep_rows)
    assert any(r["department"] == "(no user)" and r["no_department"] is True and r["requests"] == 1 for r in dep_rows)
    assert [r["user"] for r in analytics.by_user(30, department="(no user)")] == ["literal_user"]
    assert [r["user"] for r in analytics.by_user(30, no_department=True)] == [analytics.NO_USER]

    # Choices list the literal department separately from has_no_department.
    choices = analytics.log_choices(30)
    assert "(no user)" in choices["departments"] and choices["has_no_department"] is True

    # Pagination preserves department filter.
    for _ in range(4):
        add("alice", department="Ops", when="2099-01-01T00:00:00.000Z")
    expected = [r["id"] for r in analytics.request_page(30, user="alice", department="Ops", limit=50)["requests"]]
    seen, before = [], None
    while True:
        page = analytics.request_page(30, user="alice", department="Ops", before=before, limit=2)
        seen += [r["id"] for r in page["requests"]]
        if not page["more"]:
            break
        before = (page["requests"][-1]["time"], page["requests"][-1]["id"])
    assert seen == expected and len(seen) == 5
