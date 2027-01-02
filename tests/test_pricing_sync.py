"""Reference price checks and comparison. Fake providers, models and prices only (SPEC 3.7)."""
import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.governance import pricing_versions as versions
from app.governance.pricing_sync import InvalidPriceData, compare_prices, validate_prices
from app.governance.users import GovernanceError

PROVIDERS = ["provider-a", "provider-b"]


def row(model="test-model", price_in="1.00", price_out="2.00", **fields):
    return {"provider_id": "provider-a", "model_name": model, "input_price": price_in,
            "output_price": price_out, "currency": "USD", **fields}


def compare(current, retrieved, **options):
    """Return {(model, token type): comparison} for readable assertions."""
    result = compare_prices(validate_prices(current, PROVIDERS), validate_prices(retrieved, PROVIDERS), **options)
    return {(item.model_name, item.token_type): item for item in result}


def input_change(old, new, **options):
    return compare([row(price_in=old)], [row(price_in=new)], **options)["test-model", "input"]


def test_valid_rows_keep_every_digit():
    exact = "0.123456789012345678901234"
    rows = json.loads(f'[{json.dumps(row(price_out="2"))}]'.replace('"1.00"', exact), parse_float=Decimal)
    prices = validate_prices(rows, PROVIDERS)
    assert prices == {("provider-a", "test-model"): {"input": Decimal(exact), "output": Decimal(2)}}
    assert str(prices["provider-a", "test-model"]["input"]) == exact


@pytest.mark.parametrize("value", [
    "-0.01", "NaN", "sNaN", "Infinity", "-Infinity", "abc", "", None, True, [], {}, 0.1,
    "1E+999999999", "1E-999999999", "1" * 31,
])
@pytest.mark.parametrize("field", ["input_price", "output_price"])
def test_bad_prices_are_rejected(field, value):
    with pytest.raises(InvalidPriceData, match=f"Row 1: {field}"):
        validate_prices([row(**{field: value})], PROVIDERS)


@pytest.mark.parametrize("field", ["provider_id", "model_name", "input_price", "output_price", "currency"])
def test_missing_fields_are_rejected(field):
    incomplete = row()
    del incomplete[field]
    with pytest.raises(InvalidPriceData, match="Row 1"):
        validate_prices([incomplete], PROVIDERS)


@pytest.mark.parametrize("fields", [
    {"currency": "EUR"}, {"currency": "usd"}, {"provider_id": " "}, {"provider_id": 5}, {"model_name": ""},
])
def test_bad_identity_or_currency_is_rejected(fields):
    with pytest.raises(InvalidPriceData, match="Row 1"):
        validate_prices([row(**fields)], PROVIDERS)


@pytest.mark.parametrize("rows", [None, {}, "text", b"bytes"])
def test_data_that_is_not_a_list_is_rejected(rows):
    with pytest.raises(InvalidPriceData, match="must be a list"):
        validate_prices(rows, PROVIDERS)


def test_one_bad_row_rejects_the_set_and_every_bad_row_is_listed():
    with pytest.raises(InvalidPriceData) as caught:
        validate_prices([row("good"), row("bad", price_in="-1"), "not a row", row("worse", currency=None)], PROVIDERS)
    assert [error.split(":")[0] for error in caught.value.errors] == ["Row 2", "Row 3", "Row 4"]
    assert all(error in str(caught.value) for error in caught.value.errors)


def test_duplicates_are_found_after_normalizing_names():
    with pytest.raises(InvalidPriceData, match="Row 2: duplicate of row 1"):
        validate_prices([row("Model-A"), row(" model-a ", provider_id="PROVIDER-A")], PROVIDERS)


def test_the_same_model_on_two_providers_is_not_a_duplicate():
    prices = validate_prices([row(), row(price_in="7", provider_id="provider-b")], PROVIDERS)
    assert prices["provider-a", "test-model"]["input"] == 1
    assert prices["provider-b", "test-model"]["input"] == 7


def test_other_providers_are_skipped_even_when_their_rows_are_bad():
    rows = [row(), row("other", provider_id="not-configured", price_in="bad")]
    assert list(validate_prices(rows, [" Provider-A "])) == [("provider-a", "test-model")]


def test_statuses():
    result = compare(
        [row("same"), row("up"), row("half"), row("gone")],
        [row("same", "1.0", "2"), row("up", "1.20"), row("half", "0.50"), row("fresh")],
    )
    facts = {name: (item.status, item.change_percent, item.exceeds_threshold)
             for (name, token_type), item in result.items() if token_type == "input"}
    assert facts == {
        "same": ("unchanged", 0, False),
        "up": ("changed", 20, True),
        "half": ("changed", -50, True),
        "fresh": ("new", None, False),
        "gone": ("removed", None, False),
    }
    # A missing side is unknown, never 0.
    assert result["fresh", "input"].current is None
    assert result["gone", "input"].retrieved is None


def test_input_and_output_are_compared_separately():
    result = compare([row()], [row(price_out="4.00")])
    assert (result["test-model", "input"].status, result["test-model", "input"].exceeds_threshold) == ("unchanged", False)
    output = result["test-model", "output"]
    assert (output.status, output.change_percent, output.exceeds_threshold) == ("changed", 100, True)


@pytest.mark.parametrize("new, flagged", [
    ("1.5", False), ("1.50000000000000000000000000001", True),
    ("0.5", False), ("0.49999999999999999999999999999", True),
])
def test_only_changes_above_the_threshold_are_flagged(new, flagged):
    assert input_change("1", new, threshold_percent=50).exceeds_threshold is flagged


def test_threshold_is_exact_when_the_percentage_repeats():
    assert input_change("3", "4.5", threshold_percent=50).exceeds_threshold is False
    assert input_change("3", "4", threshold_percent="33.33333333333333333333333333").exceeds_threshold is True
    assert input_change("3", "4", threshold_percent="33.33333333333333333333333334").exceeds_threshold is False


@pytest.mark.parametrize("new, flagged", [
    ("1", False), ("1.00", False), ("1.00000000000000000000000000001", True), ("0.99999999999999999999999999999", True),
])
def test_every_change_is_flagged_by_default(new, flagged):
    assert input_change("1", new).exceeds_threshold is flagged


@pytest.mark.parametrize("old, new, level", [
    # A rise: below +25%, up to +100%, below +900%, and from +900%.
    ("1", "1.00000000000000000000000000001", "small"), ("1", "1.24999999999999999999999999999", "small"),
    ("1", "1.25", "medium"), ("1", "2", "medium"),
    ("1", "2.00000000000000000000000000001", "large"), ("1", "9.99999999999999999999999999999", "large"),
    ("1", "10", "extreme"), ("1", "1000", "extreme"),
    # A drop by the same factor: below -20%, up to -50%, below -90%, and from -90%.
    ("1", "0.99999999999999999999999999999", "small"), ("1", "0.80000000000000000000000000001", "small"),
    ("1", "0.8", "medium"), ("1", "0.5", "medium"),
    ("1", "0.49999999999999999999999999999", "large"), ("1", "0.10000000000000000000000000001", "large"),
    ("1", "0.1", "extreme"), ("1", "0", "extreme"),
    # No factor exists for a change from 0, so it gets the strongest level.
    ("0", "1", "extreme"),
    ("1", "1.00", None), ("0", "0", None),
])
def test_each_change_has_a_level_for_its_size(old, new, level):
    assert input_change(old, new).level == level


def test_a_price_on_one_side_only_has_no_level():
    result = compare([row("gone")], [row("fresh")])
    assert {item.level for item in result.values()} == {None}


def test_threshold_is_configurable():
    assert input_change("1", "1.2", threshold_percent=10).exceeds_threshold is True
    assert input_change("1", "1.2", threshold_percent=Decimal("20")).exceeds_threshold is False
    assert input_change("1", "1.2", threshold_percent=0).exceeds_threshold is True
    assert input_change("1", "1", threshold_percent=0).exceeds_threshold is False


@pytest.mark.parametrize("value", [-1, "NaN", "Infinity", "abc", None, 12.5])
def test_bad_threshold_is_rejected(value):
    with pytest.raises(GovernanceError, match="threshold"):
        input_change("1", "2", threshold_percent=value)


def test_zero_prices():
    raised = input_change("0", "1")
    assert (raised.status, raised.change_percent, raised.exceeds_threshold) == ("changed", None, True)
    dropped = input_change("1", "0")
    assert (dropped.status, dropped.change_percent, dropped.exceeds_threshold) == ("changed", -100, True)
    same = input_change("0", "0.00")
    assert (same.status, same.change_percent, same.exceeds_threshold) == ("unchanged", 0, False)


@pytest.mark.parametrize("retrieved", [[], [row(provider_id="not-configured")]])
def test_download_without_usable_prices_is_rejected(retrieved):
    with pytest.raises(InvalidPriceData, match="No prices were found"):
        compare([row()], retrieved)


def test_first_sync_without_current_prices():
    assert {item.status for item in compare([], [row()]).values()} == {"new"}


def test_results_have_a_stable_order():
    rows = [row("b"), row("a"), row("a", provider_id="provider-b")]
    prices, reverse = validate_prices(rows, PROVIDERS), validate_prices(rows[::-1], PROVIDERS)
    order = [(item.provider_id, item.model_name, item.token_type) for item in compare_prices(prices, reverse)]
    assert order == [("provider-a", "a", "input"), ("provider-a", "a", "output"),
                     ("provider-a", "b", "input"), ("provider-a", "b", "output"),
                     ("provider-b", "a", "input"), ("provider-b", "a", "output")]


def test_stored_versions_can_be_compared_and_stay_unchanged():
    versions.create_version("provider-a", "test-model", "1.00", "2.00",
                            effective_from=datetime(2020, 1, 1, tzinfo=timezone.utc))
    before = versions.list_versions("provider-a", "test-model")
    assert compare(before, [row(price_in="9")])["test-model", "input"].exceeds_threshold is True
    assert versions.list_versions("provider-a", "test-model") == before
