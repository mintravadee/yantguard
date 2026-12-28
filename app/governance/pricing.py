"""Step 5: cost per request.

Cost = prompt_tokens/1M * input_price + completion_tokens/1M * output_price.

The free tiers cost you $0 in real life, so the number stored is the
"equivalent list price": what the same tokens would cost on a paid plan.
That is the figure budgets and the dashboard should use.

Prices are USD per 1 million tokens and are ESTIMATES - check them against
each provider's pricing page. Rates are read from versioned SQLite storage.
Dashboard saves and data/prices.json imports create new versions.
A model that is not in the table gets cost None (unknown), never a made-up 0.
"""
import logging
from decimal import localcontext

from app.governance.db import COST_QUANTUM, get_conn, init_db
from app.governance.pricing_defaults import PRICES  # noqa: F401 (legacy import compatibility)
from app.governance.pricing_imports import import_prices
from app.governance.pricing_versions import PriceNotFound, get_price, now, timestamp
from app.governance.users import GovernanceError
from app.paths import data_dir

OVERRIDE_FILE = data_dir() / "prices.json"
logger = logging.getLogger(__name__)


def _resolve_price(provider, model, at):
    # Keep the existing optional-provider Python API and prefix matching. Gateway
    # calls always supply their actual provider ID. The repository lookup is exact.
    provider = provider or ("gemini" if model.startswith("gemini-") else "groq")
    init_db()
    if OVERRIDE_FILE.exists():
        try:
            import_prices(OVERRIDE_FILE)
        except (ValueError, OSError, GovernanceError) as exc:
            logger.warning("Could not import prices.json (%s)", type(exc).__name__)
    at = now() if at is None else at
    try:
        return get_price(provider, model, at=at)
    except PriceNotFound:
        with get_conn() as conn:
            instant = timestamp(at)
            rows = conn.execute(
                """SELECT model_name FROM model_pricing_versions WHERE provider_id=?
                   AND effective_from<=? AND (effective_to IS NULL OR effective_to>?)""",
                (provider, instant, instant),
            ).fetchall()
        matches = [row[0] for row in rows if model.startswith(row[0])]
        if not matches:
            raise
        return get_price(provider, max(matches, key=len), at=at)


def has_price(provider, model) -> bool:
    """True when a price is in effect now for this provider's model.

    SPEC PR-14 (decision 4.1 #8): a model with no price is blocked, never treated as free.
    A free local model needs an explicit price of 0 set by an admin.
    """
    if not model:
        return False
    try:
        _resolve_price(provider, str(model).lower(), None)
    except PriceNotFound:
        return False
    return True


def calculate_cost(model, prompt_tokens, completion_tokens, *, provider=None):
    """Return cost in USD (Decimal, 12 decimals) or None if it cannot be known."""
    return quote_cost(model, prompt_tokens, completion_tokens, provider=provider)[0]


def quote_cost(model, prompt_tokens, completion_tokens, *, provider=None):
    """Return (cost, price_version_id). Both are None when the cost cannot be known."""
    if not model or prompt_tokens is None or completion_tokens is None:
        return None, None
    name = str(model).lower()
    # Imported rates become effective before capturing the request pricing time.
    try:
        price = _resolve_price(provider, name, None)
    except PriceNotFound:
        return None, None
    price_in, price_out = price["input_price"], price["output_price"]
    # Keep both components exact until the final request-level rounding.
    with localcontext() as ctx:
        ctx.prec = max(50, len(price_in.as_tuple().digits) + len(str(prompt_tokens)) + 18,
                       len(price_out.as_tuple().digits) + len(str(completion_tokens)) + 18)
        cost = (prompt_tokens * price_in + completion_tokens * price_out) / 1_000_000
        return cost.quantize(COST_QUANTUM), price["id"]
