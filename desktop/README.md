# Desktop app

`yantguard_desktop.py` starts the gateway in the background (on port 8000, or a free
port if 8000 is taken) and shows the dashboard in its own window (pywebview).

## Windows

| Command | What it does |
|---|---|
| `scripts\run_desktop.bat` | Run the desktop app from source (installs `pywebview` on first run) |
| `scripts\run_desktop.bat --browser` | Same, but open the normal browser instead of the app window |
| `scripts\run_desktop.bat --admin` | Admin menu (users, keys, budgets, security rules) |
| `scripts\build_desktop.bat` | Build `YantGuard.exe` and `YantChat.exe` in `dist\YantGuard\` |

The packaged app keeps its database, log and settings in `%LOCALAPPDATA%\YantGuard\data`
(from source it is still `data\`). API keys are added in the dashboard (Manage > AI providers), not in a file.
An optional `.env` next to `YantGuard.exe` or in that folder can hold settings such as `GEMINI_MODEL`.
Log file: `yantguard.log` in the same folder.

Needs the Microsoft Edge WebView2 runtime (already part of Windows 10/11).
`YantGuard.exe --admin` opens the admin menu in a console window.

The first start asks you to create the administrator account in the window; after that you sign in
with it. Everything (users, keys, budgets, rules) can be managed in the **Manage** tab.

## YantChat on Windows (v0.3.0)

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

## Build YantGuard.app and YantChat.app on macOS

This build packages both apps for Apple Silicon (arm64). The first
build targets macOS 11.0 or later, based on the executable and bundled native
libraries. We tested the local build on macOS 26.6.2. The oldest supported OS
still needs a clean-Mac launch test. This build does not support Intel Macs.

On the build Mac, install Apple's command line tools and the
[python.org Python 3.11 macOS universal2 installer](https://www.python.org/downloads/release/python-3119/).
Use Customize to deselect the shell profile updater and Unix command-line links.
From the repository root, run

```bash
bash scripts/build_desktop.sh
```

The script checks for native python.org Python 3.11, creates a local `.venv` if
needed, checks its interpreter, installs `requirements/macos.txt`, and builds
`dist/YantGuard.app` and `dist/YantChat.app`. Close both apps before rebuilding.
The script replaces existing build output without prompting and verifies both signatures.
Use a fresh worktree if your existing environment uses
another Python. Check the reported deployment target for each build because
dependencies can raise it. Distribute each complete `.app` bundle, for example
by compressing it in Finder. Employees need only `YantChat.app`.

## Open the standalone apps on macOS

Download and unzip the trusted build, drag the app to Applications, and
double-click it. Python and the repository are only needed on the build Mac.
This build has an ad hoc signature without Developer ID or notarization.
If macOS blocks the first launch because it cannot verify the developer,
confirm the copy came from the team, then go to **System Settings → Privacy &
Security → Open Anyway** and confirm **Open**. On older macOS versions, use
**System Preferences → Security & Privacy → General**.
[Apple's instructions](https://support.apple.com/en-us/102445)

### YantGuard.app for administrators

On first launch, create the administrator account in the Yant Guard window.
In Finder, use **Go → Go to Folder** and enter
`~/Library/Application Support/YantGuard/data/`. This folder holds
`yantguard.db`, `yantguard.log`, and `secret.key` when created. If the app
fails silently, check `yantguard.log`. The packaged app looks for optional
`.env` settings in this data folder first, then in its parent.
`YANTGUARD_HOME` overrides the app home.

### YantChat.app for employees

On the same Mac, open YantGuard.app first, then double-click YantChat.app.
With no configured address, YantChat connects to the gateway at `http://127.0.0.1:8000`.
It opens the employee page at `/app` and never starts its own gateway.

For a company server, follow the [YantChat setup instructions](../docs/USER_PAGE.md#macos-apple-silicon).
Keep `server.txt` in the user's data folder. Editing files inside the signed app can invalidate its signature.

### Release checks for #13

- Download the archived bundle on a clean Apple Silicon Mac without a developer
  Python installation. Test on the oldest target OS. Confirm the app's own
  window shows first-admin setup. A browser fallback fails the check. Verify
  the files above, complete setup with a test account, quit and reopen, and
  confirm the account persists. With the gateway running, open YantChat.app and
  confirm the employee sign-in screen appears in its own window.
- Jin should run `.\scripts\build_desktop.bat` on Windows, start
  `dist\YantGuard\YantGuard.exe`, then `dist\YantGuard\YantChat.exe`.
  Confirm the dashboard and employee chat both open after the shared packaging changes.
- Before distribution, decide how to keep the bundled Python 3.11 runtime
  current with security fixes beyond the python.org 3.11.9 installer.
