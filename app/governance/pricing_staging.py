"""Keep synced reference prices for an administrator's review (SPEC PR-06, issue #18).

run_sync saves what the file says and latest_review compares it with the live prices.
Only approve changes a live price, for one model at a time.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from app.governance import providers
from app.governance.db import get_conn, init_db
from app.governance.pricing_defaults import PRICES
from app.governance.pricing_litellm import fetch_reference_prices, sync_targets
from app.governance.pricing_sync import DEFAULT_THRESHOLD_PERCENT, TOKEN_TYPES, PriceComparison, compare_prices
from app.governance.pricing_versions import find_price, identity, insert_version, now, timestamp
from app.governance.users import GovernanceError

# Live prices an administrator entered, now or in an older version. A sync never replaces them by itself.
ADMIN_SOURCES = {"manual", "migration", "prices_json"}

# A sync this old, or a "Keep using" this old, needs another look.
REMIND_AFTER = timedelta(days=30)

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
    in_use: bool                  # the model this provider is set to, not only one that has a price
    kept: bool                    # an administrator chose "Keep using" within REMIND_AFTER
    before: dict | None           # the price that comes back when the synced price in use is cancelled


@dataclass(frozen=True)
class Review:
    sync_id: int
    source_url: str
    downloaded_at: datetime
    created_by: str
    stale: bool   # older than REMIND_AFTER
    items: tuple[ReviewItem, ...]


def _admin(name):
    if not isinstance(name, str) or not name.strip():
        raise GovernanceError("The name of the administrator is needed.")
    return name.strip()


def _metered_targets():
    targets = sync_targets()
    with get_conn() as conn:
        for row in conn.execute("SELECT name, free_model FROM free_tier_models"):
            name, model = identity(row["name"], row["free_model"])
            if name in targets:
                targets[name][1].discard(model)
    return targets


def run_sync(created_by, *, transport=None) -> int:
    """Download, check and save the prices of the models in use. Returns the sync ID.

    Everything is checked before anything is saved, so a failure leaves the last sync as it was.
    """
    created_by = _admin(created_by)
    targets = _metered_targets()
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
            (result.source_url, timestamp(result.downloaded_at), created_by)).lastrowid
        conn.executemany(
            """INSERT INTO pricing_sync_items
               (sync_id, provider_id, model_name, input_price, output_price, skipped, long_prompt)
               VALUES (?, ?, ?, ?, ?, ?, ?)""", [(sync_id, *row) for row in rows])
    return sync_id


def _rates(row):
    return {kind: Decimal(row[f"{kind}_price"]) for kind in TOKEN_TYPES}


def _compare(row, live, threshold_percent=DEFAULT_THRESHOLD_PERCENT):
    if row["skipped"] is not None:
        return ()
    key = (row["provider_id"], row["model_name"])
    return tuple(compare_prices({key: _rates(live)} if live else {}, {key: _rates(row)},
                                threshold_percent=threshold_percent))


def _in_use(row, targets):
    return row["model_name"] in targets.get(row["provider_id"], (None, ()))[1]


def _state(row, live, comparisons):
    """The live price decides first, so a decision can be changed until the next sync."""
    if live is not None and live["source"] in ADMIN_SOURCES:
        return ADMIN_PRICE
    if not comparisons:
        return NO_PRICE
    if all(c.status == "unchanged" for c in comparisons):
        return APPROVED if row["status"] == APPROVED else UNCHANGED
    return REJECTED if row["status"] == REJECTED else WAITING


def _built_in(provider_id, model_name):
    """The built-in price, with the same rule as clearing a price in providers.save_provider, or None."""
    pair = PRICES.get(model_name) if provider_id == ("gemini" if model_name.startswith("gemini-") else "groq") else None
    return {"input_price": str(pair[0]), "output_price": str(pair[1]), "source": "fallback"} if pair else None


def _before_synced(conn, live):
    """The price to go back to when the synced price in use is cancelled, or None.

    Older synced prices are skipped. A price an administrator removed does not come back: the built-in
    price is used, or no price. The times alone cannot show a removal, because a synced price that came
    back by itself can start at the moment the removed price ended. Only a chosen one has a decision.
    """
    if live is None or live["source"] != "reference":
        return None
    later = None
    for price in conn.execute(
            """SELECT v.*, EXISTS (SELECT 1 FROM pricing_sync_items i WHERE i.provider_id=v.provider_id
                      AND i.model_name=v.model_name AND i.decided_at=v.effective_from) AS chosen
               FROM model_pricing_versions v WHERE v.provider_id=? AND v.model_name=? AND v.version<=?
               ORDER BY v.version DESC""", (live["provider_id"], live["model_name"], live["version"])).fetchall():
        if later is not None and not (later["chosen"] and price["effective_to"] == later["effective_from"]):
            break
        if price["source"] != "reference":
            return price
        later = price
    return _built_in(live["provider_id"], live["model_name"])


def latest_review(*, threshold_percent=DEFAULT_THRESHOLD_PERCENT) -> Review | None:
    """Return the newest sync compared with the prices in use at this moment, or None before the first sync.

    Models that are no longer in use, or whose provider can no longer be synced, are left out.
    """
    init_db()
    targets = _metered_targets()
    chosen = {identity(p["name"], p["model"]) for p in providers.list_providers() if p["model"]}
    at = now()
    with get_conn() as conn:
        sync = conn.execute("SELECT * FROM pricing_syncs ORDER BY id DESC LIMIT 1").fetchone()
        if sync is None:
            return None
        rows = conn.execute("""SELECT * FROM pricing_sync_items WHERE sync_id=?
                               ORDER BY provider_id, model_name""", (sync["id"],)).fetchall()
        rows = [row for row in rows if _in_use(row, targets)]
        live = {row["id"]: find_price(conn, row["provider_id"], row["model_name"], timestamp(at)) for row in rows}
        before = {key: _before_synced(conn, price) for key, price in live.items()}
        kept = {(row["provider_id"], row["model_name"]) for row in conn.execute(
            "SELECT * FROM pricing_kept WHERE kept_at>?", (timestamp(at - REMIND_AFTER),))}
    items = []
    for row in rows:
        key, current = (row["provider_id"], row["model_name"]), live[row["id"]]
        comparisons = _compare(row, current, threshold_percent)
        items.append(ReviewItem(row["id"], *key, _state(row, current, comparisons),
                                row["skipped"], bool(row["long_prompt"]), dict(current) if current else None,
                                comparisons, key in chosen, key in kept,
                                dict(before[row["id"]]) if before[row["id"]] else None))
    downloaded_at = datetime.fromisoformat(sync["downloaded_at"])
    return Review(sync["id"], sync["source_url"], downloaded_at, sync["created_by"],
                  at - downloaded_at > REMIND_AFTER, tuple(items))


def _open_item(conn, item_id, targets, at):
    """Return (row, live price, state) of an item of the newest sync. Runs inside the caller's write transaction."""
    row = conn.execute("""SELECT i.*, s.source_url, s.downloaded_at FROM pricing_sync_items i
                          JOIN pricing_syncs s ON s.id = i.sync_id WHERE i.id=?""", (item_id,)).fetchone()
    if row is None or row["status"] == "replaced" or not _in_use(row, targets):
        raise GovernanceError("This price is no longer waiting for a decision. Open the list again.")
    # Recheck under the write lock, even for a decision from an old dashboard tab.
    provider = conn.execute("SELECT free_model FROM free_tier_models WHERE name=?", (row["provider_id"],)).fetchone()
    if provider and provider["free_model"] and provider["free_model"].lower() == row["model_name"]:
        raise GovernanceError("Switch to Metered before changing this price.")
    live = find_price(conn, row["provider_id"], row["model_name"], timestamp(at))
    return row, live, _state(row, live, _compare(row, live))


def _same_as_shown(live, live_version_id):
    if (live["id"] if live else None) != live_version_id:
        raise GovernanceError("The price in use has changed since you opened the list. Check the list again.")


def _price_text(price):
    return f"{price['input_price']}/{price['output_price']} ({price['source']})" if price else "no price"


def _log(conn, admin_name, action, detail):
    conn.execute("INSERT INTO admin_log (admin_name, action, detail) VALUES (?, ?, ?)", (admin_name, action, detail[:200]))


def _close_item(conn, row, live, status, admin_name, at):
    """Save the decision and its single log entry."""
    conn.execute("UPDATE pricing_sync_items SET status=?, decided_by=?, decided_at=? WHERE id=?",
                 (status, admin_name, timestamp(at), row["id"]))
    detail = f"{row['provider_id']}/{row['model_name']}: {_price_text(live)} -> {row['input_price']}/{row['output_price']} (reference)"
    _log(conn, admin_name, f"{status} synced price", detail)


def approve(item_id, admin_name, *, live_version_id, replace_admin_price=False) -> dict:
    """Make one synced price live now and return its new price version.

    live_version_id is the version shown to the administrator, or None when the model had no price.
    An administrator's own price is replaced only with replace_admin_price=True. The new version,
    the decision and the log entry are saved together or not at all.
    """
    admin_name, targets = _admin(admin_name), sync_targets()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        at = now()
        row, live, state = _open_item(conn, item_id, targets, at)
        if row["skipped"] is not None:
            raise GovernanceError("The price file has no usable price for this model. Enter the price by hand.")
        _same_as_shown(live, live_version_id)
        if state == ADMIN_PRICE and replace_admin_price is not True:
            raise GovernanceError("This model uses a price entered by an administrator. Confirm that it should be replaced.")
        if live is not None and live["source"] == "reference" and state in (UNCHANGED, APPROVED):
            raise GovernanceError("This price is already in use.")
        version = insert_version(
            conn, row["provider_id"], row["model_name"], row["input_price"], row["output_price"],
            effective_from=at, created_by=admin_name, source="reference",
            change_reason=f"LiteLLM price file {row['source_url']} downloaded {row['downloaded_at']}")
        _close_item(conn, row, live, APPROVED, admin_name, at)
    return version


def reject(item_id, admin_name) -> None:
    """Keep the price in use. The model comes back in the next sync if the prices still differ."""
    admin_name, targets = _admin(admin_name), sync_targets()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        at = now()
        row, live, state = _open_item(conn, item_id, targets, at)
        if state != WAITING:
            raise GovernanceError("There is no new price to reject for this model.")
        _close_item(conn, row, live, REJECTED, admin_name, at)


def cancel(item_id, admin_name, *, live_version_id) -> dict | None:
    """Stop using the synced price and go back to the price before it. Returns that price, or None.

    A price that was removed does not come back. Without an earlier or built-in price the model has no
    price, so its requests are blocked. The synced price can be chosen again without a new sync.
    """
    admin_name, targets = _admin(admin_name), sync_targets()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        at = now()
        row, live, _ = _open_item(conn, item_id, targets, at)
        _same_as_shown(live, live_version_id)
        if live is None or live["source"] != "reference":
            raise GovernanceError("This model does not use a synced price.")
        before = _before_synced(conn, live)
        version = None
        if before is None:
            conn.execute("UPDATE model_pricing_versions SET effective_to=? WHERE id=?", (timestamp(at), live["id"]))
        else:
            version = insert_version(
                conn, row["provider_id"], row["model_name"], before["input_price"], before["output_price"],
                effective_from=at, created_by=admin_name, source=before["source"],
                change_reason="Synced price cancelled")
        conn.execute("UPDATE pricing_sync_items SET status=?, decided_by=?, decided_at=? WHERE id=?",
                     (REJECTED, admin_name, timestamp(at), row["id"]))
        _log(conn, admin_name, "cancelled synced price",
             f"{row['provider_id']}/{row['model_name']}: {_price_text(live)} -> {_price_text(before)}")
    return version


def keep_using(item_id, admin_name) -> None:
    """Keep the price of a model the file has no usable price for, and hide the warning for REMIND_AFTER."""
    admin_name, targets = _admin(admin_name), sync_targets()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        at = now()
        row, live, state = _open_item(conn, item_id, targets, at)
        if state != NO_PRICE or live is None:
            raise GovernanceError("There is no older price to keep for this model.")
        conn.execute("""INSERT INTO pricing_kept (provider_id, model_name, kept_by, kept_at) VALUES (?, ?, ?, ?)
                        ON CONFLICT(provider_id, model_name) DO UPDATE SET
                          kept_by=excluded.kept_by, kept_at=excluded.kept_at""",
                     (row["provider_id"], row["model_name"], admin_name, timestamp(at)))
        _log(conn, admin_name, "kept the price of a model", f"{row['provider_id']}/{row['model_name']}: "
             f"{live['input_price']}/{live['output_price']} ({live['source']}), {row['skipped']} in the price file")
