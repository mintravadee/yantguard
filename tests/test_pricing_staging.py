"""Synced prices wait for review and never change a live price. Fake models, no network (SPEC 3.7)."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from app.governance import pricing, providers
from app.governance import pricing_litellm as litellm
from app.governance import pricing_staging as staging
from app.governance import pricing_versions as versions
from app.governance.db import get_conn, init_db, log_request
from app.governance.pricing_sync import InvalidPriceData
from app.governance.users import GovernanceError


def serve(body, status=200):
    body = body if isinstance(body, bytes) else json.dumps(body).encode()
    return httpx.MockTransport(lambda request: httpx.Response(status, content=body))


def price_file(**models):
    """test_model=(3, 4) means $3 in and $4 out per 1M tokens for gemini/test-model."""
    return {f"gemini/{name.replace('_', '-')}": {
        "litellm_provider": "gemini", "input_cost_per_token": None if pair is None else pair[0] / 1_000_000,
        "output_cost_per_token": None if pair is None else pair[1] / 1_000_000} for name, pair in models.items()}


def live_price(model, price_in="1", price_out="2", source="fallback"):
    return versions.create_version("gemini", model, price_in, price_out, effective_from=versions.now(), source=source)


def all_versions():
    init_db()
    with get_conn() as conn:
        return [tuple(row) for row in conn.execute("SELECT * FROM model_pricing_versions ORDER BY id")]


def statuses():
    with get_conn() as conn:
        return [(row["sync_id"], row["status"]) for row in conn.execute("SELECT * FROM pricing_sync_items ORDER BY id")]


def review(**options):
    return {item.model_name: item for item in staging.latest_review(**options).items if item.model_name.startswith("test")}


@pytest.fixture(autouse=True)
def provider(clean):
    providers.add_provider("gemini", model="test-model", api_key="fake-key-1")


def test_a_sync_is_saved_for_review_and_live_prices_stay():
    live_price("test-model")
    before = all_versions()
    sync_id = staging.run_sync(" boss ", transport=serve(price_file(test_model=(3, 2))))
    result = staging.latest_review()
    assert (result.sync_id, result.created_by, result.source_url) == (sync_id, "boss", litellm.SOURCE_URL)
    assert result.downloaded_at.tzinfo is not None and result.downloaded_at.utcoffset() == timezone.utc.utcoffset(None)
    item = review()["test-model"]
    assert item.state == staging.WAITING and item.live["input_price"] == "1"
    assert [(c.token_type, c.current, c.retrieved, c.exceeds_threshold) for c in item.comparisons] == [
        ("input", 1, 3, True), ("output", 2, 2, False)]
    assert all_versions() == before


def test_there_is_no_review_before_the_first_sync():
    assert staging.latest_review() is None


def test_each_model_gets_its_state():
    for model in ("test-same", "test-changed", "test-gone", "test-zero"):
        live_price(model)
    staging.run_sync("boss", transport=serve(price_file(
        test_model=(5, 6), test_same=(1, 2), test_changed=(1, 3), test_zero=(0, 0))))
    items = review()
    assert {name: (item.state, item.skipped) for name, item in items.items()} == {
        "test-model": (staging.WAITING, None),            # new: no live price yet
        "test-same": (staging.UNCHANGED, None),
        "test-changed": (staging.WAITING, None),
        "test-gone": (staging.NO_PRICE, litellm.NOT_FOUND),
        "test-zero": (staging.NO_PRICE, litellm.ZERO),
    }
    assert items["test-model"].live is None and items["test-model"].comparisons[0].status == "new"
    assert items["test-gone"].live["input_price"] == "1" and items["test-gone"].comparisons == ()


@pytest.mark.parametrize("source", ["manual", "migration", "prices_json"])
def test_a_price_entered_by_an_administrator_never_waits_for_approval(source):
    live_price("test-model", source=source)
    staging.run_sync("boss", transport=serve(price_file(test_model=(9, 9))))
    item = review()["test-model"]
    assert item.state == staging.ADMIN_PRICE
    assert item.comparisons[0].retrieved == 9   # still shown, so the administrator can choose to switch


def test_the_review_uses_the_live_price_of_this_moment():
    live_price("test-model")
    staging.run_sync("boss", transport=serve(price_file(test_model=(3, 4))))
    assert review()["test-model"].state == staging.WAITING
    live_price("test-model", "3", "4")
    assert review()["test-model"].state == staging.UNCHANGED


def test_the_threshold_only_changes_the_flag():
    live_price("test-model", "10", "10")
    staging.run_sync("boss", transport=serve(price_file(test_model=(12, 10))))
    assert [review(threshold_percent=percent)["test-model"].comparisons[0].exceeds_threshold for percent in (50, 10)] == [
        False, True]


def test_models_and_providers_no_longer_in_use_are_left_out():
    staging.run_sync("boss", transport=serve(price_file(test_model=(3, 4))))
    providers.save_provider("gemini", model="test-other")
    assert "test-model" not in review()


def test_long_prompt_prices_are_marked():
    body = price_file(test_model=(3, 4))
    body["gemini/test-model"]["input_cost_per_token_above_200k_tokens"] = 0.00001
    staging.run_sync("boss", transport=serve(body))
    assert review()["test-model"].long_prompt is True


def test_a_new_sync_replaces_only_undecided_rows():
    live_price("test-decided")
    first = staging.run_sync("boss", transport=serve(price_file(test_model=(3, 4), test_decided=(5, 6))))
    with get_conn() as conn:
        conn.execute("UPDATE pricing_sync_items SET status='rejected' WHERE model_name='test-decided'")
    assert review()["test-decided"].state == staging.REJECTED
    second = staging.run_sync("boss", transport=serve(price_file(test_model=(7, 8), test_decided=(5, 6))))
    found = statuses()
    assert found.count((first, "rejected")) == 1 and (first, "pending") not in found
    assert {status for sync_id, status in found if sync_id == second} == {"pending"}
    assert review()["test-model"].comparisons[0].retrieved == 7


@pytest.mark.parametrize("transport, error", [
    (serve(b"", status=500), litellm.PriceDownloadError),
    (serve(b"<html>"), InvalidPriceData),
    (serve(price_file(test_model=(-1, 2))), InvalidPriceData),
])
def test_a_failed_sync_keeps_the_last_one(transport, error):
    staging.run_sync("boss", transport=serve(price_file(test_model=(3, 4))))
    before = (staging.latest_review(), statuses(), all_versions())
    with pytest.raises(error):
        staging.run_sync("boss", transport=transport)
    assert (staging.latest_review(), statuses(), all_versions()) == before


def test_an_error_while_saving_rolls_everything_back(monkeypatch):
    staging.run_sync("boss", transport=serve(price_file(test_model=(3, 4))))
    before = (staging.latest_review(), statuses())
    key = ("gemini", "test-model")
    broken = litellm.ReferencePrices({key: {"input": 1, "output": 2}}, {key: litellm.ZERO}, set(),
                                     litellm.SOURCE_URL, versions.now())   # the same model twice breaks the insert
    monkeypatch.setattr(staging, "fetch_reference_prices", lambda targets, transport: broken)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        staging.run_sync("boss")
    assert (staging.latest_review(), statuses()) == before


def test_two_syncs_at_once_do_not_mix():
    def sync(number):
        return number, staging.run_sync(f"boss-{number}", transport=serve(price_file(test_model=(number, number))))

    with ThreadPoolExecutor(4) as pool:
        by_sync = {sync_id: number for number, sync_id in pool.map(sync, range(1, 5))}
    assert len(by_sync) == 4
    result = staging.latest_review()
    assert result.sync_id == max(by_sync) and result.created_by == f"boss-{by_sync[result.sync_id]}"
    assert review()["test-model"].comparisons[0].retrieved == by_sync[result.sync_id]
    assert {sync_id for sync_id, status in statuses() if status == "pending"} == {result.sync_id}


@pytest.mark.parametrize("name", ["", "  ", None])
def test_a_sync_needs_a_name(name):
    with pytest.raises(GovernanceError, match="name of the administrator"):
        staging.run_sync(name, transport=serve({}))


def test_nothing_is_downloaded_when_no_provider_can_be_synced():
    providers.delete_provider("gemini")
    providers.add_provider("gateway", base_url="https://gateway.example.com/v1", model="test-model", api_key="fake-key-2")

    def fail(request):
        raise AssertionError("no download expected")

    with pytest.raises(GovernanceError, match="no model to sync"):
        staging.run_sync("boss", transport=httpx.MockTransport(fail))


def test_an_older_database_gets_the_tables_and_keeps_its_data():
    live_price("test-model")
    log_request(provider="gemini", model="test-model", status_code=200, success=True, cost_usd="0.5")
    with get_conn() as conn:
        conn.execute("DROP TABLE pricing_sync_items")
        conn.execute("DROP TABLE pricing_syncs")
        before = [[tuple(row) for row in conn.execute(f"SELECT * FROM {table}")]
                  for table in ("requests", "providers", "model_pricing_versions")]
    init_db()
    with get_conn() as conn:
        after = [[tuple(row) for row in conn.execute(f"SELECT * FROM {table}")]
                 for table in ("requests", "providers", "model_pricing_versions")]
    assert after == before and all(before)
    staging.run_sync("boss", transport=serve(price_file(test_model=(3, 4))))
    assert review()["test-model"].state == staging.WAITING


# ---------------------------------------------------------------- approve and reject
def waiting(price_in=3, price_out=4):
    """Sync one new price for test-model and return its review item."""
    staging.run_sync("boss", transport=serve(price_file(test_model=(price_in, price_out))))
    return review()["test-model"]


def actions():
    with get_conn() as conn:
        return [tuple(row) for row in conn.execute("SELECT admin_name, action, detail FROM admin_log ORDER BY id")]


def everything():
    """Every row a decision could change."""
    return all_versions(), statuses(), actions()


def test_an_approved_price_is_used_from_now_on_and_old_costs_stay():
    old = live_price("test-model")
    before = pricing.quote_cost("test-model", 1_000_000, 2_000_000, provider="gemini")
    log_request(provider="gemini", model="test-model", status_code=200, success=True, cost_usd=before[0],
                price_version_id=before[1])
    item = waiting()
    new = staging.approve(item.id, " boss ", live_version_id=old["id"])
    assert pricing.quote_cost("test-model", 1_000_000, 2_000_000, provider="gemini") == (11, new["id"])   # 3 + 2 x 4
    assert (new["source"], new["created_by"], new["version"]) == ("reference", "boss", 2)
    assert litellm.SOURCE_URL in new["change_reason"] and "downloaded 20" in new["change_reason"]
    first, second = reversed(versions.list_versions("gemini", "test-model"))
    assert first["effective_to"] == second["effective_from"] and first["input_price"] == 1   # no gap, no rewrite
    with get_conn() as conn:
        logged = conn.execute("SELECT cost_usd, price_version_id FROM requests").fetchone()
        decided = conn.execute("SELECT status, decided_by, decided_at FROM pricing_sync_items WHERE id=?",
                               (item.id,)).fetchone()
    assert (float(logged["cost_usd"]), logged["price_version_id"]) == (5, old["id"])
    assert tuple(decided)[:2] == ("approved", "boss") and decided["decided_at"]
    assert actions() == [("boss", "approved synced price", "gemini/test-model: 1/2 (fallback) -> 3/4 (reference)")]
    assert review()["test-model"].state == staging.APPROVED


def test_a_model_without_a_price_can_be_used_after_approval():
    item = waiting()
    assert not pricing.has_price("gemini", "test-model")
    staging.approve(item.id, "boss", live_version_id=None)
    assert pricing.has_price("gemini", "test-model")
    assert actions()[0][2].startswith("gemini/test-model: no price -> 3/4")


def test_only_the_chosen_model_changes():
    live_price("test-model")
    live_price("test-other")
    staging.run_sync("boss", transport=serve(price_file(test_model=(3, 4), test_other=(5, 6))))
    item = review()["test-model"]
    staging.approve(item.id, "boss", live_version_id=item.live["id"])
    assert versions.get_price("gemini", "test-other")["input_price"] == 1
    assert review()["test-other"].state == staging.WAITING


def test_a_rejected_price_changes_nothing_and_comes_back_with_the_next_sync():
    live_price("test-model")
    before = all_versions()
    staging.reject(waiting().id, "boss")
    assert all_versions() == before and review()["test-model"].state == staging.REJECTED
    assert actions() == [("boss", "rejected synced price", "gemini/test-model: 1/2 (fallback) -> 3/4 (reference)")]
    assert waiting().state == staging.WAITING


@pytest.mark.parametrize("source", ["manual", "migration", "prices_json"])
def test_an_administrators_own_price_needs_its_own_confirmation(source):
    own = live_price("test-model", source=source)
    item = waiting()
    before = everything()
    for confirmation in ({}, {"replace_admin_price": False}, {"replace_admin_price": "yes"}):
        with pytest.raises(GovernanceError, match="entered by an administrator"):
            staging.approve(item.id, "boss", live_version_id=own["id"], **confirmation)
    with pytest.raises(GovernanceError, match="no new price to reject"):
        staging.reject(item.id, "boss")
    assert everything() == before
    assert staging.approve(item.id, "boss", live_version_id=own["id"], replace_admin_price=True)["source"] == "reference"


def test_switching_to_the_synced_price_works_even_when_the_rates_are_equal():
    own = live_price("test-model", "3", "4", source="manual")
    staging.approve(waiting().id, "boss", live_version_id=own["id"], replace_admin_price=True)
    assert versions.get_price("gemini", "test-model")["source"] == "reference"
    assert waiting(5, 6).state == staging.WAITING   # later syncs are offered again


def test_the_administrator_can_switch_back_to_their_own_price():
    staging.approve(waiting().id, "boss", live_version_id=None)
    providers.save_provider("gemini", model="test-model")   # saving without typing a price keeps the synced one
    assert versions.get_price("gemini", "test-model")["source"] == "reference"
    providers.save_provider("gemini", model="test-model", price_in="8", price_out="9", created_by="boss")
    assert versions.get_price("gemini", "test-model")["source"] == "manual"
    assert waiting(5, 6).state == staging.ADMIN_PRICE


def test_a_price_that_changed_after_the_list_was_opened_is_not_approved():
    old = live_price("test-model")
    item = waiting()
    live_price("test-model", "2", "2")
    before = everything()
    for seen in (old["id"], None):
        with pytest.raises(GovernanceError, match="changed since you opened"):
            staging.approve(item.id, "boss", live_version_id=seen)
    assert everything() == before


def test_replaced_and_unknown_items_cannot_be_decided():
    replaced, item = waiting(), waiting()
    staging.approve(item.id, "boss", live_version_id=None)
    live = versions.get_price("gemini", "test-model")["id"]
    before = everything()
    for item_id in (replaced.id, 9999, None):
        for decide in (staging.approve, staging.cancel):
            with pytest.raises(GovernanceError, match="no longer waiting"):
                decide(item_id, "boss", live_version_id=live)
        with pytest.raises(GovernanceError, match="no longer waiting"):
            staging.reject(item_id, "boss")
    with pytest.raises(GovernanceError, match="already in use"):
        staging.approve(item.id, "boss", live_version_id=live)
    with pytest.raises(GovernanceError, match="no new price to reject"):
        staging.reject(item.id, "boss")
    assert everything() == before


def test_a_rejected_price_can_still_be_used_without_another_sync():
    old = live_price("test-model")
    item = waiting()
    staging.reject(item.id, "boss")
    with pytest.raises(GovernanceError, match="no new price to reject"):
        staging.reject(item.id, "boss")
    assert staging.approve(item.id, "boss", live_version_id=old["id"])["input_price"] == 3
    assert review()["test-model"].state == staging.APPROVED


def test_a_model_no_longer_in_use_cannot_be_approved():
    item = waiting()
    providers.save_provider("gemini", model="test-other")
    with pytest.raises(GovernanceError, match="no longer waiting"):
        staging.approve(item.id, "boss", live_version_id=None)


def test_a_built_in_price_with_the_same_rates_can_become_the_synced_price():
    live = live_price("test-model")
    same = waiting(1, 2)
    assert same.state == staging.UNCHANGED
    assert staging.approve(same.id, "boss", live_version_id=live["id"])["source"] == "reference"


def test_there_must_be_a_usable_price_to_approve():
    live = live_price("test-model")
    gone = waiting(0, 0)
    with pytest.raises(GovernanceError, match="no usable price"):
        staging.approve(gone.id, "boss", live_version_id=live["id"])
    with pytest.raises(GovernanceError, match="no new price to reject"):
        staging.reject(gone.id, "boss")


# ---------------------------------------------------------------- cancel a synced price
def use_synced(pair=(3, 4)):
    """Sync, use the synced price for test-model and return its review item."""
    item = waiting(*pair)
    staging.approve(item.id, "boss", live_version_id=item.live["id"] if item.live else None, replace_admin_price=True)
    return review()["test-model"]


@pytest.mark.parametrize("source, state", [
    ("fallback", staging.REJECTED), ("manual", staging.ADMIN_PRICE), ("migration", staging.ADMIN_PRICE),
    ("prices_json", staging.ADMIN_PRICE)])
def test_cancelling_brings_back_the_price_before_it(source, state):
    live_price("test-model", "8", "9.5", source=source)
    item = use_synced()
    assert (item.before["input_price"], item.before["output_price"], item.before["source"]) == ("8", "9.5", source)
    back = staging.cancel(item.id, " boss ", live_version_id=item.live["id"])
    live = versions.get_price("gemini", "test-model")
    assert back["id"] == live["id"]
    assert (live["input_price"], live["output_price"], live["source"], live["created_by"]) == (8, Decimal("9.5"), source, "boss")
    assert [v["source"] for v in reversed(versions.list_versions("gemini", "test-model"))] == [source, "reference", source]
    assert actions()[-1] == ("boss", "cancelled synced price", f"gemini/test-model: 3/4 (reference) -> 8/9.5 ({source})")
    again = review()["test-model"]
    assert (again.state, again.before) == (state, None)
    staging.approve(again.id, "boss", live_version_id=live["id"], replace_admin_price=True)   # no new sync is needed
    assert versions.get_price("gemini", "test-model")["source"] == "reference"


def test_cancelling_without_an_earlier_price_leaves_the_model_without_one():
    item = use_synced()
    assert item.before is None
    assert staging.cancel(item.id, "boss", live_version_id=item.live["id"]) is None
    assert not pricing.has_price("gemini", "test-model")
    assert actions()[-1][1:] == ("cancelled synced price", "gemini/test-model: 3/4 (reference) -> no price")
    assert review()["test-model"].state == staging.REJECTED
    staging.approve(item.id, "boss", live_version_id=None)
    assert pricing.has_price("gemini", "test-model")


def test_cancelling_skips_older_synced_prices_and_takes_the_latest_other_one():
    live_price("test-model")
    live_price("test-model", "8", "9", source="manual")
    use_synced((3, 4))
    item = use_synced((5, 6))
    staging.cancel(item.id, "boss", live_version_id=item.live["id"])
    assert versions.get_price("gemini", "test-model")["input_price"] == 8


def test_cancelling_never_uses_the_price_of_another_model_or_account():
    live_price("test-other", "8", "9")
    providers.add_provider("gemini", model="test-model", api_key="fake-key-2", price_in="7", price_out="7")

    def first():
        return next(i for i in staging.latest_review().items if (i.provider_id, i.model_name) == ("gemini", "test-model"))

    for pair in ((3, 4), (5, 6)):
        waiting(*pair)
        staging.approve(first().id, "boss", live_version_id=first().live["id"] if first().live else None)
    assert first().live["version"] == 2 and first().before is None


def test_cancelling_keeps_old_costs():
    live_price("test-model")
    item = use_synced()
    log_request(provider="gemini", model="test-model", status_code=200, success=True, cost_usd=Decimal("11"),
                price_version_id=item.live["id"])
    staging.cancel(item.id, "boss", live_version_id=item.live["id"])
    with get_conn() as conn:
        row = conn.execute("SELECT cost_usd, price_version_id FROM requests").fetchone()
    assert (float(row["cost_usd"]), row["price_version_id"]) == (11, item.live["id"])


def test_only_the_synced_price_that_was_shown_can_be_cancelled():
    old = live_price("test-model")
    item = waiting()
    with pytest.raises(GovernanceError, match="does not use a synced price"):
        staging.cancel(item.id, "boss", live_version_id=old["id"])
    item = use_synced()
    before = everything()
    for seen in (old["id"], None):
        with pytest.raises(GovernanceError, match="changed since you opened"):
            staging.cancel(item.id, "boss", live_version_id=seen)
    assert everything() == before
    staging.cancel(item.id, "boss", live_version_id=item.live["id"])
    with pytest.raises(GovernanceError, match="changed since you opened"):
        staging.cancel(item.id, "boss", live_version_id=item.live["id"])   # a second click changes nothing


@pytest.mark.parametrize("earlier", [True, False])
def test_a_cancellation_that_cannot_be_logged_is_undone(earlier):
    if earlier:
        live_price("test-model")
    item = use_synced()
    with get_conn() as conn:
        conn.execute("CREATE TRIGGER no_log BEFORE INSERT ON admin_log BEGIN SELECT RAISE(ABORT, 'log is broken'); END")
    before = everything()
    with pytest.raises(sqlite3.IntegrityError, match="log is broken"):
        staging.cancel(item.id, "boss", live_version_id=item.live["id"])
    assert everything() == before


def test_two_administrators_at_once_make_one_decision():
    item = waiting()

    def decide(name):
        try:
            return staging.approve(item.id, name, live_version_id=None)["created_by"]
        except GovernanceError:
            return None

    with ThreadPoolExecutor(4) as pool:
        winners = [name for name in pool.map(decide, ["boss-1", "boss-2", "boss-3", "boss-4"]) if name]
    assert len(winners) == 1 and len(versions.list_versions("gemini", "test-model")) == 1
    assert [action[0] for action in actions()] == winners


@pytest.mark.parametrize("decide", [
    lambda item: staging.approve(item.id, "boss", live_version_id=None), lambda item: staging.reject(item.id, "boss")])
def test_a_decision_that_cannot_be_logged_is_undone(decide):
    item = waiting()
    with get_conn() as conn:
        conn.execute("CREATE TRIGGER no_log BEFORE INSERT ON admin_log BEGIN SELECT RAISE(ABORT, 'log is broken'); END")
    before = everything()
    with pytest.raises(sqlite3.IntegrityError, match="log is broken"):
        decide(item)
    assert everything() == before


@pytest.mark.parametrize("name", ["", None])
def test_a_decision_needs_a_name(name):
    item = waiting()
    with pytest.raises(GovernanceError, match="name of the administrator"):
        staging.approve(item.id, name, live_version_id=None)
    with pytest.raises(GovernanceError, match="name of the administrator"):
        staging.reject(item.id, name)
    with pytest.raises(GovernanceError, match="name of the administrator"):
        staging.cancel(item.id, name, live_version_id=None)


# ---------------------------------------------------------------- keep using, and reminders
def missing(pair=None):
    """Sync a file without a usable price for test-model and return its review item."""
    staging.run_sync("boss", transport=serve({} if pair is None else price_file(test_model=pair)))
    return review()["test-model"]


def days_later(monkeypatch, days):
    real = versions.now
    monkeypatch.setattr(staging, "now", lambda: real() + timedelta(days=days))


@pytest.mark.parametrize("pair, reason", [(None, litellm.NOT_FOUND), ((0, 0), litellm.ZERO)])
def test_keep_using_hides_the_warning_for_30_days(monkeypatch, pair, reason):
    live_price("test-model")
    before = all_versions()
    item = missing(pair)
    assert (item.state, item.skipped, item.in_use, item.kept) == (staging.NO_PRICE, reason, True, False)
    staging.keep_using(item.id, "boss")
    assert review()["test-model"].kept is True and missing(pair).kept is True   # a new sync does not ask again
    assert all_versions() == before
    assert actions() == [("boss", "kept the price of a model",
                          f"gemini/test-model: 1/2 (fallback), {reason} in the price file")]
    days_later(monkeypatch, 29)
    assert review()["test-model"].kept is True
    days_later(monkeypatch, 31)
    assert review()["test-model"].kept is False
    staging.keep_using(review()["test-model"].id, "boss-2")
    assert review()["test-model"].kept is True


def test_keep_using_needs_a_missing_model_with_a_price():
    with pytest.raises(GovernanceError, match="no older price"):
        staging.keep_using(missing().id, "boss")        # no price at all: its requests are blocked
    live_price("test-model")
    with pytest.raises(GovernanceError, match="no older price"):
        staging.keep_using(waiting().id, "boss")        # there is a new price to decide on
    with pytest.raises(GovernanceError, match="no longer waiting"):
        staging.keep_using(9999, "boss")


def test_only_the_model_a_provider_is_set_to_counts_as_in_use():
    live_price("test-other")
    staging.run_sync("boss", transport=serve({}))
    assert {name: item.in_use for name, item in review().items()} == {"test-model": True, "test-other": False}


def test_a_sync_older_than_30_days_is_stale(monkeypatch):
    waiting()
    assert staging.latest_review().stale is False
    days_later(monkeypatch, 29)
    assert staging.latest_review().stale is False
    days_later(monkeypatch, 31)
    assert staging.latest_review().stale is True


# ---------------------------------------------------------------- which price comes back, and who chose it
def test_removing_an_own_price_brings_back_the_approved_price():
    """SPEC 3.3: own price, then approved reference price, then built-in price."""
    approved = staging.approve(waiting().id, "boss", live_version_id=None)
    providers.save_provider("gemini", model="test-model", price_in="8", price_out="9")
    providers.save_provider("gemini", model="test-model")
    price = versions.get_price("gemini", "test-model")
    assert (price["source"], price["input_price"], price["output_price"]) == ("reference", 3, 4)
    assert price["change_reason"] == approved["change_reason"] and price["id"] != approved["id"]


def own_price(*rates):
    """Enter an own price for gemini-test, a name that can have a built-in price. Without rates: remove it."""
    providers.save_provider("gemini", model="gemini-test", **dict(zip(("price_in", "price_out"), rates, strict=False)))


def item():
    return next(i for i in staging.latest_review().items if i.model_name == "gemini-test")


def use():
    live = item().live
    staging.approve(item().id, "boss", live_version_id=live["id"] if live else None, replace_admin_price=True)


def sync_and_use(*rates):
    staging.run_sync("boss", transport=serve(price_file(gemini_test=rates)))
    use()


@pytest.fixture(params=[True, False], ids=["built-in", "no built-in"])
def built_in(request, monkeypatch):
    if request.param:
        monkeypatch.setitem(pricing.PRICES, "gemini-test", (Decimal("1"), Decimal("2")))
    return request.param


def cancel_goes_to_built_in_or_nothing(built_in):
    """Cancel the synced price. The page must announce the same price that is used afterwards."""
    shown = item().before
    assert (shown and (shown["source"], Decimal(shown["input_price"]))) == (("fallback", 1) if built_in else None)
    staging.cancel(item().id, "boss", live_version_id=item().live["id"])
    assert pricing.has_price("gemini", "gemini-test") is built_in
    if built_in:
        price = versions.get_price("gemini", "gemini-test")
        assert (price["source"], price["input_price"], price["output_price"]) == ("fallback", 1, 2)


def test_cancelling_does_not_bring_back_a_price_that_was_removed_before(built_in):
    own_price("8", "9")
    own_price()
    sync_and_use(3, 4)
    cancel_goes_to_built_in_or_nothing(built_in)
    own_price("7", "7")                                # the administrator can set a new price
    assert versions.get_price("gemini", "gemini-test")["input_price"] == 7


@pytest.mark.parametrize("same_time", [True, False], ids=["same time", "later"])
def test_cancelling_a_synced_price_that_came_back_does_not_bring_back_the_removed_price(monkeypatch, built_in, same_time):
    """The clock on Windows can give the end of the removed price and the start of the next one the same time."""
    own_price("8", "9")
    sync_and_use(3, 4)
    own_price("8", "9")
    with monkeypatch.context() as clock:
        if same_time:
            instant = versions.now()
            clock.setattr(versions, "now", lambda: instant)
        own_price()
    back, removed = versions.list_versions("gemini", "gemini-test")[:2]
    assert (back["source"], removed["source"]) == ("reference", "manual")
    assert (back["effective_from"] == removed["effective_to"]) is same_time
    cancel_goes_to_built_in_or_nothing(built_in)


def test_cancelling_a_newer_synced_price_does_not_bring_back_the_removed_price(built_in):
    own_price("8", "9")
    sync_and_use(3, 4)
    own_price("8", "9")
    own_price()
    sync_and_use(5, 6)
    cancel_goes_to_built_in_or_nothing(built_in)


def test_cancelling_brings_back_an_own_price_that_was_not_removed(built_in):
    own_price("7", "7")
    own_price()
    own_price("8", "9")
    for rates in ((3, 4), (5, 6)):
        sync_and_use(*rates)
    staging.cancel(item().id, "boss", live_version_id=item().live["id"])
    price = versions.get_price("gemini", "gemini-test")
    assert (price["source"], price["input_price"], price["output_price"]) == ("manual", 8, 9)


def test_removing_an_own_price_never_brings_back_a_cancelled_price(built_in):
    own_price("8", "9")
    for rates in ((5, 6), (3, 4)):                     # an older synced price must not come back either
        sync_and_use(*rates)
    staging.cancel(item().id, "boss", live_version_id=item().live["id"])
    assert versions.get_price("gemini", "gemini-test")["input_price"] == 8
    own_price()
    if built_in:
        price = versions.get_price("gemini", "gemini-test")
        assert (price["source"], price["input_price"], price["output_price"]) == ("fallback", 1, 2)
    else:
        assert not pricing.has_price("gemini", "gemini-test")
    use()                                              # choosing it again makes it an approved price again
    own_price("8", "9")
    own_price()
    price = versions.get_price("gemini", "gemini-test")
    assert (price["source"], price["input_price"]) == ("reference", 3)


def test_rejecting_a_newer_price_does_not_cancel_the_approved_one():
    use_synced((3, 4))
    staging.reject(waiting(5, 6).id, "boss")
    providers.save_provider("gemini", model="test-model", price_in="8", price_out="9")
    providers.save_provider("gemini", model="test-model")
    price = versions.get_price("gemini", "test-model")
    assert (price["source"], price["input_price"]) == ("reference", 3)


@pytest.mark.parametrize("source, rates, expected", [
    ("fallback", ("1", "2"), "fallback"), ("reference", ("1.0", "2"), "reference"),
    ("fallback", ("1", "3"), "manual"), ("manual", ("1", "2"), "manual"),
    ("prices_json", ("1", "2"), "manual")])
def test_a_second_account_keeps_where_the_offered_price_came_from(source, rates, expected):
    live_price("test-model", source=source)
    name = providers.add_provider("gemini", model="test-model", api_key="fake-key-2", price_in=rates[0], price_out=rates[1])
    assert name == "gemini-2" and versions.get_price(name, "test-model")["source"] == expected
