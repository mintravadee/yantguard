from decimal import Decimal

import pytest

from app.governance import analytics, security, users
from app.governance.db import get_conn, init_db


def add(user, provider="groq", model="m", cost=0.5, tokens=100, status=200, latency=100, when="now", error=None):
    init_db()
    created = "strftime('%Y-%m-%dT%H:%M:%fZ','now')" if when == "now" else f"'{when}'"
    with get_conn() as conn:
        conn.execute(
            f"INSERT INTO requests (created_at, user_name, provider, model, total_tokens, cost_usd, "
            f"status_code, success, latency_ms, error) VALUES ({created}, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user, provider, model, tokens, cost, status, int(status == 200), latency, error))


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
    assert analytics.log_choices(30) == {"users": ["(no key)", "alice", "bob"], "providers": ["gemini", "groq"]}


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
