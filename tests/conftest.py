import pytest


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
def browser_allowed_in_most_tests(monkeypatch):
    """The user page answers only the desktop app. Tests of that gate turn it back on."""
    monkeypatch.setenv("YANTGUARD_APP_ONLY", "false")
