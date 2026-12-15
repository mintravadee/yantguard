# YantGuard handoff

December 15, 2026 · Branch `min1`

The branch matched `origin/min1` before this handoff was added.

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

Proposed price order is **Dashboard rate → `prices.json` fallback → provider default → unknown**. Neither follow-up has been implemented.

## Verification

- The latest full run at `53f5d9f` passed **235 tests**. The three targeted tests below also passed.
- Live requests using an isolated Dashboard database returned HTTP 200 for Gemini `gemini-3.5-flash-lite` and Groq `openai/gpt-oss-20b`.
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
