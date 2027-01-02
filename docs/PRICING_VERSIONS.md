# Versioned model pricing

Prices are stored in `model_pricing_versions`, keyed by the existing provider
identifier (`providers.name`) and normalized model name. Version numbers increase
within that pair. Input and output prices are USD per million tokens, stored as
SQLite TEXT and read as Python `Decimal`. Request cost rounding and storage
continue to use the existing calculation path.

`app.governance.pricing_versions` provides `get_price`, `list_versions`,
`create_version`, and `schedule_version`. Writes require `effective_from` as a
timezone-aware datetime. All dates are stored in UTC. Intervals include their
start and exclude their end. `get_price` uses an exact provider/model match and
raises `PriceNotFound` when there is no effective version. History is returned
in descending version order.

A new open-ended version closes its open predecessor in the same transaction.
Explicit ranges that overlap existing versions are rejected. Changes crossing
an already scheduled interval are also rejected, so callers must resolve the
schedule before changing the current price. SQLite triggers enforce interval
exclusion, protect old price values, and prohibit deleting history. Serialized
write transactions allocate version numbers and prevent concurrent overlap.

Price lookup requires an exact provider and model match after trimming whitespace
and normalizing case. A model with a suffix needs its own price. The gateway
blocks unpriced metered models with HTTP 403 before contacting the provider and
records the cost and price version as unknown. Legacy Python callers can still omit
the provider. Budgets and analytics continue reading the costs stored on requests.

Free tier models need no price. `free_tier_models` holds the free model of each
provider, and `requests.billing_mode` records the mode of each request. A Free tier
request keeps its token counts and has no cost or price version. Selecting Free tier
does not end an existing price version, and earlier request costs do not change.

## Migration and rollback

`init_db()` applies `app.governance.pricing_migration.upgrade` once. Existing
provider price pairs become version 1 with source `migration`. Their effective
start is the UTC epoch because the legacy schema has no creation date and its
`updated_at` also changes for unrelated provider settings. Built-in default rates
are seeded for their native provider IDs where no legacy rate exists. Existing
provider columns are retained, and dashboard saves still mirror them for older
application versions.

Stop the application before rolling back. Run this with the current code before
checking out the previous application version.

```python
from app.governance.db import get_conn
from app.governance.pricing_migration import downgrade

with get_conn() as conn:
    downgrade(conn)
```

Rollback archives the version table and import receipts and removes their active
triggers and migration marker. Legacy provider rows remain available. Reapplying
`init_db()` restores the archived history. Edits made with old application code
after rollback require reconciliation before reapplying because the archive
preserves the prices at rollback time. Prices written directly through the new
service have no equivalent in the old provider columns. Retain a database backup
when deploying or reverting the migration.

## Entering prices

Administrators enter prices in the dashboard. `data/prices.json` is no longer read,
so a price that was only in that file has to be entered there. Prices imported from
it earlier stay in use and keep the source `prices_json`. They count as the
administrator's own prices and can be changed or cleared in the same way.

USD is enforced because current cost and budget callers use USD. The dashboard
continues accepting numeric rates and presents numeric values. Service callers
can pass decimal strings or `Decimal` for full precision. Clearing a price in the
dashboard closes the administrator's current rate, preserving history. The last approved
reference price comes back first, unless an administrator cancelled it. Without
one, native providers resume a built-in fallback only when it belongs to that
provider and matches the full model name. Otherwise the model remains unpriced.

## Synced prices

`pricing_staging.run_sync` downloads LiteLLM's public price file and stores the
rates of the models in use in `pricing_syncs` and `pricing_sync_items`. It never
changes a live price. `latest_review` compares the newest sync with the prices in
use at that moment. `approve` adds one version with source `reference`, `reject`
keeps the live price, `cancel` adds a version with the rates and source of the last
price that did not come from a sync, and `keep_using` records in `pricing_kept` that
an administrator keeps the price of a model the file has no usable price for.

- The decision, the price version and the `admin_log` entry are saved together.
- `approve` and `cancel` need the version the page showed and refuse when it has
  changed.
- A decision can be changed until the next sync.
- `cancel` never brings back a price an administrator removed. It uses the built-in
  price instead, or ends the price when there is none.
- Sources `manual`, `migration` and `prices_json` are the administrator's own
  prices. Replacing one needs `replace_admin_price=True`.
- A price of 0, an incomplete price or two conflicting prices are not imported.
- Only Gemini, Groq, OpenAI, Mistral, DeepSeek, Together AI and OpenRouter at their
  own addresses are synced. Enter prices for gateways and other addresses by hand.
- A second account that is given the offered rates keeps their source.
- Free tier models are not synced. A decision sent from an old page is refused until
  the model is set to Metered.

## Follow-up issues

- #16 covers token normalization and cost arithmetic.
- #17 covers budget policies and pricing-version references in request audit logs.
- #18 covers retrieved-price staging and approval, described under Synced prices,
  and the retirement of `data/prices.json`, described under Entering prices.
- #41 covers the Metered and Free tier billing modes.

Future currency choices and other PM decisions remain open.
