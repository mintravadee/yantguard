import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.governance import pricing, pricing_migration, providers
from app.governance import pricing_versions as versions
from app.governance.db import SCHEMA, get_conn, init_db
from app.governance.pricing_imports import import_prices
from app.governance.users import GovernanceError

START = datetime(2020, 1, 1, tzinfo=timezone.utc)
LATER = datetime(2021, 1, 1, tzinfo=timezone.utc)


def create(**kwargs):
    fields = dict(provider_id="test-provider", model_name="test-model", input_price="1.000000000000000001",
                  output_price="2", effective_from=START)
    fields.update(kwargs)
    return versions.create_version(**fields)


def test_versions_preserve_exact_prices_and_boundary():
    first = create()
    second = create(input_price="3", effective_from=LATER)
    history = versions.list_versions("test-provider", "test-model")
    assert [row["version"] for row in history] == [2, 1]
    assert first["id"] != second["id"]
    assert history[1]["input_price"] == Decimal("1.000000000000000001")
    assert history[1]["effective_to"] == LATER
    assert versions.get_price("test-provider", "test-model", at=LATER - timedelta(microseconds=1))["id"] == first["id"]
    assert versions.get_price("test-provider", "test-model", at=LATER)["id"] == second["id"]
    assert versions.get_price("test-provider", "test-model")["id"] == second["id"]
    with pytest.raises(versions.PriceNotFound):
        versions.get_price("test-provider", "test-model", at=START - timedelta(seconds=1))


def test_provider_and_model_isolation():
    create()
    create(provider_id="second", input_price="7")
    create(model_name="another", input_price="9")
    assert versions.get_price("second", "test-model")["input_price"] == 7
    assert versions.get_price("test-provider", "another")["input_price"] == 9
    with pytest.raises(versions.PriceNotFound):
        versions.get_price("unknown", "test-model")
    with pytest.raises(versions.PriceNotFound):
        versions.get_price("test-provider", "test-model-new")


def test_schedule_remains_inactive_until_boundary():
    first = create()
    future = versions.now() + timedelta(days=2)
    scheduled = versions.schedule_version("test-provider", "test-model", "4", "8", effective_from=future)
    assert versions.get_price("test-provider", "test-model")["id"] == first["id"]
    assert versions.get_price("test-provider", "test-model", at=future)["id"] == scheduled["id"]
    with pytest.raises(GovernanceError):
        versions.schedule_version("test-provider", "test-model", "4", "8", effective_from=START)


@pytest.mark.parametrize("fields", [
    {"input_price": "-1"}, {"input_price": "NaN"}, {"output_price": "Infinity"},
    {"input_price": True}, {"input_price": None}, {"effective_from": None},
    {"effective_from": datetime(2020, 1, 1)}, {"effective_to": START},
    {"effective_to": START - timedelta(days=1)}, {"currency": ""}, {"currency": "EUR"},
    {"provider_id": ""}, {"model_name": ""},
])
def test_invalid_input(fields):
    with pytest.raises(GovernanceError):
        create(**fields)
    assert versions.list_versions("test-provider", "test-model") == []


def test_overlapping_range_is_rejected_without_closing_previous():
    first = create()
    with pytest.raises(GovernanceError, match="overlap"):
        create(effective_from=LATER, effective_to=LATER + timedelta(days=1))
    assert versions.list_versions("test-provider", "test-model")[0]["effective_to"] is None
    with pytest.raises(GovernanceError, match="overlap"):
        create()
    assert versions.get_price("test-provider", "test-model")["id"] == first["id"]


def test_database_rejects_overlaps_edits_and_deletion():
    first = create()
    with pytest.raises(sqlite3.IntegrityError, match="overlap"):
        with get_conn() as conn:
            conn.execute("""INSERT INTO model_pricing_versions
                (provider_id, model_name, version, input_price, output_price, currency, effective_from, created_at, source)
                SELECT provider_id, model_name, 2, input_price, output_price, currency, effective_from, created_at, source
                FROM model_pricing_versions WHERE id=?""", (first["id"],))
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with get_conn() as conn:
            conn.execute("UPDATE model_pricing_versions SET input_price='99' WHERE id=?", (first["id"],))
    with pytest.raises(sqlite3.IntegrityError, match="deleted"):
        with get_conn() as conn:
            conn.execute("DELETE FROM model_pricing_versions WHERE id=?", (first["id"],))


def test_migration_rollback_preserves_legacy_rows_and_new_history():
    with get_conn() as conn:
        conn.executescript(SCHEMA)
        conn.execute("""INSERT INTO providers (name,label,kind,model,price_in,price_out)
            VALUES ('legacy','Legacy','openai','test-model',1.25,2.5)""")
    init_db()
    first = versions.get_price("legacy", "test-model")
    assert first["version"] == 1
    assert first["source"] == "migration"
    assert first["effective_from"] == datetime(1970, 1, 1, tzinfo=timezone.utc)
    assert first["input_price"] == Decimal("1.25")
    versions.create_version("legacy", "test-model", "3", "4", effective_from=START)
    with get_conn() as conn:
        pricing_migration.downgrade(conn)
    with get_conn() as conn:
        assert tuple(conn.execute("SELECT price_in,price_out FROM providers WHERE name='legacy'").fetchone()) == ("1.25", "2.5")
        assert conn.execute("SELECT count(*) FROM model_pricing_versions_archive WHERE provider_id='legacy'").fetchone()[0] == 2
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='model_pricing_versions'").fetchone() is None
    init_db()
    init_db()
    assert len(versions.list_versions("legacy", "test-model")) == 2
    assert versions.get_price("legacy", "test-model")["input_price"] == 3


def test_scoped_import_is_idempotent_and_preserves_manual_changes(tmp_path):
    create()
    create(provider_id="second")
    path = tmp_path / "prices.json"
    path.write_text('{"test-provider":{"test-model":["7.1234567890123456789", "8"]}}', encoding="utf-8")
    import_prices(path)
    import_prices(path)
    assert len(versions.list_versions("test-provider", "test-model")) == 2
    assert versions.get_price("test-provider", "test-model")["input_price"] == Decimal("7.1234567890123456789")
    assert versions.get_price("second", "test-model")["input_price"] == Decimal("1.000000000000000001")
    versions.create_version("test-provider", "test-model", "5", "6", effective_from=versions.now())
    import_prices(path)
    assert versions.get_price("test-provider", "test-model")["input_price"] == 5
    assert len(versions.list_versions("test-provider", "test-model")) == 3


def test_import_same_rate_does_not_create_version(tmp_path):
    create(input_price="1")
    path = tmp_path / "prices.json"
    path.write_text('{"test-provider":{"test-model":[1,2]}}', encoding="utf-8")
    import_prices(path)
    assert len(versions.list_versions("test-provider", "test-model")) == 1


def test_invalid_import_rolls_back_all_entries(tmp_path):
    path = tmp_path / "prices.json"
    path.write_text('{"test-provider":{"valid":[1,2],"invalid":[-1,2]}}', encoding="utf-8")
    with pytest.raises(GovernanceError):
        import_prices(path)
    assert versions.list_versions("test-provider", "valid") == []


def test_provider_save_keeps_history_when_model_changes_and_reads_service():
    providers.save_provider("local", base_url="http://localhost/v1", model="test-model", price_in="1", price_out="2")
    providers.save_provider("local", base_url="http://localhost/v1", model="other", price_in="3", price_out="4")
    assert versions.get_price("local", "test-model")["input_price"] == 1
    assert versions.get_price("local", "other")["input_price"] == 3
    versions.create_version("local", "other", "5", "6", effective_from=versions.now())
    assert next(row for row in providers.list_providers() if row["name"] == "local")["price_in"] == 5
    assert pricing.calculate_cost("other", 1_000_000, 0, provider="local") == 5


def test_legacy_import_mapping_is_explicit(tmp_path, caplog):
    providers.save_provider("local", base_url="http://localhost/v1", model="test-model")
    path = tmp_path / "prices.json"
    path.write_text('{"test-model":[1,2]}', encoding="utf-8")
    import_prices(path)
    for provider in ("local", "gemini", "groq"):
        assert versions.get_price(provider, "test-model")["source"] == "prices_json"
    assert "Legacy global" in caplog.text
    with pytest.raises(versions.PriceNotFound):
        versions.get_price("unconfigured", "test-model")


def test_concurrent_creation_allocates_distinct_versions():
    create()
    def update(value):
        init_db()
        with get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            return versions.save_current(conn, "test-provider", "test-model", value, "2")["version"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(update, ["3", "4"]))
    assert sorted(result) == [2, 3]
    history = versions.list_versions("test-provider", "test-model")
    assert history[2]["effective_to"] == history[1]["effective_from"]
    assert history[1]["effective_to"] == history[0]["effective_from"]


def test_changed_import_creates_next_version_and_keeps_previous(tmp_path):
    path = tmp_path / "prices.json"
    path.write_text('{"test-provider":{"test-model":[1,2]}}', encoding="utf-8")
    import_prices(path)
    path.write_text('{"test-provider":{"test-model":[3,4]}}', encoding="utf-8")
    import_prices(path)
    history = versions.list_versions("test-provider", "test-model")
    assert [row["input_price"] for row in history] == [3, 1]
    assert history[1]["effective_to"] == history[0]["effective_from"]
    assert all(row["source"] == "prices_json" for row in history)


def test_adjacent_explicit_ranges_and_gap():
    create(effective_to=LATER)
    create(effective_from=LATER, effective_to=LATER + timedelta(days=1), input_price="3")
    assert versions.get_price("test-provider", "test-model", at=LATER)["input_price"] == 3
    with pytest.raises(versions.PriceNotFound):
        versions.get_price("test-provider", "test-model", at=LATER + timedelta(days=1))


def test_failed_provider_save_is_atomic_with_scheduled_price():
    providers.save_provider("local", base_url="http://localhost/v1", model="test-model", price_in=1, price_out=2)
    versions.schedule_version("local", "test-model", "3", "4", effective_from=versions.now() + timedelta(days=1))
    with pytest.raises(GovernanceError, match="overlap"):
        providers.save_provider("local", base_url="http://localhost:9000/v1", model="test-model", price_in=5, price_out=6)
    assert providers.get_custom("local")["base_url"] == "http://localhost/v1"
    assert versions.get_price("local", "test-model")["input_price"] == 1
    assert len(versions.list_versions("local", "test-model")) == 2


def test_clearing_prices_keeps_history():
    providers.save_provider("local", base_url="http://localhost/v1", model="test-model", price_in=1, price_out=2)
    providers.save_provider("local", base_url="http://localhost/v1", model="test-model")
    with pytest.raises(versions.PriceNotFound):
        versions.get_price("local", "test-model")
    assert versions.list_versions("local", "test-model")[0]["effective_to"] is not None
    assert pricing.calculate_cost("test-model", 100, 100, provider="local") is None


@pytest.mark.parametrize("model", ["test-model", "test-model-001"])
def test_clearing_manual_price_restores_only_exact_fallback(monkeypatch, model):
    monkeypatch.setitem(pricing.PRICES, "test-model", (Decimal("1"), Decimal("2")))
    monkeypatch.setattr(providers, "_env_key", lambda spec: True)
    providers.save_provider("groq", model=model, price_in="3", price_out="4")
    manual = versions.get_price("groq", model)

    providers.save_provider("groq", model=model)
    history = versions.list_versions("groq", model)
    closed = next(row for row in history if row["id"] == manual["id"])
    assert closed["effective_to"] is not None
    assert versions.get_price("groq", model, at=manual["effective_from"])["input_price"] == Decimal("3")
    if model == "test-model":
        restored = versions.get_price("groq", model)
        assert restored["source"] == "fallback"
        assert (restored["input_price"], restored["output_price"]) == (Decimal("1"), Decimal("2"))
    else:
        with pytest.raises(versions.PriceNotFound):
            versions.get_price("groq", model)
        assert len(history) == 1


def test_provider_save_preserves_exact_decimal_and_actor():
    providers.save_provider("local", base_url="http://localhost/v1", model="test-model",
                            price_in="1.123456789012345678901", price_out="2", created_by="admin")
    price = versions.get_price("local", "test-model")
    assert price["input_price"] == Decimal("1.123456789012345678901")
    assert price["created_by"] == "admin"
    with get_conn() as conn:
        stored = conn.execute("SELECT price_in FROM providers WHERE name='local'").fetchone()
    assert stored["price_in"] == "1.123456789012345678901"


# ---------------------------------------------------------------- price history
def changes(model="test-model"):
    """(old, new, source of the new one, by) for each change of one model, newest first."""
    def rates(price):
        return None if price is None else (str(price["input_price"]), str(price["output_price"]))
    return [(rates(c["old"]), rates(c["new"]), c["new"] and c["new"]["source"], c["by"])
            for c in versions.price_changes() if c["model_name"] == model]


def test_price_changes_show_old_and_new_newest_first():
    create(input_price="1", output_price="2", created_by="boss")
    create(input_price="0", output_price="0.50", effective_from=LATER, created_by="second", source="reference")
    create(model_name="other-model", input_price="7", output_price="7", effective_from=LATER + timedelta(days=1))
    create(provider_id="other-provider", input_price="9", output_price="9", effective_from=LATER + timedelta(days=2))
    found = versions.price_changes()
    assert [c["at"] for c in found] == [LATER + timedelta(days=2), LATER + timedelta(days=1), LATER, START]
    assert [c["provider_id"] for c in found] == ["other-provider", "test-provider", "test-provider", "test-provider"]
    assert changes() == [(None, ("9", "9"), "manual", None), (("1", "2"), ("0", "0.50"), "reference", "second"),
                         (None, ("1", "2"), "manual", "boss")]
    assert changes("other-model") == [(None, ("7", "7"), "manual", None)]


def test_the_old_price_never_comes_from_another_provider():
    create(provider_id="provider-a", input_price="1", effective_to=LATER)
    create(provider_id="provider-b", input_price="5", effective_from=LATER)
    assert sorted(changes(), key=str) == sorted([
        (None, ("1", "2"), "manual", None), (("1", "2"), None, None, None), (None, ("5", "2"), "manual", None)], key=str)


def test_starting_prices_are_not_changes_but_are_shown_as_the_old_price():
    init_db()
    assert versions.price_changes() == []
    versions.create_version("gemini", "gemini-3.5-flash-lite", "1", "1", effective_from=versions.now(), created_by="boss")
    (old, new, _, by), = changes("gemini-3.5-flash-lite")
    assert old is not None and (new, by) == (("1", "1"), "boss")


def test_a_price_that_ends_is_a_change_to_no_price():
    gap = LATER + timedelta(days=10)
    create(input_price="1", effective_to=LATER, created_by="boss")
    create(input_price="3", effective_from=gap, created_by="boss")
    found = versions.price_changes()
    assert [c["at"] for c in found] == [gap, LATER, START]
    assert changes() == [(None, ("3", "2"), "manual", "boss"), (("1", "2"), None, None, None), (None, ("1", "2"), "manual", "boss")]


def test_a_price_that_has_ended_without_another_one_is_listed():
    create(input_price="1", effective_to=LATER)
    create(model_name="other-model", input_price="5", effective_to=datetime(2999, 1, 1, tzinfo=timezone.utc))
    assert changes() == [(("1", "2"), None, None, None), (None, ("1", "2"), "manual", None)]
    assert changes("other-model") == [(None, ("5", "2"), "manual", None)]   # it has not ended yet


def test_a_scheduled_price_is_not_listed_before_it_starts():
    create(input_price="1")
    versions.schedule_version("test-provider", "test-model", "5", "5", effective_from=datetime(2999, 1, 1, tzinfo=timezone.utc))
    assert [new for _, new, *_ in changes()] == [("1", "2")]


def test_clearing_an_own_price_is_one_change_back_to_the_built_in_price(clean):
    providers.save_provider("gemini", model="gemini-3.5-flash-lite", api_key="fake-key-1", price_in="1", price_out="1", created_by="boss")
    providers.save_provider("gemini", model="gemini-3.5-flash-lite")
    newest, first = changes("gemini-3.5-flash-lite")
    assert newest[0] == ("1", "1") and newest[2] == "fallback" and first[2] == "manual"


def test_history_names_who_cancelled_a_synced_price():
    price = create(input_price="1", effective_to=LATER, source="reference")
    with get_conn() as conn:
        conn.execute("INSERT INTO pricing_syncs (id, source_url, downloaded_at, created_by) VALUES (1, 'test', ?, 'boss')", (versions.timestamp(START),))
        conn.execute("""INSERT INTO pricing_sync_items (sync_id, provider_id, model_name, input_price, output_price, status, decided_by, decided_at)
                        VALUES (1, ?, ?, '1', '2', 'rejected', 'second', ?)""", (price["provider_id"], price["model_name"], versions.timestamp(LATER)))
    assert changes()[0] == (("1", "2"), None, None, "second")
