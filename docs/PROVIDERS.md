# AI providers (v0.2)

Each company uses its own AI accounts. An admin adds them in the dashboard: **Manage > AI providers**.
No file editing and no restart.

## Add a provider

1. Open the dashboard (`/dashboard`), tab **Manage**, section **AI providers**.
2. Pick the provider (or just paste the key: keys starting `AIza`, `gsk_` or `sk-or-` select Gemini, Groq or OpenRouter for you).
3. Paste the **API key** and press **Check key and load models**. Yant Guard asks the provider which models
   the key can use and fills the model list. Pick one, or type a name if the list is empty.
4. Press **Save and test**. It saves the provider and sends one tiny request, then says in plain words
   what happened (connected, key rejected, no credit, model not found, provider busy, ...).
5. Allow the provider for departments in the table below it.

Editing a provider: leave the key box empty to keep the saved key; the model list still loads with it.

| Choice | What it is |
|---|---|
| Google Gemini, Groq | Built in (their own client code). Only keys saved here are used. `GEMINI_API_KEY` and `GROQ_API_KEY` in `.env` are ignored. |
| OpenAI, Mistral AI, DeepSeek, Together AI, OpenRouter | Any service with an OpenAI-style `/chat/completions` API. |
| Local model (Ollama, LM Studio) | Runs on the same computer. No API key needed. `http://` is allowed only for this. |
| Other (OpenAI-compatible API) | Enter your own name, base URL and model. |

**Prices (optional).** Enter the price per 1M input and output tokens so cost, budgets and the
dashboard work for models Yant Guard does not know. Leave both empty to show no cost.

## How keys are protected

- Keys are encrypted (Fernet) in the database. The encryption key is the file `secret.key` next to
  `yantguard.db` (or the environment variable `YANTGUARD_SECRET_KEY`).
- The dashboard shows only the last 4 characters, never the full key. Keys are not written to logs,
  the admin activity list or error messages.
- **Back up `secret.key` together with the database.** Without it the saved keys cannot be read and
  must be entered again. Anyone who can read both files can read the keys, so protect the data folder.

## Adding a provider in code

Providers with an OpenAI-style API need no code. For a different API, add a client like
`app/gateway/groq_client.py` (it returns `provider`, `model`, `answer`, `usage`), choose its name in
`providers.BUILTIN`, and map its errors in `app/gateway/routes.py`.
