"""v0.3.1: saved chats for the YantChat sidebar.

Each chat belongs to one employee, and every query here filters by that employee, so one person can never
read, rename or delete another person's chat (a wrong or foreign id looks the same as "not found").
Admins have no screen for chat text; the dashboard only shows the usual usage numbers.
Titles, questions and answers are stored encrypted, with the same key as the provider API keys (secret.key), so a
copy of the database alone cannot be read. Without that key the chats are lost: back up both files.
Limits keep the database small: 200 chats per person (the least recently used go first), 400 messages per chat.
"""
import logging

from app.governance.db import get_conn, init_db

logger = logging.getLogger(__name__)

ENCRYPTED = "enc1:"  # in front of encrypted text; anything without it was saved by an older version
LOCKED_TITLE = "Locked chat"
MAX_CHATS, MAX_MESSAGES = 200, 400
MAX_TITLE, MAX_QUESTION, MAX_ANSWER = 80, 4000, 100_000


class ChatError(Exception):
    """A problem the person can read. status is the HTTP code the page should get."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _encrypt(text: str) -> str:
    from app.governance import providers  # imported here: init_db() uses this module, providers uses init_db()
    try:
        return ENCRYPTED + providers.encrypt(text)
    except ValueError:  # YANTGUARD_SECRET_KEY or secret.key is not a valid key
        raise ChatError("Chats cannot be saved right now. Ask your administrator.", 503) from None


def _decrypt(text: str) -> str | None:
    """The readable text, or None when the key is missing or was changed."""
    if not text.startswith(ENCRYPTED):
        return text
    from app.governance import providers
    return providers.decrypt(text.removeprefix(ENCRYPTED)) or None


def encrypt_old_chats() -> int:
    """Encrypt chats saved by a version that stored plain text. Called once per start by init_db().

    All or nothing: if it stops halfway, the database is as it was and the next start tries again.
    Returns how many texts were encrypted."""
    done = 0
    with get_conn() as conn:
        conn.execute("PRAGMA secure_delete = ON")  # overwrite the plain text that is replaced
        conn.execute("BEGIN IMMEDIATE")
        for table, column in (("chats", "title"), ("chat_messages", "content")):
            rows = conn.execute(f"SELECT id, {column} AS text FROM {table} WHERE substr({column}, 1, ?) != ?",
                                (len(ENCRYPTED), ENCRYPTED)).fetchall()
            for r in rows:
                conn.execute(f"UPDATE {table} SET {column} = ? WHERE id = ?", (_encrypt(r["text"]), r["id"]))
            done += len(rows)
    if done:
        logger.info("Encrypted %d saved chat texts", done)
        with get_conn() as conn:
            conn.execute("VACUUM")  # also drops leftovers of chats that were deleted earlier
    return done


def _title(text, fallback="New chat") -> str:
    t = " ".join(str(text or "").split())
    if len(t) > MAX_TITLE:
        t = t[: MAX_TITLE - 3].rstrip() + "..."
    return t or fallback


def _user_id(conn, user: str) -> int:
    row = conn.execute("SELECT id FROM users WHERE name = ? AND is_active = 1", (user,)).fetchone()
    if row is None:
        raise ChatError("Account not found.", 401)
    return row["id"]


def _own_chat(conn, uid: int, chat_id):
    try:
        chat_id = int(chat_id)
    except (TypeError, ValueError):
        raise ChatError("Chat not found.", 404) from None
    row = conn.execute("SELECT id, title FROM chats WHERE id = ? AND user_id = ?", (chat_id, uid)).fetchone()
    if row is None:
        raise ChatError("Chat not found.", 404)
    return row


def list_chats(user: str) -> list:
    init_db()
    with get_conn() as conn:
        uid = _user_id(conn, user)
        rows = conn.execute(
            "SELECT id, title, updated_at FROM chats WHERE user_id = ? ORDER BY updated_at DESC, id DESC LIMIT ?",
            (uid, MAX_CHATS)).fetchall()
    return [{**dict(r), "title": _decrypt(r["title"]) or LOCKED_TITLE} for r in rows]


def get_chat(user: str, chat_id) -> dict:
    init_db()
    with get_conn() as conn:
        uid = _user_id(conn, user)
        chat = _own_chat(conn, uid, chat_id)
        rows = conn.execute(
            "SELECT role, content, provider, model, tokens, created_at FROM chat_messages WHERE chat_id = ? ORDER BY id",
            (chat["id"],)).fetchall()
    title, messages = _decrypt(chat["title"]), [{**dict(r), "content": _decrypt(r["content"])} for r in rows]
    if title is None or any(m["content"] is None for m in messages):
        raise ChatError("This chat cannot be opened because its key is missing. Ask your administrator.", 409)
    return {"id": chat["id"], "title": title, "messages": messages}


def save_exchange(user: str, chat_id, title, question: str, answer: str,
                  provider=None, model=None, tokens=None, replace_last: bool = False) -> int:
    """Add one question and its answer to a chat (a new chat when chat_id is empty). Returns the chat id.
    replace_last=True first removes the chat's last question + answer (used by Regenerate and Edit last message)."""
    question, answer = (question or "").strip(), (answer or "").strip()
    if not question or not answer:
        raise ChatError("Nothing to save.")
    if len(question) > MAX_QUESTION or len(answer) > MAX_ANSWER:
        raise ChatError("That message is too long to save.")
    init_db()
    with get_conn() as conn:
        uid = _user_id(conn, user)
        if chat_id in (None, "", 0):
            cur = conn.execute("INSERT INTO chats (user_id, title) VALUES (?, ?)", (uid, _encrypt(_title(title or question))))
            chat_id = cur.lastrowid
            old = conn.execute("SELECT id FROM chats WHERE user_id = ? ORDER BY updated_at DESC, id DESC LIMIT -1 OFFSET ?",
                               (uid, MAX_CHATS)).fetchall()
            for r in old:
                conn.execute("DELETE FROM chat_messages WHERE chat_id = ?", (r["id"],))
                conn.execute("DELETE FROM chats WHERE id = ?", (r["id"],))
        else:
            chat_id = _own_chat(conn, uid, chat_id)["id"]
            if replace_last:
                last = conn.execute("SELECT id FROM chat_messages WHERE chat_id = ? ORDER BY id DESC LIMIT 2",
                                    (chat_id,)).fetchall()
                for r in last:
                    conn.execute("DELETE FROM chat_messages WHERE id = ?", (r["id"],))
            count = conn.execute("SELECT COUNT(*) AS n FROM chat_messages WHERE chat_id = ?", (chat_id,)).fetchone()["n"]
            if count + 2 > MAX_MESSAGES:
                raise ChatError("This chat is full. Start a new chat to keep going.")
        conn.execute("INSERT INTO chat_messages (chat_id, role, content) VALUES (?, 'user', ?)", (chat_id, _encrypt(question)))
        conn.execute("INSERT INTO chat_messages (chat_id, role, content, provider, model, tokens) "
                     "VALUES (?, 'assistant', ?, ?, ?, ?)",
                     (chat_id, _encrypt(answer), (provider or None) and str(provider)[:60], (model or None) and str(model)[:120],
                      int(tokens) if isinstance(tokens, (int, float)) and tokens >= 0 else None))
        conn.execute("UPDATE chats SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?", (chat_id,))
    return chat_id


def rename_chat(user: str, chat_id, title) -> str:
    title = _title(title, fallback="")
    if not title:
        raise ChatError("Type a name for the chat.")
    init_db()
    with get_conn() as conn:
        uid = _user_id(conn, user)
        chat = _own_chat(conn, uid, chat_id)
        conn.execute("UPDATE chats SET title = ? WHERE id = ?", (_encrypt(title), chat["id"]))
    return title


def delete_chat(user: str, chat_id) -> None:
    init_db()
    with get_conn() as conn:
        uid = _user_id(conn, user)
        chat = _own_chat(conn, uid, chat_id)
        conn.execute("DELETE FROM chat_messages WHERE chat_id = ?", (chat["id"],))
        conn.execute("DELETE FROM chats WHERE id = ?", (chat["id"],))


def delete_all(user: str) -> int:
    """Delete every chat of this person. Returns how many chats were removed."""
    init_db()
    with get_conn() as conn:
        uid = _user_id(conn, user)
        ids = [r["id"] for r in conn.execute("SELECT id FROM chats WHERE user_id = ?", (uid,)).fetchall()]
        for cid in ids:
            conn.execute("DELETE FROM chat_messages WHERE chat_id = ?", (cid,))
        conn.execute("DELETE FROM chats WHERE user_id = ?", (uid,))
    return len(ids)
