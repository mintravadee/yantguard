"""Exact provider/model prices in USD per million tokens.

Intervals are UTC and half-open [effective_from, effective_to). SQLite TEXT
preserves decimal digits. BEGIN IMMEDIATE serializes version allocation/writes.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from app.governance.db import get_conn, init_db
from app.governance.users import GovernanceError

# Prices that were there before versions existed start here (pricing_migration). They are not changes.
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
# Ending a price and starting the next one in the same save is one change, not "no price" in between.
SAME_CHANGE = timedelta(seconds=1)


class PriceNotFound(LookupError):
    """No version is effective for the requested provider, model and time."""


def timestamp(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise GovernanceError("Price dates must be timezone-aware datetimes.")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def now():
    return datetime.now(timezone.utc)


def amount(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise GovernanceError("Prices must be non-negative finite decimals.") from exc
    if not result.is_finite() or result < 0:
        raise GovernanceError("Prices must be non-negative finite decimals.")
    return result


def identity(provider_id, model_name):
    if not isinstance(provider_id, str) or not provider_id.strip():
        raise GovernanceError("A provider ID is required.")
    if not isinstance(model_name, str) or not model_name.strip():
        raise GovernanceError("A model name is required.")
    return provider_id.strip().lower(), model_name.strip().lower()


def decode(row):
    result = dict(row)
    for field in ("input_price", "output_price"):
        result[field] = Decimal(result[field])
    for field in ("effective_from", "effective_to", "created_at"):
        result[field] = datetime.fromisoformat(result[field]) if result[field] else None
    return result


def find_price(conn, provider_id, model_name, at):
    return conn.execute(
        """SELECT * FROM model_pricing_versions WHERE provider_id=? AND model_name=?
           AND effective_from<=? AND (effective_to IS NULL OR effective_to>?)""",
        (*identity(provider_id, model_name), at, at),
    ).fetchone()


def get_price(provider_id, model_name, at=None):
    instant = timestamp(now() if at is None else at)
    init_db()
    with get_conn() as conn:
        row = find_price(conn, provider_id, model_name, instant)
    if row is None:
        raise PriceNotFound(f"No price found for {provider_id}/{model_name} at {instant}")
    return decode(row)


def list_versions(provider_id, model_name):
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM model_pricing_versions WHERE provider_id=? AND model_name=?
               ORDER BY version DESC""", identity(provider_id, model_name),
        ).fetchall()
    return [decode(row) for row in rows]


def price_changes():
    """Every price change so far, newest first. Each has at, provider_id, model_name, old, new and by.

    old and new are price versions, or None for no price. by is None when nobody was recorded: for imported
    files, and when an administrator cleared a price without another one taking its place.
    """
    init_db()
    with get_conn() as conn:
        rows = [decode(row) for row in conn.execute(
            """SELECT * FROM model_pricing_versions WHERE effective_from<=?
               ORDER BY provider_id, model_name, effective_from""", (timestamp(now()),))]
        cancelled = {(row["provider_id"], row["model_name"], row["decided_at"]): row["decided_by"] for row in conn.execute(
            "SELECT * FROM pricing_sync_items WHERE status='rejected'")}
    changes, instant = [], now()

    def add(at, old, new, by):
        source = new or old
        changes.append({"at": at, "provider_id": source["provider_id"], "model_name": source["model_name"],
                        "old": old, "new": new, "by": by})

    for before, price in zip([None, *rows], rows, strict=False):
        if before and (before["provider_id"], before["model_name"]) != (price["provider_id"], price["model_name"]):
            before = None
        if before and price["effective_from"] - before["effective_to"] > SAME_CHANGE:
            before = None
        if price["effective_from"] > EPOCH:
            add(price["effective_from"], before, price, price["created_by"])
    for price, after in zip(rows, [*rows[1:], None], strict=True):
        ended = price["effective_to"]
        if ended is None or ended > instant:
            continue
        key = (price["provider_id"], price["model_name"])
        if after and (after["provider_id"], after["model_name"]) == key and after["effective_from"] - ended <= SAME_CHANGE:
            continue
        add(ended, price, None, cancelled.get((*key, timestamp(ended))))
    return sorted(changes, key=lambda change: change["at"], reverse=True)


def insert_version(conn, provider_id, model_name, input_price, output_price, *,
                   effective_from, effective_to=None, currency="USD", created_by=None,
                   change_reason=None, source="manual", replace_current=True):
    """Internal transactional writer. Caller owns a BEGIN IMMEDIATE transaction."""
    provider_id, model_name = identity(provider_id, model_name)
    start = timestamp(effective_from)
    end = timestamp(effective_to) if effective_to is not None else None
    if end is not None and end <= start:
        raise GovernanceError("effective_to must be later than effective_from.")
    price_in, price_out = amount(input_price), amount(output_price)
    if currency != "USD":
        raise GovernanceError("Only USD pricing is supported by the current cost callers.")
    if source not in {"manual", "prices_json", "migration", "fallback", "reference"}:
        raise GovernanceError("Unknown pricing source.")
    rows = conn.execute(
        "SELECT * FROM model_pricing_versions WHERE provider_id=? AND model_name=?",
        (provider_id, model_name),
    ).fetchall()
    overlaps = [row for row in rows if (end is None or row["effective_from"] < end)
                and (row["effective_to"] is None or row["effective_to"] > start)]
    # Only an open predecessor may be superseded. Explicit overlapping ranges
    # and insertion across an already scheduled version are rejected.
    predecessor = None
    if overlaps:
        if (replace_current and effective_to is None and len(overlaps) == 1
                and overlaps[0]["effective_from"] < start and overlaps[0]["effective_to"] is None):
            predecessor = overlaps[0]
        else:
            raise GovernanceError("Pricing effective dates overlap an existing version.")
    version = max((row["version"] for row in rows), default=0) + 1
    if predecessor is not None:
        conn.execute("UPDATE model_pricing_versions SET effective_to=? WHERE id=?", (start, predecessor["id"]))
    cursor = conn.execute(
        """INSERT INTO model_pricing_versions
           (provider_id, model_name, version, input_price, output_price, currency,
            effective_from, effective_to, created_at, created_by, change_reason, source)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (provider_id, model_name, version, str(price_in), str(price_out), currency,
         start, end, timestamp(now()), created_by, change_reason, source),
    )
    return decode(conn.execute("SELECT * FROM model_pricing_versions WHERE id=?", (cursor.lastrowid,)).fetchone())


def create_version(provider_id, model_name, input_price, output_price, *, effective_from, **metadata):
    init_db()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return insert_version(conn, provider_id, model_name, input_price, output_price,
                              effective_from=effective_from, **metadata)


def schedule_version(provider_id, model_name, input_price, output_price, *, effective_from, **metadata):
    if timestamp(effective_from) <= timestamp(now()):
        raise GovernanceError("A scheduled price must start in the future.")
    return create_version(provider_id, model_name, input_price, output_price,
                          effective_from=effective_from, **metadata)


def save_current(conn, provider_id, model_name, input_price, output_price, *, source="manual", created_by=None):
    instant = now()
    current = find_price(conn, provider_id, model_name, timestamp(instant))
    if current and (amount(input_price), amount(output_price)) == (
            amount(current["input_price"]), amount(current["output_price"])):
        return decode(current)
    return insert_version(conn, provider_id, model_name, input_price, output_price,
                          effective_from=instant, source=source, created_by=created_by)
