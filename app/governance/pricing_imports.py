"""Atomic, idempotent imports of scoped or legacy prices.json files."""
import json
import logging
from decimal import Decimal

from app.governance.db import get_conn, init_db
from app.governance.pricing_versions import amount, identity, save_current
from app.governance.users import GovernanceError

logger = logging.getLogger(__name__)


def import_prices(path):
    """Scoped shape: {provider_id: {model_name: [input_per_1M, output_per_1M]}}.

    Legacy model-to-pair entries map to both native providers and every configured
    provider. Each mapping becomes its own stored version. This preserves old
    global-file behavior without using a global rate during price lookup.
    """
    payload = json.loads(path.read_text("utf-8"), parse_float=Decimal)
    if not isinstance(payload, dict):
        raise GovernanceError("prices.json must contain an object.")
    init_db()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        entries = {}
        legacy = False
        names = {"gemini", "groq"} | {row[0] for row in conn.execute("SELECT name FROM providers")}
        for name, value in payload.items():
            if isinstance(value, dict):
                for model, pair in value.items():
                    entries[identity(name, model)] = pair
            else:
                legacy = True
                for provider in names:
                    entries.setdefault(identity(provider, name), value)
        # Validate every entry before inserting anything. Transaction rollback also
        # covers failures after some entries have been inserted.
        inserted = []
        for (provider, model), pair in entries.items():
            if not isinstance(pair, list) or len(pair) != 2:
                raise GovernanceError("Each price must contain input and output rates.")
            rates = [amount(value) for value in pair]
            fingerprint = json.dumps([str(value) for value in rates])
            receipt = conn.execute(
                "SELECT fingerprint FROM pricing_imports WHERE provider_id=? AND model_name=?", (provider, model)
            ).fetchone()
            if receipt and [Decimal(value) for value in json.loads(receipt[0])] == rates:
                continue
            inserted.append(save_current(conn, provider, model, *rates, source="prices_json"))
            conn.execute("""INSERT INTO pricing_imports VALUES (?, ?, ?)
                ON CONFLICT(provider_id, model_name) DO UPDATE SET fingerprint=excluded.fingerprint""",
                         (provider, model, fingerprint))
    if legacy:
        logger.warning("Legacy global prices.json entries mapped to native and configured provider IDs; use scoped entries.")
    return inserted
