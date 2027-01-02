"""The dashboard and admin console, served by the gateway under /dashboard.

  /dashboard/login        sign-in page (first run: create the admin account)
  /dashboard              the dashboard + management page (needs a session)
  /dashboard/api/...      JSON for the page; everything except login/setup needs a session

Security: PBKDF2 passwords, HttpOnly + SameSite=Strict session cookie, JSON-only POSTs,
Origin check, login rate limit, strict Content-Security-Policy. The server listens on
127.0.0.1 only, so other computers cannot reach it.
"""
import os
import socket
import time
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.governance import (
    accounts,
    admins,
    analytics,
    backup,
    budgets,
    pricing_staging,
    pricing_versions,
    providers,
    security,
    users,
)
from app.governance.users import GovernanceError

STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "yg_session"
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
FILES = {
    "dashboard.css": "text/css; charset=utf-8",
    "dashboard.js": "text/javascript; charset=utf-8",
    "login.js": "text/javascript; charset=utf-8",
}
# No inline scripts or styles, nothing loaded from other sites.
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
HEADERS = {"Content-Security-Policy": CSP, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

# ---------------------------------------------------------------- login rate limit
MAX_FAILS, WINDOW_SECONDS = 5, 300
_fails: dict = {}


def _blocked(ip: str) -> bool:
    now = time.time()
    _fails[ip] = [t for t in _fails.get(ip, []) if now - t < WINDOW_SECONDS]
    return len(_fails[ip]) >= MAX_FAILS


# ---------------------------------------------------------------- dependencies
def current_admin(request: Request) -> dict:
    admin = admins.session_admin(request.cookies.get(COOKIE))
    if admin is None:
        raise HTTPException(401, "Please sign in.")
    return admin


def same_origin(request: Request) -> None:
    """Browsers send Origin on POSTs; refuse ones that come from another site."""
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host", ""):
        raise HTTPException(403, "Cross-site request refused.")


router = APIRouter(prefix="/dashboard", include_in_schema=False)
api = APIRouter(prefix="/dashboard/api", include_in_schema=False, dependencies=[Depends(same_origin)])
protected = APIRouter(dependencies=[Depends(current_admin)])


def _html(name: str) -> HTMLResponse:
    return HTMLResponse((STATIC / name).read_text("utf-8"), headers=HEADERS)


# ---------------------------------------------------------------- pages and files
@router.get("")
@router.get("/")
def dashboard_page(request: Request):
    if admins.session_admin(request.cookies.get(COOKIE)) is None:
        return RedirectResponse("/dashboard/login", status_code=303)
    return _html("index.html")


@router.get("/login")
def login_page():
    return _html("login.html")


@router.get("/static/{name}")
def dashboard_file(name: str):
    media = FILES.get(name)
    if media is None:
        raise HTTPException(404, "Not found")
    return Response((STATIC / name).read_bytes(), media_type=media, headers=HEADERS)


# ---------------------------------------------------------------- session
class Credentials(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=300)


class PasswordChange(BaseModel):
    old_password: str = Field(max_length=300)
    new_password: str = Field(max_length=300)


def _set_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=admins.SESSION_HOURS * 3600, httponly=True,
                        samesite="strict", secure=request.url.scheme == "https", path="/")


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


@api.get("/session")
def session_info(request: Request):
    admin = admins.session_admin(request.cookies.get(COOKIE))
    return {"authenticated": admin is not None, "username": admin["username"] if admin else None,
            "setup_needed": admins.admin_count() == 0}


@api.post("/setup")
def setup(body: Credentials, request: Request, response: Response):
    """Create the first admin. Only while there is none, and only from this computer."""
    if admins.admin_count() > 0:
        raise HTTPException(409, "An admin already exists. Please sign in.")
    if _ip(request) not in LOOPBACK:
        raise HTTPException(403, "The first admin can only be created on the computer that runs Yant Guard.")
    try:
        admin_id = admins.create_admin(body.username, body.password)
    except GovernanceError as exc:
        raise HTTPException(400, str(exc)) from None
    admins.log_action(body.username.strip(), "admin account created")
    _set_cookie(response, request, admins.create_session(admin_id))
    return {"ok": True, "username": body.username.strip()}


@api.post("/login")
def login(body: Credentials, request: Request, response: Response):
    ip = _ip(request)
    if _blocked(ip):
        raise HTTPException(429, "Too many failed attempts. Try again in a few minutes.")
    admin = admins.authenticate_admin(body.username, body.password)
    if admin is None:
        _fails.setdefault(ip, []).append(time.time())
        admins.log_action(None, "login failed", f"user '{body.username.strip()[:40]}'")
        raise HTTPException(401, "Wrong username or password.")
    _fails.pop(ip, None)
    admins.log_action(admin["username"], "signed in")
    _set_cookie(response, request, admins.create_session(admin["id"]))
    return {"ok": True, "username": admin["username"]}


@api.post("/logout")
def logout(request: Request, response: Response):
    admins.end_session(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@protected.post("/password")
def change_password(body: PasswordChange, request: Request, admin: dict = Depends(current_admin)):
    try:
        admins.change_password(admin["id"], body.old_password, body.new_password, request.cookies.get(COOKIE))
    except GovernanceError as exc:
        raise HTTPException(400, str(exc)) from None
    admins.log_action(admin["username"], "changed own password")
    return {"ok": True}


# ---------------------------------------------------------------- numbers
USER_LIMIT = 100  # the Usage page says so when the list is cut here


@protected.get("/summary")
def summary(days: int = Query(30, ge=1, le=365)):
    return {
        "days": days,
        "user_limit": USER_LIMIT,
        "kpis": analytics.kpis(days),
        "budgets": [{**b, "spent_exact": format(b["spent"], ".12f"),
                     "limit_exact": None if b["limit"] is None else format(b["limit"], ".12f")}
                    for b in budgets.all_budget_status()],
        "daily": analytics.daily(days),
        "by_department": analytics.by_department(days),
        "by_user": analytics.by_user(days, limit=USER_LIMIT),
        "by_model": analytics.by_model(days),
        "outcomes": analytics.outcomes(days),
        "security": analytics.security_summary(days),
        "filter_on": security.filter_enabled(),
        "rules": security.get_rule_actions(),
        "optional_rules": security.OPTIONAL,
        "custom_rules": security.list_custom_rules(),
        "audit": security.recent_audit(20),
    }


@protected.get("/requests")
def request_log(days: int = Query(30, ge=1, le=365), outcome: str = Query("", max_length=20),
                user: str = Query("", max_length=60), department: str = Query("", max_length=60),
                no_department: bool = Query(False), provider: str = Query("", max_length=60),
                before_time: str = Query("", max_length=40), before_id: int = Query(0, ge=0, le=2**62),
                limit: int = Query(50, ge=1, le=500)):
    """One page of the request log. The filter lists come with the first page only."""
    before = (before_time, before_id) if before_time else None
    page = analytics.request_page(days, outcome=outcome, user=user, department=department,
                                  no_department=no_department, provider=provider, before=before, limit=limit)
    return page if before else {**page, **analytics.log_choices(days)}


@protected.get("/usage/users")
def usage_users(days: int = Query(30, ge=1, le=365), department: str = Query("", max_length=60),
                no_department: bool = Query(False)):
    """Top users for the period, optionally filtered by saved department before LIMIT."""
    return {
        "users": analytics.by_user(days, limit=USER_LIMIT, department=department, no_department=no_department),
        "user_limit": USER_LIMIT,
    }


# ---------------------------------------------------------------- management
class DepartmentIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class UserIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    department: str = Field(min_length=1, max_length=60)
    email: str | None = Field(default=None, max_length=300)   # none = a program: it gets an API key instead


class MoveIn(BaseModel):
    department: str = Field(min_length=1, max_length=60)


class KeyIn(BaseModel):
    replace: bool = False


class PrefixIn(BaseModel):
    prefix: str = Field(min_length=3, max_length=20)


class ActiveIn(BaseModel):
    active: bool


class AccessIn(BaseModel):
    department: str = Field(max_length=60)
    provider: str = Field(max_length=30)
    allowed: bool


class BudgetIn(BaseModel):
    department: str = Field(max_length=60)
    monthly_limit_usd: Decimal | None = Field(default=None, ge=0, le=1_000_000_000, decimal_places=12)  # null or 0 removes the limit


class ProviderIn(BaseModel):
    billing_mode: Literal["metered", "free"] = "metered"
    name: str = Field(min_length=2, max_length=30)
    label: str | None = Field(default=None, max_length=60)
    base_url: str | None = Field(default=None, max_length=300)
    model: str | None = Field(default=None, max_length=100)
    api_key: str | None = Field(default=None, max_length=500)   # blank = keep the saved key
    price_in: Decimal | None = Field(default=None, ge=0, le=100000)
    price_out: Decimal | None = Field(default=None, ge=0, le=100000)
    new: bool = False   # True = add another entry, never overwrite one that exists


class PriceApprovalIn(BaseModel):
    live_version_id: int | None         # the price the page showed; None = the model had no price
    replace_admin_price: bool = False   # the admin also confirmed giving up their own price


class PriceCancelIn(BaseModel):
    live_version_id: int | None         # the synced price the page showed


class DiscoverIn(BaseModel):
    name: str = Field(min_length=2, max_length=30)
    base_url: str | None = Field(default=None, max_length=300)
    api_key: str | None = Field(default=None, max_length=500)   # blank = use the key already saved


class RuleIn(BaseModel):
    rule: str = Field(max_length=40)
    action: str = Field(max_length=10)


class CustomRuleIn(BaseModel):
    name: str = Field(max_length=60)
    words: list[str] = Field(max_length=200)
    action: str = Field(max_length=10)


class CustomActionIn(BaseModel):
    action: str = Field(max_length=10)


class TryIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    draft: CustomRuleIn | None = None   # a rule that is not saved yet
    draft_id: int | None = None         # the saved rule that the draft would replace


def _run(admin: dict, action: str, detail: str, fn):
    """Run a management change, turn friendly errors into HTTP 400 and log who did it."""
    try:
        result = fn()
    except GovernanceError as exc:
        raise HTTPException(400, str(exc)) from None
    admins.log_action(admin["username"], action, detail)
    return result


@protected.get("/manage")
def manage_overview():
    perms = {r["department"]: r["providers"] for r in users.list_permissions()}
    status = {b["department"]: b for b in budgets.all_budget_status()}
    return {
        "providers": [p["name"] for p in providers.list_providers() if p["configured"]],
        "departments": [{"name": n, "providers": perms[n], "budget": status[n]["limit"],
                         "budget_exact": None if status[n]["limit"] is None else format(status[n]["limit"], ".12f"),
                         "spent": status[n]["spent"], "spent_exact": format(status[n]["spent"], ".12f"),
                         "state": status[n]["state"]} for n in perms],
        "users": users.list_users(),
        "signups": accounts.list_signups(),
        "rules": security.get_rule_actions(),
        "actions": admins.recent_actions(50),
    }


@protected.post("/departments")
def add_department(body: DepartmentIn, admin: dict = Depends(current_admin)):
    _run(admin, "added department", body.name, lambda: users.create_department(body.name))
    return {"ok": True}


@protected.post("/users")
def add_user(body: UserIn, admin: dict = Depends(current_admin)):
    """With an email: a person, who signs in with the password returned here (shown once). Without: an API key."""
    if body.email is not None:
        password = _run(admin, "added user", f"{body.name.strip()} ({body.department})",
                        lambda: accounts.add_person(body.name, body.department, body.email))
        return {"ok": True, "user": body.name.strip(), "email": body.email.strip().lower(), "password": password}

    def make():
        users.create_user(body.name, body.department)
        return users.create_api_key(body.name.strip())
    key = _run(admin, "added user", f"{body.name.strip()} ({body.department})", make)
    return {"ok": True, "user": body.name.strip(), "key": key}


class ApproveIn(BaseModel):
    department: str = Field(max_length=100)


class LoginSetIn(BaseModel):
    email: str = Field(max_length=300)
    password: str | None = Field(default=None, max_length=300)   # none = make one up and return it once


@protected.post("/signups/{signup_id}/approve")
def approve_signup(signup_id: int, body: ApproveIn, admin: dict = Depends(current_admin)):
    name = _run(admin, "approved sign-up", f"#{signup_id} -> {body.department}",
                lambda: accounts.approve_signup(signup_id, body.department))
    return {"ok": True, "user": name}


@protected.post("/signups/{signup_id}/reject")
def reject_signup(signup_id: int, admin: dict = Depends(current_admin)):
    email = _run(admin, "rejected sign-up", f"#{signup_id}", lambda: accounts.reject_signup(signup_id))
    return {"ok": True, "email": email}


@protected.post("/users/{name}/login")
def set_user_login(name: str, body: LoginSetIn, admin: dict = Depends(current_admin)):
    password = body.password or admins.new_password()
    _run(admin, "set login", name, lambda: accounts.set_login(name, body.email, password))
    return {"ok": True} if body.password else {"ok": True, "user": name, "email": body.email.strip().lower(), "password": password}


@protected.post("/users/{name}/department")
def move_user(name: str, body: MoveIn, admin: dict = Depends(current_admin)):
    _run(admin, "moved user", f"{name} -> {body.department}", lambda: users.move_user(name, body.department))
    return {"ok": True}


@protected.post("/users/{name}/login/remove")
def remove_user_login(name: str, admin: dict = Depends(current_admin)):
    _run(admin, "removed login", name, lambda: accounts.remove_login(name))
    return {"ok": True}


@protected.post("/users/{name}/keys")
def new_key(name: str, body: KeyIn, admin: dict = Depends(current_admin)):
    def make():
        if body.replace:
            row = next((r for r in users.list_users() if r["user"] == name), None)
            if row is None:
                raise GovernanceError(f"Unknown user '{name}'.")
            for prefix in [p.strip() for p in (row["key_prefixes"] or "").split(",") if p.strip()]:
                users.revoke_key(prefix)
        return users.create_api_key(name)
    key = _run(admin, "replaced key" if body.replace else "created key", name, make)
    return {"ok": True, "user": name, "key": key}


@protected.post("/keys/revoke")
def revoke_key(body: PrefixIn, admin: dict = Depends(current_admin)):
    count = _run(admin, "revoked key", body.prefix, lambda: users.revoke_key(body.prefix))
    return {"ok": True, "revoked": count}


@protected.post("/users/{name}/active")
def set_active(name: str, body: ActiveIn, admin: dict = Depends(current_admin)):
    _run(admin, "enabled user" if body.active else "disabled user", name,
         lambda: users.set_user_active(name, body.active))
    return {"ok": True}


@protected.post("/access")
def set_access(body: AccessIn, admin: dict = Depends(current_admin)):
    fn = users.grant_provider if body.allowed else users.revoke_provider
    _run(admin, "allowed provider" if body.allowed else "blocked provider",
         f"{body.department}: {body.provider}", lambda: fn(body.department, body.provider))
    return {"ok": True}


@protected.post("/budgets")
def set_budget(body: BudgetIn, admin: dict = Depends(current_admin)):
    limit = body.monthly_limit_usd
    if not limit:
        _run(admin, "removed budget", body.department, lambda: budgets.clear_budget(body.department))
    else:
        _run(admin, "set budget", f"{body.department}: ${limit:.4f}", lambda: budgets.set_budget(body.department, limit))
    return {"ok": True}


@protected.get("/providers")
def list_providers():
    tests, month = providers.last_tests(), analytics.providers_this_month()
    nothing = {"cost_usd": 0, "requests": 0, "last_answer": None}
    return {"providers": [{**p, "price_in": None if p["price_in"] is None else format(p["price_in"], "f"),
                           "price_out": None if p["price_out"] is None else format(p["price_out"], "f"),
                           "test": tests.get(p["name"]), "month": month.get(p["name"], nothing)}
                          for p in providers.list_providers()]}


@protected.post("/providers")
def save_provider(body: ProviderIn, admin: dict = Depends(current_admin)):
    save = providers.add_provider if body.new else providers.save_provider
    mode = "Free tier" if body.billing_mode == "free" else "Metered"
    name = _run(admin, "saved provider", f"{body.name.strip().lower()} ({mode})", lambda: save(
        body.name, label=body.label, base_url=body.base_url, model=body.model, api_key=body.api_key,
        billing_mode=body.billing_mode, price_in=body.price_in, price_out=body.price_out, created_by=admin["username"]))
    return {"ok": True, "name": name}


def _models_error(status) -> str:
    if status in (401, 403):
        return "The provider rejected this API key. Check that it is copied completely."
    if status == 402:
        return "The key works, but the account has no credit left. Add balance on the provider's website."
    if status == 429:
        return "The provider says too many requests or the quota is used up. Try again in a moment."
    return f"The model list could not be loaded (HTTP {status}). You can type the model name yourself."


@protected.post("/providers/discover")
async def discover_models(body: DiscoverIn):
    """Check an API key and list the models it can use. Nothing is saved and the key is never returned."""
    import httpx

    from app.gateway import model_list
    from app.gateway.openai_compat import ProviderStatusError
    name = body.name.strip().lower()
    try:
        key = (body.api_key or "").strip()
        base = None
        if name in providers.BUILTIN:
            key = key or providers.saved_key(name)
        else:
            saved = providers.get_custom(name) or {}
            base = providers.clean_url(body.base_url or saved.get("base_url"))
            if base == saved.get("base_url"):
                key = key or saved["api_key"]
        if not key and not (base and providers.is_local(base)):
            return {"ok": False, "models": [], "message": "Paste the API key first."}
        models = await model_list.list_models(name=name, base_url=base, api_key=key)
    except GovernanceError as exc:
        return {"ok": False, "models": [], "message": str(exc)}
    except ProviderStatusError as exc:
        return {"ok": False, "models": [], "message": _models_error(exc.status_code)}
    except httpx.TimeoutException:
        return {"ok": False, "models": [], "message": "The provider did not answer in time. Try again."}
    except httpx.RequestError:
        return {"ok": False, "models": [], "message": "Could not reach the provider. Check the base URL and your internet connection."}
    except ValueError:
        return {"ok": False, "models": [], "message": "The provider answered, but not with a model list. Type the model name yourself."}
    if not models:
        return {"ok": True, "models": [], "message": "The key works, but no models were listed. Type the model name yourself."}
    prices = {model: {"in": format(p_in, "f"), "out": format(p_out, "f")} for model, (p_in, p_out) in providers.model_prices(name).items()}
    return {"ok": True, "models": models, "prices": prices, "message": f"Key accepted. {len(models)} models found."}


@protected.post("/providers/{name}/delete")
def delete_provider(name: str, admin: dict = Depends(current_admin)):
    _run(admin, "removed provider", name.strip().lower(), lambda: providers.delete_provider(name))
    return {"ok": True}


# ---------------------------------------------------------------- synced prices (issue #18)
def _price_pair(row) -> dict:
    return {"in": format(Decimal(row["input_price"]), "f"), "out": format(Decimal(row["output_price"]), "f")}


def _price_item(item) -> dict:
    changes = {c.token_type: {"current": None if c.current is None else format(c.current, "f"),
                              "new": format(c.retrieved, "f"), "status": c.status, "flagged": c.exceeds_threshold,
                              "level": c.level,
                              "percent": None if c.change_percent is None else f"{c.change_percent:+.1f}"}
               for c in item.comparisons}
    live = None if item.live is None else {
        "version_id": item.live["id"], "source": item.live["source"], **_price_pair(item.live)}
    before = None if item.before is None else {"source": item.before["source"], **_price_pair(item.before)}
    return {"id": item.id, "provider": item.provider_id, "model": item.model_name, "state": item.state,
            "skipped": item.skipped, "in_use": item.in_use, "kept": item.kept, "long_prompt": item.long_prompt,
            "live": live, "before": before, "changes": changes}


def _decide_price(decide) -> dict:
    """Run a price decision. It writes its own log entry together with the change, so nothing is logged here."""
    try:
        decide()
    except GovernanceError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"ok": True}


@protected.get("/prices")
def synced_prices():
    review = pricing_staging.latest_review()
    if review is None:
        return {"synced_at": None, "synced_by": None, "source_url": None, "stale": False, "items": []}
    return {"synced_at": review.downloaded_at.isoformat(), "synced_by": review.created_by,
            "source_url": review.source_url, "stale": review.stale, "items": [_price_item(i) for i in review.items]}


@protected.post("/prices/sync")
def sync_prices(admin: dict = Depends(current_admin)):
    _run(admin, "synced prices", "LiteLLM price file", lambda: pricing_staging.run_sync(admin["username"]))
    return {"ok": True}


@protected.post("/prices/{item_id}/approve")
def approve_price(item_id: int, body: PriceApprovalIn, admin: dict = Depends(current_admin)):
    return _decide_price(lambda: pricing_staging.approve(
        item_id, admin["username"], live_version_id=body.live_version_id, replace_admin_price=body.replace_admin_price))


@protected.post("/prices/{item_id}/reject")
def reject_price(item_id: int, admin: dict = Depends(current_admin)):
    return _decide_price(lambda: pricing_staging.reject(item_id, admin["username"]))


@protected.post("/prices/{item_id}/cancel")
def cancel_price(item_id: int, body: PriceCancelIn, admin: dict = Depends(current_admin)):
    return _decide_price(lambda: pricing_staging.cancel(
        item_id, admin["username"], live_version_id=body.live_version_id))


@protected.post("/prices/{item_id}/keep")
def keep_price(item_id: int, admin: dict = Depends(current_admin)):
    return _decide_price(lambda: pricing_staging.keep_using(item_id, admin["username"]))


PRICE_CHANGE_LIMIT = 1000


@protected.get("/price-history")
def price_history():
    """Read only: every price change, newest first."""
    def price(version):
        return None if version is None else {"source": version["source"], **_price_pair(version)}

    changes = pricing_versions.price_changes()
    return {"total": len(changes), "changes": [
        {"at": c["at"].isoformat(), "provider": c["provider_id"], "model": c["model_name"],
         "old": price(c["old"]), "new": price(c["new"]), "by": c["by"]} for c in changes[:PRICE_CHANGE_LIMIT]]}


# (part of the gateway's explanation, what the list shows)
TEST_RESULTS = [("rejected the API key", "Key rejected"), ("payment is required", "No credit left"),
                ("rate limit or quota", "Busy or out of quota"), ("model was not found", "Model not found"),
                ("took too long to answer", "Too slow"), ("Could not reach", "Cannot be reached")]


def _test_result(message: str) -> str:
    return next((result for part, result in TEST_RESULTS if part in message), "Not working")


@protected.post("/providers/{name}/test")
async def test_provider(name: str, admin: dict = Depends(current_admin)):
    """Send one tiny request through the real gateway code and say in plain words what happened."""
    from app.gateway.routes import gateway_request  # imported here: the gateway imports governance code
    from app.gateway.schemas import GatewayRequest
    name = name.strip().lower()
    started = time.perf_counter()
    try:
        result = await gateway_request(GatewayRequest(provider=name, prompt="Reply with the single word: OK"))
        seconds = time.perf_counter() - started
        admins.log_action(admin["username"], "tested provider", f"{name}: ok")
        message = f"Connected. {result.model} answered in {seconds:.1f} s."
        providers.record_test(name, True, "Working", message)
        return {"ok": True, "status": 200, "message": message}
    except HTTPException as exc:
        admins.log_action(admin["username"], "tested provider", f"{name}: HTTP {exc.status_code}")
        detail = exc.detail if isinstance(exc.detail, str) else "The request failed."
        if exc.status_code == 422:
            detail = "This provider is not set up yet. Save its settings first."
        else:
            providers.record_test(name, False, _test_result(detail), detail)
        return {"ok": False, "status": exc.status_code, "message": detail}
    except ValueError:
        return {"ok": False, "status": 422, "message": "That is not a valid provider name."}


@protected.post("/rules")
def set_rule(body: RuleIn, admin: dict = Depends(current_admin)):
    _run(admin, "changed security rule", f"{body.rule} -> {body.action}",
         lambda: security.set_rule_action(body.rule, body.action))
    return {"ok": True}


# The words themselves may be confidential (project or client names), so the activity log keeps only the rule's name.
@protected.post("/rules/custom")
def add_custom_rule(body: CustomRuleIn, admin: dict = Depends(current_admin)):
    rule_id = _run(admin, "added security rule", f"{body.name.strip()} -> {body.action}",
                   lambda: security.save_custom_rule(body.name, body.words, body.action))
    return {"ok": True, "id": rule_id}


@protected.post("/rules/custom/{rule_id}")
def edit_custom_rule(rule_id: int, body: CustomRuleIn, admin: dict = Depends(current_admin)):
    _run(admin, "edited security rule", f"{body.name.strip()} -> {body.action}",
         lambda: security.save_custom_rule(body.name, body.words, body.action, rule_id))
    return {"ok": True}


def _change_named(admin: dict, action: str, change, note: str = "") -> dict:
    try:
        name = change()
    except GovernanceError as exc:
        raise HTTPException(400, str(exc)) from None
    admins.log_action(admin["username"], action, name + note)
    return {"ok": True, "name": name}


@protected.post("/rules/custom/{rule_id}/action")
def set_custom_rule_action(rule_id: int, body: CustomActionIn, admin: dict = Depends(current_admin)):
    return _change_named(admin, "changed security rule", lambda: security.set_custom_action(rule_id, body.action),
                          f" -> {body.action}")


@protected.post("/rules/custom/{rule_id}/delete")
def remove_custom_rule(rule_id: int, admin: dict = Depends(current_admin)):
    return _change_named(admin, "deleted security rule", lambda: security.delete_custom_rule(rule_id))


@protected.post("/rules/try")
def try_filter(body: TryIn):
    """Show what the filter would do with a sample. Nothing is sent to an AI, saved or logged."""
    custom = security.list_custom_rules()
    try:
        if body.draft is not None:
            draft = security.clean_rule(body.draft.name or "Your rule", body.draft.words, body.draft.action)
            custom = [r for r in custom if r["id"] != body.draft_id] + [draft]
    except GovernanceError as exc:
        raise HTTPException(400, str(exc)) from None
    return security.scan_prompt(body.text, custom=custom)


# ---------------------------------------------------------------- settings
class AdminIn(BaseModel):
    username: str = Field(min_length=1, max_length=100)


class SignupRulesIn(BaseModel):
    enabled: bool
    domain: str = Field(default="", max_length=253)


def _network_address(port: int) -> str | None:
    """How other computers reach this one (best guess), or None without a network."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # only picks the network card; no packet is sent
            return f"http://{s.getsockname()[0]}:{port}"
    except OSError:
        return None


@protected.get("/settings")
def settings(request: Request, admin: dict = Depends(current_admin)):
    return {
        "admins": [{**a, "me": a["id"] == admin["id"]} for a in admins.list_admins()],
        "signup": {"enabled": accounts.signup_enabled(), "domain": accounts.signup_domain()},
        "shared": bool(os.getenv("YANTGUARD_SHARE")),
        "address": _network_address(request.url.port or 80),
        "backup": backup.last_backup(),
    }


@protected.post("/settings/signup")
def save_signup(body: SignupRulesIn, admin: dict = Depends(current_admin)):
    _run(admin, "changed sign-up rules", ("on" if body.enabled else "off") + (f", only {body.domain}" if body.domain else ""),
         lambda: accounts.save_signup_rules(body.enabled, body.domain))
    return {"ok": True}


@protected.post("/admins")
def add_admin(body: AdminIn, admin: dict = Depends(current_admin)):
    password = admins.new_password()
    _run(admin, "added admin", body.username.strip(), lambda: admins.create_admin(body.username, password))
    return {"ok": True, "username": body.username.strip(), "password": password}


@protected.post("/admins/{admin_id}/reset")
def reset_admin(admin_id: int, admin: dict = Depends(current_admin)):
    if admin_id == admin["id"]:
        raise HTTPException(400, "Use Change password for your own account.")
    name = next((a["username"] for a in admins.list_admins() if a["id"] == admin_id), "")
    username, password = _run(admin, "reset admin password", name, lambda: admins.reset_password(admin_id))
    return {"ok": True, "username": username, "password": password}


@protected.post("/admins/{admin_id}/remove")
def remove_admin(admin_id: int, admin: dict = Depends(current_admin)):
    if admin_id == admin["id"]:
        raise HTTPException(400, "You cannot remove yourself. Another admin can.")
    return _change_named(admin, "removed admin", lambda: admins.remove_admin(admin_id))


@protected.post("/backup")
def make_backup(admin: dict = Depends(current_admin)):
    return _run(admin, "made a backup", "", backup.make_backup)


api.include_router(protected)
