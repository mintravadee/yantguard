"""Keep synced reference prices for an administrator's review (SPEC PR-06, issue #18).

run_sync saves what the file says and latest_review compares it with the live prices.
Neither one changes a live price: that happens only when an administrator approves.
"""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.governance.db import get_conn, init_db
from app.governance.pricing_litellm import fetch_reference_prices, sync_targets
from app.governance.pricing_sync import DEFAULT_THRESHOLD_PERCENT, TOKEN_TYPES, PriceComparison, compare_prices
from app.governance.pricing_versions import find_price, now, timestamp
from app.governance.users import GovernanceError

# Live prices an administrator entered, now or in an older version. A sync never replaces them by itself.
ADMIN_SOURCES = {"manual", "migration", "prices_json"}

WAITING = "waiting"          # differs from the live price, or there is no live price yet
UNCHANGED = "unchanged"
ADMIN_PRICE = "admin_price"  # the administrator's own price stays in use
NO_PRICE = "no_price"        # the file has no usable price; `skipped` says why
APPROVED = "approved"
REJECTED = "rejected"


@dataclass(frozen=True)
class ReviewItem:
    id: int
    provider_id: str
    model_name: str
    state: str
    skipped: str | None
    long_prompt: bool             # long prompts cost more than the price shown
    live: dict | None             # the price version in use now, or None
    comparisons: tuple[PriceComparison, ...]   # input, then output; empty when the file has no usable price


@dataclass(frozen=True)
class Review:
    sync_id: int
    source_url: str
    downloaded_at: datetime
    created_by: str
    items: tuple[ReviewItem, ...]


def run_sync(created_by, *, transport=None) -> int:
    """Download, check and save the prices of the models in use. Returns the sync ID.

    Everything is checked before anything is saved, so a failure leaves the last sync as it was.
    """
    if not isinstance(created_by, str) or not created_by.strip():
        raise GovernanceError("A sync needs the name of the administrator who started it.")
    targets = sync_targets()
    if not any(models for _, models in targets.values()):
        raise GovernanceError("There is no model to sync. Add a known provider, or enter prices by hand.")
    result = fetch_reference_prices(targets, transport=transport)
    rows = [(*key, str(price["input"]), str(price["output"]), None, int(key in result.long_prompt_models))
            for key, price in result.prices.items()]
    rows += [(*key, None, None, reason, 0) for key, reason in result.skipped.items()]
    rows.sort(key=lambda row: row[:2])
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE pricing_sync_items SET status='replaced' WHERE status='pending'")
        sync_id = conn.execute(
            "INSERT INTO pricing_syncs (source_url, downloaded_at, created_by) VALUES (?, ?, ?)",
            (result.source_url, timestamp(result.downloaded_at), created_by.strip())).lastrowid
        conn.executemany(
            """INSERT INTO pricing_sync_items
               (sync_id, provider_id, model_name, input_price, output_price, skipped, long_prompt)
               VALUES (?, ?, ?, ?, ?, ?, ?)""", [(sync_id, *row) for row in rows])
    return sync_id


def _rates(row):
    return {kind: Decimal(row[f"{kind}_price"]) for kind in TOKEN_TYPES}


def _state(row, live, comparisons):
    if row["status"] in (APPROVED, REJECTED):
        return row["status"]
    if live is not None and live["source"] in ADMIN_SOURCES:
        return ADMIN_PRICE
    if not comparisons:
        return NO_PRICE
    return UNCHANGED if all(c.status == "unchanged" for c in comparisons) else WAITING


def latest_review(*, threshold_percent=DEFAULT_THRESHOLD_PERCENT) -> Review | None:
    """Return the newest sync compared with the prices in use at this moment, or None before the first sync.

    Models that are no longer in use, or whose provider can no longer be synced, are left out.
    """
    init_db()
    targets = sync_targets()
    instant = timestamp(now())
    with get_conn() as conn:
        sync = conn.execute("SELECT * FROM pricing_syncs ORDER BY id DESC LIMIT 1").fetchone()
        if sync is None:
            return None
        rows = conn.execute("""SELECT * FROM pricing_sync_items WHERE sync_id=?
                               ORDER BY provider_id, model_name""", (sync["id"],)).fetchall()
        rows = [row for row in rows if row["model_name"] in targets.get(row["provider_id"], (None, ()))[1]]
        live = {row["id"]: find_price(conn, row["provider_id"], row["model_name"], instant) for row in rows}
    items = []
    for row in rows:
        key, current, comparisons = (row["provider_id"], row["model_name"]), live[row["id"]], ()
        if row["skipped"] is None:
            comparisons = tuple(compare_prices({key: _rates(current)} if current else {}, {key: _rates(row)},
                                               threshold_percent=threshold_percent))
        items.append(ReviewItem(row["id"], *key, _state(row, current, comparisons), row["skipped"],
                                bool(row["long_prompt"]), dict(current) if current else None, comparisons))
    return Review(sync["id"], sync["source_url"], datetime.fromisoformat(sync["downloaded_at"]),
                  sync["created_by"], tuple(items))
