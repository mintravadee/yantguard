import threading
from http.server import ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from tests.provider_helpers import API, Fake


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Every test writes to its own temporary database."""
    monkeypatch.setenv("YANTGUARD_DB", str(tmp_path / "test.db"))


@pytest.fixture(autouse=True)
def keys_off_by_default(monkeypatch):
    """Older gateway tests send no key. Auth tests turn this back on."""
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "false")


@pytest.fixture(autouse=True)
def fast_password_hashing(monkeypatch):
    """Real hashing takes ~0.3 s; tests use a cheap setting."""
    from app.governance import admins
    monkeypatch.setattr(admins, "ITERATIONS", 1000)


@pytest.fixture(autouse=True)
def env_keys_allowed_in_tests(monkeypatch):
    """The app ignores GEMINI_API_KEY / GROQ_API_KEY from .env; most older tests still set them."""
    monkeypatch.setenv("YANTGUARD_ALLOW_ENV_KEYS", "true")


@pytest.fixture(autouse=True)
def provider_env_reset():
    """providers.apply_to_environment() writes keys and models straight into os.environ.
    Put them back after every test, so one test's provider set-up never leaks into the next.
    Models from a developer's .env are cleared too: tests use the code defaults, as in CI."""
    import os

    from app.governance import providers

    names = ("GEMINI_API_KEY", "GROQ_API_KEY", "GEMINI_MODEL", "GROQ_MODEL")
    before = {name: os.environ.get(name) for name in names}
    for name in ("GEMINI_MODEL", "GROQ_MODEL"):
        os.environ.pop(name, None)
    yield
    for name, value in before.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    providers._set_by_us.clear()


@pytest.fixture
def fake(clean):
    Fake.status, Fake.code, Fake.list_status, Fake.seen, Fake.seen_get = 200, None, 200, [], []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()
    server.server_close()


@pytest.fixture
def clean(monkeypatch):
    from app.dashboard import routes
    from app.governance import providers

    routes._fails.clear()
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "GEMINI_MODEL", "GROQ_MODEL"):
        monkeypatch.delenv(name, raising=False)
    providers._set_by_us.clear()


@pytest.fixture
def admin(clean):
    from app.main import app

    c = TestClient(app, client=("127.0.0.1", 50000))
    assert c.post(f"{API}/setup", json={"username": "boss", "password": "correct horse"}).status_code == 200
    return c


@pytest.fixture(autouse=True)
def browser_allowed_in_most_tests(monkeypatch):
    """The user page answers only the desktop app. Tests of that gate turn it back on."""
    monkeypatch.setenv("YANTGUARD_APP_ONLY", "false")
