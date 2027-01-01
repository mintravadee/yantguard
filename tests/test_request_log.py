import re
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.gateway import groq_client
from app.governance.db import db_path, init_db
from app.main import app

client = TestClient(app)
URL = "/api/gateway/request"


def rows():
    init_db()
    with closing(sqlite3.connect(db_path())) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute("SELECT * FROM requests ORDER BY id").fetchall()


def test_success_is_logged(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")

    async def fake_generate(prompt):
        return {
            "provider": "groq",
            "model": "test-model",
            "answer": "hi",
            "usage": {"prompt_tokens": 3, "completion_tokens": 5, "total_tokens": 8},
        }

    monkeypatch.setattr(groq_client, "generate", fake_generate)
    response = client.post(URL, json={"provider": "groq", "prompt": "Hello secret"})
    assert response.status_code == 200
    assert response.json()["answer"] == "hi"  # response unchanged by the middleware

    (row,) = rows()
    assert (row["provider"], row["model"]) == ("groq", "test-model")
    assert (row["prompt_tokens"], row["completion_tokens"], row["total_tokens"]) == (3, 5, 8)
    assert row["status_code"] == 200 and row["success"] == 1
    assert row["latency_ms"] is not None
    assert "secret" not in str(tuple(row))  # prompt text is never stored


def test_failure_is_logged(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    response = client.post(URL, json={"provider": "groq", "prompt": "Hello"})
    assert response.status_code == 503

    (row,) = rows()
    assert row["provider"] == "groq" and row["success"] == 0
    assert row["status_code"] == 503 and "not configured" in row["error"]


def test_other_routes_are_not_logged():
    assert client.get("/health").status_code == 200
    assert rows() == []


def test_server_start_creates_database():
    with TestClient(app):  # runs the startup (lifespan) code
        assert db_path().exists()


def test_older_database_gets_price_version_column_without_data_changes(tmp_path, monkeypatch):
    old = tmp_path / "old.db"
    monkeypatch.setenv("YANTGUARD_DB", str(old))
    with closing(sqlite3.connect(old)) as conn:
        conn.execute("""CREATE TABLE requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            user_name TEXT, provider TEXT, model TEXT, prompt_tokens INTEGER,
            completion_tokens INTEGER, total_tokens INTEGER, cost_usd REAL,
            status_code INTEGER NOT NULL, success INTEGER NOT NULL, latency_ms INTEGER, error TEXT)""")
        conn.execute("""INSERT INTO requests (created_at, provider, model, prompt_tokens, completion_tokens,
                        total_tokens, cost_usd, status_code, success)
                        VALUES ('2026-01-01T00:00:00.000Z', 'groq', 'm', 0, 0, 0, 0.5, 200, 1)""")
        conn.commit()

    (row,) = rows()
    assert row["price_version_id"] is None
    assert (row["created_at"], row["provider"], row["model"], row["cost_usd"]) == (
        "2026-01-01T00:00:00.000Z", "groq", "m", "0.500000000000")
    assert (row["prompt_tokens"], row["completion_tokens"], row["total_tokens"]) == (0, 0, 0)


def test_interrupted_upgrade_rolls_back_and_retries_with_history_intact(tmp_path, monkeypatch):
    from app.governance.db import SCHEMA

    path = tmp_path / "legacy.db"
    monkeypatch.setenv("YANTGUARD_DB", str(path))
    with closing(sqlite3.connect(path)) as conn:
        # Reproduce the legacy REAL columns, then force the second conversion to fail.
        legacy = re.sub(r"(cost_usd|price_in|price_out)\s+TEXT", r"\1 REAL", SCHEMA)
        conn.executescript(legacy)
        conn.execute("INSERT INTO requests(cost_usd,status_code,success,price_version_id) VALUES (0.12345678,200,1,7)")
        conn.execute("UPDATE sqlite_sequence SET seq = 99 WHERE name='requests'")
        conn.execute("CREATE TABLE providers_decimal (occupied INTEGER)")
        conn.commit()
    with pytest.raises(sqlite3.OperationalError, match="already exists"):
        init_db()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT typeof(cost_usd), price_version_id FROM requests").fetchone() == ("real", 7)
        conn.execute("DROP TABLE providers_decimal")
        conn.commit()
    init_db()
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT cost_usd, price_version_id FROM requests").fetchall() == [("0.123456780000", 7)]
        assert conn.execute("SELECT seq FROM sqlite_sequence WHERE name='requests'").fetchone() == (99,)


def test_partial_usage_preserves_output_and_known_zero(monkeypatch):
    from app.governance import pricing_versions, users

    monkeypatch.setenv("GROQ_API_KEY", "test-only")
    monkeypatch.setenv("GROQ_MODEL", "test-model")
    pricing_versions.create_version("groq", "test-model", "1", "2", effective_from=pricing_versions.now())
    users.create_department("Support")
    users.create_user("tester", "Support")
    users.grant_provider("Support", "groq")
    headers = {"X-API-Key": users.create_api_key("tester")}
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    counts = iter([None, -1, 0, 8])

    async def generate(prompt):
        return {"provider": "groq", "model": "test-model", "answer": "hi",
                "usage": {"prompt_tokens": next(counts), "completion_tokens": 12}}

    monkeypatch.setattr(groq_client, "generate", generate)
    for _ in range(4):
        assert client.post(URL, headers=headers, json={"provider": "groq", "prompt": "hi"}).status_code == 200
    assert [(r["prompt_tokens"], r["completion_tokens"], r["total_tokens"], r["cost_usd"])
            for r in rows()] == [(None, 12, None, None), (None, 12, None, None),
                                 (0, 12, None, "0.000024000000"), (8, 12, None, "0.000032000000")]
    history = client.get("/app/api/usage", headers=headers)
    assert history.status_code == 200
    recent = history.json()["recent"]
    assert [(r["prompt_tokens"], r["completion_tokens"], r["cost_usd"]) for r in recent] == [
        (8, 12, 0.000032), (0, 12, 0.000024), (None, 12, None), (None, 12, None)]


def test_authenticated_paths_record_department_and_anonymous_records_null(monkeypatch):
    from decimal import Decimal

    from app.governance import budgets, pricing_versions, request_log, users

    monkeypatch.setenv("GROQ_API_KEY", "test-only")
    monkeypatch.setenv("GROQ_MODEL", "test-model")
    pricing_versions.create_version("groq", "test-model", "1", "2", effective_from=pricing_versions.now())

    users.create_department("Sales")
    users.create_user("ann", "Sales")
    users.grant_provider("Sales", "groq")
    key = users.create_api_key("ann")
    headers = {"X-API-Key": key}

    # Auth disabled -> NULL department
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "false")

    async def ok_generate(prompt):
        return {"provider": "groq", "model": "test-model", "answer": "hi",
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}

    monkeypatch.setattr(groq_client, "generate", ok_generate)
    assert client.post(URL, json={"provider": "groq", "prompt": "hi"}).status_code == 200

    # Auth enabled
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    # 401 invalid key -> NULL department
    assert client.post(URL, json={"provider": "groq", "prompt": "hi"}).status_code == 401
    # 200 success -> Sales
    assert client.post(URL, headers=headers, json={"provider": "groq", "prompt": "hi"}).status_code == 200
    # 403 provider not allowed -> Sales
    assert client.post(URL, headers=headers, json={"provider": "gemini", "prompt": "hi"}).status_code == 403
    # 400 security filter block -> Sales
    assert client.post(URL, headers=headers, json={"provider": "groq", "prompt": "sk-1234567890123456789012345"}).status_code == 400
    # 422 validation error (unknown provider) -> Sales
    assert client.post(URL, headers=headers, json={"provider": "unknown-ai", "prompt": "hi"}).status_code == 422
    # 502 provider error -> Sales
    async def fail_generate(prompt):
        raise RuntimeError("upstream boom")

    with monkeypatch.context() as mp:
        mp.setattr(groq_client, "generate", fail_generate)
        assert client.post(URL, headers=headers, json={"provider": "groq", "prompt": "hi"}).status_code == 502

    # 403 unpriced model -> Sales
    with monkeypatch.context() as mp:
        mp.setenv("GROQ_MODEL", "unpriced-model")
        assert client.post(URL, headers=headers, json={"provider": "groq", "prompt": "hi"}).status_code == 403

    # 429 budget exceeded -> Sales
    budgets.set_budget("Sales", Decimal("0.000001"))
    assert client.post(URL, headers=headers, json={"provider": "groq", "prompt": "hi"}).status_code == 429

    # 503 budget check error -> Sales
    def broken_budget(dept):
        raise sqlite3.OperationalError("locked")

    with monkeypatch.context() as mp:
        mp.setattr(request_log, "budget_status", broken_budget)
        assert client.post(URL, headers=headers, json={"provider": "groq", "prompt": "hi"}).status_code == 503

    # 503 price check error -> Sales
    budgets.clear_budget("Sales")

    def broken_price(provider, model):
        raise RuntimeError("price db error")

    with monkeypatch.context() as mp:
        mp.setattr(request_log, "has_price", broken_price)
        assert client.post(URL, headers=headers, json={"provider": "groq", "prompt": "hi"}).status_code == 503

    # 503 security filter error -> Sales
    def broken_scan(prompt):
        raise RuntimeError("filter crash")

    with monkeypatch.context() as mp:
        mp.setattr(request_log, "scan_prompt", broken_scan)
        assert client.post(URL, headers=headers, json={"provider": "groq", "prompt": "hi"}).status_code == 503

    logged = [(r["status_code"], r["user_name"], r["department"]) for r in rows()]
    assert logged == [
        (200, None, None),
        (401, None, None),
        (200, "ann", "Sales"),
        (403, "ann", "Sales"),
        (400, "ann", "Sales"),
        (422, "ann", "Sales"),
        (502, "ann", "Sales"),
        (403, "ann", "Sales"),
        (429, "ann", "Sales"),
        (503, "ann", "Sales"),
        (503, "ann", "Sales"),
        (503, "ann", "Sales"),
    ]


def test_inflight_move_preserves_authenticated_department_snapshot(monkeypatch):
    from app.governance import pricing_versions, users

    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    monkeypatch.setenv("GROQ_API_KEY", "test-only")
    monkeypatch.setenv("GROQ_MODEL", "test-model")
    pricing_versions.create_version("groq", "test-model", "1", "2", effective_from=pricing_versions.now())

    users.create_department("Sales")
    users.create_department("HR")
    users.grant_provider("Sales", "groq")
    users.create_user("ann", "Sales")
    key = users.create_api_key("ann")

    async def generate_during_move(prompt):
        # Employee changes department while the upstream call is still running.
        users.move_user("ann", "HR")
        return {"provider": "groq", "model": "test-model", "answer": "hi",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}

    monkeypatch.setattr(groq_client, "generate", generate_during_move)
    assert client.post(URL, headers={"X-API-Key": key}, json={"provider": "groq", "prompt": "hi"}).status_code == 200
    (row,) = rows()
    assert row["user_name"] == "ann" and row["department"] == "Sales"


def test_fresh_database_has_department_column_and_migration_marker():
    init_db()
    with closing(sqlite3.connect(db_path())) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(requests)")}
        marker = conn.execute("SELECT 1 FROM governance_migrations WHERE name='request_department'").fetchone()
    assert "department" in cols and marker == (1,)


def test_migration_pre_decimal_backfills_department_and_preserves_money_and_ids(tmp_path, monkeypatch):
    from app.governance.db import SCHEMA

    path = tmp_path / "pre_decimal.db"
    monkeypatch.setenv("YANTGUARD_DB", str(path))
    with closing(sqlite3.connect(path)) as conn:
        legacy = re.sub(r"\n\s*department\s+TEXT,[^\n]*", "", SCHEMA)
        legacy = re.sub(r"(cost_usd|price_in|price_out)\s+TEXT", r"\1 REAL", legacy)
        conn.executescript(legacy)
        conn.execute("INSERT INTO departments (id, name) VALUES (1, 'Sales')")
        conn.execute("INSERT INTO users (id, name, department_id) VALUES (1, 'ann', 1)")
        conn.execute(
            "INSERT INTO requests (id, user_name, provider, model, cost_usd, status_code, success, price_version_id) "
            "VALUES (42, 'ann', 'groq', 'm', 0.12345678, 200, 1, 7)"
        )
        conn.execute("UPDATE sqlite_sequence SET seq = 99 WHERE name='requests'")
        conn.commit()

    init_db()
    with closing(sqlite3.connect(path)) as conn:
        row = conn.execute("SELECT id, user_name, department, cost_usd, price_version_id FROM requests").fetchone()
        seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='requests'").fetchone()
        markers = {r[0] for r in conn.execute("SELECT name FROM governance_migrations")}
    assert row == (42, "ann", "Sales", "0.123456780000", 7)
    assert seq == (99,)
    assert {"pricing_versions", "decimal_usd", "request_department"} <= markers


def test_migration_post_decimal_backfills_once_and_is_idempotent(tmp_path, monkeypatch):
    from app.governance import users
    from app.governance.db import SCHEMA, log_request

    path = tmp_path / "post_decimal.db"
    monkeypatch.setenv("YANTGUARD_DB", str(path))
    with closing(sqlite3.connect(path)) as conn:
        legacy = re.sub(r"\n\s*department\s+TEXT,[^\n]*", "", SCHEMA)
        conn.executescript(legacy)
        conn.execute("CREATE TABLE governance_migrations (name TEXT PRIMARY KEY)")
        conn.execute("INSERT INTO governance_migrations VALUES ('pricing_versions'), ('decimal_usd')")
        conn.execute("INSERT INTO departments (id, name) VALUES (1, 'Sales'), (2, 'HR')")
        conn.execute("INSERT INTO users (id, name, department_id) VALUES (1, 'ann', 1)")
        conn.execute(
            "INSERT INTO requests (id, user_name, provider, cost_usd, status_code, success, price_version_id) "
            "VALUES (10, 'ann', 'groq', '80.000000000000', 200, 1, 3)"
        )
        conn.execute(
            "INSERT INTO requests (id, user_name, provider, cost_usd, status_code, success) "
            "VALUES (11, 'ghost', 'groq', '1.000000000000', 200, 1)"
        )
        conn.execute(
            "INSERT INTO requests (id, user_name, provider, cost_usd, status_code, success) "
            "VALUES (12, NULL, 'groq', NULL, 401, 0)"
        )
        conn.commit()

    init_db()
    with closing(sqlite3.connect(path)) as conn:
        after_first = conn.execute(
            "SELECT id, user_name, department, cost_usd, price_version_id FROM requests ORDER BY id"
        ).fetchall()
    assert after_first == [
        (10, "ann", "Sales", "80.000000000000", 3),
        (11, "ghost", None, "1.000000000000", None),
        (12, None, None, None, None),
    ]

    # Moving ann and logging a new NULL-department row must not be overwritten on rerun.
    users.move_user("ann", "HR")
    log_request(user_name="ann", department=None, provider="groq", cost_usd="2", status_code=200, success=True)
    init_db()
    with closing(sqlite3.connect(path)) as conn:
        after_rerun = conn.execute("SELECT id, user_name, department FROM requests ORDER BY id").fetchall()
    assert after_rerun == [
        (10, "ann", "Sales"),
        (11, "ghost", None),
        (12, None, None),
        (13, "ann", None),
    ]


def test_migration_preserves_existing_non_null_departments_and_rolls_back_on_failure(tmp_path, monkeypatch):
    from app.governance.db import SCHEMA

    path = tmp_path / "rollback.db"
    monkeypatch.setenv("YANTGUARD_DB", str(path))
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA)
        conn.execute("CREATE TABLE governance_migrations (name TEXT PRIMARY KEY)")
        conn.execute("INSERT INTO governance_migrations VALUES ('pricing_versions'), ('decimal_usd')")
        conn.execute("INSERT INTO departments (id, name) VALUES (1, 'Sales'), (2, 'Legacy')")
        conn.execute("INSERT INTO users (id, name, department_id) VALUES (1, 'ann', 1)")
        conn.execute(
            "INSERT INTO requests (id, user_name, department, provider, cost_usd, status_code, success, price_version_id) "
            "VALUES (1, 'ann', 'Legacy', 'groq', '10.000000000000', 200, 1, 5)"
        )
        conn.execute(
            "INSERT INTO requests (id, user_name, department, provider, cost_usd, status_code, success, price_version_id) "
            "VALUES (2, 'ann', NULL, 'groq', '20.000000000000', 200, 1, 6)"
        )
        conn.execute(
            "CREATE TRIGGER fail_backfill BEFORE UPDATE ON requests "
            "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END"
        )
        conn.commit()

    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        init_db()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT 1 FROM governance_migrations WHERE name='request_department'").fetchone() is None
        assert conn.execute("SELECT id, department FROM requests ORDER BY id").fetchall() == [(1, "Legacy"), (2, None)]
        conn.execute("DROP TRIGGER fail_backfill")
        conn.commit()

    init_db()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT 1 FROM governance_migrations WHERE name='request_department'").fetchone() == (1,)
        assert conn.execute(
            "SELECT id, department, cost_usd, price_version_id FROM requests ORDER BY id"
        ).fetchall() == [
            (1, "Legacy", "10.000000000000", 5),
            (2, "Sales", "20.000000000000", 6),
        ]
