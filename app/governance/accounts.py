"""v0.3.0: employee accounts - sign up, admin approval, sign in with email + password.

  signup()          an employee asks for an account (name, email, password); it waits for an admin
  approve_signup()  an admin picks the department; the account is created and can sign in
  login()           email + password -> a session token (ygs_...), valid 12 hours
  session_user()    token -> {'user', 'department'}; users.authenticate() accepts it like an API key

So everything behind the X-API-Key header (provider permission, budget, security filter, request log)
works the same for people who signed in with a password. Passwords are salted PBKDF2 hashes.
"""
import os
import re
import secrets
import sqlite3

from app.governance import admins
from app.governance.db import get_conn, get_setting, init_db, set_setting
from app.governance.users import GovernanceError, create_user, delete_unused_user, hash_key

SESSION_HOURS = 12
SESSION_PREFIX = "ygs_"
EMAIL = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,}$")
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")
_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"


class LoginError(GovernanceError):
    """Sign-in refused. `status` is the HTTP code to answer with."""

    def __init__(self, message: str, status: int = 401):
        super().__init__(message)
        self.status = status


def signup_enabled() -> bool:
    saved = get_setting("signup")
    if saved is None:
        saved = os.getenv("YANTGUARD_SIGNUP", "true")
    return saved.strip().lower() not in ("0", "false", "no")


def signup_domain() -> str:
    """The only email domain that is accepted, or "" for any."""
    saved = get_setting("signup_domain")
    if saved is None:
        saved = os.getenv("YANTGUARD_SIGNUP_DOMAIN", "")
    return saved.strip().lower().lstrip("@")


def save_signup_rules(enabled: bool, domain) -> None:
    domain = str(domain or "").strip().lower().lstrip("@")
    if domain and not DOMAIN.fullmatch(domain):
        raise GovernanceError("Enter a domain such as company.com, or leave it empty.")
    set_setting("signup", "true" if enabled else "false")
    set_setting("signup_domain", domain)


def clean_email(email) -> str:
    email = (email or "").strip().lower() if isinstance(email, str) else ""
    if len(email) > 254 or not EMAIL.match(email):
        raise GovernanceError("Enter a valid email address.")
    domain = signup_domain()
    if domain and not email.endswith("@" + domain):
        raise GovernanceError(f"Use your company email address (@{domain}).")
    return email


def _clean_name(name) -> str:
    name = " ".join((name or "").split()) if isinstance(name, str) else ""
    if not 2 <= len(name) <= 60 or any(ord(c) < 32 for c in name):
        raise GovernanceError("Enter your name (2 to 60 characters).")
    return name


# ---------------------------------------------------------------- sign up and approval
def signup(name, email, password) -> None:
    if not signup_enabled():
        raise GovernanceError("Sign-up is switched off. Ask your administrator for an account.")
    name, email = _clean_name(name), clean_email(email)
    admins._check_new_password(password)
    init_db()
    hashed = admins.hash_password(password)
    with get_conn() as conn:
        if conn.execute("SELECT 1 FROM user_logins WHERE email = ?", (email,)).fetchone():
            raise GovernanceError("This email already has an account. Sign in instead.")
        row = conn.execute("SELECT status FROM signups WHERE email = ?", (email,)).fetchone()
        if row and row["status"] == "pending":
            raise GovernanceError("A request for this email is already waiting for approval.")
        if row:   # an earlier request was rejected: allow asking again
            conn.execute("UPDATE signups SET name=?, password_hash=?, status='pending', created_at=" + _NOW +
                         " WHERE email = ?", (name, hashed, email))
        else:
            conn.execute("INSERT INTO signups (email, name, password_hash) VALUES (?, ?, ?)", (email, name, hashed))


def list_signups() -> list:
    init_db()
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, name, email, created_at FROM signups WHERE status = 'pending' ORDER BY id")]


def approve_signup(signup_id: int, department: str) -> str:
    """Create the user in the chosen department. Returns the user name."""
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM signups WHERE id = ? AND status = 'pending'", (signup_id,)).fetchone()
        if row is None:
            raise GovernanceError("That request no longer exists.")
        if conn.execute("SELECT 1 FROM departments WHERE name = ?", (department,)).fetchone() is None:
            raise GovernanceError(f"Choose a department first. '{department}' does not exist.")
        taken = {r["name"] for r in conn.execute("SELECT name FROM users")}
    name, n = row["name"], 1
    while name in taken:        # two people can share a name: the second becomes "Name 2"
        n += 1
        name = f"{row['name']} {n}"
    create_user(name, department)
    with get_conn() as conn:
        uid = conn.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()["id"]
        conn.execute("INSERT INTO user_logins (user_id, email, password_hash) VALUES (?, ?, ?)",
                     (uid, row["email"], row["password_hash"]))
        conn.execute("DELETE FROM signups WHERE id = ?", (signup_id,))
    return name


def reject_signup(signup_id: int) -> str:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT email FROM signups WHERE id = ? AND status = 'pending'", (signup_id,)).fetchone()
        if row is None:
            raise GovernanceError("That request no longer exists.")
        conn.execute("UPDATE signups SET status = 'rejected' WHERE id = ?", (signup_id,))
    return row["email"]


# ---------------------------------------------------------------- admin: give a user a login
def add_person(name: str, department: str, email) -> str:
    """Create a user who signs in with an email. Returns the password, which is not kept anywhere.
    If the email cannot be used, no user is left behind."""
    email, password = clean_email(email), admins.new_password()
    create_user(name, department)
    try:
        set_login(name.strip(), email, password)
    except Exception:
        delete_unused_user(name.strip())
        raise
    return password


def set_login(user_name: str, email, password) -> None:
    """Create or replace the email + password of a user. Their open sessions end."""
    email = clean_email(email)
    admins._check_new_password(password)
    init_db()
    with get_conn() as conn:
        user = conn.execute("SELECT id FROM users WHERE name = ?", (user_name,)).fetchone()
        if user is None:
            raise GovernanceError(f"Unknown user '{user_name}'.")
        taken = conn.execute("SELECT user_id FROM user_logins WHERE email = ?", (email,)).fetchone()
        if taken and taken["user_id"] != user["id"]:
            raise GovernanceError("This email belongs to another user.")
        conn.execute("DELETE FROM signups WHERE email = ? AND status = 'rejected'", (email,))  # the admin decided again
        if conn.execute("SELECT 1 FROM signups WHERE email = ?", (email,)).fetchone():
            raise GovernanceError("This email has a sign-up request. Approve or reject that request first.")
        try:
            conn.execute(
                """INSERT INTO user_logins (user_id, email, password_hash) VALUES (?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET email = excluded.email, password_hash = excluded.password_hash""",
                (user["id"], email, admins.hash_password(password)))
        except sqlite3.IntegrityError:
            raise GovernanceError("This email belongs to another user.") from None
        conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (user["id"],))


def remove_login(user_name: str) -> None:
    init_db()
    with get_conn() as conn:
        user = conn.execute("SELECT id FROM users WHERE name = ?", (user_name,)).fetchone()
        if user is None:
            raise GovernanceError(f"Unknown user '{user_name}'.")
        conn.execute("DELETE FROM user_logins WHERE user_id = ?", (user["id"],))
        conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (user["id"],))


# ---------------------------------------------------------------- sign in
_DUMMY = None


def login(email, password) -> dict:
    """Check email + password. Returns {'token', 'user', 'department'} or raises LoginError."""
    global _DUMMY
    init_db()
    email = (email or "").strip().lower() if isinstance(email, str) else ""
    password = password if isinstance(password, str) and len(password) <= 200 else ""
    with get_conn() as conn:
        row = conn.execute(
            """SELECT u.id AS id, u.name AS user, u.is_active AS active, d.name AS department, l.password_hash AS ph
               FROM user_logins l JOIN users u ON u.id = l.user_id JOIN departments d ON d.id = u.department_id
               WHERE l.email = ?""", (email,)).fetchone()
        pending = None if row else conn.execute(
            "SELECT status, password_hash AS ph FROM signups WHERE email = ?", (email,)).fetchone()
    stored = row["ph"] if row else pending["ph"] if pending else None
    if stored is None:                      # unknown email: spend the same time, give the same answer
        _DUMMY = _DUMMY or admins.hash_password("not a real password")
        admins.check_password(password, _DUMMY)
        raise LoginError("Email or password is wrong.")
    if not admins.check_password(password, stored):
        raise LoginError("Email or password is wrong.")
    if pending:
        raise LoginError("Your sign-up is waiting for administrator approval." if pending["status"] == "pending"
                         else "Your sign-up was not approved. Ask your administrator.", 403)
    if not row["active"]:
        raise LoginError("This account is disabled. Ask your administrator.", 403)
    token = SESSION_PREFIX + secrets.token_urlsafe(32)
    with get_conn() as conn:
        conn.execute(f"DELETE FROM user_sessions WHERE expires_at < {_NOW}")
        conn.execute(
            f"INSERT INTO user_sessions (token_hash, user_id, expires_at) VALUES (?, ?, "
            f"strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '+{SESSION_HOURS} hours'))", (hash_key(token), row["id"]))
    return {"token": token, "user": row["user"], "department": row["department"]}


def session_user(token):
    """{'user', 'department'} for a live session token, otherwise None."""
    if not isinstance(token, str) or not token.startswith(SESSION_PREFIX):
        return None
    init_db()
    with get_conn() as conn:
        row = conn.execute(
            f"""SELECT u.name AS user, d.name AS department
                FROM user_sessions s JOIN users u ON u.id = s.user_id JOIN departments d ON d.id = u.department_id
                WHERE s.token_hash = ? AND s.expires_at > {_NOW} AND u.is_active = 1""",
            (hash_key(token.strip()),)).fetchone()
    return dict(row) if row else None


def change_password(user_name: str, current, new, keep_token=None) -> None:
    """A signed-in employee changes their own password. Other open sessions end; the one in use (keep_token) stays."""
    init_db()
    with get_conn() as conn:
        row = conn.execute(
            """SELECT u.id AS id, l.password_hash AS ph FROM users u JOIN user_logins l ON l.user_id = u.id
               WHERE u.name = ? AND u.is_active = 1""", (user_name,)).fetchone()
    if row is None:
        raise GovernanceError("This account signs in with an API key, not a password. Ask your administrator.")
    if not isinstance(current, str) or not admins.check_password(current[:200], row["ph"]):
        raise GovernanceError("Your current password is wrong.")
    if current == new:
        raise GovernanceError("Choose a password that is different from the current one.")
    admins._check_new_password(new)
    with get_conn() as conn:
        conn.execute("UPDATE user_logins SET password_hash = ? WHERE user_id = ?", (admins.hash_password(new), row["id"]))
        if isinstance(keep_token, str) and keep_token.startswith(SESSION_PREFIX):
            conn.execute("DELETE FROM user_sessions WHERE user_id = ? AND token_hash != ?", (row["id"], hash_key(keep_token.strip())))
        else:
            conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (row["id"],))


def logout(token) -> None:
    if isinstance(token, str) and token.startswith(SESSION_PREFIX):
        init_db()
        with get_conn() as conn:
            conn.execute("DELETE FROM user_sessions WHERE token_hash = ?", (hash_key(token.strip()),))
