import importlib.util
import socket
import sys
import types
import urllib.request
from pathlib import Path

from app import paths

ROOT = Path(__file__).resolve().parents[1]


def load_desktop():
    spec = importlib.util.spec_from_file_location("yantguard_desktop", ROOT / "desktop" / "yantguard_desktop.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_data_dir_from_source_is_repo_data(monkeypatch):
    monkeypatch.delenv("YANTGUARD_HOME", raising=False)
    assert paths.data_dir() == ROOT / "data"


def test_data_dir_when_packaged_is_localappdata(monkeypatch, tmp_path):
    monkeypatch.delenv("YANTGUARD_HOME", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert paths.data_dir() == tmp_path / "YantGuard" / "data"


def test_packaged_macos_home(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("YANTGUARD_HOME", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert paths.data_dir() == tmp_path / "Library" / "Application Support" / "YantGuard" / "data"

    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path / "custom"))
    assert paths.data_dir() == tmp_path / "custom" / "data"


def test_packaged_macos_env(monkeypatch, tmp_path):
    import os
    import runpy
    from unittest.mock import Mock

    desktop = load_desktop()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "YantGuard"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path / "support"))
    monkeypatch.delenv("YG_TEST_SETTING", raising=False)
    (tmp_path / ".env").write_text("YG_TEST_SETTING=development", encoding="utf-8")
    desktop.load_env()
    assert "YG_TEST_SETTING" not in os.environ

    # Importing the gateway must not start a second, implicit dotenv search.
    with monkeypatch.context() as gateway:
        load_settings = Mock()
        gateway.setattr("dotenv.load_dotenv", load_settings)
        runpy.run_path(str(ROOT / "app" / "gateway" / "routes.py"))
        load_settings.assert_not_called()

    paths.data_dir().mkdir(parents=True)
    (paths.data_dir() / ".env").write_text("YG_TEST_SETTING=packaged", encoding="utf-8")
    desktop.load_env()
    assert os.getenv("YG_TEST_SETTING") == "packaged"
    monkeypatch.delenv("YG_TEST_SETTING")


def test_home_override(monkeypatch, tmp_path):
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path))
    assert paths.data_dir() == tmp_path / "data"


def test_pick_port_prefers_8000_but_falls_back():
    d = load_desktop()
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        taken = busy.getsockname()[1]
        assert d.pick_port(taken) != taken
    assert isinstance(d.pick_port(), int)


def test_server_starts_and_serves_dashboard():
    d = load_desktop()
    port = d.pick_port(0)
    server = d.start_server(port)
    try:
        assert d.wait_until_ready(port, timeout=20)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/dashboard", timeout=5) as r:
            assert r.status == 200 and b"Yant Guard" in r.read()
    finally:
        server.should_exit = True


def test_env_file_is_loaded(monkeypatch, tmp_path):
    d = load_desktop()
    (tmp_path / ".env").write_text("YG_TEST_SETTING=hello\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("YG_TEST_SETTING", raising=False)
    d.load_env()
    import os
    assert os.getenv("YG_TEST_SETTING") == "hello"
    monkeypatch.delenv("YG_TEST_SETTING", raising=False)


# ---------------------------------------------------------------- user mode and sharing (v0.3.0)
def test_server_address_is_cleaned_and_checked():
    d = load_desktop()
    assert d.clean_server_url(" http://it-pc:8000/ ") == "http://it-pc:8000"
    assert d.clean_server_url("https://yantguard.company.com") == "https://yantguard.company.com"
    for bad in ("", None, "it-pc:8000", "ftp://x", "http://u:p@it-pc:8000", "http://it-pc:8000/dashboard",
                "http://it-pc:8000/?a=1", "javascript:alert(1)"):
        assert d.clean_server_url(bad) is None, bad


def test_server_address_is_remembered(monkeypatch, tmp_path):
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path))
    d = load_desktop()
    assert d.saved_server() is None
    d.save_server("http://it-pc:8000")
    assert d.saved_server() == "http://it-pc:8000"


def test_user_mode_with_a_bad_address_refuses_without_starting_anything(monkeypatch, tmp_path):
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path))
    d = load_desktop()
    shown = []
    monkeypatch.setattr(d, "show_error", shown.append)
    monkeypatch.setattr(d, "start_server", lambda *a, **k: pytest_fail())
    assert d.main(["--user", "--server", "not an address"]) == 1 and "not valid" in shown[0]


def test_user_mode_unreachable_server_says_so(monkeypatch, tmp_path):
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path))
    d = load_desktop()
    shown = []
    monkeypatch.setattr(d, "show_error", shown.append)
    monkeypatch.setattr(d, "wait_until_ready", lambda *a, **k: False)
    monkeypatch.setattr(d, "start_server", lambda *a, **k: pytest_fail())
    assert d.main(["--user", "--server", "http://127.0.0.1:9"]) == 1 and "Could not reach" in shown[0]
    assert d.saved_server() == "http://127.0.0.1:9"      # remembered, so fixing the network is enough


def test_sharing_needs_api_keys(monkeypatch, tmp_path):
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path))
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "false")
    d = load_desktop()
    shown = []
    monkeypatch.setattr(d, "show_error", shown.append)
    monkeypatch.setattr(d, "load_env", lambda: None)
    monkeypatch.setattr(d, "start_server", lambda *a, **k: pytest_fail())
    assert d.main(["--share"]) == 1 and "API keys" in shown[0]


def pytest_fail():
    raise AssertionError("the server must not start")


def test_packaged_app_includes_the_user_page():
    assert "app/userapp/static" in (ROOT / "desktop" / "yantguard.spec").read_text(encoding="utf-8")


# ---------------------------------------------------------------- YantChat (employees' app)
def test_yantchat_exe_is_recognised_by_its_name(monkeypatch):
    d = load_desktop()
    monkeypatch.setattr(d, "is_frozen", lambda: True)
    monkeypatch.setattr(d.sys, "executable", "/apps/YantGuard/YantChat.exe")
    assert d.is_chat_app()
    monkeypatch.setattr(d.sys, "executable", "/apps/YantGuard/YantGuard.exe")
    assert not d.is_chat_app()
    monkeypatch.setattr(d, "is_frozen", lambda: False)
    assert not d.is_chat_app()


def test_address_can_come_from_server_txt_next_to_the_program(monkeypatch, tmp_path):
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path / "home"))
    d = load_desktop()
    shipped = tmp_path / "server.txt"
    monkeypatch.setattr(d, "shipped_server_file", lambda: shipped)
    assert d.saved_server() is None
    shipped.write_text("http://it-pc:8000\n", encoding="utf-8")
    assert d.saved_server() == "http://it-pc:8000"
    d.save_server("http://other:9000")                      # an address the user chose wins
    assert d.saved_server() == "http://other:9000"


def test_yantchat_without_any_server_asks_to_open_yantguard_and_starts_none(monkeypatch, tmp_path):
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path))
    d = load_desktop()
    shown = []
    monkeypatch.setattr(d, "is_chat_app", lambda: True)
    monkeypatch.setattr(d, "shipped_server_file", lambda: tmp_path / "none.txt")
    monkeypatch.setattr(d, "wait_until_ready", lambda *a, **k: False)
    monkeypatch.setattr(d, "show_error", shown.append)
    monkeypatch.setattr(d, "start_server", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no server")))
    assert d.main([]) == 1 and "Open YantGuard.exe" in shown[0] and "server.txt" in shown[0]


def test_yantchat_uses_the_yantguard_server_on_the_same_computer(monkeypatch, tmp_path):
    """TEMPORARY same-computer behaviour: no address -> the local Yant Guard server on port 8000."""
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path))
    d = load_desktop()
    seen = {}
    monkeypatch.setattr(d, "is_chat_app", lambda: True)
    monkeypatch.setattr(d, "shipped_server_file", lambda: tmp_path / "none.txt")
    monkeypatch.setattr(d, "wait_until_ready", lambda port, timeout=0, base=None: seen.setdefault("base", base) or True)
    monkeypatch.setattr(d, "start_server", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no server")))
    monkeypatch.setitem(sys.modules, "webview", types.SimpleNamespace(
        create_window=lambda title, url, **k: seen.update(title=title, url=url), start=lambda **k: None))
    assert d.main([]) == 0
    assert seen["url"] == "http://127.0.0.1:8000/app" and seen["title"] == "YantChat"


def test_user_mode_uses_the_yantchat_window_title(monkeypatch, tmp_path):
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path))
    d = load_desktop()
    monkeypatch.setattr(d, "show_error", lambda m: None)
    monkeypatch.setattr(d, "wait_until_ready", lambda *a, **k: False)
    d.main(["--user", "--server", "http://it-pc:8000"])
    assert d.TITLE == "YantChat"


def test_macos_build_packages_both_apps():
    spec = (ROOT / "desktop" / "yantguard.spec").read_text(encoding="utf-8")
    assert 'name="YantGuard.app"' in spec and 'name="YantChat.app"' in spec
    assert 'bundle_identifier="com.yantguard.desktop"' in spec
    assert 'bundle_identifier="com.yantguard.yantchat"' in spec
    assert "COLLECT(chat, a.binaries, a.datas" in spec


def test_macos_yantchat_uses_employee_window_and_saved_server(monkeypatch, tmp_path):
    d = load_desktop()
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    macos = tmp_path / "YantChat.app" / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(macos / "YantChat"))
    assert d.is_chat_app()
    assert d.main(["--admin"]) == 1
    # Configuration belongs in user data, never inside the signed bundle.
    (macos / "server.txt").write_text("http://unused:8000", encoding="utf-8")
    assert d.saved_server() is None

    windows = []
    monkeypatch.setattr(d, "start_server", lambda *args, **kwargs: pytest_fail())
    monkeypatch.setattr(d, "wait_until_ready", lambda port, timeout, base: base == "http://it-pc:8000")
    monkeypatch.setitem(sys.modules, "webview", types.SimpleNamespace(
        create_window=lambda title, url, **kwargs: windows.append((title, url)), start=lambda **kwargs: None))
    assert d.main(["--server", "http://it-pc:8000"]) == 0
    assert d.main([]) == 0
    assert windows == [("YantChat", "http://it-pc:8000/app")] * 2


def test_macos_yantchat_missing_server_names_the_mac_app(monkeypatch, tmp_path):
    d = load_desktop()
    monkeypatch.setenv("YANTGUARD_HOME", str(tmp_path))
    monkeypatch.setattr(d, "is_packaged_macos", lambda: True)
    monkeypatch.setattr(d, "is_chat_app", lambda: True)
    monkeypatch.setattr(d, "wait_until_ready", lambda *args, **kwargs: False)
    monkeypatch.setattr(d, "start_server", lambda *args, **kwargs: pytest_fail())
    shown = []
    monkeypatch.setattr(d, "show_error", shown.append)
    assert d.main([]) == 1
    assert "YantGuard.app" in shown[0] and "server.txt" in shown[0] and ".exe" not in shown[0]


def test_the_build_makes_both_programs():
    spec = (ROOT / "desktop" / "yantguard.spec").read_text(encoding="utf-8")
    assert 'name="YantGuard"' in spec and 'name="YantChat"' in spec and "COLLECT(exe, chat" in spec
