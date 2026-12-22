# Desktop app

`yantguard_desktop.py` starts the gateway in the background (on port 8000, or a free
port if 8000 is taken) and shows the dashboard in its own window (pywebview).

| Command | What it does |
|---|---|
| `scripts\run_desktop.bat` | Run the desktop app from source (installs `pywebview` on first run) |
| `scripts\run_desktop.bat --browser` | Same, but open the normal browser instead of the app window |
| `scripts\run_desktop.bat --admin` | Admin menu (users, keys, budgets, security rules) |
| `scripts\build_desktop.bat` | Build `dist\YantGuard\YantGuard.exe` with PyInstaller (`yantguard.spec`) |

The packaged app keeps its database, log and settings in `%LOCALAPPDATA%\YantGuard\data`
(from source it is still `data\`). API keys are added in the dashboard (Manage > AI providers), not in a file.
An optional `.env` next to `YantGuard.exe` or in that folder can hold settings such as `GEMINI_MODEL`.
Log file: `yantguard.log` in the same folder.

Needs the Microsoft Edge WebView2 runtime (already part of Windows 10/11).
`YantGuard.exe --admin` opens the admin menu in a console window.

The first start asks you to create the administrator account in the window; after that you sign in
with it. Everything (users, keys, budgets, rules) can be managed in the **Manage** tab.

## For employees: YantChat (v0.3.0)

Employees use **YantChat** (`YantChat.exe`, built together with `YantGuard.exe`); the administrator uses
**Yant Guard**. YantChat is the same program in user mode only: they sign up and sign in with their email,
chat with AI and see their own usage, and never see the admin dashboard. It never starts a server; it connects to
the company server. The server refuses the chat page in a normal web browser (see `docs/USER_PAGE.md`;
`YANTGUARD_APP_ONLY=false` turns this off).

**Setting up an employee's computer:** copy `dist\YantGuard` there and put a file `server.txt` next to
`YantChat.exe` with the server address (for example `http://192.168.1.20:8000`). Then make a shortcut to `YantChat.exe`.

| Command | What it does |
|---|---|
| `YantChat.exe` | Start YantChat with the address from `server.txt` or the remembered one |
| `YantChat.exe --server http://it-pc:8000` | Same, with this address (it is remembered) |
| `scripts\run_user.bat --server http://it-pc:8000` | The same from source (no .exe needed) |

`YantGuard.exe --user` also works, for testing: with no address it starts a local server and opens the chat page.

> **Temporary (same-computer use):** for now YantChat can run on the same computer as Yant Guard. With no
> `server.txt` and no `--server`, `YantChat.exe` connects to the Yant Guard server on this computer
> (`http://127.0.0.1:8000`), so **open `YantGuard.exe` first**. TODO for later: when employees use their own
> computers, remove this fallback in `desktop/yantguard_desktop.py` (search "TEMPORARY") so a missing address is an
> error again, or add a first-run "server address" screen.

### For the administrator: sharing the server
On the computer that runs Yant Guard, start it with `YantGuard.exe --share` (or `scripts\run_desktop.bat --share`).
It prints the address to give to employees, for example `http://192.168.1.20:8000`.

- Only the user page (`/app`) and the gateway are reachable from other computers. The **admin dashboard answers
  only the computer that runs Yant Guard**.
- Sharing needs API keys, so it refuses to start if `YANTGUARD_REQUIRE_KEY=false`.
- It needs port 8000. Allow it once in the Windows firewall when Windows asks.
- Traffic on the company network is not encrypted. For use outside one trusted office network, put it behind HTTPS.

## Run from source on macOS

Follow the [platform setup](../README.md#setup), then run `.venv/bin/python desktop/yantguard_desktop.py` from the repository root.
