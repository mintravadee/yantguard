"""Shared results (Shared projects, part 2): who can share, decide, open and remove."""
import threading

import pytest
from fastapi.testclient import TestClient

from app.governance import accounts, admins, chats, projects, providers, security, shared, users
from app.governance.chats import ChatError
from app.governance.db import get_conn
from app.main import app

APP, DASH = "/app/api/shared", "/dashboard/api"
UA = {"User-Agent": "YantGuardDesktop/0.5.0"}
EMAIL, CARD, API_KEY = "ann.secret@corp.com", "4111 1111 1111 1111", "sk-" + "abcd1234" * 4
# Support: Ann, Ben, Hana (head), Hugo (head). Sales: Cat (member of the Support project), Dan, Sam (head).
PEOPLE = {"Support": ("Ann", "Ben", "Hana", "Hugo"), "Sales": ("Cat", "Dan", "Sam")}


@pytest.fixture(autouse=True)
def project():
    for dept, names in PEOPLE.items():
        users.create_department(dept)
        for name in names:
            users.create_user(name, dept)
    for head in ("Hana", "Hugo", "Sam"):
        users.set_head(head, True)
    p = projects.create_project("Website", "Support")
    projects.add_members(p, ["Ann", "Cat", "Hana"])
    return p


@pytest.fixture
def admin():
    admins.create_admin("boss", "correct horse")
    c = TestClient(app, client=("127.0.0.1", 50000))
    assert c.post(f"{DASH}/login", json={"username": "boss", "password": "correct horse"}).status_code == 200
    return c


def answer_id(user, question="How?", answer="Like this."):
    return chats.last_answer_id(user, chats.save_exchange(user, None, None, question, answer))


def share(user, project, title="Good answer", **texts):
    message = answer_id(user, **texts)
    return shared.share(user, message, project, title, shared.preview(user, message)["check"])


def approved(user, project, **kw):
    result = share(user, project, **kw)
    shared.decide_as_admin("boss", result, True)
    return result


def refused(status, call, *args):
    with pytest.raises(ChatError) as exc:
        call(*args)
    assert exc.value.status == status, str(exc.value)
    return str(exc.value)


def can_open(result):
    out = set()
    for name in sum(PEOPLE.values(), ()):
        try:
            shared.open_for_user(name, result)
            out.add(name)
        except ChatError as exc:
            assert exc.status == 404 or not users_active(name)
    return out


def users_active(name):
    return next(u["active"] for u in users.list_users() if u["user"] == name)


# ------------------------------------------------------------ who can open what
def test_who_can_open_a_result_at_every_step(project):
    result = share("Ann", project)
    assert can_open(result) == {"Ann", "Hana", "Hugo"}                 # waiting: author and the department's heads
    shared.decide_as_head("Hana", result, True)
    assert can_open(result) == {"Ann", "Cat", "Hana", "Hugo"}          # approved: members too, not Ben, Dan or Sam
    rejected = share("Cat", project)
    shared.decide_as_head("Hugo", rejected, False)
    assert can_open(rejected) == {"Cat"}                               # rejected: only the author


def test_lists_agree_with_what_can_be_opened(project):
    results = {approved("Ann", project), share("Cat", project), approved("Hana", project), share("Hana", project)}
    gone = share("Ann", project)
    shared.decide_as_head("Hana", gone, False)
    for name in sum(PEOPLE.values(), ()):
        lists = shared.list_for_user(name)
        listed = {r["id"] for part in ("approved", "mine", "to_approve") for r in lists[part]}
        assert listed == {r for r in results | {gone} if name in can_open(r)}, name


def test_leaving_a_project_ends_access_at_once_but_the_result_stays(project):
    result = approved("Ann", project)
    projects.remove_member(project, "Cat")
    projects.remove_member(project, "Ann")
    assert can_open(result) == {"Ann", "Hana", "Hugo"}  # Ann still sees her own text
    message = answer_id("Ann")
    refused(403, shared.share, "Ann", message, project, "Title", shared.preview("Ann", message)["check"])
    users.set_user_active("Ann", False)
    assert can_open(result) == {"Hana", "Hugo"}
    assert shared.open_for_user("Hana", result)["author"] == "Ann"


def test_a_head_who_moves_or_is_turned_off_loses_access(project):
    result = approved("Ann", project)
    users.move_user("Hugo", "Sales")
    users.set_user_active("Hana", False)
    assert can_open(result) == {"Ann", "Cat"}


def test_only_members_can_share(project):
    for name, target in (("Ben", project), ("Hugo", project), ("Ann", 999)):  # Hugo is head there, but not a member
        message = answer_id(name)
        seen = shared.preview(name, message)
        assert [p["id"] for p in seen["projects"]] == ([project] if name == "Ann" else [])
        assert "not in this project" in refused(403, shared.share, name, message, target, "Title", seen["check"])


def test_nobody_can_share_another_persons_chat(project):
    chat = chats.save_exchange("Ann", None, None, "q", "a")
    message = chats.last_answer_id("Ann", chat)
    refused(404, shared.preview, "Cat", message)
    refused(404, shared.share, "Cat", message, project, "Title", shared.preview("Ann", message)["check"])
    question = chats.get_chat("Ann", chat)["messages"][0]["id"]
    refused(404, shared.preview, "Ann", question)  # only an answer can be shared
    refused(404, chats.last_answer_id, "Cat", chat)


# ------------------------------------------------------------ deciding
def test_heads_cannot_decide_on_their_own_result(project):
    own = share("Hana", project)
    assert "your own" in refused(403, shared.decide_as_head, "Hana", own, True)
    assert not shared.open_for_user("Hana", own)["can_decide"] and shared.list_for_user("Hana")["to_approve"] == []
    shared.decide_as_head("Hugo", own, True)  # another head may
    assert shared.open_for_user("Cat", own)["decided_by"] == "Hugo"


def test_only_heads_of_that_department_decide(project):
    result = share("Ann", project)
    refused(403, shared.decide_as_head, "Ann", result, True)
    for name in ("Cat", "Ben", "Dan", "Sam"):
        refused(404, shared.decide_as_head, name, result, True)
    assert [r["status"] for r in shared.list_for_user("Ann")["mine"]] == ["waiting"]


def test_a_decision_is_final_and_the_reason_is_only_for_the_author(project):
    result = share("Ann", project)
    shared.decide_as_head("Hana", result, False, f"  Too   old, ask {EMAIL} ")
    assert shared.open_for_user("Ann", result)["reason"] == "Too old, ask [EMAIL]"
    refused(404, shared.decide_as_head, "Hugo", result, True)
    done = approved("Ann", project)
    assert "already decided" in refused(409, shared.decide_as_head, "Hugo", done, False)
    assert shared.open_for_user("Cat", done)["reason"] is None


def test_two_people_deciding_at_the_same_time(project):
    result, answers = share("Ann", project), []

    def decide(name, approve):
        try:
            shared.decide_as_head(name, result, approve)
            answers.append(name)
        except ChatError:
            pass
    both = [threading.Thread(target=decide, args=a) for a in (("Hana", True), ("Hugo", True))]
    [t.start() for t in both]
    [t.join() for t in both]
    assert len(answers) == 1 and shared.open_for_user("Cat", result)["decided_by"] == answers[0]


# ------------------------------------------------------------ removing
def test_who_can_remove(project):
    waiting, done = share("Ann", project), approved("Ann", project)
    for name in ("Cat", "Hana"):
        refused(404 if name == "Cat" else 403, shared.remove_as_user, name, waiting)
    refused(403, shared.remove_as_user, "Cat", done)
    refused(404, shared.remove_as_user, "Dan", done)
    shared.remove_as_user("Hana", done)
    shared.remove_as_user("Ann", waiting)
    assert can_open(waiting) == can_open(done) == set() and shared.list_for_admin() == []


def test_deleting_the_chat_keeps_the_result_and_deleting_the_project_removes_it(project):
    result = approved("Ann", project)
    chats.delete_all("Ann")
    assert shared.open_for_user("Cat", result)["answer"] == "Like this."
    other = projects.create_project("Other", "Sales")
    projects.add_members(other, ["Ann"])
    kept = approved("Ann", other)
    projects.delete_project(project)
    with get_conn() as conn:
        assert [r["id"] for r in conn.execute("SELECT id FROM shared_results")] == [kept]


# ------------------------------------------------------------ what is saved
def test_private_data_is_hidden_and_everything_is_encrypted(project):
    security.save_custom_rule("Client", ["Lotus"], "block")
    message = answer_id("Ann", f"mail {EMAIL} for Lotus", f"card {CARD}, key {API_KEY}, {EMAIL}, lotus")
    seen = shared.preview("Ann", message)
    assert seen["answer"] == "card [CREDIT_CARD], key [API_KEY], [EMAIL], [CLIENT]"
    result = shared.share("Ann", message, project, f"Lotus {EMAIL}", seen["check"])
    r = shared.open_for_user("Ann", result)
    assert (r["title"], r["question"], r["answer"]) == ("[CLIENT] [EMAIL]", seen["question"], seen["answer"])
    with get_conn() as conn:
        row = conn.execute("SELECT title, question, answer FROM shared_results").fetchone()
    assert all(text.startswith("enc1:") for text in row)


def test_what_was_previewed_is_what_is_shared(project):
    message = answer_id("Ann", "Plan", "The code is EMP-1234")
    security.save_custom_rule("Staff", ["EMP-####"], "mask")
    old = shared.preview("Ann", message)["check"]
    security.set_custom_action(security.list_custom_rules()[0]["id"], "off")  # now the code would be shown
    assert "changed since" in refused(409, shared.share, "Ann", message, project, "Title", old)
    assert shared.list_for_admin() == []


def test_nothing_is_shared_when_the_filter_fails(project, monkeypatch):
    message, result = answer_id("Ann"), share("Ann", project)
    check = shared.preview("Ann", message)["check"]

    def broken(*args, **kwargs):
        raise RuntimeError(EMAIL)
    monkeypatch.setattr(security, "scan_prompt", broken)
    assert "nothing was shared" in refused(503, shared.preview, "Ann", message)
    refused(503, shared.share, "Ann", message, project, "Title", check)
    refused(503, shared.decide_as_head, "Hana", result, False, "a reason")
    assert [r["id"] for r in shared.list_for_admin()] == [result]


def test_limits(project, monkeypatch):
    long = answer_id("Ann", answer="word " * 4001)
    assert "too long" in refused(400, shared.preview, "Ann", long)
    message = answer_id("Ann")
    check = shared.preview("Ann", message)["check"]
    assert "title" in refused(400, shared.share, "Ann", message, project, "  ", check)
    first = shared.share("Ann", message, project, "Title", check)
    assert "already shared" in refused(409, shared.share, "Ann", message, project, "Title", check)
    shared.decide_as_admin("boss", first, False)
    shared.share("Ann", message, project, "Better title", check)  # after a rejection they may try again
    monkeypatch.setattr(shared, "MAX_PER_PROJECT", 1)  # the rejected one does not count
    assert "full" in refused(400, shared.share, "Ann", answer_id("Ann"), project, "Title", check)


def test_a_missing_key_does_not_break_the_lists(project, monkeypatch):
    result = approved("Ann", project)
    monkeypatch.setattr(providers, "decrypt", lambda text: "")
    assert shared.list_for_user("Cat")["approved"][0]["title"] == "Locked result"
    refused(409, shared.open_for_user, "Cat", result)


# ------------------------------------------------------------ YantChat addresses
def sign_in(name, email):
    accounts.set_login(name, email, "correct horse battery")
    return {**UA, "X-API-Key": accounts.login(email, "correct horse battery")["token"]}


def test_the_whole_way_in_yantchat(project):
    c = TestClient(app)
    ann, hana, cat, dan = (sign_in(n, f"{n.lower()}@corp.com") for n in ("Ann", "Hana", "Cat", "Dan"))
    saved = c.post("/app/api/chats/save", json={"question": "q", "answer": "a"}, headers=ann).json()
    opened = c.get(f"/app/api/chats/{saved['chat_id']}", headers=ann).json()["messages"]
    assert opened[-1]["id"] == saved["answer_id"]
    seen = c.get(f"{APP}/preview/{saved['answer_id']}", headers=ann).json()
    assert [p["name"] for p in seen["projects"]] == ["Website"]
    body = {"message_id": saved["answer_id"], "project_id": project, "title": "T1", "check": seen["check"]}
    result = c.post(APP, json=body, headers=ann).json()["id"]
    assert c.get(f"{APP}/{result}", headers=cat).status_code == 404
    assert [r["id"] for r in c.get(APP, headers=hana).json()["to_approve"]] == [result]
    assert c.post(f"{APP}/{result}/decide", json={"approve": True}, headers=hana).status_code == 200
    assert c.get(f"{APP}/{result}", headers=cat).json()["answer"] == "a"
    assert "answer" not in c.get(APP, headers=cat).json()["approved"][0]  # lists never carry the text
    assert c.get(f"{APP}/{result}", headers=dan).status_code == 404
    assert c.post(f"{APP}/{result}/remove", headers=cat).status_code == 403
    assert c.post(f"{APP}/{result}/remove", headers=ann).status_code == 200


def test_yantchat_addresses_need_a_sign_in_and_the_app(project, monkeypatch):
    monkeypatch.setenv("YANTGUARD_APP_ONLY", "true")
    c, ann = TestClient(app), sign_in("Ann", "ann@corp.com")
    result = share("Ann", project)
    for method, path in (("get", ""), ("get", "/preview/1"), ("get", f"/{result}"), ("post", ""), ("post", f"/{result}/decide"), ("post", f"/{result}/remove")):
        kw = {} if method == "get" else {"json": {"message_id": 1, "project_id": 1, "title": "x", "check": "", "approve": True}}
        assert getattr(c, method)(APP + path, headers=UA, **kw).status_code == 401
        assert getattr(c, method)(APP + path, headers={"X-API-Key": ann["X-API-Key"], "User-Agent": "Mozilla"}, **kw).status_code == 403
        if method == "post":
            assert c.post(APP + path, headers={**ann, "Origin": "https://evil.example"}, **kw).status_code == 403


# ------------------------------------------------------------ dashboard
def test_an_admin_decides_and_the_log_has_no_titles(admin, project):
    first, second = share("Ann", project, title="Secret title"), share("Hana", project)
    d = admin.get(f"{DASH}/manage").json()["shared"]
    assert {r["id"]: r["title"] for r in d} == {first: "Secret title", second: "Good answer"} and "answer" not in d[0]
    assert admin.get(f"{DASH}/shared/{first}").json()["answer"] == "Like this."
    assert admin.post(f"{DASH}/shared/{first}/decide", json={"approve": False, "reason": "Old"}).status_code == 200
    assert admin.post(f"{DASH}/shared/{second}/decide", json={"approve": True}).status_code == 200
    assert admin.get(f"{DASH}/shared/{first}").status_code == 404  # rejected: only the author sees it now
    assert admin.post(f"{DASH}/shared/{second}/decide", json={"approve": False}).status_code == 400
    assert shared.open_for_user("Ann", first)["reason"] == "Old" and shared.open_for_user("Cat", second)["decided_by"] == "boss"
    shared.remove_as_user("Hugo", second)
    log = admin.get(f"{DASH}/manage").json()["actions"]
    lines = [(a["admin_name"], a["action"], a["detail"]) for a in log]
    assert ("boss", "rejected result", "Website") in lines and ("boss", "approved result", "Website") in lines
    assert (None, "head removed result", "Hugo -> Website") in lines and "Secret title" not in str(log) and "Old" not in str(log)
    third = approved("Ann", project)
    assert admin.post(f"{DASH}/shared/{third}/remove").status_code == 200 and admin.get(f"{DASH}/manage").json()["shared"] == []


def test_dashboard_addresses_need_an_admin(project):
    result, c = share("Ann", project), TestClient(app, client=("127.0.0.1", 50000))
    assert c.get(f"{DASH}/shared/{result}").status_code == 401
    assert c.post(f"{DASH}/shared/{result}/decide", json={"approve": True}).status_code == 401
    assert c.post(f"{DASH}/shared/{result}/remove").status_code == 401
    assert shared.list_for_admin()[0]["status"] == "waiting"


# ------------------------------------------------------------ use in my chat (part 3)
def ask_on(user, chat, question="And then?", answer="Next step."):
    chats.save_exchange(user, chat, None, question, answer)
    return chats.last_answer_id(user, chat)


def test_a_result_starts_a_private_chat_that_names_the_author(project):
    result = approved("Ann", project, title="Steps")
    chat = shared.use("Cat", result)
    c = chats.get_chat("Cat", chat)
    assert (c["title"], c["based_on"]) == ("Steps", "Ann")
    assert [(m["role"], m["content"], m["copied"]) for m in c["messages"]] == [("user", "How?", False), ("assistant", "Like this.", True)]
    for name in ("Ann", "Hana"):
        refused(404, chats.get_chat, name, chat)
    ask_on("Cat", chat)
    assert [m["copied"] for m in chats.get_chat("Cat", chat)["messages"]] == [False, True, False, False]
    assert chats.get_chat("Ann", chats.list_chats("Ann")[0]["id"])["based_on"] is None


def test_only_people_who_may_open_an_approved_result_can_use_it(project):
    waiting, done = share("Ann", project), approved("Ann", project)
    for name in ("Ben", "Dan", "Sam"):
        refused(404, shared.use, name, done)
    refused(404, shared.use, "Cat", waiting)
    for name in ("Ann", "Hana"):
        refused(409, shared.use, name, waiting)
    assert chats.list_chats("Ben") == chats.list_chats("Cat") == chats.list_chats("Hana") == []


def test_nobody_can_share_somebody_elses_answer_as_their_own(project):
    chat = shared.use("Cat", approved("Ann", project))
    copy = chats.last_answer_id("Cat", chat)
    assert "by Ann" in refused(400, shared.preview, "Cat", copy)
    refused(400, shared.share, "Cat", copy, project, "Mine", "")
    message = ask_on("Cat", chat)
    seen = shared.preview("Cat", message)
    new = shared.share("Cat", message, project, "Next", seen["check"])
    shared.decide_as_admin("boss", new, True)
    r = shared.open_for_user("Ann", new)
    assert (seen["based_on"], r["author"], r["based_on"]) == ("Ann", "Cat", "Ann")
    assert shared.open_for_admin(new)["based_on"] == "Ann"


def test_the_copy_stays_private_and_stays_after_the_result_is_removed(project):
    result = approved("Ann", project)
    chat = shared.use("Cat", result)
    projects.remove_member(project, "Cat")
    refused(404, shared.use, "Cat", result)
    shared.remove_as_user("Ann", result)
    assert chats.get_chat("Cat", chat)["messages"][1]["content"] == "Like this."


def test_a_copy_is_masked_with_the_rules_of_today(project, monkeypatch):
    result = approved("Ann", project, answer="Ask Lotus")
    security.save_custom_rule("Client", ["Lotus"], "mask")
    assert chats.get_chat("Cat", shared.use("Cat", result))["messages"][1]["content"] == "Ask [CLIENT]"

    def broken(*args, **kwargs):
        raise RuntimeError("no")
    monkeypatch.setattr(security, "scan_prompt", broken)
    refused(503, shared.use, "Cat", result)
    assert len(chats.list_chats("Cat")) == 1


def test_copies_count_for_the_limit_of_saved_chats(project, monkeypatch):
    monkeypatch.setattr(chats, "MAX_CHATS", 2)
    result = approved("Ann", project)
    made = [shared.use("Cat", result) for _ in range(3)]
    assert sorted(c["id"] for c in chats.list_chats("Cat")) == made[1:]


def test_use_in_yantchat(project):
    c, cat, dan, result = TestClient(app), sign_in("Cat", "cat@corp.com"), sign_in("Dan", "dan@corp.com"), approved("Ann", project)
    assert c.post(f"{APP}/{result}/use", headers=UA).status_code == 401
    assert c.post(f"{APP}/{result}/use", headers=dan).status_code == 404
    assert c.post(f"{APP}/{result}/use", headers={**cat, "Origin": "https://evil.example"}).status_code == 403
    chat = c.post(f"{APP}/{result}/use", headers=cat).json()["chat_id"]
    assert c.get(f"/app/api/chats/{chat}", headers=cat).json()["based_on"] == "Ann"


def test_an_older_database_gets_the_new_columns_and_keeps_its_chats(project):
    chat = chats.save_exchange("Ann", None, "Plan", "q", "a")
    with get_conn() as conn:
        for table, column in (("chats", "based_on"), ("chats", "copied_answer"), ("shared_results", "based_on"), ("shared_results", "author_news")):
            conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    c = chats.get_chat("Ann", chat)
    assert (c["title"], c["based_on"], [m["copied"] for m in c["messages"]]) == ("Plan", None, [False, False])
    assert shared.use("Cat", approved("Ann", project))


# ------------------------------------------------------------ after the review of 0.5.0
def test_rejected_results_do_not_fill_a_project(project, monkeypatch):
    monkeypatch.setattr(shared, "MAX_PER_PROJECT", 2)
    for _ in range(3):
        shared.decide_as_admin("boss", share("Ann", project), False)
    share("Ann", project)
    approved("Ann", project)
    assert "full" in refused(400, share, "Ann", project)


def test_the_author_is_told_about_a_decision_once(project):
    first, second = share("Ann", project), share("Ann", project)
    assert shared.list_for_user("Ann")["news"] == []
    shared.decide_as_head("Hana", first, True)
    shared.decide_as_admin("boss", second, False)
    assert shared.list_for_user("Ann")["news"] == [first, second]
    for name in ("Cat", "Hana"):
        shared.mark_seen(name)  # somebody else looking changes nothing
        assert shared.list_for_user(name)["news"] == []
    assert len(shared.list_for_user("Ann")["news"]) == 2
    c, ann = TestClient(app), sign_in("Ann", "ann@corp.com")
    assert c.post(f"{APP}/seen", headers=UA).status_code == 401
    assert c.post(f"{APP}/seen", headers=ann).status_code == 200
    assert c.get(APP, headers=ann).json()["news"] == []
