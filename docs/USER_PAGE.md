# YantChat: the employees' app (v0.5.0)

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
4. **My usage.** This month's requests, tokens, cost and blocked requests, and the latest 20 requests. In each successful request, a reported token count of zero is shown as 0. Missing or invalid counts are unknown. The provider must report both input and output counts for the gateway to calculate an estimated cost.
   The department's monthly budget is shown when the admin has set one.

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

## In the desktop app
Employees use **YantChat** (`YantChat.exe`, built next to `YantGuard.exe`). Put `server.txt` with the server address next to it,
or start it once with `YantChat.exe --server http://it-pc:8000` (the address is remembered).
The administrator shares the server with `YantGuard.exe --share`; from other computers only `/app` and the
gateway answer, never the admin dashboard. See `desktop/README.md`.

## The chat screen
YantChat looks like a modern chat app: a sidebar (New chat, Chat / My usage, provider and model, theme and sign out)
and a centred conversation. Answers are formatted (headings, lists, tables, code blocks with a Copy button), there is
a typing indicator, a welcome screen with example prompts, and a dark / light theme that is remembered.
Answers are built from text only (never HTML), so a reply cannot run anything. Links are shown as text.

### Shared results
- **Share** under a saved answer (only for members of a project): the person picks a project, checks the text and can change the title. Only that question and answer are shared, never the rest of the chat.
- **The preview is exactly what is shared.** Title, question and answer go through the security filter first, so private data is already replaced, for example by `[EMAIL]`. When the filter would hide something else by the time they press Share, they must look again. When the filter fails, nothing is shared.
- **Approval.** A head of the project's department (in YantChat) or an admin (in the dashboard) approves or rejects. Nobody approves their own result as a head.

| Status | Who can open it |
|---|---|
| Waiting | The author, heads of the project's department, admins |
| Approved | Also every active member of the project |
| Rejected | Only the author, with the reason |

- Somebody who leaves the project or is turned off loses access at once; what they shared stays, with their name. Authors can always open and remove their own results. A head or an admin can remove an approved one.
- **Use in my chat** (on an approved result) starts a new private chat with a copy of that question and answer. The chat says "Based on a result by ..." and shows the copy as "Shared by ...". The AI gets it as earlier context, up to the gateway's prompt limit; a longer result is not sent and the page says so.
- The copied answer cannot be shared again as one's own. A new answer from that chat can be shared, and then shows whose result it is based on.
- The copy belongs to the person who made it and is deleted like any saved chat (30 days). It stays when the shared result is removed or they leave the project.
- Shared results are encrypted like saved chats and stay until they are removed; the 30 days of saved chats do not apply. Deleting the chat does not remove them. Backups made earlier still contain a removed result.
- **The author is told.** The red number on Shared also counts decisions the author has not seen; the result is marked "New". The page asks the server once a minute.
- The Share window warns when a text is too long to be sent to the AI by "Use in my chat" (about 12,000 characters).
- Limits: answers up to 20,000 characters, 500 waiting and approved results per project. The activity log keeps the project and who decided, never a title or text.
- The text is taken from the person's saved chat. That chat is written by the YantChat page, so it shows what the author saved; it is not proof of what the AI said.
- Endpoints: `GET /app/api/shared`, `GET .../preview/{message_id}`, `POST .../seen`, `GET .../{id}`, `POST /app/api/shared`, `POST .../{id}/decide`, `POST .../{id}/use`, `POST .../{id}/remove`. Rules: `app/governance/shared.py`.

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
