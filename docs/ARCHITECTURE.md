# Architecture

## Request flow

```
Client / desktop app
        │  POST /api/gateway/request   (X-API-Key header)
        ▼
RequestLogMiddleware  (app/governance/request_log.py)
   1. authenticate the key            → 401 if invalid
   2. check department → provider     → 403 if not allowed
   3. read the monthly budget         → 503 if it cannot be checked
   4. check billing mode and price    → metered: 429 if the budget is used up, 403 if there is no price
                                        Free tier: neither applies
   5. security filter                 → 400 if blocked; other sensitive data is masked
   6. forward to the gateway route    (app/gateway/routes.py, Gemini / Groq clients)
   7. write one row to the request log (refused requests too)
        ▼
External AI provider
```

The governance layer wraps the gateway routes, so the provider code and the
governance code can be developed independently.

## Packages

| Path | Responsibility |
|---|---|
| `app/gateway/` | Provider clients, request and response schemas, error mapping |
| `app/governance/db.py` | SQLite connection and schema |
| `app/governance/users.py` | Departments, users, API keys, provider permissions |
| `app/governance/providers.py` | AI providers and their encrypted API keys (added in the dashboard) |
| `app/governance/pricing.py`, `pricing_versions.py` | Request cost, and the stored price versions behind it |
| `app/governance/pricing_litellm.py`, `pricing_sync.py`, `pricing_staging.py` | Price sync: download LiteLLM's list, check and compare it, and keep it for an admin's decision |
| `app/gateway/openai_compat.py` | One adapter for any OpenAI-style API (OpenAI, Mistral, DeepSeek, local Ollama, ...) |
| `app/governance/request_log.py` | Middleware: key check, permission check, logging |
| `scripts/` | Launchers and admin tools |
| `app/dashboard/` | Usage and cost dashboard served by the gateway at `/dashboard` (plain HTML/JS, no extra server) |
| `app/governance/backup.py` | Backup of the database and its key file (dashboard, Settings) |
| `app/governance/accounts.py` | Employee sign-up, admin approval, email + password sign-in and session tokens |
| `app/governance/chats.py` | Saved chats per employee (list, open, save, rename, delete); owner-only, with size limits; masks before saving and deletes chats 30 days after their last message |
| `app/userapp/` | User page served at `/app`: an employee signs in with their API key, asks questions and sees their own usage (plain HTML/JS) |
| `desktop/` | Desktop app: starts the gateway and shows the dashboard in a window (pywebview); PyInstaller recipe |

## Data (SQLite, `data/yantguard.db`)

| Table | Purpose |
|---|---|
| `departments`, `users` | Who may use the gateway |
| `api_keys` | Hashed keys (SHA-256), prefix for display, revoked flag |
| `department_providers` | Which providers a department may use (default deny) |
| `providers` | Providers the company set up: base URL, model, encrypted API key, optional prices |
| `free_tier_models` | The model of a provider that an admin set to Free tier. No row means Metered |
| `model_pricing_versions` | Every price of a provider's model with its start and end time; old prices are never changed |
| `pricing_syncs`, `pricing_sync_items` | Each price sync (source, time, admin) and its prices waiting for a decision; never used as live prices |
| `pricing_kept` | Models an admin keeps using although the list has no usable price |
| `requests` | One row per gateway request: user, provider, model, tokens, billing mode, cost, status, latency |
| `chats`, `chat_messages` | Saved YantChat conversations; titles, questions and answers are encrypted |

Raw API keys are never stored, and the request log never holds message text. YantChat's saved chats do hold it:
questions and titles after the security filter masked them, all encrypted with `secret.key` (next to the database),
shown only to their owner, and deleted 30 days after the last message.

## Next

Cached and reasoning token prices, token optimization, memory system.
