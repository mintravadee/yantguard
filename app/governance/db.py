"""SQLite storage for Yant Guard governance data (Step 2: request log)."""
import logging
import os
import sqlite3
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from app.paths import REPO_ROOT, data_dir  # noqa: F401  (REPO_ROOT kept for older imports)

logger = logging.getLogger(__name__)


COST_QUANTUM = Decimal("0.000000000001")


def _stored_cost(value):
    if value is None:
        return None
    return format(Decimal(str(value)).quantize(COST_QUANTUM), "f")


class _CostSum:
    """SQLite SUM coerces decimal text to floats. Return exact text to SQLite instead."""

    def __init__(self):
        self.total = Decimal(0)

    def step(self, amount):
        if amount is not None:
            self.total += Decimal(amount)

    def finalize(self):
        return format(self.total, "f")


def _decimal_order(left, right):
    return int(Decimal(left).compare(Decimal(right)))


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
    conn.create_aggregate("cost_sum", 1, _CostSum)
    conn.create_collation("decimal_order", _decimal_order)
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
    department        TEXT,            -- snapshot at authentication time; NULL if no authenticated user
    provider          TEXT,
    model             TEXT,
    prompt_tokens     INTEGER,
    completion_tokens INTEGER,
    total_tokens      INTEGER,
    cost_usd          TEXT,            -- USD with 12 decimal places, NULL if unknown or Free tier
    status_code       INTEGER NOT NULL,
    success           INTEGER NOT NULL,
    latency_ms        INTEGER,
    error             TEXT,
    price_version_id  INTEGER          -- model_pricing_versions.id used for cost_usd; NULL if unknown or older row
);
CREATE INDEX IF NOT EXISTS idx_requests_created_at ON requests (created_at);

CREATE TABLE IF NOT EXISTS free_tier_models (
    name TEXT PRIMARY KEY,
    free_model TEXT NOT NULL
);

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
    monthly_limit_usd TEXT NOT NULL CHECK (CAST(monthly_limit_usd AS NUMERIC) > 0)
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
    price_in    TEXT,
    price_out   TEXT,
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

-- Reference prices waiting for an administrator's review (issue #18). Nothing in these two tables is a live price.
CREATE TABLE IF NOT EXISTS pricing_syncs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    source_url    TEXT NOT NULL,
    downloaded_at TEXT NOT NULL,
    created_by    TEXT NOT NULL
);

-- One row per model, because one price version holds both rates. A newer sync replaces rows nobody decided on.
CREATE TABLE IF NOT EXISTS pricing_sync_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sync_id      INTEGER NOT NULL REFERENCES pricing_syncs (id),
    provider_id  TEXT NOT NULL,
    model_name   TEXT NOT NULL,
    input_price  TEXT,
    output_price TEXT,
    skipped      TEXT,   -- why the file gave no usable price; NULL when it did
    long_prompt  INTEGER NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'replaced')),
    decided_by   TEXT,
    decided_at   TEXT,
    UNIQUE (sync_id, provider_id, model_name),
    CHECK ((input_price IS NULL) = (output_price IS NULL)),
    CHECK ((input_price IS NULL) = (skipped IS NOT NULL))
);

-- "Keep using" for a model the price file has no price for. The reminder comes back after a while.
CREATE TABLE IF NOT EXISTS pricing_kept (
    provider_id TEXT NOT NULL,
    model_name  TEXT NOT NULL,
    kept_by     TEXT NOT NULL,
    kept_at     TEXT NOT NULL,
    PRIMARY KEY (provider_id, model_name)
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


def _upgrade_money(conn):
    """Use the pricing upgrade transaction so failures roll back all conversions."""
    if conn.execute("SELECT 1 FROM governance_migrations WHERE name='decimal_usd'").fetchone():
        return
    conn.create_function("stored_cost", 1, _stored_cost)
    conn.create_function("decimal_text", 1, lambda n: None if n is None else str(n))
    for table, columns in (("requests", ("cost_usd",)), ("providers", ("price_in", "price_out")),
                           ("department_budgets", ("monthly_limit_usd",))):
        types = {row["name"]: row["type"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if all(types[key].upper() == "TEXT" for key in columns):
            continue
        # SQLite cannot change column affinity in place. Copy by name to retain
        # IDs and price links even when older upgrades added columns out of order.
        start = SCHEMA.index(f"CREATE TABLE IF NOT EXISTS {table} (")
        definition = SCHEMA[start:SCHEMA.index("\n);", start) + 2]
        conn.execute(definition.replace(f"IF NOT EXISTS {table}", f"{table}_decimal"))
        sequence = None
        if table == "requests":
            sequence = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='requests'").fetchone()
        conversion = "stored_cost" if table == "requests" else "decimal_text"
        quoted = {key: '"' + key.replace('"', '""') + '"' for key in types}
        names = ", ".join(quoted.values())
        values = ", ".join(f"{conversion}({name})" if key in columns else name
                           for key, name in quoted.items())
        conn.execute(f"INSERT INTO {table}_decimal ({names}) SELECT {values} FROM {table}")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {table}_decimal RENAME TO {table}")
        if table == "requests":
            conn.execute("CREATE INDEX idx_requests_created_at ON requests (created_at)")
            # The last logged IDs may already have been deleted by retention.
            if sequence is not None:
                conn.execute("UPDATE sqlite_sequence SET seq=? WHERE name='requests'", (sequence[0],))
    conn.execute("INSERT INTO governance_migrations(name) VALUES ('decimal_usd')")


def _upgrade_request_department(conn):
    """Use the pricing upgrade transaction so the column, backfill, and marker commit together."""
    if conn.execute("SELECT 1 FROM governance_migrations WHERE name='request_department'").fetchone():
        return
    if "department" not in {r["name"] for r in conn.execute("PRAGMA table_info(requests)")}:
        conn.execute("ALTER TABLE requests ADD COLUMN department TEXT")
    conn.execute(
        """UPDATE requests
           SET department = (
               SELECT d.name
               FROM users u
               JOIN departments d ON d.id = u.department_id
               WHERE u.name = requests.user_name
           )
           WHERE department IS NULL AND user_name IS NOT NULL"""
    )
    conn.execute("INSERT INTO governance_migrations(name) VALUES ('request_department')")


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
        _upgrade_money(conn)
        _upgrade_request_department(conn)
        # Existing accounts and historical requests default to metered.
        if "billing_mode" not in {r["name"] for r in conn.execute("PRAGMA table_info(requests)")}:
            conn.execute("ALTER TABLE requests ADD COLUMN billing_mode TEXT NOT NULL DEFAULT 'metered'")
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
    department=None,
    cost_usd=None,
    price_version_id=None,
    billing_mode="metered",
) -> None:
    """Insert one row of the request log. It never holds prompt text."""
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO requests
               (user_name, department, provider, model, prompt_tokens, completion_tokens,
                total_tokens, cost_usd, status_code, success, latency_ms, error, price_version_id, billing_mode)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_name, department, provider, model, prompt_tokens, completion_tokens,
             total_tokens, _stored_cost(cost_usd), status_code, int(success), latency_ms, error, price_version_id, billing_mode),
        )
