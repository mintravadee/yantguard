"""Reversible SQLite pricing migration, invoked by init_db.

Legacy rows lack a creation timestamp, so version 1 starts at the UTC epoch.
Rollback archives the version table and import receipts, retaining new history.
Reapplying restores the archives. Existing provider columns are never removed.
"""
import os
from datetime import datetime, timezone

from app.governance.pricing_defaults import PRICES

TABLE = """CREATE TABLE IF NOT EXISTS model_pricing_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    model_name TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    input_price TEXT NOT NULL,
    output_price TEXT NOT NULL,
    currency TEXT NOT NULL CHECK (currency = 'USD'),
    effective_from TEXT NOT NULL,
    effective_to TEXT,
    created_at TEXT NOT NULL,
    created_by TEXT,
    change_reason TEXT,
    source TEXT NOT NULL,
    UNIQUE (provider_id, model_name, version),
    CHECK (effective_to IS NULL OR effective_to > effective_from)
)"""


def upgrade(conn):
    # The transaction also covers legacy conversion and the migration marker.
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("CREATE TABLE IF NOT EXISTS governance_migrations (name TEXT PRIMARY KEY)")
    if conn.execute("SELECT 1 FROM governance_migrations WHERE name='pricing_versions'").fetchone():
        return
    archived = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_pricing_versions_archive'"
    ).fetchone()
    if archived:
        conn.execute("ALTER TABLE model_pricing_versions_archive RENAME TO model_pricing_versions")
        conn.execute("ALTER TABLE pricing_imports_archive RENAME TO pricing_imports")
    else:
        conn.execute(TABLE)
        conn.execute("""CREATE TABLE pricing_imports (
            provider_id TEXT NOT NULL, model_name TEXT NOT NULL, fingerprint TEXT NOT NULL,
            PRIMARY KEY (provider_id, model_name))""")
        seed(conn)
    for action in ("INSERT", "UPDATE"):
        conn.execute(f"""CREATE TRIGGER IF NOT EXISTS pricing_overlap_{action.lower()}
            BEFORE {action} ON model_pricing_versions
            WHEN EXISTS (SELECT 1 FROM model_pricing_versions p
              WHERE p.provider_id=NEW.provider_id AND p.model_name=NEW.model_name
                AND p.id != NEW.id
                AND (NEW.effective_to IS NULL OR p.effective_from < NEW.effective_to)
                AND (p.effective_to IS NULL OR p.effective_to > NEW.effective_from))
            BEGIN SELECT RAISE(ABORT, 'Pricing effective dates overlap'); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS pricing_immutable
        BEFORE UPDATE ON model_pricing_versions
        WHEN NEW.id IS NOT OLD.id OR NEW.provider_id IS NOT OLD.provider_id
          OR NEW.model_name IS NOT OLD.model_name OR NEW.version IS NOT OLD.version
          OR NEW.input_price IS NOT OLD.input_price OR NEW.output_price IS NOT OLD.output_price
          OR NEW.currency IS NOT OLD.currency OR NEW.effective_from IS NOT OLD.effective_from
          OR NEW.created_at IS NOT OLD.created_at OR NEW.created_by IS NOT OLD.created_by
          OR NEW.change_reason IS NOT OLD.change_reason OR NEW.source IS NOT OLD.source
          OR OLD.effective_to IS NOT NULL OR NEW.effective_to IS NULL
        BEGIN SELECT RAISE(ABORT, 'Pricing history is immutable'); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS pricing_no_delete
        BEFORE DELETE ON model_pricing_versions
        BEGIN SELECT RAISE(ABORT, 'Pricing history cannot be deleted'); END""")
    conn.execute("INSERT INTO governance_migrations VALUES ('pricing_versions')")


def seed(conn):
    from app.governance.pricing_versions import insert_version
    from app.governance.providers import BUILTIN

    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    for row in conn.execute("SELECT * FROM providers").fetchall():
        spec = BUILTIN.get(row["name"], {})
        model = row["model"] or os.getenv(spec.get("model_env", "")) or spec.get("default_model")
        if model and row["price_in"] is not None and row["price_out"] is not None:
            insert_version(conn, row["name"], model, row["price_in"], row["price_out"],
                           effective_from=epoch, source="migration")
    for model, pair in PRICES.items():
        provider = "gemini" if model.startswith("gemini-") else "groq"
        if not conn.execute("SELECT 1 FROM model_pricing_versions WHERE provider_id=? AND model_name=?",
                            (provider, model)).fetchone():
            insert_version(conn, provider, model, *pair, effective_from=epoch, source="fallback")


def downgrade(conn):
    """Run with the application stopped, using get_conn(); do not call init_db."""
    conn.execute("BEGIN IMMEDIATE")
    if not conn.execute("SELECT 1 FROM governance_migrations WHERE name='pricing_versions'").fetchone():
        return
    for name in ("pricing_overlap_insert", "pricing_overlap_update", "pricing_immutable", "pricing_no_delete"):
        conn.execute(f"DROP TRIGGER IF EXISTS {name}")
    conn.execute("ALTER TABLE model_pricing_versions RENAME TO model_pricing_versions_archive")
    conn.execute("ALTER TABLE pricing_imports RENAME TO pricing_imports_archive")
    conn.execute("DELETE FROM governance_migrations WHERE name='pricing_versions'")
