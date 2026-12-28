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
