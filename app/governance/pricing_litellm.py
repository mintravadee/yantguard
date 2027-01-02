"""Read reference prices from LiteLLM's public price file (SPEC PR-06 and 3.6, issue #18).

The download runs only when it is asked for, never during a gateway request. It sends no
API key or company data and changes no live price. Field names and units were checked
against the real file on 2027-01-01: costs are USD for one token, so they are converted
to USD per million tokens here. LiteLLM is a community list, not the provider's own
prices, so an Admin still has to review every price.
"""
import json
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlparse

import httpx

from app.governance import providers
from app.governance.db import get_conn
from app.governance.pricing_sync import TOKEN_TYPES, InvalidPriceData, validate_prices
from app.governance.pricing_versions import identity, now, timestamp
from app.governance.users import GovernanceError

SOURCE_URL = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
MAX_BYTES = 30_000_000   # the real file was 7 MB
MAX_SECONDS = 60

# The address decides, not the name an Admin typed. Any other address, such as a company
# gateway, can charge its own price, so its price has to be entered by hand.
SERVICE_BY_HOST = {
    "generativelanguage.googleapis.com": "gemini",
    "api.groq.com": "groq",
    "api.openai.com": "openai",
    "api.mistral.ai": "mistral",
    "api.deepseek.com": "deepseek",
    "api.together.xyz": "together_ai",
    "openrouter.ai": "openrouter",
}

# Why a model we use got no price from the file.
NOT_FOUND = "not_found"
INCOMPLETE = "incomplete"   # no input or no output price
ZERO = "zero"               # free, or billed in another way; the file does not say which
CONFLICT = "conflict"       # listed twice with different prices


class PriceDownloadError(GovernanceError):
    """The price file could not be downloaded."""


@dataclass(frozen=True)
class ReferencePrices:
    prices: dict             # same shape as validate_prices, ready for compare_prices
    skipped: dict            # {(provider_id, model_name): reason}
    long_prompt_models: set  # these cost more for long prompts; only the normal price is used
    source_url: str
    downloaded_at: datetime


def service_for(provider):
    """Return LiteLLM's name for a provider from list_providers(), or None when it cannot be synced."""
    if provider["kind"] == "builtin":
        return provider["name"]
    return SERVICE_BY_HOST.get(urlparse(provider["base_url"] or "").hostname)


def sync_targets():
    """Return {provider_id: (LiteLLM's name, models)} for models that have a price or are in use."""
    connections = [p for p in providers.list_providers() if p["configured"]]
    instant = timestamp(now())
    with get_conn() as conn:
        priced = conn.execute(
            """SELECT provider_id, model_name FROM model_pricing_versions
               WHERE effective_from<=? AND (effective_to IS NULL OR effective_to>?)""", (instant, instant)).fetchall()
    targets = {}
    for provider in connections:
        service = service_for(provider)
        if service is None:
            continue
        models = {row["model_name"] for row in priced if row["provider_id"] == provider["name"]}
        if provider["model"]:
            models.add(identity(provider["name"], provider["model"])[1])
        targets[provider["name"]] = (service, models)
    return targets


def download(*, transport=None):
    """Return the price file as bytes. Every failure becomes a PriceDownloadError."""
    body, deadline = bytearray(), time.monotonic() + MAX_SECONDS
    try:
        with (httpx.Client(timeout=httpx.Timeout(15.0, connect=5.0), transport=transport,
                           follow_redirects=False) as client,
              client.stream("GET", SOURCE_URL) as response):
            if response.status_code != 200:
                raise PriceDownloadError(f"The price file could not be downloaded (HTTP {response.status_code}).")
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise PriceDownloadError("The price file is larger than expected, so it was not used.")
                if time.monotonic() > deadline:
                    raise PriceDownloadError("The price file took too long to download.")
    except httpx.HTTPError as exc:
        raise PriceDownloadError("The price file could not be downloaded. Check the internet connection.") from exc
    return bytes(body)


def _parse(body):
    try:
        data = json.loads(body, parse_float=Decimal)
    except (ValueError, ArithmeticError, RecursionError) as exc:
        raise InvalidPriceData(["The price file is not valid JSON."]) from exc
    if not isinstance(data, dict):
        raise InvalidPriceData(["The price file must be an object of models."])
    return data


def _entries(data, service):
    """Return {lowercase model name: entries}. An entry named "service/model" wins over a bare "model"."""
    prefixed, bare = {}, {}
    for key, entry in data.items():
        if isinstance(entry, dict) and entry.get("litellm_provider") == service:
            group = prefixed if key.startswith(service + "/") else bare
            group.setdefault(key.removeprefix(service + "/").strip().lower(), []).append(entry)
    return bare | prefixed


def _per_million(cost):
    if isinstance(cost, bool) or not isinstance(cost, (int, Decimal)):
        raise GovernanceError("a token cost must be a number.")
    # Moving the decimal point is exact; multiplying could round a long number.
    sign, digits, exponent = Decimal(cost).as_tuple()
    result = Decimal((sign, digits, exponent + 6))
    return result if exponent + 6 <= 0 else result.quantize(Decimal(1))


def read_prices(body, targets):
    """Return (prices, skipped, long_prompt_models) for the targets. Broken data refuses the whole file."""
    data = _parse(body)
    rows, skipped, long_prompt_models, errors = [], {}, set(), []
    by_service = {service: _entries(data, service) for service, _ in targets.values()}
    for provider_id, (service, models) in sorted(targets.items()):
        for model in sorted(models):
            key, entries = (provider_id, model), by_service[service].get(model)
            if not entries:
                skipped[key] = NOT_FOUND
                continue
            pairs = [[entry.get(f"{kind}_cost_per_token") for kind in TOKEN_TYPES] for entry in entries]
            if any(pair != pairs[0] for pair in pairs):
                skipped[key] = CONFLICT
                continue
            if None in pairs[0]:
                skipped[key] = INCOMPLETE
                continue
            try:
                price_in, price_out = (_per_million(cost) for cost in pairs[0])
            except (GovernanceError, ArithmeticError):
                errors.append(f"{provider_id}/{model}: a token cost must be a number.")
                continue
            if price_in == 0 or price_out == 0:
                skipped[key] = ZERO
                continue
            rows.append({"provider_id": provider_id, "model_name": model, "currency": "USD",
                         "input_price": price_in, "output_price": price_out})
            if any("cost_per_token_above_" in field or field == "tiered_pricing" for entry in entries for field in entry):
                long_prompt_models.add(key)
    if errors:
        raise InvalidPriceData(errors)
    return validate_prices(rows, targets), skipped, long_prompt_models


def fetch_reference_prices(targets, *, transport=None):
    """Download the file and return ReferencePrices. Nothing is saved, so a failure changes nothing."""
    body = download(transport=transport)
    downloaded_at = now()
    return ReferencePrices(*read_prices(body, targets), source_url=SOURCE_URL, downloaded_at=downloaded_at)
