"""Projects: a name, one department, and the people who work on it (Shared projects, version 0.5.0).

Members may come from any department. A project gives no extra rights to use AI: what somebody may use is still
decided by their own department. Heads of department are kept in users.py.
"""
import sqlite3

from app.governance.db import get_conn, init_db
from app.governance.users import GovernanceError

MIN_NAME, MAX_NAME = 2, 60
MAX_ADD = 200  # people added in one go


def _clean_name(name) -> str:
    name = " ".join(str(name or "").split())
    if not MIN_NAME <= len(name) <= MAX_NAME or not name.isprintable():
        raise GovernanceError(f"The project name must have {MIN_NAME} to {MAX_NAME} characters.")
    return name


def _project(conn, project_id: int):
    row = conn.execute("SELECT id, name FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise GovernanceError("That project no longer exists.")
    return row


def _user(conn, name: str):
    row = conn.execute("SELECT id, is_active FROM users WHERE name = ?", (name,)).fetchone()
    if row is None:
        raise GovernanceError(f"Unknown user '{name}'.")
    return row


def list_projects() -> list:
    """Every project with its members. People without access stay in the list, with active = 0."""
    init_db()
    with get_conn() as conn:
        found = [dict(r) for r in conn.execute(
            """SELECT p.id, p.name, d.name AS department FROM projects p
               JOIN departments d ON d.id = p.department_id ORDER BY p.name COLLATE NOCASE""")]
        members: dict = {}
        for r in conn.execute(
                """SELECT m.project_id, u.name AS user, d.name AS department, u.is_active AS active
                   FROM project_members m JOIN users u ON u.id = m.user_id
                   JOIN departments d ON d.id = u.department_id ORDER BY u.name COLLATE NOCASE"""):
            members.setdefault(r["project_id"], []).append(
                {"user": r["user"], "department": r["department"], "active": r["active"]})
    return [{**p, "members": members.get(p["id"], [])} for p in found]


def create_project(name: str, department: str) -> int:
    name = _clean_name(name)
    init_db()
    try:
        with get_conn() as conn:
            dept = conn.execute("SELECT id FROM departments WHERE name = ?", (department,)).fetchone()
            if dept is None:
                raise GovernanceError(f"Unknown department '{department}'.")
            return conn.execute("INSERT INTO projects (name, department_id) VALUES (?, ?)",
                                (name, dept["id"])).lastrowid
    except sqlite3.IntegrityError:
        raise GovernanceError(f"There is already a project called '{name}'.") from None


def rename_project(project_id: int, name: str) -> tuple:
    """Returns (old name, new name)."""
    name = _clean_name(name)
    init_db()
    try:
        with get_conn() as conn:
            old = _project(conn, project_id)["name"]
            conn.execute("UPDATE projects SET name = ? WHERE id = ?", (name, project_id))
    except sqlite3.IntegrityError:
        raise GovernanceError(f"There is already a project called '{name}'.") from None
    return old, name


def delete_project(project_id: int) -> str:
    """Delete a project, its member list and its shared results. The people are not touched. Returns its name."""
    from app.governance import shared  # imported here: shared.py is only needed for this
    init_db()
    with get_conn() as conn:
        conn.execute("PRAGMA secure_delete = ON")
        name = _project(conn, project_id)["name"]
        shared.delete_for_project(conn, project_id)
        conn.execute("DELETE FROM project_members WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    return name


def add_members(project_id: int, names: list) -> str:
    """Add people to a project: all of them or, when one is wrong, nobody. Returns the project's name."""
    names = list(dict.fromkeys(names))
    if not names:
        raise GovernanceError("Choose at least one person.")
    if len(names) > MAX_ADD:
        raise GovernanceError(f"Add at most {MAX_ADD} people at a time.")
    init_db()
    with get_conn() as conn:
        project = _project(conn, project_id)
        for name in names:
            user = _user(conn, name)
            if not user["is_active"]:
                raise GovernanceError(f"Access is turned off for {name}. Turn it on first.")
            conn.execute("INSERT OR IGNORE INTO project_members (project_id, user_id) VALUES (?, ?)",
                         (project_id, user["id"]))
    return project["name"]


def remove_member(project_id: int, name: str) -> str:
    """Take one person out of a project. Returns the project's name."""
    init_db()
    with get_conn() as conn:
        project = _project(conn, project_id)
        if not conn.execute("DELETE FROM project_members WHERE project_id = ? AND user_id = ?",
                            (project_id, _user(conn, name)["id"])).rowcount:
            raise GovernanceError(f"{name} is not in this project.")
    return project["name"]
