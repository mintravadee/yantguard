"""Synced prices wait for review and never change a live price. Fake models, no network (SPEC 3.7)."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timezone

import httpx
import pytest

from app.governance import pricing_litellm as litellm
from app.governance import pricing_staging as staging
from app.governance import pricing_versions as versions
from app.governance import providers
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
