# Architecture

## Request flow

```
Client / desktop app
        │  POST /api/gateway/request   (X-API-Key header)
        ▼
RequestLogMiddleware  (app/governance/request_log.py)
   1. authenticate the key            → 401 if invalid
   2. check department → provider     → 403 if not allowed
   3. forward to the gateway route    (app/gateway/routes.py, Gemini / Groq clients)
   4. write one row to the request log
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
| `app/governance/users.py` | Departments, heads of department, users, API keys, provider permissions |
| `app/governance/projects.py` | Projects and their members |
| `app/governance/shared.py` | Shared results: who can share, approve, open and remove; masked and encrypted |
| `app/governance/providers.py` | AI providers and their encrypted API keys (added in the dashboard) |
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
| `requests` | One row per gateway request: user, provider, model, tokens, status, latency |
| `chats`, `chat_messages` | Saved YantChat conversations; titles, questions and answers are encrypted |

Raw API keys are never stored, and the request log never holds message text. YantChat's saved chats do hold it:
questions and titles after the security filter masked them, all encrypted with `secret.key` (next to the database),
shown only to their owner, and deleted 30 days after the last message.

## Next

Cost per request (price table), budgets and alerts, security filter with audit log,
token optimization, memory system.
