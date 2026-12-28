"""SQLite storage for Yant Guard governance data (Step 2: request log)."""
import logging
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from app.paths import REPO_ROOT, data_dir  # noqa: F401  (REPO_ROOT kept for older imports)

logger = logging.getLogger(__name__)


def db_path() -> Path:
    """Database file (data/yantguard.db). Override with YANTGUARD_DB (tests use this)."""
    return Path(os.getenv("YANTGUARD_DB", data_dir() / "yantguard.db"))


@contextmanager
def get_conn():
    """Open the database, commit on success, roll back on error, always close."""
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    user_name         TEXT,            -- filled in Step 3
    provider          TEXT,
    model             TEXT,
    prompt_tokens     INTEGER,
    completion_tokens INTEGER,
    total_tokens      INTEGER,
    cost_usd          REAL,            -- filled in Step 5
    status_code       INTEGER NOT NULL,
    success           INTEGER NOT NULL,
    latency_ms        INTEGER,
    error             TEXT,
    price_version_id  INTEGER          -- model_pricing_versions.id used for cost_usd; NULL if unknown or older row
);
CREATE INDEX IF NOT EXISTS idx_requests_created_at ON requests (created_at);

CREATE TABLE IF NOT EXISTS departments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Which providers a department may use. No row = not allowed.
CREATE TABLE IF NOT EXISTS department_providers (
    department_id INTEGER NOT NULL REFERENCES departments (id),
    provider      TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (department_id, provider)
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL UNIQUE,
    department_id INTEGER NOT NULL REFERENCES departments (id),
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Step 6: optional monthly spending limit per department (USD). No row = no limit.
CREATE TABLE IF NOT EXISTS department_budgets (
    department_id     INTEGER PRIMARY KEY REFERENCES departments (id),
    monthly_limit_usd REAL NOT NULL CHECK (monthly_limit_usd > 0)
);

-- Step 7: security filter. Rule actions override the defaults in security.py.
CREATE TABLE IF NOT EXISTS security_rules (
    name   TEXT PRIMARY KEY,
    action TEXT NOT NULL CHECK (action IN ('mask', 'block', 'off'))
);

-- The company's own words and codes to look for (one per line in `words`, # = any digit). See security.py.
CREATE TABLE IF NOT EXISTS custom_rules (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    words      TEXT NOT NULL,
    action     TEXT NOT NULL CHECK (action IN ('mask', 'block', 'off')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Step 7: what the filter found. Never stores the sensitive value or the prompt.
CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    user_name   TEXT,
    department  TEXT,
    provider    TEXT,
    rule        TEXT NOT NULL,
    action      TEXT NOT NULL,      -- masked | blocked
    match_count INTEGER NOT NULL
);

-- Dashboard admin accounts (password stored as a salted PBKDF2 hash) and login sessions.
CREATE TABLE IF NOT EXISTS admins (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE IF NOT EXISTS admin_sessions (
    token_hash TEXT PRIMARY KEY,
    admin_id   INTEGER NOT NULL REFERENCES admins (id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    expires_at TEXT NOT NULL
);
-- What admins did in the dashboard (never passwords or keys).
CREATE TABLE IF NOT EXISTS admin_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    admin_name TEXT,
    action     TEXT NOT NULL,
    detail     TEXT
);

-- v0.3.0: employees sign in with email + password (salted PBKDF2 hash). A sign-up waits here until an
-- admin approves it and picks the department; then it becomes a users row plus a user_logins row.
CREATE TABLE IF NOT EXISTS signups (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'rejected')),
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE IF NOT EXISTS user_logins (
    user_id       INTEGER PRIMARY KEY REFERENCES users (id),
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
-- A sign-in session. The token (ygs_...) works in the X-API-Key header like an API key but expires.
CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users (id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    expires_at TEXT NOT NULL
);

-- v0.3.1: each employee's saved chats (YantChat sidebar). title and content are encrypted (see chats.py). Only the owner can read them through /app/api/chats.
CREATE TABLE IF NOT EXISTS chats (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users (id),
    title      TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_chats_user ON chats (user_id, updated_at);
CREATE TABLE IF NOT EXISTS chat_messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER NOT NULL REFERENCES chats (id) ON DELETE CASCADE,
    role       TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content    TEXT NOT NULL,
    provider   TEXT,
    model      TEXT,
    tokens     INTEGER,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_chat ON chat_messages (chat_id, id);

-- v0.2: AI providers the company uses. API keys are stored encrypted, never in plain text.
CREATE TABLE IF NOT EXISTS providers (
    name        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('builtin', 'openai')),
    base_url    TEXT,
    model       TEXT,
    api_key_enc TEXT,
    price_in    REAL,
    price_out   REAL,
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    preset      TEXT   -- dashboard preset chosen when the entry was added; NULL for older rows
);

-- What the last "Test" of each provider said (never a key or an answer). Cleared when the provider is changed.
CREATE TABLE IF NOT EXISTS provider_tests (
    provider  TEXT PRIMARY KEY,
    ok        INTEGER NOT NULL,
    result    TEXT NOT NULL,
    message   TEXT NOT NULL,
    tested_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Choices made on the Settings page. A row here wins over the matching variable in .env.
CREATE TABLE IF NOT EXISTS app_settings (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Only a SHA-256 hash of each key is stored; the key itself is shown once at creation.
CREATE TABLE IF NOT EXISTS api_keys (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users (id),
    key_hash   TEXT NOT NULL UNIQUE,
    key_prefix TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    revoked_at TEXT
);
"""


_checked_for_old_chats: set = set()  # database files this process has already looked at


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)
        # Older databases: add the nullable preset column. Existing rows keep NULL; no data changes.
        if "preset" not in {r["name"] for r in conn.execute("PRAGMA table_info(providers)")}:
            conn.execute("ALTER TABLE providers ADD COLUMN preset TEXT")
        # Older databases: add the nullable price version link. Existing rows keep NULL; no data changes.
        if "price_version_id" not in {r["name"] for r in conn.execute("PRAGMA table_info(requests)")}:
            conn.execute("ALTER TABLE requests ADD COLUMN price_version_id INTEGER")
        from app.governance.pricing_migration import upgrade

        upgrade(conn)
    _look_after_old_chats()


def _look_after_old_chats() -> None:
    """Once per start: encrypt chats of an older version, then delete the expired ones."""
    path = str(db_path())
    if path in _checked_for_old_chats:
        return
    _checked_for_old_chats.add(path)  # first: encrypting reads the key file, which must not start this again
    from app.governance import chats
    try:
        chats.encrypt_old_chats()
    except Exception as exc:  # old chats stay readable and the gateway keeps working; the next start tries again
        logger.error("Could not encrypt older saved chats (%s)", type(exc).__name__)
    try:
        chats.delete_expired_chats()
    except Exception as exc:  # the next chat list or start tries again
        logger.error("Could not delete expired chats (%s)", type(exc).__name__)


def get_setting(name: str) -> str | None:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE name = ?", (name,)).fetchone()
    return row["value"] if row else None


def set_setting(name: str, value: str) -> None:
    init_db()
    with get_conn() as conn:
        conn.execute("""INSERT INTO app_settings (name, value) VALUES (?, ?)
                        ON CONFLICT(name) DO UPDATE SET value = excluded.value""", (name, value))


def log_request(
    *,
    provider=None,
    model=None,
    prompt_tokens=None,
    completion_tokens=None,
    total_tokens=None,
    status_code: int,
    success: bool,
    latency_ms=None,
    error=None,
    user_name=None,
    cost_usd=None,
    price_version_id=None,
) -> None:
    """Insert one row of the request log. It never holds prompt text."""
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO requests
               (user_name, provider, model, prompt_tokens, completion_tokens,
                total_tokens, cost_usd, status_code, success, latency_ms, error, price_version_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_name, provider, model, prompt_tokens, completion_tokens,
             total_tokens, cost_usd, status_code, int(success), latency_ms, error, price_version_id),
        )
