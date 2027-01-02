"""Projects and heads of department (Shared projects, part 1)."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.governance import admins, projects, users
from app.governance.db import db_path, get_conn, init_db
from app.governance.users import GovernanceError
from app.main import app

API = "/dashboard/api"


@pytest.fixture(autouse=True)
def people():
    for dept, names in (("Support", ("Ann", "Ben")), ("Sales", ("Cat", "Dan"))):
        users.create_department(dept)
        for name in names:
            users.create_user(name, dept)


@pytest.fixture
def client():
    admins.create_admin("boss", "correct horse")
    c = TestClient(app, client=("127.0.0.1", 50000))
    assert c.post(f"{API}/login", json={"username": "boss", "password": "correct horse"}).status_code == 200
    return c


def members(project_id):
    return [m["user"] for p in projects.list_projects() if p["id"] == project_id for m in p["members"]]


def heads():
    return {u["user"]: u["department"] for u in users.list_users() if u["head"]}


# ------------------------------------------------------------ projects
def test_a_project_has_a_department_and_people_from_any_department():
    website = projects.create_project("  Web   site ", "Support")
    assert projects.add_members(website, ["Dan", "Ann", "Ann"]) == "Web site"
    assert projects.list_projects() == [{"id": website, "name": "Web site", "department": "Support", "members": [
        {"user": "Ann", "department": "Support", "active": 1}, {"user": "Dan", "department": "Sales", "active": 1}]}]


@pytest.mark.parametrize("name", ["", " ", "x", "y" * 61, "a\x00b", None])
def test_wrong_names_are_refused(name):
    with pytest.raises(GovernanceError):
        projects.create_project(name, "Support")
    good = projects.create_project("Good", "Support")
    with pytest.raises(GovernanceError):
        projects.rename_project(good, name)
    assert [p["name"] for p in projects.list_projects()] == ["Good"]


def test_two_projects_cannot_have_the_same_name():
    projects.create_project("Website", "Support")
    other = projects.create_project("Other", "Sales")
    with pytest.raises(GovernanceError, match="already a project"):
        projects.create_project("WEBSITE", "Sales")
    with pytest.raises(GovernanceError, match="already a project"):
        projects.rename_project(other, "website")
    assert projects.rename_project(other, "OTHER") == ("Other", "OTHER")  # its own name in capitals is fine


def test_a_project_needs_a_department_that_exists():
    with pytest.raises(GovernanceError, match="Unknown department"):
        projects.create_project("Website", "Nope")


def test_adding_people_is_all_or_nothing():
    p = projects.create_project("Website", "Support")
    users.set_user_active("Ben", False)
    for names, message in ((["Ann", "Nobody"], "Unknown user"), (["Ann", "Ben"], "turned off"), ([], "at least one"),
                           ([str(i) for i in range(projects.MAX_ADD + 1)], "at most")):
        with pytest.raises(GovernanceError, match=message):
            projects.add_members(p, names)
    assert members(p) == []


def test_someone_without_access_stays_in_the_list_and_is_marked():
    p = projects.create_project("Website", "Support")
    projects.add_members(p, ["Ann"])
    users.set_user_active("Ann", False)
    assert projects.list_projects()[0]["members"] == [{"user": "Ann", "department": "Support", "active": 0}]
    assert projects.remove_member(p, "Ann") == "Website"
    with pytest.raises(GovernanceError, match="not in this project"):
        projects.remove_member(p, "Ann")


def test_deleting_a_project_keeps_the_people_and_other_projects():
    first, second = projects.create_project("First", "Support"), projects.create_project("Second", "Support")
    for p in (first, second):
        projects.add_members(p, ["Ann", "Cat"])
    assert projects.delete_project(first) == "First"
    assert [p["name"] for p in projects.list_projects()] == ["Second"] and members(second) == ["Ann", "Cat"]
    assert len(users.list_users()) == 4
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM project_members").fetchone()[0] == 2
    for change in (lambda: projects.delete_project(first), lambda: projects.rename_project(first, "New"),
                   lambda: projects.add_members(first, ["Ann"]), lambda: projects.remove_member(first, "Ann")):
        with pytest.raises(GovernanceError, match="no longer exists"):
            change()


# ------------------------------------------------------------ heads of department
def test_a_department_can_have_several_heads():
    assert users.set_head("Ann", True) == "Support"
    users.set_head("Ann", True)
    users.set_head("Ben", True)
    assert heads() == {"Ann": "Support", "Ben": "Support"}
    users.set_head("Ann", False)
    assert heads() == {"Ben": "Support"}
    with pytest.raises(GovernanceError, match="Unknown user"):
        users.set_head("Nobody", True)


def test_moving_to_another_department_ends_being_head():
    users.set_head("Ann", True)
    users.move_user("Ann", "Support")  # not a real move
    assert heads() == {"Ann": "Support"}
    users.move_user("Ann", "Sales")
    assert heads() == {}
    users.move_user("Ann", "Support")
    assert heads() == {}


def test_someone_without_access_cannot_be_made_head():
    users.set_user_active("Ann", False)
    with pytest.raises(GovernanceError, match="turned off"):
        users.set_head("Ann", True)


# ------------------------------------------------------------ dashboard
def test_every_address_needs_an_admin():
    p = projects.create_project("Website", "Support")
    c = TestClient(app, client=("127.0.0.1", 50000))
    for path, body in (("/projects", {"name": "New", "department": "Support"}), (f"/projects/{p}/rename", {"name": "New"}),
                       (f"/projects/{p}/delete", {}), (f"/projects/{p}/members", {"users": ["Ann"]}),
                       (f"/projects/{p}/members/remove", {"user": "Ann"}), ("/users/Ann/head", {"head": True})):
        assert c.post(API + path, json=body).status_code == 401
    assert [q["name"] for q in projects.list_projects()] == ["Website"] and not members(p) and not heads()


def test_an_admin_manages_projects_and_it_is_logged(client):
    p = client.post(f"{API}/projects", json={"name": "Website", "department": "Support"}).json()["id"]
    assert client.post(f"{API}/projects/{p}/members", json={"users": ["Ann", "Cat"]}).status_code == 200
    assert client.post(f"{API}/projects/{p}/members/remove", json={"user": "Cat"}).status_code == 200
    assert client.post(f"{API}/projects/{p}/rename", json={"name": "New site"}).status_code == 200
    assert client.post(f"{API}/users/Ann/head", json={"head": True}).json()["department"] == "Support"
    d = client.get(f"{API}/manage").json()
    assert [(q["name"], [m["user"] for m in q["members"]]) for q in d["projects"]] == [("New site", ["Ann"])]
    assert [u["user"] for u in d["users"] if u["head"]] == ["Ann"]
    assert client.post(f"{API}/projects/{p}/delete").status_code == 200
    log = [(a["action"], a["detail"]) for a in client.get(f"{API}/manage").json()["actions"]]
    for line in (("added project", "Website (Support)"), ("added to project", "Ann, Cat -> Website"),
                 ("removed from project", "Cat -> Website"), ("renamed project", "Website -> New site"),
                 ("made head", "Ann"), ("deleted project", "New site")):
        assert line in log


def test_mistakes_get_a_clear_answer_and_are_not_logged(client):
    before = len(client.get(f"{API}/manage").json()["actions"])
    for path, body in (("/projects", {"name": "x", "department": "Support"}), ("/projects/99/delete", {}),
                       ("/projects/99/members", {"users": ["Ann"]}), ("/users/Nobody/head", {"head": True})):
        r = client.post(API + path, json=body)
        assert r.status_code == 400 and r.json()["detail"]
    assert len(client.get(f"{API}/manage").json()["actions"]) == before


# ------------------------------------------------------------ older databases
def test_an_older_database_gets_the_new_tables_and_keeps_its_data():
    with sqlite3.connect(db_path()) as conn:
        for table in ("project_members", "projects", "department_heads"):
            conn.execute(f"DROP TABLE {table}")
    init_db()
    assert projects.list_projects() == [] and [u["user"] for u in users.list_users()] == ["Cat", "Dan", "Ann", "Ben"]
