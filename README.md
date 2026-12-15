# Yant Guard

Yant Guard is an AI governance gateway (Senior Project I) for Gemini and Groq. It uses department-level permissions and employee API keys to control access, tracks usage and costs, enforces monthly budgets, and can mask or block sensitive information in prompts. Administrators manage these settings in the built-in dashboard.

## Setup

Run these commands from the repository root. The project recommends Python 3.11. Configure provider API keys in the dashboard after starting the gateway. Keep the optional `.env` file out of Git and restart the gateway after changing settings in that file.

### macOS

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements/macos.txt
cp -n .env.example .env
```

After editing `.env`, start the gateway:

```bash
bash scripts/run_gateway.sh --reload
```

`requirements/macos.txt` includes the shared dependencies and adds `uvloop`. The launcher uses `.venv/bin/python` and forwards arguments to Uvicorn.

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements/base.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

After editing `.env`, start the gateway:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Use the commands above for gateway setup. The existing `scripts\run_gateway.bat` and `scripts\run_gateway.ps1` still reference the removed root-level `requirements.txt`.

## Send your first request

1. Open the [dashboard](http://127.0.0.1:8000/dashboard) and create the administrator account on first visit.
2. Under **Manage → AI providers**, add Gemini or Groq with its provider API key and choose a model. If you previously used `.env` for provider keys, enter them here. See [Provider setup](docs/PROVIDERS.md).
3. In **Manage**, create a department and a user, issue an API key for the user, and allow the department to use a configured provider. Provider access is denied by default.
4. Open the [API docs](http://127.0.0.1:8000/docs), select **Authorize**, and enter the user's Yant Guard API key. Try `POST /api/gateway/request` with the following JSON. Use `gemini` instead of `groq` if you configured Gemini.

```json
{"provider": "groq", "prompt": "Say hello in one short sentence."}
```

The gateway checks the `X-API-Key` header, department permissions, monthly budget, and prompt security rules before sending a request to the provider. The request log records metadata such as status, latency, and token usage. It does not store prompt text.

Change keys and models in the Dashboard. Changes apply to the next request without restarting. If you change a custom provider’s base URL, enter its key again. A local server can use an empty key. Dashboard prices apply to the selected provider and model. Model overrides in `data/prices.json` remain global.

Gemini, Groq, and OpenAI-compatible generation requests have a 45-second deadline, including 3 seconds reserved for cleanup. Each attempt defaults to 20 seconds. The gateway retries once after a connection setup failure or HTTP 500, 502, or 503 when enough time remains. Read timeouts and rate limits are never retried. To override Gemini’s per-attempt timeout, set `GEMINI_TIMEOUT_SECONDS` in `.env` to a value greater than 0 and at most 42.

## Desktop and administration

The desktop app starts its own local gateway and displays the dashboard in a window. See [desktop setup and Windows packaging](desktop/README.md).

For terminal administration, run `.venv/bin/python scripts/admin_menu.py` on macOS or `scripts\admin.bat` on Windows after creating the virtual environment.

## Tests

```bash
# macOS
.venv/bin/python -m pytest -q
```

```powershell
# Windows
.\.venv\Scripts\python.exe -m pytest -q
```

## Project layout

| Path | Contents |
| --- | --- |
| `app/gateway/` | Gateway endpoint, schemas, and Gemini and Groq clients |
| `app/governance/` | SQLite storage, users and API keys, permissions, budgets, prompt filtering, and logs |
| `app/dashboard/` | Dashboard API and browser interface |
| `desktop/` | Desktop entry point and Windows PyInstaller recipe |
| `requirements/` | Shared and macOS dependency lists |
| `scripts/` | Launchers and administration tools |
| `tests/` | Automated tests |
| `data/` | Local runtime data, ignored by Git |

See the [architecture notes](docs/ARCHITECTURE.md) for the design and roadmap.
