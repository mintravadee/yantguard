"""Shared results: one question and its answer, shared with a project (Shared projects, version 0.5.0).

An employee picks one answer of their own saved chat. A head of the project's department or an admin approves or
rejects it. The rest of the chat stays private.

  waiting   the author, the heads of the project's department and the admins can open it
  approved  also every active member of the project
  rejected  only the author, with the reason

Anyone who may open an approved result can start a private chat from it. That chat remembers the author. The copied
answer cannot be shared again as one's own; a new answer from that chat can, and then says whose result it is based on.

Everything is masked by the security filter (title, question AND answer) and then encrypted, like saved chats. If the
filter fails, nothing is shared. Shared results stay until somebody removes them. A result that a person may not open
looks the same as one that does not exist. Texts and titles are never written to a log.
"""
import hashlib
import sqlite3

from app.governance import admins, chats
from app.governance.chats import ChatError
from app.governance.db import get_conn, init_db
from app.governance.users import GovernanceError

MAX_TITLE, MAX_REASON = chats.MAX_TITLE, 200
MAX_ANSWER = 20_000          # longer answers are hard to review
MAX_PER_PROJECT = 500        # waiting and approved ones: nobody but the author can see or remove a rejected one
LOCKED_TITLE = "Locked result"
NOT_FOUND = "This shared result was not found."
_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"

# "me" is the signed-in employee. A head leads the department they are in now, so both columns must match.
_COLUMNS = """r.id, r.project_id, p.name AS project, a.name AS author, r.author_id, r.title, r.status, r.created_at, r.based_on,
              r.decided_at, COALESCE(h.name, r.decided_admin) AS decided_by"""
_FROM = """FROM shared_results r JOIN projects p ON p.id = r.project_id JOIN users a ON a.id = r.author_id
           LEFT JOIN users h ON h.id = r.decided_user"""
_IS_MEMBER = "EXISTS (SELECT 1 FROM project_members m WHERE m.project_id = r.project_id AND m.user_id = :me)"
_IS_HEAD = """EXISTS (SELECT 1 FROM department_heads d JOIN users u ON u.id = d.user_id
                      WHERE d.user_id = :me AND d.department_id = p.department_id AND u.department_id = p.department_id)"""


def _mask(*texts: str) -> list:
    try:
        return chats._mask(*texts)
    except ChatError:
        raise ChatError("The security filter had a problem, so nothing was shared.", 503) from None


def _check(question: str, answer: str) -> str:
    """A fingerprint of the preview. It changes when the filter would hide something else by now."""
    return hashlib.sha256(f"{question}\0{answer}".encode()).hexdigest()


def _shown(row) -> dict:
    """A line for a list: the title, never the question or the answer."""
    line = {k: row[k] for k in ("id", "project_id", "project", "author", "status", "created_at", "decided_at", "decided_by",
                                "based_on")}
    return {**line, "title": chats._decrypt(row["title"]) or LOCKED_TITLE}


def _open(row, reason: bool) -> dict:
    texts = {k: chats._decrypt(row[k]) for k in ("title", "question", "answer")}
    if None in texts.values():
        raise ChatError("This result cannot be opened because its key is missing. Ask your administrator.", 409)
    texts["reason"] = (chats._decrypt(row["reason"]) if row["reason"] else None) if reason else None
    return {**_shown(row), **texts}


# ---------------------------------------------------------------- sharing (only from the person's own saved chat)
def _exchange(user: str, message_id: int) -> tuple:
    """(question, answer, based_on) of one saved answer in one of this person's own chats."""
    init_db()
    with get_conn() as conn:
        uid = chats._user_id(conn, user)
        answer = conn.execute("""SELECT m.id, m.chat_id, m.content, c.based_on, c.copied_answer FROM chat_messages m JOIN chats c ON c.id = m.chat_id
                                 WHERE m.id = ? AND m.role = 'assistant' AND c.user_id = ?""", (message_id, uid)).fetchone()
        question = answer and conn.execute("""SELECT content FROM chat_messages WHERE chat_id = ? AND id < ? AND role = 'user'
                                              ORDER BY id DESC LIMIT 1""", (answer["chat_id"], answer["id"])).fetchone()
    if not question:
        raise ChatError("This answer is no longer in your saved chats.", 404)
    if answer["id"] == answer["copied_answer"]:
        raise ChatError(f"This answer is already shared, by {answer['based_on']}. Ask something new and share that answer.")
    texts = chats._decrypt(question["content"]), chats._decrypt(answer["content"])
    if None in texts:
        raise ChatError("This chat cannot be opened because its key is missing. Ask your administrator.", 409)
    if len(texts[1]) > MAX_ANSWER:
        raise ChatError(f"This answer is too long to share (more than {MAX_ANSWER:,} characters).")
    return *texts, answer["based_on"]


def my_projects(user: str) -> list:
    init_db()
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT p.id, p.name FROM projects p JOIN project_members m ON m.project_id = p.id
               WHERE m.user_id = ? ORDER BY p.name COLLATE NOCASE""", (chats._user_id(conn, user),))]


def preview(user: str, message_id: int) -> dict:
    """Exactly what would be shared: private data is already hidden."""
    question, answer, based_on = _exchange(user, message_id)
    question, answer = _mask(question, answer)
    return {"title": chats._title(question), "question": question, "answer": answer,
            "based_on": based_on, "check": _check(question, answer), "projects": my_projects(user)}


def share(user: str, message_id: int, project_id: int, title, check: str) -> int:
    """Send one answer to a project for approval. check comes from preview(). Returns the id."""
    if not chats._title(title, fallback=""):
        raise ChatError("Type a title.")
    question, answer, based_on = _exchange(user, message_id)
    question, answer, title = _mask(question, answer, str(title))
    if _check(question, answer) != check:
        raise ChatError("The text changed since you looked at it. Close this window and click Share again.", 409)
    values = [chats._encrypt(t) for t in (chats._title(title), question, answer)]
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")  # the member list and the limit must still be true when it is saved
        uid = chats._user_id(conn, user)
        project = conn.execute("""SELECT p.name FROM projects p JOIN project_members m ON m.project_id = p.id
                                  WHERE p.id = ? AND m.user_id = ?""", (project_id, uid)).fetchone()
        if project is None:
            raise ChatError("You are not in this project.", 403)
        if conn.execute("SELECT 1 FROM shared_results WHERE project_id = ? AND source_message = ? AND status != 'rejected'",
                        (project_id, message_id)).fetchone():
            raise ChatError(f"You already shared this answer with {project['name']}.", 409)
        if conn.execute("SELECT COUNT(*) FROM shared_results WHERE project_id = ? AND status != 'rejected'",
                        (project_id,)).fetchone()[0] >= MAX_PER_PROJECT:
            raise ChatError(f"This project is full ({MAX_PER_PROJECT} shared results). Ask an administrator to remove old ones.")
        return conn.execute("""INSERT INTO shared_results (project_id, author_id, source_message, based_on, title, question, answer)
                               VALUES (?, ?, ?, ?, ?, ?, ?)""", (project_id, uid, message_id, based_on, *values)).lastrowid


# ---------------------------------------------------------------- employees
def list_for_user(user: str) -> dict:
    """approved: from their projects. mine: everything they shared. to_approve: waiting for them as a head.
    news: ids of their own results that were decided since they last looked."""
    init_db()
    with get_conn() as conn:
        me = {"me": chats._user_id(conn, user)}

        def rows(where):
            return [_shown(r) for r in conn.execute(f"SELECT {_COLUMNS} {_FROM} WHERE {where} ORDER BY r.id DESC", me)]
        news = [r["id"] for r in conn.execute("SELECT id FROM shared_results WHERE author_id = :me AND author_news = 1", me)]
        return {"projects": my_projects(user), "news": news,
                "approved": rows(f"r.status = 'approved' AND ({_IS_MEMBER} OR {_IS_HEAD})"),
                "mine": rows("r.author_id = :me"),
                "to_approve": rows(f"r.status = 'waiting' AND r.author_id != :me AND {_IS_HEAD}")}


def mark_seen(user: str) -> None:
    """The author has seen the decisions about their results."""
    init_db()
    with get_conn() as conn:
        conn.execute("UPDATE shared_results SET author_news = 0 WHERE author_id = ? AND author_news = 1", (chats._user_id(conn, user),))


def _for_user(conn, uid: int, result_id: int):
    """The result when this person may open it. Anything else is "not found"."""
    row = conn.execute(f"""SELECT {_COLUMNS}, r.question, r.answer, r.reason, {_IS_HEAD} AS i_am_head {_FROM}
                           WHERE r.id = :id AND (r.author_id = :me OR (r.status = 'approved' AND {_IS_MEMBER})
                                                 OR (r.status IN ('waiting', 'approved') AND {_IS_HEAD}))""",
                       {"id": result_id, "me": uid}).fetchone()
    if row is None:
        raise ChatError(NOT_FOUND, 404)
    return row


def open_for_user(user: str, result_id: int) -> dict:
    init_db()
    with get_conn() as conn:
        uid = chats._user_id(conn, user)
        row = _for_user(conn, uid, result_id)
    mine, head = row["author_id"] == uid, bool(row["i_am_head"])
    return {**_open(row, reason=mine), "can_decide": head and not mine and row["status"] == "waiting",
            "can_remove": mine or (head and row["status"] == "approved")}


def use(user: str, result_id: int) -> int:
    """Start a private chat of this person from an approved result. Returns the chat id."""
    result = open_for_user(user, result_id)
    if result["status"] != "approved":
        raise ChatError("Only an approved result can be used.", 409)
    return chats.start_from_result(user, result["title"], result["question"], result["answer"], result["author"])


def _decide(conn, result_id: int, approve: bool, reason, *, user_id=None, admin=None) -> None:
    done = conn.execute(f"""UPDATE shared_results SET status = ?, reason = ?, decided_user = ?, decided_admin = ?, decided_at = {_NOW},
                                author_news = 1
                            WHERE id = ? AND status = 'waiting'""",
                        ("approved" if approve else "rejected", None if approve else reason, user_id, admin, result_id)).rowcount
    if not done:
        raise ChatError("Somebody already decided on this one.", 409)


def _clean_reason(reason) -> str | None:
    reason = " ".join(str(reason or "").split())[:MAX_REASON]
    return chats._encrypt(_mask(reason)[0]) if reason else None


def decide_as_head(user: str, result_id: int, approve: bool, reason=None) -> None:
    init_db()
    reason = _clean_reason(reason)
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")  # still head when it is saved
        uid = chats._user_id(conn, user)
        row = _for_user(conn, uid, result_id)
        if not row["i_am_head"]:
            raise ChatError("Only a head of this department can do that.", 403)
        if row["author_id"] == uid:
            raise ChatError("You cannot approve your own result. Another head or an administrator can.", 403)
        _decide(conn, result_id, approve, reason, user_id=uid)
    admins.log_action(None, "head approved result" if approve else "head rejected result", f"{user} -> {row['project']}")


def remove_as_user(user: str, result_id: int) -> None:
    """The author can always take it back. A head can remove an approved one."""
    init_db()
    with get_conn() as conn:
        conn.execute("PRAGMA secure_delete = ON")
        conn.execute("BEGIN IMMEDIATE")
        uid = chats._user_id(conn, user)
        row = _for_user(conn, uid, result_id)
        if row["author_id"] != uid and not (row["i_am_head"] and row["status"] == "approved"):
            raise ChatError("Only the author, a head of the department or an administrator can remove this.", 403)
        conn.execute("DELETE FROM shared_results WHERE id = ?", (result_id,))
    if row["author_id"] != uid:
        admins.log_action(None, "head removed result", f"{user} -> {row['project']}")


# ---------------------------------------------------------------- admins (rejected results are only for their author)
def list_for_admin() -> list:
    init_db()
    with get_conn() as conn:
        return [_shown(r) for r in conn.execute(f"SELECT {_COLUMNS} {_FROM} WHERE r.status != 'rejected' ORDER BY r.id DESC")]


def _for_admin(conn, result_id: int):
    row = conn.execute(f"SELECT {_COLUMNS}, r.question, r.answer, r.reason {_FROM} WHERE r.id = ? AND r.status != 'rejected'",
                       (result_id,)).fetchone()
    if row is None:
        raise GovernanceError(NOT_FOUND)
    return row


def open_for_admin(result_id: int) -> dict:
    init_db()
    with get_conn() as conn:
        row = _for_admin(conn, result_id)
    try:
        return _open(row, reason=False)
    except ChatError as exc:
        raise GovernanceError(str(exc)) from None


def decide_as_admin(admin: str, result_id: int, approve: bool, reason=None) -> str:
    """Returns the project's name."""
    init_db()
    try:
        reason = _clean_reason(reason)
        with get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = _for_admin(conn, result_id)
            _decide(conn, result_id, approve, reason, admin=admin)
    except ChatError as exc:
        raise GovernanceError(str(exc)) from None
    return row["project"]


def remove_as_admin(result_id: int) -> str:
    """Returns the project's name."""
    init_db()
    with get_conn() as conn:
        conn.execute("PRAGMA secure_delete = ON")
        conn.execute("BEGIN IMMEDIATE")
        row = _for_admin(conn, result_id)
        conn.execute("DELETE FROM shared_results WHERE id = ?", (result_id,))
    return row["project"]


def delete_for_project(conn: sqlite3.Connection, project_id: int) -> None:
    """Part of deleting a project (same transaction)."""
    conn.execute("DELETE FROM shared_results WHERE project_id = ?", (project_id,))
