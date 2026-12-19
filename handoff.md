# YantGuard handoff

December 20, 2026 · Branch `min`

The latest commit is `38d32ce`, which added `AGENTS.md` v0.3 section 11 (working
efficiently / token budget). The working tree has one uncommitted change: a
trailing `#` added to `.gitignore`. Confirm whether to keep or revert it.

## Recent changes since the last handoff (`4f8d00b`)

- `9d38f63` added versioned pricing storage and a reversible migration (`app/governance/pricing_versions.py`, `pricing_migration.py`, `pricing_defaults.py`).
- `8085c8d` integrated versioned prices and scoped `data/prices.json` imports (`pricing_imports.py`, `docs/PRICING_VERSIONS.md`, `tests/test_pricing_versions.py`).
- `3cfdafd` fixed ruff rules E702 and I001.
- `2a4cac7` moved shared provider fixtures to `tests/conftest.py` and `tests/provider_helpers.py`, and added a pytest `pythonpath` in `pyproject.toml`.
- `0fed017` corrected `README.md`.
- `38d32ce` updated `AGENTS.md` to v0.3 (new section 11; sections 12-15 renumbered).

Earlier: `53f5d9f` (provider timeouts and retries, #9, #10, #11) and `6408e7b`
(invalid provider logging, #5 and #6).

## What works

| Issue | Result |
| --- | --- |
| #5 and #6 | Invalid provider types return HTTP 422 and create one log entry with the provider stored as `NULL`. |
| #7 | Rechecked December 20, 2026: eight checks (array, object, number, and `null` in `provider` and `prompt`) each returned 422 and were logged once. Committed tests cover only the `provider` side (`test_invalid_provider_type_is_logged`); add a regression test for `prompt`. GitHub issue status not checked. |
| #9 | Discovery at a changed URL skips the saved key. Saving a changed remote URL requires a key. Saving a changed local URL with a blank key clears the stored key. |
| #10 | Prices are versioned per provider and model. Legacy global `prices.json` entries are copied to each provider as separate versions, so lookups never use a global rate. |
| #11 | Gemini uses the new key and model on the next request after saving in the Dashboard. The old SDK client closes after its active requests finish. |

Gemini, Groq, and OpenAI-compatible requests share a 45-second deadline, a
20-second default per attempt, and at most one retry for selected temporary failures.

## Open pricing work

1. **Confirm Dashboard rates beat `prices.json` for the same model.** The old global-override problem is likely fixed by `8085c8d`. No test yet sets two different Dashboard rates plus a third rate in the file and asserts the Dashboard rate wins. Add that test or close the item.
2. **Default prices for extra Gemini and Groq accounts.** Still open. `pricing_migration.py` seeds defaults only for the `gemini` and `groq` IDs, so accounts such as `gemini-2` and `groq-2` have no built-in rate. Identify the provider type from its known destination, keep it in sync when the URL changes, and leave the price unknown when nothing applies.
3. **Decide how `prices.json` fits the `SPEC.md` priority** (Admin override → approved reference snapshot → built-in fallback → unknown). The file's entries are stored with source `prices_json`, which is not a `SPEC.md` status. Decide its mapping before further pricing work.
4. `requests.pricing_version_id` is not stored yet (`SPEC.md` PR-03).

## Specification follow-up

`SPEC.md` is draft v0.2.

- PM decisions remain for cached/reasoning tokens, rounding, currency, subscription/quota tracking, sync scheduling, and budget enforcement.
- Define approval and rejection behavior for all synchronized price changes, including removed prices and changes from a zero rate.
- Clarify the budget guarantee. A per-department lock alone cannot prevent a single request from costing more than the remaining budget.
- Align the specification's local-provider wording with the model-neutral wording approved in `README.md`.
- Section 3.0 has two rows that disagree about pricing version history ("Historical request cost preservation" vs "Pricing version history and request references"). Reconcile them.

## Verification

- December 19, 2026 on `min` at `38d32ce`: `.venv/bin/python -m ruff check . --output-format concise` reported **no findings**.
- Full `pytest -q` in a restricted sandbox: 244 passed, 22 failed. The failures were all in `tests/test_desktop.py`, `tests/test_model_list.py` and `tests/test_providers.py`. They use a fake server on `127.0.0.1` and logged `ConnectError`. Rerunning those three files outside the sandbox passed **84 of 84**. The full suite was not run in one pass outside the sandbox.
- December 20, 2026: `pytest tests/test_gateway.py -k "invalid_provider or missing_fields"` passed 13 tests, and an ad hoc script confirmed the eight #7 checks.
- Live provider calls were not repeated for this update. Earlier live requests returned HTTP 200 for Gemini `gemini-3.5-flash-lite` and Groq `openai/gpt-oss-20b`.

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
