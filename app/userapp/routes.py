"""The user page, served by the gateway under /app.

  /app                the page: sign in with your API key, ask, see your own usage
  /app/api/signup     ask for an account (name, email, password); an admin must approve it
  /app/api/login      email + password -> a session token (12 hours), used in the X-API-Key header
  /app/api/logout     end the session
  /app/api/me         who you are, the providers you may use, your department's budget
  /app/api/usage      your own numbers this month and your latest requests
  /app/api/chats      your saved chats: list, open, save, rename, delete (only yours)
  /app/api/shared     results shared with your projects: list, open, share, approve or reject (heads), use in a chat, remove

A user sees only their own data. The key is sent in the X-API-Key header, the same key the
gateway already checks, and questions go to POST /api/gateway/request, so the permission,
budget and security-filter checks are the same ones every other client gets.
Wrong keys are rate limited per IP. Same strict Content-Security-Policy as the dashboard.
"""
import os
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.dashboard.routes import HEADERS, same_origin
from app.dashboard.routes import STATIC as DASHBOARD_STATIC
from app.gateway.schemas import MAX_PROMPT_CHARS
from app.governance import accounts, analytics, budgets, chats, providers, shared, users
from app.governance.users import GovernanceError

STATIC = Path(__file__).resolve().parent / "static"
FILES = {
    "app.js": (STATIC, "text/javascript; charset=utf-8"),
    "app.css": (STATIC, "text/css; charset=utf-8"),
    "dashboard.css": (DASHBOARD_STATIC, "text/css; charset=utf-8"),   # shared look
}
MAX_FAILS, WINDOW_SECONDS = 10, 300
_fails: dict = {}
_login_fails: dict = {}      # key = ip or email -> times of wrong passwords
_signups: dict = {}          # ip -> times of sign-up requests
MAX_LOGIN_FAILS, MAX_SIGNUPS_PER_HOUR = 5, 10

# The desktop app identifies itself with this word in its User-Agent (see desktop/yantguard_desktop.py).
APP_MARKER = "YantGuardDesktop"
NOT_APP_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>YantChat</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/dashboard/static/dashboard.css">
</head><body class="login-page"><main class="login-card"><h1>💬 YantChat</h1>
<p>Chat with AI in the <b>YantChat app</b>. It cannot be used in a web browser.</p>
<p class="muted note">Open the YantChat app on this computer. If you do not have it, ask your administrator.</p>
</main></body></html>"""


def app_only() -> bool:
    return os.getenv("YANTGUARD_APP_ONLY", "true").strip().lower() not in ("0", "false", "no")


def from_desktop_app(request: Request) -> bool:
    return not app_only() or APP_MARKER in request.headers.get("user-agent", "")


def desktop_only(request: Request) -> None:
    """Refuse the page's files and data unless the request comes from the YantChat app (the desktop app in user mode).

    This keeps employees in the app. It is not a password: the API key is still what protects the data,
    and a determined person can fake the header. Set YANTGUARD_APP_ONLY=false to allow browsers."""
    if not from_desktop_app(request):
        raise HTTPException(403, "Please use the YantChat app.")


router = APIRouter(prefix="/app", include_in_schema=False)


def current_user(request: Request) -> dict:
    ip = request.client.host if request.client else "?"
    now = time.time()
    _fails[ip] = [t for t in _fails.get(ip, []) if now - t < WINDOW_SECONDS]
    if len(_fails[ip]) >= MAX_FAILS:
        raise HTTPException(429, "Too many wrong keys. Wait a few minutes and try again.")
    who = users.authenticate(request.headers.get("x-api-key"))
    if who is None:
        _fails[ip].append(now)
        raise HTTPException(401, "Missing or invalid API key.")
    return who


@router.get("")
@router.get("/")
def user_page(request: Request):
    if not from_desktop_app(request):
        return HTMLResponse(NOT_APP_PAGE, status_code=403, headers=HEADERS)
    return HTMLResponse((STATIC / "index.html").read_text("utf-8"), headers=HEADERS)


@router.get("/static/{name}", dependencies=[Depends(desktop_only)])
def user_file(name: str):
    entry = FILES.get(name)
    if entry is None:
        raise HTTPException(404, "Not found")
    folder, media = entry
    return Response((folder / name).read_bytes(), media_type=media, headers=HEADERS)


class SignupIn(BaseModel):
    name: str = Field(max_length=100)
    email: str = Field(max_length=300)
    password: str = Field(max_length=300)


class LoginIn(BaseModel):
    email: str = Field(max_length=300)
    password: str = Field(max_length=300)


def _recent(table: dict, key: str, window: int) -> list:
    now = time.time()
    table[key] = [t for t in table.get(key, []) if now - t < window]
    return table[key]


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


@router.post("/api/signup", dependencies=[Depends(desktop_only), Depends(same_origin)])
def signup(body: SignupIn, request: Request):
    ip = _ip(request)
    if len(_recent(_signups, ip, 3600)) >= MAX_SIGNUPS_PER_HOUR:
        raise HTTPException(429, "Too many sign-up requests from this computer. Try again later.")
    try:
        accounts.signup(body.name, body.email, body.password)
    except GovernanceError as exc:
        raise HTTPException(400, str(exc)) from None
    _signups[ip].append(time.time())
    return {"ok": True, "message": "Request sent. An administrator must approve it before you can sign in."}


@router.post("/api/login", dependencies=[Depends(desktop_only), Depends(same_origin)])
def login(body: LoginIn, request: Request):
    ip, email = _ip(request), body.email.strip().lower()
    if (len(_recent(_login_fails, ip, WINDOW_SECONDS)) >= MAX_LOGIN_FAILS * 2
            or len(_recent(_login_fails, "mail:" + email, WINDOW_SECONDS)) >= MAX_LOGIN_FAILS):
        raise HTTPException(429, "Too many wrong passwords. Wait a few minutes and try again.")
    try:
        return accounts.login(body.email, body.password)
    except accounts.LoginError as exc:
        if exc.status == 401:
            now = time.time()
            _login_fails.setdefault(ip, []).append(now)
            _login_fails.setdefault("mail:" + email, []).append(now)
        raise HTTPException(exc.status, str(exc)) from None


@router.post("/api/logout", dependencies=[Depends(desktop_only), Depends(same_origin)])
def logout(request: Request):
    accounts.logout(request.headers.get("x-api-key"))
    return {"ok": True}


@router.get("/api/me", dependencies=[Depends(desktop_only)])
def me(who: dict = Depends(current_user)):
    allowed = set(users.allowed_providers(who["department"]))
    options = [{"name": p["name"], "label": p["label"], "model": p["model"]}
               for p in providers.list_providers() if p["configured"] and p["name"] in allowed]
    b = budgets.budget_status(who["department"])
    return {
        "user": who["user"], "department": who["department"], "providers": options,
        "limits": {"prompt_chars": MAX_PROMPT_CHARS, "message_chars": chats.MAX_QUESTION},
        "chat_retention": {"days": chats.KEEP_DAYS, "warn_days": chats.WARN_DAYS},
        "budget": {"state": b["state"], "limit": b["limit"], "spent": b["spent"],
                   "remaining": b["remaining"], "percent": b["percent"]},
    }


@router.get("/api/usage", dependencies=[Depends(desktop_only)])
def usage(who: dict = Depends(current_user)):
    return {"month": analytics.user_month(who["user"]), "recent": analytics.user_recent(who["user"], 20)}


# ---------------------------------------------------------------- saved chats (only the owner's)
class SaveIn(BaseModel):
    chat_id: int | None = None
    title: str | None = Field(default=None, max_length=200)
    question: str = Field(max_length=chats.MAX_QUESTION)
    answer: str = Field(max_length=chats.MAX_ANSWER)
    provider: str | None = Field(default=None, max_length=60)
    model: str | None = Field(default=None, max_length=120)
    tokens: int | None = Field(default=None, ge=0)
    replace_last: bool = False


class RenameIn(BaseModel):
    title: str = Field(max_length=200)


def _chat_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except chats.ChatError as exc:
        raise HTTPException(exc.status, str(exc)) from None


@router.get("/api/chats", dependencies=[Depends(desktop_only)])
def chat_list(who: dict = Depends(current_user)):
    return {"chats": _chat_call(chats.list_chats, who["user"])}


@router.get("/api/chats/{chat_id}", dependencies=[Depends(desktop_only)])
def chat_open(chat_id: int, who: dict = Depends(current_user)):
    return _chat_call(chats.get_chat, who["user"], chat_id)


@router.post("/api/chats/save", dependencies=[Depends(desktop_only), Depends(same_origin)])
def chat_save(body: SaveIn, who: dict = Depends(current_user)):
    cid = _chat_call(chats.save_exchange, who["user"], body.chat_id, body.title, body.question, body.answer,
                     body.provider, body.model, body.tokens, body.replace_last)
    return {"chat_id": cid, "answer_id": _chat_call(chats.last_answer_id, who["user"], cid)}


@router.post("/api/chats/{chat_id}/rename", dependencies=[Depends(desktop_only), Depends(same_origin)])
def chat_rename(chat_id: int, body: RenameIn, who: dict = Depends(current_user)):
    return {"title": _chat_call(chats.rename_chat, who["user"], chat_id, body.title)}


@router.post("/api/chats/{chat_id}/delete", dependencies=[Depends(desktop_only), Depends(same_origin)])
def chat_delete(chat_id: int, who: dict = Depends(current_user)):
    _chat_call(chats.delete_chat, who["user"], chat_id)
    return {"ok": True}


@router.post("/api/chats/delete-all", dependencies=[Depends(desktop_only), Depends(same_origin)])
def chat_delete_all(who: dict = Depends(current_user)):
    return {"deleted": _chat_call(chats.delete_all, who["user"])}


# ---------------------------------------------------------------- shared results (the rules are in shared.py)
class ShareIn(BaseModel):
    message_id: int
    project_id: int
    title: str = Field(max_length=200)
    check: str = Field(max_length=64)


class DecideIn(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=shared.MAX_REASON)


@router.get("/api/shared", dependencies=[Depends(desktop_only)])
def shared_list(who: dict = Depends(current_user)):
    return _chat_call(shared.list_for_user, who["user"])


@router.post("/api/shared/seen", dependencies=[Depends(desktop_only), Depends(same_origin)])
def shared_seen(who: dict = Depends(current_user)):
    _chat_call(shared.mark_seen, who["user"])
    return {"ok": True}


@router.get("/api/shared/preview/{message_id}", dependencies=[Depends(desktop_only)])
def shared_preview(message_id: int, who: dict = Depends(current_user)):
    return _chat_call(shared.preview, who["user"], message_id)


@router.get("/api/shared/{result_id}", dependencies=[Depends(desktop_only)])
def shared_open(result_id: int, who: dict = Depends(current_user)):
    return _chat_call(shared.open_for_user, who["user"], result_id)


@router.post("/api/shared", dependencies=[Depends(desktop_only), Depends(same_origin)])
def shared_new(body: ShareIn, who: dict = Depends(current_user)):
    return {"id": _chat_call(shared.share, who["user"], body.message_id, body.project_id, body.title, body.check)}


@router.post("/api/shared/{result_id}/decide", dependencies=[Depends(desktop_only), Depends(same_origin)])
def shared_decide(result_id: int, body: DecideIn, who: dict = Depends(current_user)):
    _chat_call(shared.decide_as_head, who["user"], result_id, body.approve, body.reason)
    return {"ok": True}


@router.post("/api/shared/{result_id}/use", dependencies=[Depends(desktop_only), Depends(same_origin)])
def shared_use(result_id: int, who: dict = Depends(current_user)):
    return {"chat_id": _chat_call(shared.use, who["user"], result_id)}


@router.post("/api/shared/{result_id}/remove", dependencies=[Depends(desktop_only), Depends(same_origin)])
def shared_remove(result_id: int, who: dict = Depends(current_user)):
    _chat_call(shared.remove_as_user, who["user"], result_id)
    return {"ok": True}


# ---------------------------------------------------------------- my account
class PasswordIn(BaseModel):
    current: str = Field(max_length=300)
    new: str = Field(max_length=300)


@router.post("/api/password", dependencies=[Depends(desktop_only), Depends(same_origin)])
def change_password(body: PasswordIn, request: Request, who: dict = Depends(current_user)):
    key = "pw:" + who["user"]
    if len(_recent(_login_fails, key, WINDOW_SECONDS)) >= MAX_LOGIN_FAILS:
        raise HTTPException(429, "Too many wrong passwords. Wait a few minutes and try again.")
    try:
        accounts.change_password(who["user"], body.current, body.new, request.headers.get("x-api-key"))
    except GovernanceError as exc:
        if "current password is wrong" in str(exc):
            _login_fails.setdefault(key, []).append(time.time())
        raise HTTPException(400, str(exc)) from None
    return {"ok": True, "message": "Password changed. Your other sign-ins were ended."}
