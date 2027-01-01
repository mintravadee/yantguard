"""Reading LiteLLM's price file. Fake models and prices, and no network (SPEC 3.7)."""
import json
from datetime import timezone
from decimal import Decimal

import httpx
import pytest

from app.governance import pricing_litellm as litellm
from app.governance import pricing_versions as versions
from app.governance import providers
from app.governance.pricing_sync import InvalidPriceData, compare_prices, validate_prices

GEMINI = {"gemini": ("gemini", {"test-model"})}


def entry(cost_in=0.000001, cost_out=0.000002, service="gemini", **fields):
    return {"litellm_provider": service, "input_cost_per_token": cost_in, "output_cost_per_token": cost_out, **fields}


def read(data, targets=GEMINI):
    return litellm.read_prices(data if isinstance(data, bytes) else json.dumps(data).encode(), targets)


def serve(body=b"{}", status=200):
    return httpx.MockTransport(lambda request: httpx.Response(status, content=body))


@pytest.fixture(autouse=True)
def clean_provider_env(clean):
    """Ignore provider keys loaded from a developer's .env during full-suite runs."""


def test_costs_for_one_token_become_exact_prices_per_million():
    body = b'''{"gemini/test-model": {"litellm_provider": "gemini",
                "input_cost_per_token": 7.5e-07, "output_cost_per_token": 0.00000012345678901234567}}'''
    prices, skipped, _ = read(body)
    assert prices == {("gemini", "test-model"): {"input": Decimal("0.75"), "output": Decimal("0.12345678901234567")}}
    assert skipped == {}


@pytest.mark.parametrize("cost, price", [("0.000004", "4"), ("4e-5", "40"), ("1", "1000000"), ("1.5E-7", "0.15")])
def test_prices_are_stored_as_plain_numbers(cost, price):
    body = json.dumps({"gemini/test-model": entry(cost_out="COST")}).replace('"COST"', cost).encode()
    assert str(read(body)[0]["gemini", "test-model"]["output"]) == price


def test_only_the_models_we_use_are_read():
    prices, skipped, _ = read({"gemini/test-model": entry(), "gemini/other": entry(), "gemini/broken": entry("bad"),
                               "sample_spec": {"litellm_provider": "text"}, "note": "text"})
    assert list(prices) == [("gemini", "test-model")] and skipped == {}


def test_another_service_with_the_same_model_name_is_not_used():
    data = {"vertex_ai/test-model": entry(9, 9, "vertex_ai"), "test-model": entry(9, 9, "vertex_ai")}
    assert read(data)[:2] == ({}, {("gemini", "test-model"): litellm.NOT_FOUND})


def test_names_match_with_or_without_the_service_prefix():
    targets = {"openai": ("openai", {"test-model"}), "groq": ("groq", {"maker/test-model"})}
    prices, skipped, _ = read({"Test-Model": entry(service="openai"),
                               "groq/maker/test-model": entry(service="groq")}, targets)
    assert set(prices) == {("openai", "test-model"), ("groq", "maker/test-model")} and skipped == {}


def test_the_prefixed_name_wins_over_the_bare_name():
    prices = read({"test-model": entry(0.000009), "gemini/test-model": entry()})[0]
    assert prices["gemini", "test-model"]["input"] == 1


@pytest.mark.parametrize("fields, reason", [
    ({"cost_in": 0}, litellm.ZERO), ({"cost_out": 0.0}, litellm.ZERO),
    ({"cost_in": None}, litellm.INCOMPLETE), ({"cost_out": None}, litellm.INCOMPLETE),
    ({"cost_in": 0, "cost_out": None}, litellm.INCOMPLETE),
])
def test_zero_and_incomplete_prices_are_left_out_with_a_reason(fields, reason):
    targets = {"gemini": ("gemini", {"test-model", "good"})}
    prices, skipped, _ = read({"gemini/test-model": entry(**fields), "gemini/good": entry()}, targets)
    assert list(prices) == [("gemini", "good")] and skipped == {("gemini", "test-model"): reason}


def test_the_same_model_listed_twice_is_used_only_when_the_prices_agree():
    same = {"gemini/Test-Model": entry(), "gemini/test-model": entry()}
    assert read(same)[0]["gemini", "test-model"]["input"] == 1
    different = {"gemini/Test-Model": entry(), "gemini/test-model": entry(0.000003)}
    assert read(different)[:2] == ({}, {("gemini", "test-model"): litellm.CONFLICT})


@pytest.mark.parametrize("field", ["input_cost_per_token_above_200k_tokens", "output_cost_per_token_above_200k_tokens",
                                   "tiered_pricing"])
def test_long_prompt_prices_are_marked_and_the_normal_price_is_used(field):
    prices, _, marked = read({"gemini/test-model": entry(**{field: 0.000009})})
    assert marked == {("gemini", "test-model")} and prices["gemini", "test-model"]["input"] == 1
    assert read({"gemini/test-model": entry()})[2] == set()


@pytest.mark.parametrize("cost", ['"0.000001"', "true", "[]", "{}", "NaN", "Infinity", "-0.000001", "1e999999999", "1e40"])
def test_a_broken_price_refuses_the_whole_file(cost):
    targets = {"gemini": ("gemini", {"test-model", "good"})}
    body = json.dumps({"gemini/test-model": entry("COST"), "gemini/good": entry()}).replace('"COST"', cost).encode()
    with pytest.raises(InvalidPriceData):
        read(body, targets)


@pytest.mark.parametrize("body", [b"", b"<html>", b"[]", b'"text"', b"\xff\xfe\x00", b"[" * 200_000])
def test_a_file_that_is_not_a_price_list_is_refused(body):
    with pytest.raises(InvalidPriceData):
        read(body)


def test_fetch_keeps_the_source_and_the_download_time():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=json.dumps({"gemini/test-model": entry()}).encode())

    before = versions.now()
    result = litellm.fetch_reference_prices(GEMINI, transport=httpx.MockTransport(handler))
    assert result.prices["gemini", "test-model"] == {"input": 1, "output": 2}
    assert result.source_url == litellm.SOURCE_URL == str(seen[0].url) and result.source_url.startswith("https://")
    assert before <= result.downloaded_at <= versions.now() and result.downloaded_at.tzinfo == timezone.utc
    assert len(seen) == 1 and seen[0].method == "GET" and not seen[0].content
    assert not {"authorization", "cookie", "x-goog-api-key", "x-api-key"} & set(seen[0].headers)


@pytest.mark.parametrize("status", [301, 403, 404, 429, 500])
def test_other_answers_are_download_errors(status):
    with pytest.raises(litellm.PriceDownloadError, match=str(status)):
        litellm.download(transport=serve(status=status))


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError])
def test_no_network_is_a_clear_error(error):
    def fail(request):
        raise error("secret detail")

    with pytest.raises(litellm.PriceDownloadError, match="Check the internet connection") as caught:
        litellm.download(transport=httpx.MockTransport(fail))
    assert "secret" not in str(caught.value)


def test_a_file_that_is_too_large_or_too_slow_is_stopped(monkeypatch):
    monkeypatch.setattr(litellm, "MAX_BYTES", 10)
    with pytest.raises(litellm.PriceDownloadError, match="larger"):
        litellm.download(transport=serve(b"x" * 11))
    monkeypatch.setattr(litellm, "MAX_SECONDS", -1)
    with pytest.raises(litellm.PriceDownloadError, match="too long"):
        litellm.download(transport=serve(b"x"))


def test_targets_are_known_services_with_models_in_use():
    providers.add_provider("gemini", model="Test-Model", api_key="fake-key-1")
    providers.add_provider("gemini", model="test-model-2", api_key="fake-key-2")
    providers.add_provider("openai", base_url="https://gateway.example.com/v1", model="test-model", api_key="fake-key-3")
    providers.add_provider("shop", base_url="https://api.openai.com/v1", model="test-model", api_key="fake-key-4")
    versions.create_version("gemini-2", "priced-model", "1", "2", effective_from=versions.now())
    targets = litellm.sync_targets()
    assert targets["gemini"][0] == "gemini" and "test-model" in targets["gemini"][1]
    assert targets["gemini-2"] == ("gemini", {"test-model-2", "priced-model"})   # a second key for the same service
    assert targets["shop"] == ("openai", {"test-model"})                           # known by its address
    assert "openai" not in targets                                                  # a gateway that only has the name
    assert "groq" not in targets                                                    # not set up


def test_an_ended_price_is_not_a_model_in_use():
    providers.add_provider("gemini", model="test-model", api_key="fake-key-1")
    start = versions.now().replace(year=2020, day=1)
    versions.create_version("gemini", "ended", "1", "2", effective_from=start, effective_to=start.replace(year=2021))
    assert "ended" not in litellm.sync_targets()["gemini"][1]


def test_reading_prices_changes_no_live_price():
    providers.add_provider("gemini", model="test-model", api_key="fake-key-1", price_in="1", price_out="2")
    before = versions.list_versions("gemini", "test-model")
    targets = litellm.sync_targets()
    body = json.dumps({"gemini/test-model": entry(0.000003)}).encode()
    result = litellm.fetch_reference_prices(targets, transport=serve(body))
    changes = compare_prices(validate_prices(before, targets), result.prices)
    assert [(c.token_type, c.change_percent, c.exceeds_threshold) for c in changes] == [
        ("input", 200, True), ("output", 0, False)]
    assert versions.list_versions("gemini", "test-model") == before
