# AI providers (v0.2)

Each company uses its own AI accounts. An admin adds them in the dashboard: **Providers**.
No file editing and no restart.

## Add a provider

1. Open the dashboard (`/dashboard`), page **Providers**, and press **+ Add provider**.
2. Choose the provider and paste its **API key**. Yant Guard asks the provider which models the key can use.
3. Pick the **model** and the **billing mode**, and check the price (filled in when it is known).
4. Tick the **departments** that may use it and finish. Yant Guard saves it and sends one tiny request, then says
   in plain words what happened (connected, key rejected, no credit, model not found, provider busy, ...).

Editing a provider: leave the key box empty to keep the saved key; the model list still loads with it.

| Choice | What it is |
|---|---|
| Google Gemini, Groq | Built in (their own client code). Only keys saved here are used. `GEMINI_API_KEY` and `GROQ_API_KEY` in `.env` are ignored. |
| OpenAI, Mistral AI, DeepSeek, Together AI, OpenRouter | Any service with an OpenAI-style `/chat/completions` API. |
| Local model (Ollama, LM Studio) | Runs on the same computer. No API key needed. `http://` is allowed only for this. |
| Other (OpenAI-compatible API) | Enter your own name, base URL and model. |

**Billing mode and prices.**

- **Metered** (default): the provider charges per token. Enter the price per 1M input and output tokens when
  Yant Guard does not know it. Without a price, requests to the model are blocked (HTTP 403).
- **Free tier**: no price is needed. Tokens are recorded with "No per-token cost", nothing is added to department
  spending, and requests still work when the budget is used up.

Yant Guard cannot see the provider's bill. If a billed account is set to Free tier, its cost is not counted and not
stopped. To stay safe, use an API key from an account with no payment method, or set a spending limit at the
provider if it offers one.

**Synced prices (metered models).** Under **Model prices** on the Providers page, **Sync prices** downloads LiteLLM's
public price list and compares it with the prices in use. No price changes until you press **Apply LiteLLM price** on a
line. **Reject** keeps the price in use. The list is not official, so check the provider's own price page first. Only
Gemini, Groq, OpenAI, Mistral AI, DeepSeek, Together AI and OpenRouter at their own addresses can be synced. Enter other
prices by hand. See [Model prices](DASHBOARD.md#model-prices) for every button and the colours.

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
