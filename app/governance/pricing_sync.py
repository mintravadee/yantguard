"""Check downloaded reference prices and compare them with current prices (SPEC PR-06, issue #18).

Nothing here reads the network or the database, or changes a live price. The result
only states facts. Deciding what needs approval belongs to the approval step.

Rows use the field names of stored price versions: provider_id, model_name, input_price,
output_price and currency. Prices are USD per million tokens. An importer must convert
other units first, and read JSON with parse_float=Decimal so that no digits are lost.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext

from app.governance.pricing_versions import amount, identity
from app.governance.users import GovernanceError

TOKEN_TYPES = ("input", "output")
DEFAULT_THRESHOLD_PERCENT = Decimal("0")   # every change is flagged
# The size of a change is how many times higher or lower the new price is, so a rise to 2 times (+100%)
# and a drop to half (-50%) have the same size. Below MEDIUM_FROM is small, and the rest is large.
MEDIUM_FROM = Decimal("1.25")   # +25% / -20%: can take a budget at its 80% warning to 100%
MEDIUM_TO = Decimal("2")        # +100% / -50%: the largest planned rise noted in pricing_defaults
EXTREME_FROM = Decimal("10")    # +900% / -90%: may be a wrong unit or a moved decimal point
# Downloads are untrusted. This limit keeps the arithmetic below exact and cheap.
MAX_DIGITS = 30


class InvalidPriceData(GovernanceError):
    """The whole set is refused. `errors` has one message for each bad row."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("Invalid price data. " + " ".join(self.errors))


@dataclass(frozen=True)
class PriceComparison:
    """One token type of one model. A missing price is None, never 0."""

    provider_id: str
    model_name: str
    token_type: str
    current: Decimal | None
    retrieved: Decimal | None
    status: str  # new, changed, removed (missing from the download) or unchanged
    change_percent: Decimal | None  # for display; None when there is no percentage to show
    exceeds_threshold: bool
    level: str | None  # small, medium, large or extreme; None when nothing changed


def _exact(value):
    if isinstance(value, float):
        raise GovernanceError("Prices must be exact decimals, not floats.")
    result = amount(value)
    _, digits, exponent = result.as_tuple()
    if len(digits) > MAX_DIGITS or abs(exponent) > MAX_DIGITS:
        raise GovernanceError(f"Prices can have at most {MAX_DIGITS} digits.")
    return result


def _read_row(row):
    key = identity(row.get("provider_id"), row.get("model_name"))
    if row.get("currency") != "USD":
        raise GovernanceError("The currency must be USD.")
    rates = {}
    for token_type in TOKEN_TYPES:
        try:
            rates[token_type] = _exact(row.get(f"{token_type}_price"))
        except GovernanceError as exc:
            raise GovernanceError(f"{token_type}_price: {exc}") from exc
    return key, rates


def validate_prices(rows, providers):
    """Return {(provider_id, model_name): {"input": Decimal, "output": Decimal}}.

    Rows for providers outside `providers` are skipped. Any bad row among the others
    refuses the whole set, so a partly broken download can never be used.
    """
    if not isinstance(rows, (list, tuple)):
        raise InvalidPriceData(["The price data must be a list of rows."])
    configured = {name.strip().lower() for name in providers}
    prices, first_seen, errors = {}, {}, []
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, Mapping):
            errors.append(f"Row {number}: a row must be an object.")
            continue
        provider = row.get("provider_id")
        if isinstance(provider, str) and provider.strip() and provider.strip().lower() not in configured:
            continue
        try:
            key, rates = _read_row(row)
        except GovernanceError as exc:
            errors.append(f"Row {number}: {exc}")
            continue
        if key in prices:
            errors.append(f"Row {number}: duplicate of row {first_seen[key]} ({key[0]}/{key[1]}).")
            continue
        prices[key], first_seen[key] = rates, number
    if errors:
        raise InvalidPriceData(errors)
    return prices


def _level(old, new):
    """Return the size of a change. A change from or to 0 has no factor, so it is extreme."""
    low, high = sorted((old, new))
    with localcontext() as ctx:
        ctx.prec = MAX_DIGITS * 8
        if high >= low * EXTREME_FROM:
            return "extreme"
        if high > low * MEDIUM_TO:
            return "large"
        return "medium" if high >= low * MEDIUM_FROM else "small"


def _compare(key, token_type, old, new, threshold):
    status, percent, exceeds, level = "unchanged", None, False, None
    if old is None:
        status = "new"
    elif new is None:
        status = "removed"
    elif old == new:
        percent = Decimal(0)
    else:
        status, level = "changed", _level(old, new)
        # No percentage exists for a change from 0, so it is always flagged.
        exceeds = old == 0
        if old != 0:
            with localcontext() as ctx:
                ctx.prec = MAX_DIGITS * 8
                scaled = (new - old) * 100
                # Multiplying instead of dividing keeps the boundary exact.
                exceeds = abs(scaled) > old * threshold
            percent = scaled / old
    return PriceComparison(*key, token_type, old, new, status, percent, exceeds, level)


def compare_prices(current, retrieved, *, threshold_percent=DEFAULT_THRESHOLD_PERCENT):
    """Compare two results of validate_prices and return one PriceComparison per token type.

    A change is flagged only when it is larger than the threshold, in either direction.
    """
    try:
        threshold = _exact(threshold_percent)
    except GovernanceError as exc:
        raise GovernanceError("The change threshold must be an exact, non-negative percentage.") from exc
    # Without this check, an empty download would report every current price as removed.
    if not retrieved:
        raise InvalidPriceData(["No prices were found for the configured providers."])
    return [
        _compare(key, token_type, current.get(key, {}).get(token_type), retrieved.get(key, {}).get(token_type), threshold)
        for key in sorted(current.keys() | retrieved.keys())
        for token_type in TOKEN_TYPES
    ]
