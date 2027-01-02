# SPEC.md — YantGuard

Status: DRAFT v0.2.5 — Last reviewed: 2027-01-02

Changes to this file are user decisions (Min or Jin, depending on who is the user), as defined in `AGENTS.md` section 1, and go in a `docs/` branch (never mixed with code).
Items marked **[PM DECISION]** or **[PM DECISION REQUIRED]** are unresolved team decisions. AI agents must not decide them; they ask the user, and the team decides.

## 1. Overview

- **Product:** YantGuard, an AI governance gateway and desktop application.
- **Purpose:** YantGuard acts as a centralized gateway between an organization's users and external or local AI providers (such as Gemini, Groq, and OpenAI-compatible APIs). Administrators use the built-in dashboard to configure providers with encrypted API keys, assign department-level provider permissions and monthly budgets, and enforce prompt security rules that mask or block sensitive data. The gateway tracks token usage, latency, and estimated costs without storing raw prompt text, helping teams control AI spend and access.
- **Users:**
  - **Admin:** Configures AI providers, pricing, departments, users, employee API keys, permissions, monthly budgets, and security filter rules; reviews usage/cost analytics and admin activity logs.
  - **Employee / API Client:** Calls the AI gateway (`POST /api/gateway/request`) using an issued `X-API-Key`. Employees can also sign in to YantChat, the desktop chat app, with an email and password.
- **Current platforms:** Windows and macOS (gateway and desktop app run from source on both; Windows standalone executable packaging is supported).

## 2. Scope

**In scope (this version)**
- Pricing and cost estimation of AI usage (section 3)
- Multi-provider gateway routing (Gemini, Groq, OpenAI-compatible cloud APIs, and local Ollama/LM Studio servers)
- Department-level provider permissions (default deny) and employee `X-API-Key` authentication
- Monthly department budget enforcement and usage/cost dashboard analytics
- Prompt security filtering (masking or blocking sensitive patterns), including custom rules set by an Admin
- Encrypted provider key storage and admin audit logging
- YantChat for employees, with saved chats. Questions and titles are masked by the security filter before saving, even when the filter is switched off for sending; AI answers are not masked. Saved chats are encrypted, only their owner can open them in the app, and they are deleted 30 days after the last message, with a notice in the app (`AGENTS.md` section 6)
- Backup of the database and its key file from the dashboard

**Planned, not started**
- macOS standalone executable packaging

**Out of scope**
- Direct billing, payment processing, or automatic invoicing with AI providers
- Storing raw prompt text or unmasked provider API keys in request logs

## 3. Pricing

### 3.0 Current Implementation Status (Baseline vs. Target)

| Requirement | Status | Notes |
| --- | --- | --- |
| Provider-specific model pricing | Partial | Done: prices are versioned per provider and model, and a price is used only on an exact match. `data/prices.json` is no longer read; prices imported from it earlier stay in use as Admin prices. Built-in `PRICES` cover only the `gemini` and `groq` provider IDs. Planned next: cached and reasoning token prices (PR-02), together with one record per token type and its own `source_url` (PR-01). |
| Reference price sync and approval | Implemented for input and output rates | An Admin starts a LiteLLM sync in the dashboard and applies or rejects each price. Live prices do not change before that, and a failed sync changes nothing (PR-06). Not yet: the dashboard does not show the date of a reference or built-in price (section 3.3, PR-12). |
| Historical request cost preservation | Implemented | `requests.cost_usd` is stored at request time and never recalculated. The rates behind it are kept in `model_pricing_versions`. |
| Pricing version history and audit references | Partial | Price versions are immutable, and `requests.price_version_id` records the version used (`NULL` for unknown costs, Free tier requests and older rows). One version covers both input and output prices, not one per token type. Stored sources (`manual`, `prices_json`, `migration`, `fallback`, `reference`) do not all match the status values in section 3.3 yet. |
| Unknown pricing and invalid token usage handling | Partial | A metered model with no price is blocked with HTTP `403` before the provider is called. Missing or invalid token counts are recorded as unknown (`NULL`), and so is the cost when the input or output count is missing. Budgets do not count requests with an unknown cost (see PR-14). |
| Billing mode and Free tier | Implemented | An Admin chooses Metered or Free tier for each configured provider and model. `requests.billing_mode` records the mode of each request (`metered` for older rows and failed requests). Free tier requests keep their reported token counts, have no cost or price version, and are allowed when the budget is used up (PR-11). |
| Concurrent request budget protection | Best effort (accepted for v1) | The budget check and the request log are not atomic, so requests already in flight can exceed the limit (section 4.1 #9). |
| Pre-request budget validation | Implemented | `RequestLogMiddleware` checks `budget_status` before calling the provider. It returns HTTP `429` for metered requests when the budget is used up, and HTTP `503` when the check fails for a department with a budget. |

> [!NOTE]
> The requirements below describe the **target** system. The current implementation calculates request costs using `Decimal` and stores known costs as SQLite `TEXT` with 12 decimal places. Usage reports and department budgets sum stored amounts before rounding to 4 decimal places for display.

### 3.1 Goal

Show users a cost figure they can trust, understand, and verify. A governance tool that shows a wrong or unexplained cost loses user trust, so every figure must state where it came from and how reliable it is.

### 3.2 Definitions

| Term | Meaning |
| --- | --- |
| Token count | Number of tokens a request used. Always taken from the provider's response `usage` field. Never computed from a price source. |
| Price | Rate per token type for one provider and model. |
| Admin override | A price entered by an Admin, for example from a company contract. |
| Reference price | A price taken from a public source (OpenRouter, LiteLLM, or an official pricing page) and approved by an Admin. |
| Fallback price | A built-in price in the code, used only when nothing else exists. |
| Test price | A price for a fake model, used only in tests. |

### 3.3 Price source priority

For each (provider, model, token type), the system uses the first available source:

| Priority | Source | Status value | Label shown to user |
| --- | --- | --- | --- |
| 1 | Admin override | `admin` | "Organization price" |
| 2 | Approved reference snapshot | `reference` | "Reference price (estimated) as of [date]" |
| 3 | Built-in fallback table | `fallback` | "Fallback price, may be outdated ([date])" |
| 4 | None | `unknown` | "Price unknown" |

Rules:
- For each provider and model, an Admin can enter a price manually or choose LiteLLM to review reference rates. Selecting LiteLLM or syncing prices leaves any active Admin override in place until the Admin explicitly confirms a switch under PR-06.
- Retire `data/prices.json` as a price source. Stop importing new or changed file entries. Previously imported prices that are active remain active as Admin overrides. Preserve their version history and original `prices_json` attribution.
- An unknown price is shown as "unknown". It is never shown as 0 and never guessed from a similar model.
- The `test` status exists only in the test environment and must never appear in production data.
- Prices must never be fetched from the network during a live gateway request.

### 3.4 Requirements

**PR-01 Price data model.** Each price record is uniquely scoped by `(provider_id, model_id, token_type)` and stores: immutable `version_id`, `provider_id`, `model_id`, `token_type`, price per 1,000,000 tokens (`Decimal`), `currency`, `status` (section 3.3), `source_url` (if any), `effective_from` (UTC), `created_at` (UTC), and `created_by`.
- Acceptance: a record missing any required field is rejected.
- Acceptance: identical model names on different providers (e.g., `provider-a` vs. `provider-b`) resolve independently without global override collisions.

**PR-02 Token types & usage normalization.** The system requires `input` and `output` token pricing in v1 and standardizes `usage` across all providers: valid `0` token counts are preserved as `0`, whereas missing or invalid (`None`, negative, non-integer) counts are recorded as `None` (`unknown`).
- Acceptance: invalid or missing `usage` never raises an unhandled exception or prevents audit logging; the request is logged with `cost = unknown`.
- Decided (section 4.1 #1): `cached` and `reasoning` token pricing is in v1 scope. Details are still being drafted. Nested counts such as OpenAI `reasoning_tokens` must be subtracted from `completion_tokens` to prevent double-counting.

**PR-03 Price history & request-to-version link.** Prices are immutable and versioned (`version_id`, `effective_from`). A price change inserts a new version and never overwrites prior versions. Each logged request records the applied `version_id` per token type, reported `usage`, and calculated `cost`.
- Acceptance: after a price change, historical `requests.cost_usd` values and their version explanations remain unchanged.

**PR-04 Admin override.** Only Admins can access price management, including viewing and editing prices, syncing references, and approving or rejecting changes. An Admin can create or change a price for any provider, model, and token type.
- Acceptance: the override takes priority over all other sources from its `effective_from` date.
- Acceptance: to switch from a reference price to an Admin override, the Admin enters and confirms the manual rate. The new version takes priority from its effective date.
- Acceptance: in either direction, apply the source switch, create the new price version and record exactly one audit entry per price change in a single transaction. Preserve prior versions and historical request costs (PR-03 and PR-05). Cancellation, rejection or failure leaves the active price and source unchanged.
- Acceptance: invalid input is rejected (negative values, non-numeric values, missing currency). A price of 0 requires an extra confirmation and a reason.

**PR-05 Audit log.** Every price creation or change is logged with: who, when, old value, new value, reason, and source status.
- Acceptance: the log cannot be edited from the UI. Every price change has exactly one log entry.

**PR-06 Reference price sync.** An Admin starts a sync manually with a dashboard button. There is no scheduled sync in v1. Download reference prices into staging and leave live prices unchanged until approval.
- The first sync implementation covers input and output rates only. Cached and reasoning rates remain in v1 scope for later work under PR-02.
- Acceptance: list only models from configured providers. Before applying anything, show current and retrieved rates side by side and identify new, changed and removed entries.
- Acceptance: if a model is missing from a new download, flag it and keep its existing price active.
- Acceptance: the Admin approves or rejects each proposed price individually. No bulk approval is allowed, whatever the size of the change. New models and changes from a previous price of zero always require individual approval.
- Acceptance: highlight every change with its percentage and sign, for input and output separately. The colour shows the size of the change and affects highlighting only. In v1 the limits are fixed in the code.

  | Colour | Price goes up | Price goes down | Reason for the limit |
  | --- | --- | --- | --- |
  | Green | below 25% | below 20% | With the same usage, a department below its 80% budget warning stays within its budget. |
  | Yellow | 25% to 100% | 20% to 50% | A rise of 25% can take a department at the 80% warning to 100%. |
  | Orange | above 100%, below 900% | above 50%, below 90% | More than 2 times higher or lower. |
  | Red | 900% or more | 90% or more | 10 times or more. It may be a wrong unit or a moved decimal point. |

- Acceptance: approval creates a reference price version subject to section 3.3 priority. Approving a reference price alone cannot displace an active Admin override.
- Acceptance: to switch from an Admin override to LiteLLM, show the current override and proposed reference rate together. The Admin must explicitly confirm ending the override and approving the individual reference price in the same action. The override ends only when the reference price takes effect (PR-04).
- Acceptance: a failed or invalid download changes nothing and shows an error.
- Acceptance: each applied record stores the source URL and download time.

**PR-07 Offline behaviour.** If the network is unavailable, the system keeps working with existing prices.
- Acceptance: with no network, cost calculation still succeeds using the existing price records.

**PR-08 Cost calculation & storage.**
- Cost = `(token_count * price_per_1M) / 1,000,000`, per token type, summed using `Decimal` (never floating point) and stored without float drift (exact decimal string or scaled integer). `price_per_1M` keeps its exact `Decimal` precision as entered or imported (not truncated to 2 decimal places).
- Rounding rule (section 4.1 #6): store each known request cost in USD to 12 decimal places. Sum the stored amounts for usage history, reports, and department budgets before rounding to 4 decimal places for display.
- Acceptance: for known inputs and expected outputs (section 3.7), the calculated cost matches `Decimal` arithmetic exactly.
- Acceptance: a displayed aggregate equals the sum of stored `Decimal` values rounded to 4 decimal places (never the sum of rounded display values).
- Acceptance: a `price_per_1M` rate with more than 2 decimal places (e.g. `0.003` or `0.0375`) is stored and applied without truncating to 2 decimal places.

**PR-09 Estimated vs actual.** Every cost shown to users is labeled "estimated" unless it comes from provider billing data.
- Acceptance: no cost figure in the UI or in an export appears without a label and a price status.

**PR-10 Explainability.** For any cost figure, the user can see: token counts, the price used, the price status, the price's effective date, and the formula.
- Acceptance: from a cost line, the user can open a detail view showing those items.

**PR-11 Billing mode and Free tier (v1, decision 4.1 #3).**
- Admins choose **Metered** (default for new and existing providers) or **Free tier** for the configured provider and model in Add provider and Model and price. A missing rate never selects Free tier. Choosing Free tier asks for confirmation, and the admin activity log records the mode each time a provider is saved.
- Free tier disables both price fields. Switching back before saving retains the entered rates. The provider and model price views identify Free tier. LiteLLM actions are hidden and the server refuses stale pricing decisions for the free model.
- Record provider-reported tokens and the billing mode used for each successful request. For Free tier show **No per-token cost**, leave the request cost and price version empty, and exclude the request from API costs and department spending. Keep historical charges when the mode changes.
- Free tier remains available when the department budget is exhausted (PR-14). Access controls, security checks and budget validation errors still apply.
- Subscription and quota tracking are deferred. Admins must verify the provider plan. The local setting cannot change provider billing.

**PR-12 Missing or stale data warnings.**
- Acceptance: when a fallback price is used, the UI shows a warning with the price date.
- Acceptance: for historical metered usage without a price, retain reported token counts and show "unknown". For new requests see PR-11 and PR-14.

**PR-13 Currency.** Decided (section 4.1 #7): USD only in v1. `currency` is stored on every record so it can be extended later.

**PR-14 Budget governance & concurrency.**
- Preserve existing pre-request budget validation and HTTP `429` blocking for metered requests when `spent >= limit`.
- **Unknown pricing / missing usage bypass risk:** Metered models with no price are blocked before the request is sent. When the provider does not report `usage`, the cost is recorded as unknown, but the budget sum skips it, so that request still adds nothing to the department's spend.
  - **Unknown pricing enforcement policy (decided, section 4.1 #8):** block requests to any metered model that has no price, in every department. An unknown cost is never counted as free ($0). *Trade-off:* a new metered model is blocked until an Admin sets its price.
- **Concurrent request risk:** Non-atomic check-then-act allows parallel requests to exceed remaining budget.
  - **Concurrent budget enforcement strategy (decided, section 4.1 #9):** best-effort post-request accounting in v1 (no lock). Spending may exceed the limit by at most the cost of requests already in flight; the next metered request after `spent >= limit` is blocked. Reservation is revisited after v1.
- **Validation failure risk:** A `budget_status()` error must not let a request bypass the budget. The policy below is implemented; if the system cannot tell whether a department has a budget, the request is also refused.
  - **Budget validation failure policy (decided, section 4.1 #10):** fail closed (HTTP `503`) for departments with an active budget when the budget check errors. Departments without a budget are unaffected. *Trade-off:* brief outage if SQLite is locked or corrupted.
- Acceptance: a request to a metered model with no price is blocked and never logged as $0 cost.
- Acceptance: once `spent >= limit`, the next metered request is blocked with HTTP `429`. An authorized Free tier request can still proceed.
- Acceptance: a simulated `budget_status()` error returns HTTP `503` for a department with an active budget.

### 3.5 Pre-request token estimates (optional)

Estimating tokens before a request is not exact. Only OpenAI-family tokenizers are reliable with a matching local tokenizer. For other providers it is a rough estimate.
- Any pre-request figure must be labeled "estimated".
- Final cost always uses the provider's reported `usage`.
- Decided (section 4.1 #4): no pre-request cost blocking or warning in v1. The existing budget check (HTTP `429` for Metered when `spent >= limit`) stays.

### 3.6 Reference sources (responsible: the team, Min and Jin)

- LiteLLM's community price file is the first optional reference source. Admins can enter manual rates without syncing. OpenRouter's public models list remains a candidate for later work.
- Third-party data can lag behind official pricing or differ from direct provider billing.
- Before an Admin approves a reference snapshot, check key models against the provider's official pricing page.
- Field names and units must be verified against the real source before building the importer. Do not rely on memory.

### 3.7 Test data

- Tests use fake models only, for example `test-model` with input 1.00 and output 2.00 per 1M tokens, so results can be checked by hand.
- Example: 500,000 input tokens and 250,000 output tokens on `test-model` = 0.50 + 0.50 = 1.00.
- Test prices are stored separately from demo and production data.

### 3.8 Demo data (while there is no company contract)

- Use a reference snapshot for the models actually used in the demo, with `source_url` and download time stored.
- Label them "Reference price (estimated)" everywhere.
- Do not invent prices. If a price is unknown, show "unknown".

## 4. Open questions (all [PM DECISION])

1. Cached/reasoning token pricing in the first version? (Decided, see 4.1 #1)
2. Manual sync only, or scheduled sync too? (Decided: manual only, see 4.1 #2)
3. Rounding and decimal places? (Decided: store 12, display 4, see 4.1 #6)
4. Single currency or multi-currency? (Decided, see 4.1 #7)
5. Track subscription/quota usage in the first version? (Decided, see 4.1 #3)
6. Pre-request cost blocking or warning in scope? (Decided, see 4.1 #4)
7. Which roles besides Admin may view or edit prices in price management? (Decided: Admin only, see 4.1 #5)
8. Which reference source is available first? (Decided: LiteLLM is optional. See sections 3.3 and 3.6 and PR-06 for explicit switching.)
9. When should the built-in Gemini prices be updated? (Deferred: Min and Jin discuss it at the end of January 2027, or sooner if real users start earlier. The code notes that the introductory prices end on 2026-12-31, so costs may be shown too low after that.)

### 4.1 v1 decision proposals (pending team decision)

Proposals only. Nothing here is decided until the team marks it "Decided" and updates the matching requirement.

| # | Decision | Where | Proposal for v1 | Status |
| --- | --- | --- | --- | --- |
| 1 | Cached/reasoning token pricing | PR-02 | Include `cached` and `reasoning` token pricing in v1, in addition to `input` and `output`. Details are still being drafted (nested counts such as `reasoning_tokens` must not be double-counted, see PR-02). | Decided |
| 2 | Manual or scheduled reference sync | PR-06 | Manual sync button only. | Decided |
| 3 | Track subscription/quota usage | PR-11 | Defer subscriptions and quotas. Support explicit Free tier with token tracking and no per-token cost. | Decided |
| 4 | Pre-request cost blocking or warning | 3.5 | Defer. Keep the existing budget check (HTTP `429` for Metered when `spent >= limit`). | Decided |
| 5 | Roles besides Admin for prices | PR-04, PR-06 | Only Admins can manage prices. | Decided |
| 6 | Rounding and decimal places | PR-08 | Preserve the full precision of each per-million rate. Store request costs to 12 decimal places and sum stored amounts before displaying costs to 4 decimal places. | Decided |
| 7 | Currency | PR-13 | USD only; store `currency` on every record. | Decided |
| 8 | Unknown pricing enforcement | PR-14 | (A) Block requests to any metered model that has no price, in every department. An unknown cost is never counted as free ($0). | Decided |
| 9 | Concurrent budget enforcement | PR-14 | (B) Best-effort post-request accounting. v1 may exceed the limit by at most the cost of requests already in flight; revisit reservation after v1. | Decided |
| 10 | Budget validation failure | PR-14 | (A) Fail closed (HTTP `503`) for departments with an active budget; departments without a budget are unaffected. | Decided |

## 5. Change log

| Date | Change | By |
| --- | --- | --- |
| 2026-12-15 | Initial draft with overview and scope filled in | PM / Antigravity |
| 2026-12-16 | v0.2: added current implementation status, versioning/audit links, token normalization, and budget/concurrency PM decisions | PM / Antigravity |
| 2026-12-20 | v0.2 update: align ownership and edit policy with `AGENTS.md` v0.4 (team decides; no per-agent roles); add v1 decision table (section 4.1); decided #1, #4, #6, #7, #8, #9, #10 and updated PR-02, PR-08, PR-13, PR-14, section 3.5 | Min |
| 2026-12-27 | v0.2.1: updated the implementation status (section 3.0), PR-14 risk notes, and the overview and scope to match version 0.4.0; no requirement or decision changed | Min |
| 2026-12-28 | v0.2.2 draft: update PR-08 and section 4.1 #6 to propose 10 vs 12 stored decimals, preserve `price_per_1M` precision, and sum from stored values before 4-decimal display rounding; note current 8-decimal code baseline in section 3.0 | Min |
| 2026-12-28 | v0.2.3: saved-chat rule decided by the team (section 2); updated the status of missing token usage in section 3.0 and the PR-14 risk note to match the code; no pricing requirement or decision changed | Min / Jin |
| 2026-12-28 | v0.2.4: confirmed 12 decimal places for request costs and 4 for display (PR-08, section 4.1 #6) | Approved by Min |
| 2026-12-31 | v0.2.5: recorded Admin-only price management, manual sync with optional LiteLLM pricing, explicit source switching, individual review, missing models, first-sync token types and retirement of `prices.json` (#12, #18). | Min |
| 2027-01-01 | Updated the section 3.0 baseline to reflect request cost calculation, storage, aggregation, and display after #16. | Min / Codex |
| 2027-01-02 | v0.2.5: replaced the 50% highlight threshold with four colours for the size of a price change (PR-06, #18). | Min |
| 2027-01-02 | v0.2.5: added explicit Free tier billing and the budget exception (PR-11, PR-14, #41). Deferred subscription and quota tracking. | - |
| 2027-01-02 | v0.2.5: updated the section 3.0 baseline for exact price matching and reference price sync (#18), and noted cached and reasoning token prices as planned next (PR-02). No requirement changed. | - |
| 2027-01-02 | v0.2.5: added open question 9 about the built-in Gemini prices, moved here from `handoff.md`. No requirement changed. | - |
