"""v0.3.1: saved chats - each employee sees only their own, with sensible limits."""
import pytest
from fastapi.testclient import TestClient

from app.governance import accounts, chats, db, providers, users
from app.governance.db import db_path, get_conn
from app.main import app

client = TestClient(app)
PW = "correct horse battery"
LIST, SAVE = "/app/api/chats", "/app/api/chats/save"


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    from app.userapp import routes
    for table in (routes._fails, routes._login_fails, routes._signups):
        table.clear()
    users.create_department("Engineering")
    for name, email in (("Ann Lee", "ann@corp.com"), ("Bob Ray", "bob@corp.com")):
        users.create_user(name, "Engineering")
        accounts.set_login(name, email, PW)


def token(email):
    return {"X-API-Key": client.post("/app/api/login", json={"email": email, "password": PW}).json()["token"]}


ANN, BOB = "Ann Lee", "Bob Ray"


# ---------------------------------------------------------------- storage
def test_first_exchange_creates_a_chat_titled_from_the_question():
    cid = chats.save_exchange(ANN, None, None, "  How do I   reset my VPN?  ", "Open settings...", "groq", "m", 12)
    assert chats.list_chats(ANN) == [{"id": cid, "title": "How do I reset my VPN?", "updated_at": chats.list_chats(ANN)[0]["updated_at"]}]
    got = chats.get_chat(ANN, cid)
    assert [(m["role"], m["content"]) for m in got["messages"]] == [("user", "How do I   reset my VPN?"), ("assistant", "Open settings...")]
    assert got["messages"][1]["provider"] == "groq" and got["messages"][1]["tokens"] == 12


def test_follow_ups_are_added_to_the_same_chat_in_order():
    cid = chats.save_exchange(ANN, None, "Plan", "q1", "a1")
    assert chats.save_exchange(ANN, cid, None, "q2", "a2") == cid
    assert [m["content"] for m in chats.get_chat(ANN, cid)["messages"]] == ["q1", "a1", "q2", "a2"]
    assert len(chats.list_chats(ANN)) == 1


def test_most_recently_used_chat_is_first():
    a = chats.save_exchange(ANN, None, "A", "qa", "aa")
    b = chats.save_exchange(ANN, None, "B", "qb", "ab")
    assert [c["id"] for c in chats.list_chats(ANN)] == [b, a]
    chats.save_exchange(ANN, a, None, "again", "ok")
    assert chats.list_chats(ANN)[0]["id"] == a


def test_people_never_see_or_touch_each_others_chats():
    cid = chats.save_exchange(ANN, None, "Secret plan", "q", "a")
    assert chats.list_chats(BOB) == []
    for action in (lambda: chats.get_chat(BOB, cid), lambda: chats.rename_chat(BOB, cid, "mine"),
                   lambda: chats.delete_chat(BOB, cid), lambda: chats.save_exchange(BOB, cid, None, "x", "y")):
        with pytest.raises(chats.ChatError) as e:
            action()
        assert e.value.status == 404
    assert chats.get_chat(ANN, cid)["title"] == "Secret plan"


def test_rename_and_delete():
    cid = chats.save_exchange(ANN, None, None, "q", "a")
    assert chats.rename_chat(ANN, cid, "  Budget   notes ") == "Budget notes"
    with pytest.raises(chats.ChatError):
        chats.rename_chat(ANN, cid, "   ")
    chats.delete_chat(ANN, cid)
    assert chats.list_chats(ANN) == []
    with pytest.raises(chats.ChatError) as e:
        chats.get_chat(ANN, cid)
    assert e.value.status == 404


def test_long_titles_are_shortened_and_empty_messages_refused():
    cid = chats.save_exchange(ANN, None, None, "x" * 300, "a")
    assert len(chats.list_chats(ANN)[0]["title"]) <= chats.MAX_TITLE and cid
    with pytest.raises(chats.ChatError):
        chats.save_exchange(ANN, None, None, "  ", "a")
    with pytest.raises(chats.ChatError):
        chats.save_exchange(ANN, None, None, "q", "")


def test_old_chats_are_dropped_past_the_limit_and_full_chats_refuse_more(monkeypatch):
    monkeypatch.setattr(chats, "MAX_CHATS", 3)
    ids = [chats.save_exchange(ANN, None, f"T{i}", "q", "a") for i in range(5)]
    assert [c["id"] for c in chats.list_chats(ANN)] == ids[:1:-1][:3] == [ids[4], ids[3], ids[2]]
    with pytest.raises(chats.ChatError):
        chats.get_chat(ANN, ids[0])
    monkeypatch.setattr(chats, "MAX_MESSAGES", 4)
    chats.save_exchange(ANN, ids[4], None, "q2", "a2")
    with pytest.raises(chats.ChatError) as e:
        chats.save_exchange(ANN, ids[4], None, "q3", "a3")
    assert "full" in str(e.value)


# ---------------------------------------------------------------- endpoints
def test_chat_endpoints_need_a_sign_in():
    assert client.get(LIST).status_code == 401
    assert client.post(SAVE, json={"question": "q", "answer": "a"}).status_code == 401


def test_save_list_open_rename_delete_over_http():
    h = token("ann@corp.com")
    r = client.post(SAVE, headers=h, json={"question": "Hello", "answer": "Hi!", "provider": "groq", "model": "m", "tokens": 5})
    cid = r.json()["chat_id"]
    assert client.get(LIST, headers=h).json()["chats"][0]["title"] == "Hello"
    opened = client.get(f"{LIST}/{cid}", headers=h).json()
    assert [m["content"] for m in opened["messages"]] == ["Hello", "Hi!"]
    assert client.post(f"{LIST}/{cid}/rename", headers=h, json={"title": "Greeting"}).json() == {"title": "Greeting"}
    assert client.post(f"{LIST}/{cid}/delete", headers=h).json() == {"ok": True}
    assert client.get(f"{LIST}/{cid}", headers=h).status_code == 404


def test_another_persons_chat_is_not_found_over_http():
    ann, bob = token("ann@corp.com"), token("bob@corp.com")
    cid = client.post(SAVE, headers=ann, json={"question": "q", "answer": "a"}).json()["chat_id"]
    assert client.get(f"{LIST}/{cid}", headers=bob).status_code == 404
    assert client.post(f"{LIST}/{cid}/delete", headers=bob).status_code == 404
    assert client.get(f"{LIST}/{cid}", headers=ann).status_code == 200


def test_chats_survive_signing_out_and_in_again():
    ann = token("ann@corp.com")
    client.post(SAVE, headers=ann, json={"question": "q", "answer": "a"})
    client.post("/app/api/logout", headers=ann)
    assert len(client.get(LIST, headers=token("ann@corp.com")).json()["chats"]) == 1


def test_browsers_and_other_sites_are_refused(monkeypatch):
    h = token("ann@corp.com")
    assert client.post(SAVE, headers={**h, "Origin": "http://evil.example"}, json={"question": "q", "answer": "a"}).status_code == 403
    monkeypatch.setenv("YANTGUARD_APP_ONLY", "true")
    assert client.get(LIST, headers={**h, "User-Agent": "Mozilla/5.0 Chrome/130"}).status_code == 403
    assert client.get(LIST, headers={**h, "User-Agent": "YantGuardDesktop/0.3.0"}).status_code == 200


def test_bad_input_is_refused_politely():
    h = token("ann@corp.com")
    assert client.post(SAVE, headers=h, json={"question": "q"}).status_code == 422
    assert client.post(SAVE, headers=h, json={"question": " ", "answer": "a"}).status_code == 400
    assert client.post(SAVE, headers=h, json={"chat_id": 999, "question": "q", "answer": "a"}).status_code == 404


# ---------------------------------------------------------------- Round 3: replace the last exchange, delete everything
def test_replace_last_swaps_only_the_last_question_and_answer():
    cid = chats.save_exchange(ANN, None, "T", "q1", "a1")
    chats.save_exchange(ANN, cid, None, "q2", "a2")
    chats.save_exchange(ANN, cid, None, "q2 edited", "a2 new", replace_last=True)
    assert [m["content"] for m in chats.get_chat(ANN, cid)["messages"]] == ["q1", "a1", "q2 edited", "a2 new"]


def test_replace_last_on_a_new_chat_just_saves_it():
    cid = chats.save_exchange(ANN, None, None, "q", "a", replace_last=True)
    assert [m["content"] for m in chats.get_chat(ANN, cid)["messages"]] == ["q", "a"]


def test_a_full_chat_can_still_regenerate_its_last_answer(monkeypatch):
    monkeypatch.setattr(chats, "MAX_MESSAGES", 4)
    cid = chats.save_exchange(ANN, None, None, "q1", "a1")
    chats.save_exchange(ANN, cid, None, "q2", "a2")
    chats.save_exchange(ANN, cid, None, "q2", "a2 again", replace_last=True)      # same size: allowed
    assert chats.get_chat(ANN, cid)["messages"][-1]["content"] == "a2 again"


def test_delete_all_removes_only_my_chats():
    a1 = chats.save_exchange(ANN, None, "A1", "q", "a")
    chats.save_exchange(ANN, None, "A2", "q", "a")
    b1 = chats.save_exchange(BOB, None, "B1", "q", "a")
    assert chats.delete_all(ANN) == 2
    assert chats.list_chats(ANN) == [] and len(chats.list_chats(BOB)) == 1
    with pytest.raises(chats.ChatError):
        chats.get_chat(ANN, a1)
    assert chats.get_chat(BOB, b1)["title"] == "B1"
    assert chats.delete_all(ANN) == 0


def test_replace_and_delete_all_over_http():
    h = token("ann@corp.com")
    cid = client.post(SAVE, headers=h, json={"question": "q1", "answer": "a1"}).json()["chat_id"]
    client.post(SAVE, headers=h, json={"chat_id": cid, "question": "q1b", "answer": "a1b", "replace_last": True})
    assert [m["content"] for m in client.get(f"{LIST}/{cid}", headers=h).json()["messages"]] == ["q1b", "a1b"]
    assert client.post(f"{LIST}/delete-all", headers=h).json() == {"deleted": 1}
    assert client.get(LIST, headers=h).json() == {"chats": []}
    assert client.post(f"{LIST}/delete-all", headers={**h, "Origin": "http://evil.example"}).status_code == 403
    assert client.post(f"{LIST}/delete-all").status_code == 401


# ------------------------------------------------------------ encryption

THAI = "\u0e04\u0e27\u0e32\u0e21\u0e25\u0e31\u0e1a"


def raw_files():
    """Everything SQLite has written to disk."""
    return b"".join(p.read_bytes() for p in db_path().parent.glob(db_path().name + "*"))


def old_chat(title="Old topic lotus", question="old question lotus", answer="old answer " + THAI):
    """A chat as an older version saved it: plain text."""
    with get_conn() as conn:
        uid = conn.execute("SELECT id FROM users WHERE name = ?", (ANN,)).fetchone()["id"]
        cid = conn.execute("INSERT INTO chats (user_id, title, updated_at) VALUES (?, ?, '2026-12-01T00:00:00.000Z')",
                           (uid, title)).lastrowid
        for role, text in (("user", question), ("assistant", answer)):
            conn.execute("INSERT INTO chat_messages (chat_id, role, content) VALUES (?, ?, ?)", (cid, role, text))
    return cid


def restart():
    db._checked_for_old_chats.clear()
    providers._fernets.clear()


def test_nothing_readable_reaches_the_database_file():
    cid = chats.save_exchange(ANN, None, None, "project lotus question", "lotus answer " + THAI)
    chats.save_exchange(ANN, cid, None, "second lotus", "more lotus", replace_last=True)
    chats.rename_chat(ANN, cid, "Lotus plans")
    raw = raw_files()
    assert b"lotus" not in raw.lower() and THAI.encode() not in raw
    chat = chats.get_chat(ANN, cid)
    assert chat["title"] == "Lotus plans" == chats.list_chats(ANN)[0]["title"]
    assert [m["content"] for m in chat["messages"]] == ["second lotus", "more lotus"]


def test_longest_answer_and_text_that_looks_encrypted_survive():
    for answer in (THAI[0] * chats.MAX_ANSWER, "enc1:not really", "\u0000 \U0001f600"):
        cid = chats.save_exchange(ANN, None, None, "enc1:q", answer)
        assert [m["content"] for m in chats.get_chat(ANN, cid)["messages"]] == ["enc1:q", answer.strip()]


def test_older_chats_are_encrypted_on_the_next_start():
    cid = old_chat()
    assert b"lotus" in raw_files()
    restart()
    listed = chats.list_chats(ANN)
    raw = raw_files()
    assert b"lotus" not in raw and THAI.encode() not in raw
    assert listed == [{"id": cid, "title": "Old topic lotus", "updated_at": "2026-12-01T00:00:00.000Z"}]
    assert [m["content"] for m in chats.get_chat(ANN, cid)["messages"]] == ["old question lotus", "old answer " + THAI]
    assert chats.encrypt_old_chats() == 0  # a second time changes nothing


def test_a_conversion_that_stops_halfway_changes_nothing_and_is_tried_again(monkeypatch):
    cid, real, calls = old_chat(), chats._encrypt, []

    def breaks(text):
        calls.append(text)
        if len(calls) == 3:
            raise OSError("disk full")
        return real(text)

    monkeypatch.setattr(chats, "_encrypt", breaks)
    restart()
    assert chats.get_chat(ANN, cid)["title"] == "Old topic lotus"  # still readable
    with get_conn() as conn:
        assert conn.execute("SELECT title FROM chats").fetchone()["title"] == "Old topic lotus"
    monkeypatch.setattr(chats, "_encrypt", real)
    restart()
    assert chats.get_chat(ANN, cid)["messages"][0]["content"] == "old question lotus"
    assert b"lotus" not in raw_files()


def test_a_lost_key_says_so_instead_of_showing_an_empty_chat():
    chats.save_exchange(ANN, None, "Plans", "q", "a")
    cid = chats.list_chats(ANN)[0]["id"]
    (db_path().parent / "secret.key").unlink()
    providers._fernets.clear()
    ann = token("ann@corp.com")
    assert client.get(LIST, headers=ann).json()["chats"][0]["title"] == "Locked chat"
    r = client.get(f"{LIST}/{cid}", headers=ann)
    assert r.status_code == 409 and "key is missing" in r.json()["detail"]
    new = chats.save_exchange(ANN, None, "New", "works", "again")  # new chats still work, the locked one can be deleted
    assert chats.get_chat(ANN, new)["title"] == "New"
    chats.delete_chat(ANN, cid)


def test_an_invalid_key_refuses_to_save_and_never_falls_back_to_plain_text(monkeypatch):
    monkeypatch.setenv("YANTGUARD_SECRET_KEY", "not a key")
    with pytest.raises(chats.ChatError) as exc:
        chats.save_exchange(ANN, None, None, "lotus", "a")
    assert exc.value.status == 503
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM chats").fetchone()[0] == 0
    assert b"lotus" not in raw_files()
