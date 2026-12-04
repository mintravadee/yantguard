# Yant Guard desktop app

The desktop app starts its own gateway on `127.0.0.1` and opens the dashboard in a pywebview window. It uses port 8000 when available and picks a free port if 8000 is occupied. On first use, create an administrator account. Use **Manage** to administer departments, users, API keys, permissions, budgets, and security rules.

## Run from source

Follow the [platform setup in the main README](../README.md#setup) to create `.venv`, install dependencies, and configure `.env`. The desktop app starts the gateway itself.

### macOS

From the repository root:

```bash
.venv/bin/python desktop/yantguard_desktop.py
```

### Windows (PowerShell)

From the repository root:

```powershell
.\scripts\run_desktop.bat
```

The Windows window uses the Microsoft Edge WebView2 Runtime. If pywebview cannot open a window, the app falls back to your default browser. Pass `--browser` to the platform command to open the browser directly or `--admin` to open the terminal admin menu.

From source, the app uses the repository's `data/` directory for its SQLite database and `yantguard.log` by default.

## Build a Windows executable

With the Windows virtual environment in place, run:

```powershell
.\scripts\build_desktop.bat
```

The build script uses `desktop/yantguard.spec` to produce `dist\YantGuard\YantGuard.exe`. Keep the build folder together when moving the executable. The repository's build script and packaging recipe target Windows.

The packaged Windows app stores its SQLite database and `yantguard.log` under `%LOCALAPPDATA%\YantGuard\data` by default. Put `.env` next to `YantGuard.exe` or in that data directory. Set `YANTGUARD_HOME` to override the app's home directory, which contains `data`. The executable also accepts `--browser` and `--admin`.
