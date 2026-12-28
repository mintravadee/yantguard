"""v0.3.1: saved chats - each employee sees only their own, with sensible limits."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.governance import accounts, chats, db, providers, security, users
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
    listed = chats.list_chats(ANN)
    assert listed == [{"id": cid, "title": "How do I reset my VPN?", "updated_at": listed[0]["updated_at"],
                       "expires_at": listed[0]["expires_at"]}]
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


def ago(**time):
    """That long ago, written as SQLite writes updated_at."""
    return (datetime.now(UTC) - timedelta(**time)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


OLD_DATE = ago(days=20)


def old_chat(title="Old topic lotus", question="old question lotus", answer="old answer " + THAI):
    """A chat as an older version saved it: plain text."""
    with get_conn() as conn:
        uid = conn.execute("SELECT id FROM users WHERE name = ?", (ANN,)).fetchone()["id"]
        cid = conn.execute("INSERT INTO chats (user_id, title, updated_at) VALUES (?, ?, ?)",
                           (uid, title, OLD_DATE)).lastrowid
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
    assert [(c["id"], c["title"], c["updated_at"]) for c in listed] == [(cid, "Old topic lotus", OLD_DATE)]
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


# ------------------------------------------------------------ masked before saving

def stored(cid):
    """Title and texts as they are in the database, only decrypted."""
    with get_conn() as conn:
        rows = [conn.execute("SELECT title AS t FROM chats WHERE id = ?", (cid,)).fetchone(),
                *conn.execute("SELECT content AS t FROM chat_messages WHERE chat_id = ? ORDER BY id", (cid,))]
    return [chats._decrypt(r["t"]) for r in rows]


def test_questions_and_titles_are_masked_before_saving_but_answers_are_not():
    cid = chats.save_exchange(ANN, None, None, "mail somchai@abc.com", "Sent to info@abc.com")
    assert stored(cid) == ["mail [EMAIL]", "mail [EMAIL]", "Sent to info@abc.com"]
    chats.save_exchange(ANN, cid, None, "again somchai@abc.com", "ok", replace_last=True)
    assert stored(cid)[1:] == ["again [EMAIL]", "ok"]
    named = chats.save_exchange(ANN, None, "For somchai@abc.com", "q", "a")
    assert stored(named)[0] == "For [EMAIL]"


def test_a_new_name_is_masked_and_the_page_gets_the_saved_one():
    h, cid = token("ann@corp.com"), chats.save_exchange(ANN, None, "T", "q", "a")
    r = client.post(f"{LIST}/{cid}/rename", headers=h, json={"title": "Call somchai@abc.com"})
    assert r.json()["title"] == "Call [EMAIL]" == stored(cid)[0]


def test_block_rules_hide_the_value_too_built_in_and_custom():
    security.save_custom_rule("Secret project", ["Falcon"], "block")
    security.save_custom_rule("Not used", ["harmless"], "off")
    cid = chats.save_exchange(ANN, None, None, "Falcon password: hunter2 harmless", "a")
    assert stored(cid)[1] == "[SECRET PROJECT] [PASSWORD] harmless"


def test_masking_happens_before_the_title_is_shortened():
    question = "x" * 70 + " somchai@abc.com and more"   # shortening first would leave "somcha..."
    cid = chats.save_exchange(ANN, None, None, question, "a")
    assert "somc" not in stored(cid)[0] and len(stored(cid)[0]) <= chats.MAX_TITLE


def test_saved_text_is_masked_even_when_the_filter_is_switched_off(monkeypatch):
    monkeypatch.setenv("YANTGUARD_FILTER", "false")
    assert stored(chats.save_exchange(ANN, None, None, "mail somchai@abc.com", "a"))[1] == "mail [EMAIL]"


def test_nothing_is_saved_or_logged_when_the_filter_fails(monkeypatch, caplog):
    cid = chats.save_exchange(ANN, None, "Plans", "q", "a")

    def breaks(text, *_):
        raise RuntimeError("cannot read " + text)

    monkeypatch.setattr(security, "scan_prompt", breaks)
    h = token("ann@corp.com")
    for path, body in ((SAVE, {"question": "lotus", "answer": "a"}),
                       (SAVE, {"chat_id": cid, "question": "lotus", "answer": "a", "replace_last": True}),
                       (f"{LIST}/{cid}/rename", {"title": "lotus"})):
        r = client.post(path, headers=h, json=body)
        assert r.status_code == 503 and "not saved" in r.json()["detail"] and "lotus" not in r.text
    assert stored(cid) == ["Plans", "q", "a"] and len(chats.list_chats(ANN)) == 1
    assert "lotus" not in caplog.text


def test_a_long_first_question_is_saved_with_a_title_from_the_server():
    r = client.post(SAVE, headers=token("ann@corp.com"), json={"question": "long " * 700, "answer": "a"})
    assert r.status_code == 200 and stored(r.json()["chat_id"])[0].startswith("long long")


# ------------------------------------------------------------ deleted after 30 days

def set_age(cid, **time):
    with get_conn() as conn:
        conn.execute("UPDATE chats SET updated_at = ? WHERE id = ?", (ago(**time), cid))


def left_over():
    with get_conn() as conn:
        return ([r["id"] for r in conn.execute("SELECT id FROM chats ORDER BY id")],
                conn.execute("SELECT COUNT(DISTINCT chat_id) AS n FROM chat_messages").fetchone()["n"])


def test_loading_a_list_deletes_everybodys_expired_chats_and_only_those():
    old, bobs, young = (chats.save_exchange(who, None, "T", "q", "a") for who in (ANN, BOB, ANN))
    set_age(old, days=30, minutes=1)
    set_age(bobs, days=31)
    set_age(young, days=29, hours=23, minutes=55)
    assert [c["id"] for c in chats.list_chats(ANN)] == [young]
    assert left_over() == ([young], 1)


def test_a_start_of_the_server_deletes_expired_chats():
    cid = chats.save_exchange(ANN, None, "T", "q", "a")
    set_age(cid, days=31)
    db.init_db()
    assert left_over() == ([cid], 1)  # only once per start
    restart()
    db.init_db()
    assert left_over() == ([], 0)


def test_a_new_message_restarts_the_30_days_but_opening_and_renaming_do_not():
    cid = chats.save_exchange(ANN, None, "T", "q", "a")
    set_age(cid, days=25)

    def days_left():
        return (datetime.fromisoformat(chats.list_chats(ANN)[0]["expires_at"]) - datetime.now(UTC)) / timedelta(days=1)

    chats.get_chat(ANN, cid)
    chats.rename_chat(ANN, cid, "New name")
    assert 4.9 < days_left() < 5.1
    chats.save_exchange(ANN, cid, None, "q2", "a2")
    assert 29.9 < days_left() <= 30


def test_the_page_gets_the_numbers_from_the_server():
    me = client.get("/app/api/me", headers=token("ann@corp.com")).json()
    assert me["chat_retention"] == {"days": chats.KEEP_DAYS, "warn_days": chats.WARN_DAYS} == {"days": 30, "warn_days": 7}
