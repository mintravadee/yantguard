# YantChat: the employees' app (v0.3.0)

Employees do not need the dashboard or any code. **YantChat** is what they use (the administrator uses **Yant Guard**). It shows the page **`/app`** (for example
`http://127.0.0.1:8000/app`) and create an account and sign in with their email.

## Only in the YantChat app
Employees chat in the **YantChat app** (`YantChat.exe`), not in a web browser. The app window identifies itself to
the server, and the server answers the page, its files and its data (`/app`, `/app/static`, `/app/api`)
only to that window. A browser that opens `/app` sees a short page saying to use the YantChat app.

- This keeps employees in the app. It is **not a password**: the sign-in (and the API key, for scripts) is what protects the data, and a
  determined person could fake the header. The gateway API (`POST /api/gateway/request`) stays open to
  scripts that have a valid key, and the admin dashboard has its own sign-in.
- To allow browsers anyway (for testing), start the server with `YANTGUARD_APP_ONLY=false`.
- `YantChat.exe --browser` (or `YantGuard.exe --user --browser`) (local server only) switches the gate off for that run.
- If the app window cannot open (missing WebView2), user mode shows an error instead of opening a browser.
- After updating, rebuild the app (`scripts\build_desktop.bat`) so employees get the new window.

> **Temporary (same-computer use):** for now YantChat can run on the same computer as Yant Guard. With no
> `server.txt` and no `--server`, `YantChat.exe` connects to the Yant Guard server on this computer
> (`http://127.0.0.1:8000`), so **open `YantGuard.exe` first**. TODO for later: when employees use their own
> computers, remove this fallback in `desktop/yantguard_desktop.py` (search "TEMPORARY") so a missing address is an
> error again, or add a first-run "server address" screen.

## Giving YantChat to employees
`scripts\build_desktop.bat` makes both programs in `dist\YantGuard\`: `YantGuard.exe` (administrator) and
`YantChat.exe` (employees). Copy the folder to the employees' computers, and before that put a file
**`server.txt`** next to `YantChat.exe` containing the server address, for example `http://192.168.1.20:8000`.
YantChat reads it, remembers it, and never starts a server of its own. (Temporary: with no address it uses the Yant Guard server on the same computer, see the note above.)
From source: `scripts\run_user.bat --server http://it-pc:8000`.

## What a user can do
1. **Create an account and sign in with email.** First time: **Create an account** (name, email, password of
   at least 8 characters). An administrator approves the request and picks the department, then the
   employee signs in with email + password. A sign-in lasts 12 hours, stays in the app window only and
   ends on Sign out. Wrong passwords are rate limited (5 per email, then a short wait).
2. **Chat.** Pick a provider (only the ones the department may use; the model is shown) and type a message
   (up to 4000 characters). Enter sends, Shift+Enter adds a line. Answers appear as chat bubbles with the
   tokens used, and follow-up questions remember the earlier messages. **New chat** starts over.
3. **See why something failed.** Blocked by the security filter, provider not allowed, budget used up,
   provider has no credit or is busy: each is shown in plain words, not as an HTTP code.
4. **My usage.** This month's requests, tokens, cost and blocked requests, and the latest 20 requests.
   The department's monthly budget is shown when the admin has set one.

**About the chat memory.** The conversation exists only in the browser tab: nothing is stored on the server
(prompt text is never saved), and it is gone when the tab is closed or on New chat. The gateway takes one
text per request, so each question is sent together with the latest earlier messages, trimmed to fit
4000 characters. Longer chats therefore cost more tokens, and the security filter checks the whole text,
so a blocked message needs New chat or an edit.

## What a user cannot see
Other users, other departments, provider keys or addresses, other departments' budgets, admin settings.
Prompt text is never stored, so it cannot be shown back either.

## How it works
- `GET /app/api/me` and `GET /app/api/usage` read the key from the `X-API-Key` header and return only that
  user's data.
- Questions go to the normal `POST /api/gateway/request`, so the permission, budget and security-filter
  checks are the same as for any other client.
- Same strict Content-Security-Policy as the dashboard (no inline scripts or styles).
- Admins: allow providers for the department. People ask for accounts themselves; approve them under
  **Manage > Sign-up requests** (choose the department, press Approve). For someone who already exists,
  use **Email login for an existing user** to set an email and a password (also how to reset a forgotten one).
- Settings (environment variables on the server): `YANTGUARD_SIGNUP=false` switches self sign-up off;
  `YANTGUARD_SIGNUP_DOMAIN=company.com` accepts only that email domain.
- Passwords are stored only as salted PBKDF2 hashes. A sign-in session is a random token (`ygs_...`) that is
  stored hashed and accepted in the `X-API-Key` header, so the permission, budget and security-filter checks
  are the same as for API keys. API keys still work for scripts.

## In the desktop app
Employees use **YantChat** (`YantChat.exe`, built next to `YantGuard.exe`). Put `server.txt` with the server address next to it,
or start it once with `YantChat.exe --server http://it-pc:8000` (the address is remembered).
The administrator shares the server with `YantGuard.exe --share`; from other computers only `/app` and the
gateway answer, never the admin dashboard. See `desktop/README.md`.
