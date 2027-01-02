"""Step 8: read-only numbers for the dashboard (and, later, the desktop app).

Every function takes `days` (the time window, counted back from now) and
returns plain lists of dicts, so any front end can use them.
Costs are the "equivalent list price" from Step 5; requests with an unknown
model have no cost and count as 0 here.
"""
from decimal import Decimal

from app.governance.db import get_conn, init_db

SINCE = "r.created_at >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)"
NO_DEPARTMENT = "(no user)"
NO_USER = "(no key)"

STATUS_LABELS = {
    200: "Answered",
    400: "Stopped by the filter",
    401: "Wrong or missing key",
    403: "Provider not allowed",
    422: "Not a valid request",
    429: "AI provider busy or out of quota",
    502: "AI provider error",
    503: "AI provider unavailable",
    504: "AI provider too slow",
}
# A 429 has two causes. The gateway writes this text when it refused the request itself (request_log.py).
BUDGET_ERROR = "%used its monthly budget%"
BUDGET_LABEL = "Budget used up"


def _window(days: int) -> str:
    return f"-{int(days)} days"


def _format_costs(rows: list) -> list:
    for row in rows:
        if row.get("cost_usd") is not None:
            row["cost_usd"] = Decimal(row["cost_usd"])
            # Keep the existing numeric API field. Browsers use the exact value
            # for display and grouping, even beyond the JSON number precision.
            row["cost_usd_exact"] = format(row["cost_usd"], ".12f")
    return rows


def _hydrate_department(row: dict) -> dict:
    raw = row.pop("raw_department")
    row["no_department"] = raw is None
    row["department"] = NO_DEPARTMENT if raw is None else raw
    return row


def _rows(sql: str, params: tuple) -> list:
    init_db()
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, params)]
    return _format_costs(rows)


def kpis(days: int = 30) -> dict:
    row = _rows(
        f"""SELECT COUNT(*) AS requests,
                   COALESCE(SUM(r.success), 0) AS successful,
                   COALESCE(cost_sum(r.cost_usd), 0) AS cost_usd,
                   COALESCE(SUM(r.total_tokens), 0) AS tokens,
                   AVG(CASE WHEN r.success = 1 THEN r.latency_ms END) AS avg_latency_ms
            FROM requests r WHERE {SINCE}""",
        (_window(days),),
    )[0]
    row["success_rate"] = (row["successful"] / row["requests"] * 100) if row["requests"] else None
    audit = _rows(
        """SELECT COALESCE(SUM(CASE WHEN action='blocked' THEN match_count END), 0) AS blocked,
                  COALESCE(SUM(CASE WHEN action='masked' THEN match_count END), 0) AS masked
           FROM audit_log WHERE created_at >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)""",
        (_window(days),),
    )[0]
    row["filter_blocked"], row["filter_masked"] = audit["blocked"], audit["masked"]
    return row


def daily(days: int = 30) -> list:
    """One row per day and department: requests and cost."""
    rows = _rows(
        f"""SELECT substr(r.created_at, 1, 10) AS day, r.department AS raw_department,
                   COUNT(*) AS requests, COALESCE(cost_sum(r.cost_usd), 0) AS cost_usd
            FROM requests r WHERE {SINCE}
            GROUP BY day, r.department
            ORDER BY day, r.department IS NULL, r.department""",
        (_window(days),),
    )
    return [_hydrate_department(row) for row in rows]


def by_department(days: int = 30) -> list:
    rows = _rows(
        f"""SELECT r.department AS raw_department, COUNT(*) AS requests,
                   COALESCE(SUM(r.total_tokens), 0) AS tokens,
                   COALESCE(cost_sum(r.cost_usd), 0) AS cost_usd
            FROM requests r WHERE {SINCE}
            GROUP BY r.department
            ORDER BY cost_usd COLLATE decimal_order DESC, requests DESC,
                     r.department IS NULL, r.department""",
        (_window(days),),
    )
    return [_hydrate_department(row) for row in rows]


def by_user(days: int = 30, limit: int = 10, *, department: str = "", no_department: bool = False) -> list:
    where, params = [SINCE], [_window(days)]
    if no_department:
        where.append("r.department IS NULL")
    if department:
        where.append("r.department = ?")
        params.append(department)
    where_sql = " AND ".join(where)
    init_db()
    with get_conn() as conn:
        users = _format_costs([dict(r) for r in conn.execute(
            f"""SELECT r.user_name AS raw_user, COUNT(*) AS requests,
                       COALESCE(SUM(r.total_tokens), 0) AS tokens,
                       COALESCE(cost_sum(r.cost_usd), 0) AS cost_usd
                FROM requests r WHERE {where_sql}
                GROUP BY r.user_name
                ORDER BY cost_usd COLLATE decimal_order DESC, requests DESC,
                         r.user_name IS NULL, r.user_name
                LIMIT ?""",
            (*params, limit),
        )])
        if not users:
            return []
        named = [u["raw_user"] for u in users if u["raw_user"] is not None]
        has_null = any(u["raw_user"] is None for u in users)
        user_clauses, user_params = [], []
        if named:
            placeholders = ", ".join("?" for _ in named)
            user_clauses.append(f"r.user_name IN ({placeholders})")
            user_params.extend(named)
        if has_null:
            user_clauses.append("r.user_name IS NULL")
        breakdown_rows = _format_costs([dict(r) for r in conn.execute(
            f"""SELECT r.user_name AS raw_user, r.department AS raw_department,
                       COUNT(*) AS requests, COALESCE(SUM(r.total_tokens), 0) AS tokens,
                       COALESCE(cost_sum(r.cost_usd), 0) AS cost_usd
                FROM requests r WHERE {where_sql} AND ({" OR ".join(user_clauses)})
                GROUP BY r.user_name, r.department
                ORDER BY cost_usd COLLATE decimal_order DESC, requests DESC,
                         r.department IS NULL, r.department""",
            (*params, *user_params),
        )])
    grouped = {}
    for b in breakdown_rows:
        raw_user = b.pop("raw_user")
        grouped.setdefault(raw_user, []).append(_hydrate_department(b))
    result = []
    for u in users:
        raw_user = u.pop("raw_user")
        depts = grouped.get(raw_user, [])
        u["user"] = NO_USER if raw_user is None else raw_user
        u["departments"] = depts
        u["department"] = depts[0]["department"] if len(depts) == 1 else ", ".join(d["department"] for d in depts)
        result.append(u)
    return result


def by_model(days: int = 30) -> list:
    return _rows(
        f"""SELECT r.provider AS provider, COALESCE(r.model, '-') AS model, COUNT(*) AS requests,
                   COALESCE(cost_sum(r.cost_usd), 0) AS cost_usd,
                   AVG(r.latency_ms) AS avg_latency_ms
            FROM requests r WHERE {SINCE} AND r.success = 1
            GROUP BY provider, model ORDER BY requests DESC""",
        (_window(days),),
    )


OVER_BUDGET = "(r.status_code = 429 AND COALESCE(r.error, '') LIKE ?)"


def _name_outcome(row: dict) -> dict:
    """Add the plain name, and a key such as "400" or "429-budget" that request_page() can filter by."""
    row["over_budget"] = bool(row["over_budget"])
    code = row["status_code"]
    row["outcome"] = BUDGET_LABEL if row["over_budget"] else STATUS_LABELS.get(code, f"HTTP {code}")
    row["outcome_key"] = f"{code}-budget" if row["over_budget"] else str(code)
    return row


def providers_this_month() -> dict:
    """provider -> cost, requests and the time of the last answer, for this calendar month (UTC)."""
    rows = _rows(
        """SELECT provider, COALESCE(cost_sum(cost_usd), 0) AS cost_usd, COUNT(*) AS requests,
                  MAX(CASE WHEN success = 1 THEN created_at END) AS last_answer
           FROM requests WHERE provider IS NOT NULL AND created_at >= strftime('%Y-%m-01T00:00:00.000Z', 'now')
           GROUP BY provider""", ())
    return {r.pop("provider"): r for r in rows}


def outcomes(days: int = 30) -> list:
    """How requests ended. "Budget used up" (our own refusal) is kept apart from a provider's 429."""
    rows = _rows(
        f"""SELECT r.status_code AS status_code, COUNT(*) AS requests, {OVER_BUDGET} AS over_budget
            FROM requests r WHERE {SINCE}
            GROUP BY status_code, over_budget ORDER BY requests DESC""",
        (BUDGET_ERROR, _window(days)),
    )
    return [_name_outcome(r) for r in rows]


def security_summary(days: int = 30) -> list:
    return _rows(
        """SELECT rule, action, SUM(match_count) AS matches, COUNT(DISTINCT user_name) AS users
           FROM audit_log WHERE created_at >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)
           GROUP BY rule, action ORDER BY matches DESC""",
        (_window(days),),
    )


# ---------------------------------------------------------------- request log
def request_page(days: int = 30, *, outcome: str = "", user: str = "", department: str = "",
                 no_department: bool = False, provider: str = "", before: tuple | None = None,
                 limit: int = 50) -> dict:
    """One page of the request log, newest first.

    outcome: "" = all, "answered", "problems" (everything else), or an outcome_key such as "429-budget".
    before:  (time, id) of the last row of the previous page. Pages do not shift when new requests arrive."""
    where, params = [SINCE], [_window(days)]
    if outcome == "answered":
        where.append("r.status_code = 200")
    elif outcome == "problems":
        where.append("r.status_code != 200")
    elif outcome:
        code, _, budget = outcome.partition("-")
        where.append(f"r.status_code = ? AND {OVER_BUDGET} = ?")
        params += [int(code) if code.isdecimal() else -1, BUDGET_ERROR, int(budget == "budget")]
    if user == NO_USER:
        where.append("r.user_name IS NULL")
    elif user:
        where.append("r.user_name = ?")
        params.append(user)
    if no_department:
        where.append("r.department IS NULL")
    if department:
        where.append("r.department = ?")
        params.append(department)
    if provider:
        where.append("r.provider = ?")
        params.append(provider)
    if before:
        where.append("(r.created_at, r.id) < (?, ?)")
        params += before
    rows = _rows(
        f"""SELECT r.id AS id, r.created_at AS time, COALESCE(r.user_name, '{NO_USER}') AS user,
                   r.department AS department,
                   r.provider AS provider, r.model AS model, r.total_tokens AS tokens, r.billing_mode, r.cost_usd AS cost_usd,
                   r.status_code AS status_code, r.latency_ms AS latency_ms, r.error AS error,
                   {OVER_BUDGET} AS over_budget
            FROM requests r WHERE {" AND ".join(where)} ORDER BY r.created_at DESC, r.id DESC LIMIT ?""",
        (BUDGET_ERROR, *params, limit + 1),
    )
    return {"requests": [_name_outcome(r) for r in rows[:limit]], "more": len(rows) > limit}


def log_choices(days: int = 30) -> dict:
    """The users, departments and providers that appear in the log, for its filter lists."""
    users = _rows(f"SELECT DISTINCT COALESCE(r.user_name, '{NO_USER}') AS v FROM requests r WHERE {SINCE} "
                  "ORDER BY v LIMIT 500", (_window(days),))
    departments = _rows(f"SELECT DISTINCT r.department AS v FROM requests r WHERE {SINCE} "
                        "AND r.department IS NOT NULL ORDER BY v LIMIT 500", (_window(days),))
    no_dept = _rows(f"SELECT 1 AS v FROM requests r WHERE {SINCE} AND r.department IS NULL LIMIT 1",
                    (_window(days),))
    names = _rows(f"SELECT DISTINCT r.provider AS v FROM requests r WHERE {SINCE} AND r.provider IS NOT NULL "
                  "ORDER BY v LIMIT 50", (_window(days),))
    return {
        "users": [r["v"] for r in users],
        "departments": [r["v"] for r in departments],
        "has_no_department": bool(no_dept),
        "providers": [r["v"] for r in names],
    }


# ---------------------------------------------------------------- one user (the user page)
def user_month(user_name: str) -> dict:
    """This calendar month for one user. The request log holds no prompt text."""
    return _rows(
        """SELECT COUNT(*) AS requests,
                  COALESCE(SUM(success), 0) AS successful,
                  COALESCE(SUM(CASE WHEN status_code = 400 THEN 1 ELSE 0 END), 0) AS blocked,
                  COALESCE(SUM(total_tokens), 0) AS tokens,
                  COALESCE(cost_sum(cost_usd), 0) AS cost_usd
           FROM requests
           WHERE user_name = ? AND substr(created_at, 1, 7) = strftime('%Y-%m', 'now')""",
        (user_name,),
    )[0]


def user_recent(user_name: str, limit: int = 20) -> list:
    return _rows(
        """SELECT created_at, provider, model, prompt_tokens, completion_tokens, total_tokens,
                  cost_usd, billing_mode, status_code, success, error
           FROM requests WHERE user_name = ? ORDER BY id DESC LIMIT ?""",
        (user_name, max(1, min(int(limit), 100))),
    )
