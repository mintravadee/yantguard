r"""Yant Guard (administrator) and YantChat (employees): one program, two names.

YantGuard.exe / YantGuard.app starts the gateway in the background and shows the dashboard in its own window (pywebview).
YantChat.exe / YantChat.app is the same program started as user mode only: it never starts a server, it connects to the
company server (address from --server, the data folder, or server.txt next to the Windows executable).
Run from source with scripts\run_desktop.bat, or build both with scripts\build_desktop.bat.

  YantGuard.exe --admin     opens the admin menu (users, keys, budgets, security rules)
  YantGuard.exe --browser   use the normal web browser instead of the app window
  YantGuard.exe --user      user mode: the page where employees ask AI with their API key
  YantGuard.exe --user --server http://it-pc:8000
                            user mode against the company server (the address is remembered)
  YantGuard.exe --share     admin computer: also let other computers on the network reach /app
"""
import logging
import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

# Make "import app" work when started from source (desktop/ is not the repo root).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.paths import app_home, data_dir, is_frozen, is_packaged_macos  # noqa: E402

TITLE = "Yant Guard"          # the admin app; user mode switches this to CHAT_TITLE
CHAT_TITLE = "YantChat"       # the employees' app
# The server's user page (/app) answers only requests that carry this word in the User-Agent.
USER_AGENT = "YantGuardDesktop/0.4.0"


def setup_logging() -> Path:
    """A windowed .exe has no console (stdout is None), so log to a file."""
    data_dir().mkdir(parents=True, exist_ok=True)
    log_file = data_dir() / "yantguard.log"
    logging.basicConfig(filename=log_file, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(log_file, "a", buffering=1, encoding="utf-8")
    return log_file


def load_env() -> None:
    """Read settings (not API keys) from the first nonempty .env file.

    The packaged macOS app checks only the data folder, then its parent (the app home).
    Source runs check the working directory before those folders. Other packaged builds
    check the executable folder, then the working directory, then those two folders.
    """
    from dotenv import load_dotenv
    candidates = [data_dir() / ".env", app_home() / ".env"]
    if not is_packaged_macos():
        candidates.insert(0, Path.cwd() / ".env")
        if is_frozen():
            candidates.insert(0, Path(sys.executable).parent / ".env")
    for path in candidates:
        if path.is_file() and path.stat().st_size > 0:
            load_dotenv(path)
            logging.info("Loaded settings from %s", path)
            return
    logging.info("No .env found (optional). API keys are added in the dashboard, under Manage > AI providers.")


def pick_port(preferred: int = 8000) -> int:
    for port in (preferred, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("No free network port.")


def start_server(port: int, host: str = "127.0.0.1"):
    import uvicorn

    from app.main import app
    config = uvicorn.Config(app, host=host, port=port, log_config=None, log_level="warning")
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, name="yantguard-server", daemon=True).start()
    return server


# ---------------------------------------------------------------- user mode: which server to use
def server_file() -> Path:
    return data_dir() / "server.txt"


def clean_server_url(text) -> "str | None":
    """'http://it-pc:8000/' -> 'http://it-pc:8000'. Only an address, no path, login or query."""
    try:
        parts = urlparse((text or "").strip())
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            return None
        if parts.path not in ("", "/") or parts.query or parts.fragment:
            return None
        return f"{parts.scheme}://{parts.netloc}"
    except ValueError:
        return None


def is_chat_app() -> bool:
    """Recognize the employee executable in YantChat.app or on Windows."""
    return is_frozen() and Path(sys.executable).stem.lower() == "yantchat"


def shipped_server_file() -> Path:
    """server.txt next to the program: the admin can put the company address there before handing the app out."""
    return (Path(sys.executable).parent if is_frozen() else app_home()) / "server.txt"


def saved_server() -> "str | None":
    # A signed macOS bundle must stay intact. Keep its server address in user data.
    candidates = (server_file(),) if is_packaged_macos() else (server_file(), shipped_server_file())
    for path in candidates:
        try:
            url = clean_server_url(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if url:
            return url
    return None


def save_server(url: str) -> None:
    data_dir().mkdir(parents=True, exist_ok=True)
    server_file().write_text(url + "\n", encoding="utf-8")


def lan_address(port: int) -> str:
    """The address other computers on the network can use (best guess)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))     # no packet is sent
            return f"http://{s.getsockname()[0]}:{port}"
    except OSError:
        return f"http://{socket.gethostname()}:{port}"


def wait_until_ready(port: int, timeout: float = 30.0, base: "str | None" = None) -> bool:
    base = base or f"http://127.0.0.1:{port}"
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base}/health", timeout=1) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def attach_console() -> None:
    """Give the windowed .exe a console window for --admin (Windows only)."""
    if sys.platform == "win32" and is_frozen():
        import ctypes
        ctypes.windll.kernel32.AllocConsole()
        sys.stdin = open("CONIN$", "r")
        sys.stdout = open("CONOUT$", "w", buffering=1)
        sys.stderr = sys.stdout


def show_error(message: str) -> None:
    logging.error(message)
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, message, TITLE, 0x10)
    else:
        print(message, file=sys.stderr)


def option(argv, name):
    """The value after --name, or None."""
    if name in argv:
        i = argv.index(name)
        return argv[i + 1] if i + 1 < len(argv) else ""
    return None


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--admin" in argv:
        if is_packaged_macos() and is_chat_app():
            return 1
        attach_console()
        load_env()
        from scripts import admin_menu
        code = admin_menu.main()
        if is_frozen():
            input("\nPress Enter to close this window.")
        return code

    log_file = setup_logging()
    user_mode = "--user" in argv or is_chat_app()
    if user_mode:
        global TITLE
        TITLE = CHAT_TITLE
    share = "--share" in argv
    remote = None
    if user_mode:
        given = option(argv, "--server")
        if given is not None:
            remote = clean_server_url(given)
            if remote is None:
                show_error("The server address is not valid. Use a form like http://it-pc:8000")
                return 1
            save_server(remote)
        else:
            remote = saved_server()

    if is_chat_app() and not remote:
        # TEMPORARY (same-computer use): with no company address, YantChat talks to the Yant Guard server that
        # is running on THIS computer (YantGuard.exe must be open). TODO: when employees use their own computers,
        # drop this fallback and require server.txt / --server again (or add a proper first-run "server address" screen).
        if wait_until_ready(8000, timeout=3):
            remote = "http://127.0.0.1:8000"
        else:
            if is_packaged_macos():
                show_error("Open YantGuard.app on this Mac first, then start YantChat.app again.\n"
                           f"For a company server, put its address in {server_file()}.")
            else:
                show_error("YantChat needs the Yant Guard server.\n"
                           "Open YantGuard.exe on this computer first, then start YantChat again.\n"
                           "(On another computer, put the server address in server.txt next to YantChat.exe.)")
            return 1

    server = None
    if remote:                      # user mode against the company server: nothing is started here
        if not wait_until_ready(0, timeout=8, base=remote):
            show_error(f"Could not reach the company server at {remote}.\n"
                       "Check that the server computer is on and that you are on the company network.")
            return 1
        url = f"{remote}/app"
    else:
        load_env()
        if user_mode and "--browser" in argv:
            os.environ["YANTGUARD_APP_ONLY"] = "false"   # this local server only: you asked for a browser
        host = "127.0.0.1"
        if share:
            if os.getenv("YANTGUARD_REQUIRE_KEY", "true").strip().lower() in ("0", "false", "no"):
                show_error("Sharing needs API keys. Remove YANTGUARD_REQUIRE_KEY=false from .env first.")
                return 1
            host = "0.0.0.0"
            os.environ["YANTGUARD_SHARE"] = "1"      # the admin dashboard then answers this computer only
        port = pick_port(8000)
        if share and port != 8000:
            show_error("Port 8000 is in use, so other computers could not find the server. Close the other program.")
            return 1
        server = start_server(port, host)
        if not wait_until_ready(port):
            show_error(f"The Yant Guard server did not start. Details: {log_file}")
            return 1
        url = f"http://127.0.0.1:{port}/{'app' if user_mode else 'dashboard'}"
        if share:
            logging.info("Shared with the network at %s/app", lan_address(port))
            print(f"Employees can use YantChat with the server address {lan_address(port)}")
    logging.info("Ready at %s", url)

    try:
        if "--browser" in argv:
            raise ImportError("--browser requested")
        import webview
        webview.create_window(TITLE, url, width=1280, height=840, min_size=(900, 600))
        webview.start(user_agent=USER_AGENT)  # returns when the window is closed
    except Exception as exc:
        if user_mode and (remote or "--browser" not in argv):   # employees chat in the app window only
            if server is not None:
                server.should_exit = True
            hint = ("Ask your administrator for help opening the app on macOS." if is_packaged_macos()
                    else "Install the Microsoft Edge WebView2 runtime or ask your administrator.")
            show_error(f"The {TITLE} window could not open ({exc}).\n{hint}")
            return 1
        logging.warning("App window not available (%s). Opening the browser instead.", exc)
        import webbrowser
        webbrowser.open(url)
        print(f"{TITLE} is running at {url}. Press Ctrl+C to stop.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    if server is not None:
        server.should_exit = True
        time.sleep(0.5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
