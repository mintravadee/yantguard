"""AI providers (v0.2): which providers this company uses, and their API keys.

An admin adds a provider and pastes the company's own API key in the dashboard. No file editing
and no restart. Keys are stored encrypted (Fernet) in the database; the key for that encryption
lives in secret.key next to the database (or in YANTGUARD_SECRET_KEY). Keys are never sent back to
the browser: lists only show the last 4 characters.

Two kinds of provider:
  builtin  gemini and groq. They use the existing native clients. A key saved here wins over .env.
  openai   any provider with an OpenAI-style /chat/completions API (OpenAI, Mistral, DeepSeek,
           Together, OpenRouter, a local Ollama, ...). Needs a base URL and a model name.
"""
import os
import re
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

from app.governance import pricing_versions
from app.governance.db import db_path, get_conn, init_db
from app.governance.users import GovernanceError

BUILTIN = {
    "gemini": {"label": "Google Gemini", "key_env": "GEMINI_API_KEY",
               "model_env": "GEMINI_MODEL", "default_model": "gemini-3.5-flash"},
    "groq": {"label": "Groq", "key_env": "GROQ_API_KEY",
             "model_env": "GROQ_MODEL", "default_model": "openai/gpt-oss-20b"},
}
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_NAME = re.compile(r"^[a-z][a-z0-9_-]{1,29}$")

# ---------------------------------------------------------------- encryption
_fernets: dict = {}


def _fernet() -> Fernet:
    env_key = os.getenv("YANTGUARD_SECRET_KEY", "").strip()
    if env_key:
        cache_id, key = "env:" + env_key, env_key.encode()
    else:
        path = db_path().parent / "secret.key"
        cache_id = str(path)
        if cache_id in _fernets:
            return _fernets[cache_id]
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(path, "xb") as f:  # create once, never overwrite
                f.write(Fernet.generate_key())
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        except FileExistsError:
            pass
        key = path.read_bytes().strip()
    if cache_id not in _fernets:
        _fernets[cache_id] = Fernet(key)
    return _fernets[cache_id]


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""  # key file lost or changed: treat as "no key", the admin enters it again


def mask(key: str) -> str:
    """What the dashboard may show of a key."""
    if not key:
        return ""
    return "…" + key[-4:] if len(key) >= 8 else "…"


# ---------------------------------------------------------------- validation
def _clean_key(api_key) -> str:
    api_key = (api_key or "").strip()
    if api_key and (len(api_key) > 500 or re.search(r"\s", api_key)):
        raise GovernanceError("That does not look like an API key (it contains spaces or is too long).")
    return api_key


_ENDPOINT_SUFFIXES = ("/chat/completions", "/completions", "/responses", "/messages")


def normalize_base_url(url) -> str:
    """People paste the full endpoint (.../v1/responses). Keep only the base (.../v1)."""
    url = (url or "").strip().rstrip("/")
    for suffix in _ENDPOINT_SUFFIXES:
        if url.lower().endswith(suffix):
            return url[: -len(suffix)].rstrip("/")
    return url


def clean_url(url) -> str:
    url = normalize_base_url(url)
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise GovernanceError("The base URL must start with https:// (for example https://api.openai.com/v1).")
    if parts.username or parts.password or parts.fragment or parts.query:
        raise GovernanceError("The base URL must not contain a user name, password, query or #fragment.")
    if parts.scheme == "http" and parts.hostname not in LOOPBACK:
        raise GovernanceError("Only a model running on this computer may use http://. Use https:// for others.")
    return url


def is_local(base_url: str) -> bool:
    return (urlparse(base_url or "").hostname or "") in LOOPBACK


def _clean_prices(price_in, price_out):
    if price_in is None and price_out is None:
        return None, None
    if price_in is None or price_out is None:
        raise GovernanceError("Enter both prices (input and output per 1M tokens), or leave both empty.")
    return pricing_versions.amount(price_in), pricing_versions.amount(price_out)


# ---------------------------------------------------------------- reading
def _rows() -> dict:
    init_db()
    with get_conn() as conn:
        rows = conn.execute("""SELECT p.*, f.free_model FROM providers p
                               LEFT JOIN free_tier_models f ON f.name=p.name ORDER BY p.name""")
        return {r["name"]: dict(r) for r in rows}


def known_providers() -> tuple:
    """Built-in names first, then the custom providers the admin added."""
    try:
        custom = [n for n, r in _rows().items() if r["kind"] == "openai"]
    except Exception:
        custom = []
    return tuple(BUILTIN) + tuple(custom)


def get_custom(name: str):
    """A custom provider ready to call (key decrypted), or None. Internal use only."""
    row = _rows().get((name or "").strip().lower())
    if row is None or row["kind"] != "openai":
        return None
    return {"name": row["name"], "label": row["label"], "base_url": row["base_url"], "model": row["model"],
            "api_key": decrypt(row["api_key_enc"]) if row["api_key_enc"] else "",
            "local": is_local(row["base_url"])}


def env_keys_allowed() -> bool:
    """Keys in .env are ignored unless YANTGUARD_ALLOW_ENV_KEYS=true (used by the test suite)."""
    return os.getenv("YANTGUARD_ALLOW_ENV_KEYS", "").strip().lower() in ("1", "true", "yes")


def _env_key(spec) -> str:
    return os.getenv(spec["key_env"], "").strip() if env_keys_allowed() else ""


def saved_key(name: str) -> str:
    """The key saved in the dashboard for a provider ("" if none). Keys in .env are not used. Internal use only."""
    row = _rows().get((name or "").strip().lower())
    return decrypt(row["api_key_enc"]) if row and row["api_key_enc"] else ""


def list_providers() -> list:
    """Every provider with what the dashboard may show. Never contains a full key."""
    rows = _rows()
    out = []
    for name, spec in BUILTIN.items():
        row = rows.get(name)
        saved = decrypt(row["api_key_enc"]) if row and row["api_key_enc"] else ""
        env_key = "" if saved else _env_key(spec)
        if not (saved or env_key):
            continue   # not added yet: the list starts empty
        out.append({
            "name": name, "label": spec["label"], "kind": "builtin", "base_url": None,
            "model": (row or {}).get("model") or os.getenv(spec["model_env"]) or spec["default_model"],
            "configured": bool(saved or env_key),
            "key_source": "dashboard" if saved else (".env" if env_key else None),
            "key_hint": mask(saved or env_key),
            "preset": (row or {}).get("preset") or name,   # NULL = older row: guess for display only
            **_active_prices(name, (row or {}).get("model") or os.getenv(spec["model_env"]) or spec["default_model"]),
        })
    for name, row in rows.items():
        if row["kind"] != "openai":
            continue
        key = decrypt(row["api_key_enc"]) if row["api_key_enc"] else ""
        local = is_local(row["base_url"])
        out.append({
            "name": name, "label": row["label"], "kind": "openai", "base_url": row["base_url"],
            "model": row["model"], "configured": bool(key or local),
            "key_source": "dashboard" if key else None, "key_hint": mask(key),
            "preset": row["preset"] or name,   # NULL = older row: guess for display only
            **_active_prices(name, row["model"]),
        })
    for entry in out:
        free_model = rows.get(entry["name"], {}).get("free_model")
        entry["billing_mode"] = "free" if free_model and free_model == entry["model"] else "metered"
    return out


def _active_prices(provider, model):
    try:
        price = pricing_versions.get_price(provider, model)
    except pricing_versions.PriceNotFound:
        return {"price_in": None, "price_out": None, "price_source": None}
    return {"price_in": price["input_price"], "price_out": price["output_price"],
            "price_source": price["source"]}


def model_prices(provider: str) -> dict:
    """Active stored rates for all models belonging to this provider."""
    init_db()
    with get_conn() as conn:
        models = [row[0] for row in conn.execute(
            "SELECT DISTINCT model_name FROM model_pricing_versions WHERE provider_id=?", (provider,))]
    prices = {}
    for model in models:
        try:
            price = pricing_versions.get_price(provider, model)
        except pricing_versions.PriceNotFound:
            continue
        prices[model] = (price["input_price"], price["output_price"])
    return prices


# ---------------------------------------------------------------- test results
def record_test(name: str, ok: bool, result: str, message: str) -> None:
    init_db()
    with get_conn() as conn:
        conn.execute("""INSERT INTO provider_tests (provider, ok, result, message) VALUES (?, ?, ?, ?)
                        ON CONFLICT(provider) DO UPDATE SET ok=excluded.ok, result=excluded.result,
                          message=excluded.message, tested_at=strftime('%Y-%m-%dT%H:%M:%fZ', 'now')""",
                     (name, int(ok), result[:60], message[:300]))


def last_tests() -> dict:
    init_db()
    with get_conn() as conn:
        return {r["provider"]: {"ok": bool(r["ok"]), "result": r["result"], "message": r["message"], "at": r["tested_at"]}
                for r in conn.execute("SELECT * FROM provider_tests")}


# ---------------------------------------------------------------- changing
def save_provider(name, *, label=None, base_url=None, model=None, api_key=None,
                  price_in=None, price_out=None, created_by=None, preset=None, price_from=None, billing_mode="metered") -> str:
    """Add or update a provider. A blank key is retained only for the same destination.
    preset is stored only when the entry is first added; an update never changes it.
    price_from is the price version the rates were copied from, when an admin did not choose them.
    A blank label keeps the saved label."""
    init_db()
    name = (name or "").strip().lower()
    api_key = _clean_key(api_key)
    if billing_mode not in ("metered", "free"):
        raise GovernanceError("Choose Metered or Free tier.")
    if billing_mode == "free":
        if not (model or "").strip():
            raise GovernanceError("Choose a model for Free tier.")
        if price_in is not None or price_out is not None:
            raise GovernanceError("Free tier cannot include token prices.")
    price_in, price_out = _clean_prices(price_in, price_out)
    model = (model or "").strip() or None
    if model and len(model) > 100:
        raise GovernanceError("The model name is too long.")
    existing = _rows().get(name)
    stored = existing

    if name in BUILTIN:
        kind, base_url, label = "builtin", None, BUILTIN[name]["label"]
        if not (api_key or (existing and existing["api_key_enc"]) or _env_key(BUILTIN[name])):
            raise GovernanceError(f"Enter the API key for {label}.")
    else:
        if not _NAME.match(name):
            raise GovernanceError("The provider name must be 2-30 characters: lowercase letters, numbers, - or _, "
                                  "starting with a letter.")
        if existing and existing["kind"] != "openai":
            raise GovernanceError(f"'{name}' is already taken.")
        kind = "openai"
        base_url = clean_url(base_url)
        if existing and existing["base_url"] != base_url:
            existing = None  # Credentials belong to the original destination.
        if not model:
            raise GovernanceError("Enter the model name this provider should use.")
        label = (label or "").strip()[:60] or (stored["label"] if stored else name.title())
        if not api_key and not (existing and existing["api_key_enc"]) and not is_local(base_url):
            raise GovernanceError("Enter the API key.")

    key_enc = encrypt(api_key) if api_key else (existing["api_key_enc"] if existing else None)
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        spec = BUILTIN.get(name, {})
        priced_model = model or os.getenv(spec.get("model_env", "")) or spec.get("default_model")
        if price_in is not None and price_from:
            pricing_versions.insert_version(conn, name, priced_model, price_in, price_out,
                                            effective_from=pricing_versions.now(), created_by=created_by,
                                            source=price_from["source"], change_reason=price_from["change_reason"])
        elif price_in is not None:
            pricing_versions.save_current(conn, name, priced_model, price_in, price_out, created_by=created_by)
        elif priced_model and billing_mode == "metered":
            instant = pricing_versions.timestamp(pricing_versions.now())
            current = pricing_versions.find_price(conn, name, priced_model, instant)
            if current and current["source"] in {"manual", "migration", "prices_json"}:
                if current["effective_to"] is not None:
                    raise GovernanceError("Resolve scheduled prices before clearing the current price.")
                conn.execute("UPDATE model_pricing_versions SET effective_to=? WHERE id=?", (instant, current["id"]))
                from app.governance.pricing_defaults import PRICES

                # SPEC 3.3: the approved reference price comes before the built-in one. A cancelled one is no longer
                # approved: pricing_staging.cancel ends the price and saves its decision with the same time.
                reference = conn.execute(
                    """SELECT v.*, EXISTS (SELECT 1 FROM pricing_sync_items i WHERE i.provider_id=v.provider_id
                              AND i.model_name=v.model_name AND i.status='rejected' AND i.decided_at=v.effective_to) AS cancelled
                       FROM model_pricing_versions v WHERE v.provider_id=? AND v.model_name=? AND v.source='reference'
                       ORDER BY v.version DESC LIMIT 1""", pricing_versions.identity(name, priced_model)).fetchone()
                model_key = priced_model.strip().lower()
                owner = "gemini" if model_key.startswith("gemini-") else "groq"
                if reference and not reference["cancelled"]:
                    pricing_versions.insert_version(
                        conn, name, priced_model, reference["input_price"], reference["output_price"],
                        effective_from=pricing_versions.now(), created_by=created_by, source="reference",
                        change_reason=reference["change_reason"])
                elif name == owner and model_key in PRICES:
                    pricing_versions.save_current(conn, name, priced_model, *PRICES[model_key],
                                                  source="fallback")
        conn.execute(
            """INSERT INTO providers (name, label, kind, base_url, model, api_key_enc, price_in, price_out, preset,
                                       updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
               ON CONFLICT(name) DO UPDATE SET label=excluded.label, kind=excluded.kind,
                 base_url=excluded.base_url, model=excluded.model, api_key_enc=excluded.api_key_enc,
                 price_in=excluded.price_in, price_out=excluded.price_out, updated_at=excluded.updated_at""",
            (name, label, kind, base_url, model, key_enc,
             str(price_in) if price_in is not None else None,
             str(price_out) if price_out is not None else None, preset))
        conn.execute("DELETE FROM free_tier_models WHERE name=?", (name,))
        if billing_mode == "free":
            conn.execute("INSERT INTO free_tier_models (name, free_model) VALUES (?, ?)", (name, model))
        conn.execute("DELETE FROM provider_tests WHERE provider = ?", (name,))  # it says nothing about the new settings
    apply_to_environment()
    return name


# Extra accounts of a built-in provider use the provider's OpenAI-style address.
COMPAT_URL = {"gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
              "groq": "https://api.groq.com/openai/v1"}


def _offered_price(name, model, price_in, price_out):
    """The first account's price version, when a second account was given the same rates.

    The dashboard fills these in, so they must not count as a price the administrator entered.
    """
    if not (model or "").strip() or price_in is None or price_out is None:
        return None
    try:
        price = pricing_versions.get_price(name, model)
    except pricing_versions.PriceNotFound:
        return None
    same = (price["input_price"], price["output_price"]) == _clean_prices(price_in, price_out)
    return price if same and price["source"] in {"reference", "fallback"} else None


def add_provider(name, *, label=None, base_url=None, model=None, api_key=None,
                 price_in=None, price_out=None, created_by=None, billing_mode="metered") -> str:
    """Add a NEW provider entry. The same provider with a different API key becomes another entry
    (openai, openai-2, ...). The same key twice is refused. Returns the name that was saved."""
    init_db()
    name = (name or "").strip().lower()
    key = _clean_key(api_key)
    rows = _rows()
    if key:
        for row in rows.values():
            if row["api_key_enc"] and decrypt(row["api_key_enc"]) == key:
                raise GovernanceError(f"This API key is already saved as '{row['name']}'. Use Edit on that row to change it.")
    in_use = name in rows or (name in BUILTIN and any(
        r["name"] == name and r["configured"] for r in list_providers()))
    if not in_use:
        return save_provider(name, label=label, base_url=base_url, model=model, api_key=key,
                             price_in=price_in, price_out=price_out, created_by=created_by, billing_mode=billing_mode, preset=name)
    n = 2
    while f"{name}-{n}" in rows or f"{name}-{n}" in BUILTIN:
        n += 1
    new_name = f"{name}-{n}"
    if name in BUILTIN:
        label, base_url = f"{BUILTIN[name]['label']} ({n})", COMPAT_URL[name]
    else:
        label = f"{(label or rows[name]['label'])[:50]} ({n})"
    return save_provider(new_name, label=label, base_url=base_url, model=model, api_key=key,
                         price_in=price_in, price_out=price_out, created_by=created_by, billing_mode=billing_mode, preset=name,
                         price_from=_offered_price(name, model, price_in, price_out))


def delete_provider(name) -> None:
    """Remove a provider. A built-in one goes back to using .env. Departments lose access to it."""
    init_db()
    name = (name or "").strip().lower()
    with get_conn() as conn:
        if conn.execute("SELECT 1 FROM providers WHERE name = ?", (name,)).fetchone() is None:
            raise GovernanceError(f"Provider '{name}' has no saved settings.")
        conn.execute("DELETE FROM free_tier_models WHERE name=?", (name,))
        conn.execute("DELETE FROM providers WHERE name = ?", (name,))
        conn.execute("DELETE FROM provider_tests WHERE provider = ?", (name,))
        if name not in BUILTIN:
            conn.execute("DELETE FROM department_providers WHERE provider = ?", (name,))
    apply_to_environment()


# ---------------------------------------------------------------- built-in providers read env vars
_set_by_us: dict = {}  # env name -> (value before we touched it, value we set)


def _set_env(env_name: str, value) -> None:
    if value:
        before = _set_by_us[env_name][0] if env_name in _set_by_us else os.environ.get(env_name)
        _set_by_us[env_name] = (before, value)
        os.environ[env_name] = value
    elif env_name in _set_by_us:
        before, mine = _set_by_us.pop(env_name)
        if os.environ.get(env_name) == mine:  # leave it alone if someone else changed it since
            if before is None:
                os.environ.pop(env_name, None)
            else:
                os.environ[env_name] = before


def apply_to_environment() -> None:
    """Give the built-in gemini/groq clients the key saved in the dashboard, and only that key.

    Keys in .env or the shell are not used (the variable is emptied when nothing is saved here),
    unless YANTGUARD_ALLOW_ENV_KEYS=true.
    A model saved here wins over GEMINI_MODEL / GROQ_MODEL, which are not secret and still work.
    """
    try:
        rows = _rows()
    except Exception:
        return
    for name, spec in BUILTIN.items():
        row = rows.get(name) or {}
        key = decrypt(row["api_key_enc"]) if row.get("api_key_enc") else ""
        if env_keys_allowed():
            _set_env(spec["key_env"], key)
        else:
            os.environ[spec["key_env"]] = key   # "" when nothing is saved: .env keys are not used
        _set_env(spec["model_env"], row.get("model") or "")
