# YantChat: the employees' app (v0.4.0)

Employees do not need the dashboard or any code. **YantChat** is what they use (the administrator uses **Yant Guard**). It shows the page **`/app`** (for example
`http://127.0.0.1:8000/app`) and create an account and sign in with their email.

## Only in the YantChat app
Employees chat in the **YantChat app** (`YantChat.exe` on Windows or `YantChat.app` on Apple Silicon Macs). The app window identifies itself to
the server, and the server answers the page, its files and its data (`/app`, `/app/static`, `/app/api`)
only to that window. A browser that opens `/app` sees a short page saying to use the YantChat app.

- This keeps employees in the app. It is **not a password**: the sign-in (and the API key, for scripts) is what protects the data, and a
  determined person could fake the header. The gateway API (`POST /api/gateway/request`) stays open to
  scripts that have a valid key, and the admin dashboard has its own sign-in.
- To allow browsers anyway (for testing), start the server with `YANTGUARD_APP_ONLY=false`.
- `YantChat.exe --browser` (or `YantGuard.exe --user --browser`) (local server only) switches the gate off for that run.
- If the employee window cannot open, YantChat exits. On macOS, check `yantguard.log` in the data folder.
- Rebuild with `scripts\build_desktop.bat` on Windows or `bash scripts/build_desktop.sh` on macOS.

> **Temporary (same-computer use):** for now YantChat can run on the same computer as Yant Guard. With no
> `server.txt` and no `--server`, `YantChat.exe` connects to the Yant Guard server on this computer
> (`http://127.0.0.1:8000`), so **open `YantGuard.exe` first**. TODO for later: when employees use their own
> computers, remove this fallback in `desktop/yantguard_desktop.py` (search "TEMPORARY") so a missing address is an
> error again, or add a first-run "server address" screen.

## Giving YantChat to employees

### macOS (Apple Silicon)

Give employees the complete `dist/YantChat.app` bundle from the [desktop build](../desktop/README.md).
Drag it to Applications. To connect to a company server, create the folder
`~/Library/Application Support/YantGuard/data/` if needed. Put the address supplied by
your administrator in a plain-text file named `server.txt` there. Use the base URL
without `/app`. Leave the contents of the signed bundle unchanged.

Alternatively, quit YantChat and run this once in Terminal. Replace the example with your server address.

```bash
open -a YantChat --args --server http://it-pc:8000
```

YantChat saves the address in the same `server.txt` file.
On later launches, double-click YantChat.app. Without a saved address, open YantGuard.app
first on the same Mac so YantChat can connect to `http://127.0.0.1:8000`.

### Windows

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
2. **Chat.** Pick a provider (only the ones the department may use; the model is shown, and free ones say "Free tier") and type a message
   (up to 4000 characters). Enter sends, Shift+Enter adds a line. Answers appear as chat bubbles with the
   tokens used, and follow-up questions remember the earlier messages. **New chat** starts over.
3. **See why something failed.** Blocked by the security filter, provider not allowed, budget used up,
   provider has no credit or is busy: each is shown in plain words, not as an HTTP code.
4. **My usage.** This month's requests, tokens, cost and blocked requests, and the latest 20 requests. In each successful request, a reported token count of zero is shown as 0. Missing or invalid counts are unknown. The provider must report both input and output counts for the gateway to calculate an estimated cost. Free tier requests show their tokens and "No per-token cost".
   The department's monthly budget is shown when the admin has set one. When it is used up, Free tier models still work.

**About the chat memory.** Conversations are saved, encrypted, on the company server (see "Saved chats"). The gateway takes one
text per request, so each question is sent together with the latest earlier messages, trimmed to fit
the prompt limit (`YANTGUARD_MAX_PROMPT`, 12000 characters by default). Longer chats therefore cost more tokens, and the security filter checks the whole text,
so a blocked message needs New chat or an edit.

## What a user cannot see
Other users, other departments, provider keys or addresses, other departments' budgets, admin settings.
Nobody else can open their saved chats, and the request log holds no message text.

## How it works
- `GET /app/api/me` and `GET /app/api/usage` read the key from the `X-API-Key` header and return only that
  user's data.
- Questions go to the normal `POST /api/gateway/request`, so the permission, budget and security-filter
  checks are the same as for any other client.
- Same strict Content-Security-Policy as the dashboard (no inline scripts or styles).
- Admins: allow providers for the department. People ask for accounts themselves; approve them under
  **People > Waiting for approval** (choose the department, press Approve). For someone who already exists,
  open their line in People and press **Set up sign-in**, or **Reset password** when they forgot it. Yant Guard makes the
  password and shows it once, inside a message the admin can copy.
- Sign-up on/off and the only accepted email domain are set in the dashboard: **Settings**, Sign-ups. They work at once.
  Until they are saved there, `YANTGUARD_SIGNUP` and `YANTGUARD_SIGNUP_DOMAIN` in `.env` apply; after that `.env` is ignored for both.
- Passwords are stored only as salted PBKDF2 hashes. A sign-in session is a random token (`ygs_...`) that is
  stored hashed and accepted in the `X-API-Key` header, so the permission, budget and security-filter checks
  are the same as for API keys. API keys still work for scripts.

## In the Windows desktop app
Employees use **YantChat** (`YantChat.exe`, built next to `YantGuard.exe`). Put `server.txt` with the server address next to it,
or start it once with `YantChat.exe --server http://it-pc:8000` (the address is remembered).
The administrator shares the server with `YantGuard.exe --share`; from other computers only `/app` and the
gateway answer, never the admin dashboard. See `desktop/README.md`.

## The chat screen
YantChat looks like a modern chat app: a sidebar (New chat, Chat / My usage, provider and model, theme and sign out)
and a centred conversation. Answers are formatted (headings, lists, tables, code blocks with a Copy button), there is
a typing indicator, a welcome screen with example prompts, and a dark / light theme that is remembered.
Answers are built from text only (never HTML), so a reply cannot run anything. Links are shown as text.

### Saved chats
Every answered question is saved on the company server (SQLite, `chats` and `chat_messages` tables), so chats survive
closing the app and signing out. The sidebar lists them by day (Today, Yesterday, Previous 7 days, Earlier), with search,
inline rename (pencil) and delete (bin, click twice to confirm). Opening an old chat continues the conversation.

- **Only the owner can read a chat.** Every query filters by the signed-in person; another person's chat id answers "not found".
  The admin dashboard has no screen for chat text.
- **Encrypted.** Titles, questions and answers are encrypted with the same key as the provider API keys (`secret.key` next to
  the database, or `YANTGUARD_SECRET_KEY`). A copy of the database alone cannot be read; someone with both files can read it.
  Who wrote a chat, when, the AI model and the token count are not encrypted.
- **Without the key the chats cannot be recovered.** Back up `secret.key` together with the database. A chat whose key is
  missing is listed as "Locked chat" and cannot be opened.
- Chats saved by an older version are encrypted once, when the new version first starts. Older versions cannot read them after that.
- Limits: 200 chats per person (the least recently used are dropped first) and 400 messages per chat.
- **Masked before saving.** Questions and titles (also a new name) go through the security filter first, with the
  administrator's rules, so a reopened chat shows `[EMAIL]` instead of the address. Values of "block" rules are hidden too,
  and this also happens when the filter is switched off with `YANTGUARD_FILTER=false`. If the filter fails, the chat is not
  saved and the page says so. AI answers are saved as they are. The filter only knows its patterns and rules: names of
  people and places are not recognised. Chats saved by an older version are not masked afterwards.
- **Deleted after 30 days without a new message**, for everybody, when the server starts and when somebody loads their chat
  list. Opening or renaming a chat does not restart the 30 days; a new message does. A deleted chat cannot be recovered,
  except from a backup.
- **The page says so in time:** a pop-up with the first message of every new chat, and from 7 days before the end a label in
  the list ("Deletes in 3 days") and a note at the top. Both numbers are in `app/governance/chats.py` (`KEEP_DAYS`, `WARN_DAYS`).
- Endpoints: `GET /app/api/chats`, `GET /app/api/chats/{id}`, `POST /app/api/chats/save`,
  `POST /app/api/chats/{id}/rename`, `POST /app/api/chats/{id}/delete`.

### More controls while chatting
- **Stop** - while waiting, the send button becomes a square. Pressing it (or Esc) stops the page waiting, removes the
  pending message and puts the text back in the box. The provider may still finish and bill that request.
- **Regenerate** and **Edit last message** - replace the last question and answer. The old pair stays dimmed until the new
  answer arrives, then it is replaced in the saved chat too (`replace_last` on `POST /app/api/chats/save`).
- **Older messages notice** - the chat sends recent messages to the AI as context, up to the gateway prompt limit
  (`YANTGUARD_MAX_PROMPT`, default 12000 characters, allowed 500-100000). When earlier messages no longer fit, a note says so.
- **Hidden before sending** - when the security filter masks emails, phone numbers or IDs, the answer shows what was hidden
  (from the `X-Security-Filter` header). The counts can include lines from earlier messages sent as context.
- **My account** - change password (`POST /app/api/password`: needs the current password, ends the person's other
  sign-ins, 5 wrong tries per 5 minutes) and **Delete all my chats** (click twice; `POST /app/api/chats/delete-all`).
  There is no e-mail reset: "Forgot password?" tells the person to ask the administrator, who sets a new one.

Not yet built: streaming replies (answers still appear all at once) and file attachments.
