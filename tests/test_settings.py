"""The Settings page: admins, sign-up rules, backup and the admin menu's password reset."""
import re
import shutil

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.governance import accounts, admins, backup, chats, users
from app.governance.db import db_path
from app.governance.providers import save_provider, saved_key
from app.governance.users import GovernanceError
from app.main import app
from scripts import admin_menu

API = "/dashboard/api"


def sign_in(username, password):
    c = TestClient(app, client=("127.0.0.1", 50000))
    return c, c.post(f"{API}/login", json={"username": username, "password": password}).status_code


@pytest.fixture
def client():
    admins.create_admin("boss", "correct horse")
    c, status = sign_in("boss", "correct horse")
    assert status == 200
    return c


def admin_id(client, name):
    return next(a["id"] for a in client.get(f"{API}/settings").json()["admins"] if a["username"] == name)


def test_every_settings_address_needs_an_admin():
    c = TestClient(app, client=("127.0.0.1", 50000))
    assert c.get(f"{API}/settings").status_code == 401
    for path, body in (("/settings/signup", {"enabled": True}), ("/admins", {"username": "eve"}),
                       ("/admins/1/reset", {}), ("/admins/1/remove", {}), ("/backup", {})):
        assert c.post(API + path, json=body).status_code == 401
    assert not admins.list_admins() and backup.last_backup() is None


def test_added_admin_can_sign_in_and_is_signed_out_when_removed(client):
    made = client.post(f"{API}/admins", json={"username": "mia"}).json()
    mia, status = sign_in("mia", made["password"])
    assert status == 200 and mia.get(f"{API}/settings").status_code == 200
    rows = {a["username"]: a for a in client.get(f"{API}/settings").json()["admins"]}
    assert rows["boss"]["me"] and not rows["mia"]["me"] and rows["mia"]["last_signed_in"]

    assert client.post(f"{API}/admins/{rows['mia']['id']}/remove").status_code == 200
    assert mia.get(f"{API}/settings").status_code == 401
    assert sign_in("mia", made["password"])[1] == 401


def test_reset_gives_a_new_password_and_ends_sessions(client):
    old = client.post(f"{API}/admins", json={"username": "mia"}).json()["password"]
    mia, _ = sign_in("mia", old)
    new = client.post(f"{API}/admins/{admin_id(client, 'mia')}/reset").json()["password"]
    assert new != old and mia.get(f"{API}/settings").status_code == 401
    assert sign_in("mia", old)[1] == 401 and sign_in("mia", new)[1] == 200


def test_nobody_can_remove_themselves_or_the_last_admin(client):
    me = admin_id(client, "boss")
    assert client.post(f"{API}/admins/{me}/remove").status_code == 400
    assert client.post(f"{API}/admins/{me}/reset").status_code == 400
    with pytest.raises(GovernanceError, match="last admin"):
        admins.remove_admin(me)
    assert client.post(f"{API}/admins/999/remove").status_code == 400
    assert client.post(f"{API}/admins", json={"username": "boss"}).status_code == 400
    assert len(admins.list_admins()) == 1


def test_activity_names_the_admin_but_never_shows_a_password(client):
    first = client.post(f"{API}/admins", json={"username": "mia"}).json()["password"]
    second = client.post(f"{API}/admins/{admin_id(client, 'mia')}/reset").json()["password"]
    client.post(f"{API}/admins/{admin_id(client, 'mia')}/remove")
    log = client.get(f"{API}/manage")
    done = [(a["action"], a["detail"]) for a in log.json()["actions"]]
    assert ("added admin", "mia") in done and ("reset admin password", "mia") in done and ("removed admin", "mia") in done
    assert first not in log.text and second not in log.text


def test_signup_rules_win_over_env_and_work_at_once(client, monkeypatch):
    monkeypatch.setenv("YANTGUARD_SIGNUP", "false")
    monkeypatch.setenv("YANTGUARD_SIGNUP_DOMAIN", "old.com")
    assert client.get(f"{API}/settings").json()["signup"] == {"enabled": False, "domain": "old.com"}

    assert client.post(f"{API}/settings/signup", json={"enabled": True, "domain": "@Corp.com"}).status_code == 200
    assert client.get(f"{API}/settings").json()["signup"] == {"enabled": True, "domain": "corp.com"}
    assert accounts.clean_email("ann@corp.com") == "ann@corp.com"
    with pytest.raises(GovernanceError):
        accounts.clean_email("ann@old.com")

    client.post(f"{API}/settings/signup", json={"enabled": False, "domain": ""})
    assert not accounts.signup_enabled() and accounts.clean_email("ann@old.com") == "ann@old.com"


@pytest.mark.parametrize("domain", ["corp", "two words.com", "a@corp.com", "-corp.com", "corp..com", "http://corp.com"])
def test_a_wrong_domain_is_refused_and_changes_nothing(client, domain):
    assert client.post(f"{API}/settings/signup", json={"enabled": False, "domain": domain}).status_code == 400
    assert accounts.signup_enabled() and accounts.signup_domain() == ""


def test_backup_can_be_opened_and_read_somewhere_else(client, tmp_path, monkeypatch):
    monkeypatch.delenv("YANTGUARD_SECRET_KEY", raising=False)
    users.create_department("Eng")
    users.create_user("alice", "Eng")
    save_provider("fake", base_url="https://ai.example.com/v1", model="m", label="Fake", api_key="sk-saved-key")
    chats.save_exchange("alice", None, None, "secret question", "secret answer")
    made = client.post(f"{API}/backup").json()
    assert made["has_key"] and client.get(f"{API}/settings").json()["backup"] == made

    copy = tmp_path / "restored"  # use the copy as if it was restored on another computer
    shutil.copytree(made["folder"], copy)
    monkeypatch.setenv("YANTGUARD_DB", str(copy / "yantguard.db"))
    assert db_path().parent == copy
    assert saved_key("fake") == "sk-saved-key"
    assert "secret question" in str(chats.get_chat("alice", chats.list_chats("alice")[0]["id"]))
    assert sign_in("boss", "correct horse")[1] == 200


def test_backup_says_when_the_key_is_kept_elsewhere(client, monkeypatch):
    monkeypatch.setenv("YANTGUARD_SECRET_KEY", Fernet.generate_key().decode())
    (db_path().parent / "secret.key").write_text("an old key that is not in use")
    assert client.post(f"{API}/backup").json()["has_key"] is False


def test_failed_backup_leaves_nothing_behind(client, monkeypatch):
    def full(*args):
        raise OSError("disk full")
    monkeypatch.setattr(backup.shutil, "copy2", full)
    monkeypatch.delenv("YANTGUARD_SECRET_KEY", raising=False)
    (db_path().parent / "secret.key").write_text("key")
    r = client.post(f"{API}/backup")
    assert r.status_code == 400 and "could not be saved" in r.json()["detail"]
    assert backup.last_backup() is None and not list(backup.backup_dir().iterdir())


def test_other_folders_are_not_taken_for_a_backup(client):
    for name in ("zzz", "2026-01-01_10-00-00.unfinished"):
        (backup.backup_dir() / name).mkdir(parents=True)
    assert backup.last_backup() is None


def test_admin_menu_resets_a_forgotten_password(client, monkeypatch, capsys):
    monkeypatch.setattr(admin_menu, "ask", lambda *a, **k: "boss")
    admin_menu.reset_admin_password()
    password = re.search(r"[a-z]{4}-[a-z]{4}-[a-z]{4}-\d\d", capsys.readouterr().out).group()
    assert client.get(f"{API}/settings").status_code == 401
    assert sign_in("boss", "correct horse")[1] == 401 and sign_in("boss", password)[1] == 200
    assert password not in str(admins.recent_actions(20))
