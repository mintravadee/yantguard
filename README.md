# Yant Guard

Yant Guard is an AI governance gateway (Senior Project I) for Gemini, Groq, and OpenAI-compatible providers (including OpenAI, Mistral AI, DeepSeek, Together AI, OpenRouter, Meta (Muse), custom OpenAI-compatible APIs, and local servers such as LM Studio). It uses department-level permissions and employee API keys to control access, tracks usage and costs, enforces monthly budgets, and can mask or block sensitive information in prompts. Administrators manage these settings in the built-in dashboard.

## Setup

Run these commands from the repository root. The project recommends Python 3.11. Configure provider API keys in the dashboard on the **Providers** page after starting the gateway. Keep the optional `.env` file out of Git and restart the gateway after changing settings in that file (such as `YANTGUARD_REQUIRE_KEY` or `GEMINI_TIMEOUT_SECONDS`; provider keys in `.env` are ignored by default unless `YANTGUARD_ALLOW_ENV_KEYS=true`).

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

The `requirements` folder contains `base.txt` for shared dependencies, `macos.txt` for macOS, and `dev.txt` for development tools. On Windows, install `requirements/base.txt` and start the gateway with the Uvicorn command above. The Windows launcher scripts need updating before they can be used.

## Send your first request

1. Open the [dashboard](http://127.0.0.1:8000/dashboard) and create the administrator account on first visit.
2. On the **Providers** page, configure Gemini, Groq, or any OpenAI-compatible provider:
   - **Key loading & auto-detection**: Select a provider preset or paste an API key directly (keys starting with `AIza`, `gsk_`, or `sk-or-` select Gemini, Groq, or OpenRouter automatically), then click **Load models** to verify the key and fetch available models. When editing an existing provider, leave the key field empty to keep the saved key and still load models.
   - **Model selection and pricing.** Choose a model from the loaded list or type a model name. Enter both input and output prices per million tokens, or leave both blank.
   - **Saving & testing**: Click **Save and test** to save the configuration and send a test request, or use **Test** on any saved provider row at any time.
   - **Custom providers**: Choose **Other (OpenAI-compatible API)** and enter a custom name, `https://` base URL, API key, and model name. If you change a custom provider’s base URL later, enter its API key again.
   - **Optional local providers.** If you serve models locally, choose the **Local model** preset and enter the base URL your server uses for its `/chat/completions` endpoint. `http://` is allowed for loopback addresses such as `localhost` and `127.0.0.1`. You can leave the API key blank.
   - **Security & live updates**: Provider keys are stored encrypted (Fernet) in SQLite and are never shown again (only the last 4 characters are displayed). Changes saved in the dashboard take effect on the next request without restarting the gateway. See [Provider setup](docs/PROVIDERS.md).
3. On the **People** page, create a department and a user, issue an API key for the user, and allow the department to use a configured provider. Provider access is denied by default.
4. Open the [API docs](http://127.0.0.1:8000/docs), select **Authorize**, and enter the user's Yant Guard API key. Try `POST /api/gateway/request` with the following JSON, replacing `"groq"` with the provider identifier shown in parentheses in the dashboard’s **AI providers** table (for example, `"gemini"`, `"openai"`, a custom provider name, or `"openai-2"` if you added a second account).

```json
{"provider": "groq", "prompt": "Say hello in one short sentence."}
```

The gateway checks the `X-API-Key` header, department permissions, monthly budget, and prompt security rules before sending a request to the provider. The request log records metadata such as status, latency, and token usage. It does not store prompt text.

Prices are versioned by provider and model. Dashboard saves and `data/prices.json` imports preserve previous rates. Use provider-scoped file entries for independent rates. See [versioned pricing](docs/PRICING_VERSIONS.md) for the file format, legacy mapping, and migration rollback.

Gemini, Groq, and OpenAI-compatible generation requests have a 45-second deadline, including 3 seconds reserved for cleanup. Each attempt defaults to 20 seconds. The gateway retries once after a connection setup failure or HTTP 500, 502, or 503 when enough time remains. Read timeouts and rate limits are never retried. To override Gemini’s per-attempt timeout, set `GEMINI_TIMEOUT_SECONDS` in `.env` to a value greater than 0 and at most 42.

## Desktop and administration

The desktop app starts its own local gateway and displays the dashboard in a window. See [desktop setup](desktop/README.md) for instructions on running from source and packaging for Windows and macOS. Both builds include YantGuard for administrators and YantChat for employees. The macOS build targets Apple Silicon.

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
| `app/gateway/` | Gateway endpoint, schemas, and Gemini, Groq, and OpenAI-compatible clients |
| `app/governance/` | SQLite storage, users and API keys, permissions, budgets, prompt filtering, and logs |
| `app/dashboard/` | Dashboard API and browser interface |
| `desktop/` | Desktop entry point and PyInstaller recipe for YantGuard and YantChat on Windows and macOS |
| `requirements/` | Shared and macOS dependency lists |
| `scripts/` | Launchers and administration tools |
| `tests/` | Automated tests |
| `data/` | Local runtime data, ignored by Git |

See the [architecture notes](docs/ARCHITECTURE.md) for the design and roadmap.

## YantChat for employees

Employees can sign in to YantChat to chat and view their own usage. See the [desktop setup guide](desktop/README.md) and [YantChat user guide](docs/USER_PAGE.md).
