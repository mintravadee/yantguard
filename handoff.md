# YantGuard handoff

December 16, 2026 · Branch `min`

The latest commit is `4f8d00b`, which updated Windows setup and AI provider
instructions. `min1` was merged into `min` by `e71516b`. The working tree was
clean before this handoff update.

The branch `docs/update-handoff` was deleted locally and on GitHub at the PM's
request. Its commit `aef4d2a` was not merged into `min`.

- `53f5d9f` standardized provider timeouts and retries and addressed #9, #10, and #11.
- `6408e7b` fixed invalid provider logging and added regression tests for #5 and #6.

## What works

| Issue | Result |
| --- | --- |
| #5 and #6 | Invalid provider types return HTTP 422 and create one log entry with the provider stored as `NULL`. |
| #7 | Eight checks covered arrays, objects, numbers, and `null` in `provider` and `prompt`. Each returned 422 and was logged once. The issue was still open when checked. |
| #9 | Discovery at a changed URL skips the saved key. Saving a changed remote URL requires a key. Saving a changed local URL with a blank key clears the stored key. |
| #10 | Dashboard rates distinguish providers that use the same model name. Two pricing edge cases remain below. |
| #11 | Gemini uses the new key and model on the next request after saving in the Dashboard. The old SDK client closes after its active requests finish. |

Gemini, Groq, and OpenAI-compatible requests share a 45-second deadline, a 20-second default per attempt, and at most one retry for selected temporary failures.

## Open pricing work

1. **Preserve Dashboard prices when `data/prices.json` includes the same model.** In `app/governance/pricing.py`, a global file entry can currently override the saved rates for both providers. Give the Dashboard rate for the provider and model first priority. Add a test with two different Dashboard rates and a third rate in the file.
2. **Restore default prices for extra Gemini and Groq accounts.** Accounts such as `gemini-2` and `groq-2` currently miss built-in rates. Use the provider's known destination to identify which default rates apply. If storing the provider type for new entries, keep it in sync when the URL changes. Leave the price unknown when no configured or built-in rate applies.

The earlier proposed interim price order was **Dashboard rate → `prices.json` fallback → provider default → unknown**. Both follow-ups remain open. The target source priority in `SPEC.md` is **Admin override → approved reference snapshot → built-in fallback → unknown**. Resolve how the existing file overrides migrate into that design before implementing the pricing changes.

## Specification follow-up

`SPEC.md` is draft v0.2. It now documents the current implementation, immutable
pricing versions, request references to those versions, token normalization,
exact decimal storage, and open budget decisions.

- PM decisions remain for cached/reasoning tokens, rounding, currency, subscription/quota tracking, sync scheduling, and budget enforcement.
- Define approval and rejection behavior for all synchronized price changes, including removed prices and changes from a zero rate.
- Clarify the budget guarantee. A per-department lock alone cannot prevent a single request from costing more than the remaining budget.
- Align the specification's local-provider wording with the model-neutral wording approved in `README.md`.

## Verification

- December 16, 2026 on `min` at `4f8d00b`, `.venv/bin/python -m pytest -q` passed **235 tests in 30.28 seconds**.
- `.venv/bin/python -m ruff check . --output-format concise` reported **29 existing findings** across source and test files.
- Earlier verification at `53f5d9f` passed **235 tests**, including the three targeted tests below.
- Earlier live requests using an isolated Dashboard database returned HTTP 200 for Gemini `gemini-3.5-flash-lite` and Groq `openai/gpt-oss-20b`. Live provider calls were not repeated for this handoff update.
- The original Swagger “Load failed” symptom was not reproduced during earlier browser testing. The latest live verification used the Dashboard API directly.

Run the full suite from the repository root on macOS.

```bash
.venv/bin/python -m pytest -q
```

Run just the tests for #9, #10, and #11.

```bash
.venv/bin/python -m pytest -v \
  tests/test_providers.py::test_saved_key_stays_at_original_destination \
  tests/test_providers.py::test_prices_are_provider_specific \
  tests/test_gemini_client.py::test_dashboard_rotates_gemini_without_restart
```
