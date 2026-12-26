import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.gateway import groq_client
from app.governance import security, users
from app.governance.db import db_path, init_db
from app.main import app

client = TestClient(app)
URL = "/api/gateway/request"
VALID_CARD = "4111 1111 1111 1111"
VALID_THAI_ID = "1-1018-00123-45-6"  # checksum computed below in test


def thai_id():
    d = [1, 1, 0, 1, 8, 0, 0, 1, 2, 3, 4, 5]
    s = sum(x * (13 - i) for i, x in enumerate(d))
    return "".join(map(str, d)) + str((11 - s % 11) % 10)


# ------------------------------------------------------------ pure scanning

def test_email_phone_masked_by_default():
    r = security.scan_prompt("Mail bob@example.com or call 081-234-5678 please")
    assert r["text"] == "Mail [EMAIL] or call [PHONE] please"
    assert r["blocked"] == []
    assert {f["rule"] for f in r["findings"]} == {"email", "phone"}


def test_blocked_by_default():
    for text in (
        "key sk-abcdefghijklmnopqrstuvwxyz123456",
        "my password: hunter2",
        f"card {VALID_CARD}",
        "AKIAABCDEFGHIJKLMNOP",
    ):
        assert security.scan_prompt(text)["blocked"], text


def test_card_needs_valid_luhn():
    assert security.scan_prompt("order 4111 1111 1111 1112")["findings"] == []


def test_thai_id_checksum():
    assert security.scan_prompt(f"id {thai_id()}")["text"] == "id [THAI_ID]"
    bad = thai_id()[:-1] + str((int(thai_id()[-1]) + 1) % 10)
    assert security.scan_prompt(f"id {bad}")["findings"] == []


def test_normal_text_untouched():
    text = "Summarise the Q3 report: revenue grew 12% to 4,500,000 baht in 2026."
    r = security.scan_prompt(text)
    assert r["text"] == text and r["findings"] == []


def test_rule_actions_can_change():
    security.set_rule_action("email", "off")
    assert security.scan_prompt("a@b.com")["findings"] == []
    security.set_rule_action("email", "block")
    assert security.scan_prompt("a@b.com")["blocked"] == ["email"]
    with pytest.raises(users.GovernanceError):
        security.set_rule_action("nope", "mask")
    with pytest.raises(users.GovernanceError):
        security.set_rule_action("email", "explode")


# ------------------------------------------------------------ through the gateway

@pytest.fixture
def sent(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    box = {}

    async def generate(prompt):
        box["prompt"] = prompt
        return {"provider": "groq", "model": "openai/gpt-oss-20b", "answer": "ok",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}

    monkeypatch.setattr(groq_client, "generate", generate)
    return box


def post(prompt):
    return client.post(URL, json={"provider": "groq", "prompt": prompt})


def audit_rows():
    init_db()
    with closing(sqlite3.connect(db_path())) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()


def test_masked_prompt_reaches_provider_cleaned(sent):
    r = post("Write to bob@example.com about the invoice")
    assert r.status_code == 200
    assert sent["prompt"] == "Write to [EMAIL] about the invoice"
    assert "email x1" in r.headers["x-security-filter"]
    (row,) = audit_rows()
    assert (row["rule"], row["action"], row["match_count"]) == ("email", "masked", 1)
    assert "bob" not in str(tuple(row))  # the value itself is never stored


def test_blocked_prompt_never_reaches_provider(sent):
    r = post(f"Pay with {VALID_CARD}")
    assert r.status_code == 400 and "credit_card" in r.json()["detail"]
    assert "prompt" not in sent
    with closing(sqlite3.connect(db_path())) as conn:
        status, err = conn.execute("SELECT status_code, error FROM requests").fetchone()
    assert status == 400 and "credit_card" in err
    assert VALID_CARD not in err
    assert audit_rows()[0]["action"] == "blocked"


def test_clean_prompt_passes_untouched(sent):
    r = post("Hello there")
    assert r.status_code == 200 and sent["prompt"] == "Hello there"
    assert "x-security-filter" not in r.headers and audit_rows() == []


def test_filter_can_be_switched_off(sent, monkeypatch):
    monkeypatch.setenv("YANTGUARD_FILTER", "false")
    assert post(f"Pay with {VALID_CARD}").status_code == 200
    assert sent["prompt"].endswith(VALID_CARD)


def test_audit_records_user_and_department(sent, monkeypatch):
    monkeypatch.setenv("YANTGUARD_REQUIRE_KEY", "true")
    users.create_department("Engineering")
    users.create_user("alice", "Engineering")
    users.grant_provider("Engineering", "groq")
    key = users.create_api_key("alice")
    r = client.post(URL, json={"provider": "groq", "prompt": "mail a@b.com"}, headers={"X-API-Key": key})
    assert r.status_code == 200
    row = audit_rows()[0]
    assert (row["user_name"], row["department"], row["provider"]) == ("alice", "Engineering", "groq")


# ------------------------------------------------------------ ready-made types (off until added)

def only(rule, action="mask"):
    return {**{name: "off" for name in security.DEFAULTS}, rule: action}


READY_MADE = {
    "private_key": ("key:\n-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----\nthanks",
                    "key:\n[PRIVATE_KEY]\nthanks"),
    "login_token": ("use eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.c2lnbmF0dXJl now", "use [LOGIN_TOKEN] now"),
    "database_url": ("at postgresql+psycopg2://bob:p@ss@db.corp/x ok", "at [DATABASE_ADDRESS] ok"),
    "iban": ("pay DE89 3704 0044 0532 0130 00 TODAY", "pay [IBAN] TODAY"),
    "ip_address": ("server 192.168.1.20.", "server [IP_ADDRESS]."),
}


def test_ready_made_types_start_off_and_find_their_kind():
    assert set(READY_MADE) == set(security.OPTIONAL)
    for rule, (text, cleaned) in READY_MADE.items():
        assert security.get_rule_actions()[rule] == "off"
        assert security.scan_prompt(text, only(rule))["text"] == cleaned, rule


def test_ready_made_types_leave_lookalikes_alone():
    for rule, text in (("iban", "DE89 3704 0044 0532 0130 01"), ("ip_address", "version 1.2.3.4.5 or 300.1.1.1"),
                       ("database_url", "https://example.com:80/a@b"), ("login_token", "eyJhbGciOiJIUzI1.abc")):
        assert security.scan_prompt(text, only(rule))["findings"] == [], rule


def test_a_cut_off_private_key_is_hidden_to_the_end():
    text = "-----BEGIN PRIVATE KEY-----\nMIIsecretpart"
    assert security.scan_prompt(text, only("private_key"))["text"] == "[PRIVATE_KEY]"


# ------------------------------------------------------------ the company's own words

def test_own_words_are_hidden_as_whole_words_in_any_case():
    security.save_custom_rule("Client names", ["Siam Steel", "ABC"], "mask")
    r = security.scan_prompt("siam  steel and abc, not ABCD or xABC")
    assert r["text"] == "[CLIENT NAMES] and [CLIENT NAMES], not ABCD or xABC"
    assert r["findings"] == [{"rule": "Client names", "action": "mask", "count": 2}]


def test_hash_means_one_digit_and_signs_are_literal():
    security.save_custom_rule("Staff IDs", ["EMP-###", "a.c+"], "mask")
    r = security.scan_prompt("EMP-123 EMP-1234 EMP-12 abc+ a.c+")
    assert r["text"] == "[STAFF IDS] EMP-1234 EMP-12 abc+ [STAFF IDS]"


def test_thai_words_are_found_inside_a_sentence():
    word = "\u0e42\u0e04\u0e23\u0e07\u0e01\u0e32\u0e23\u0e25\u0e31\u0e1a"
    security.save_custom_rule("Projects", [word], "mask")
    assert security.scan_prompt("\u0e40\u0e23\u0e37\u0e48\u0e2d\u0e07" + word + "\u0e19\u0e35\u0e49")["findings"][0]["count"] == 1


def test_a_stop_word_wins_over_hiding():
    security.save_custom_rule("Clients", ["Siam Lotus Steel"], "mask")
    security.save_custom_rule("Secret", ["Lotus"], "block")
    assert security.scan_prompt("about Siam Lotus Steel")["blocked"] == ["Secret"]
    assert security.scan_prompt("mail lotus@corp.com")["blocked"] == ["Secret"]  # even inside a hidden email


def test_typing_brackets_does_not_get_a_word_through():
    security.save_custom_rule("Project Lotus", ["Project Lotus"], "mask")
    assert security.scan_prompt("[PROJECT LOTUS]")["findings"][0]["count"] == 1


def test_own_words_do_not_touch_built_in_placeholders():
    security.save_custom_rule("Words", ["email"], "mask")
    assert security.scan_prompt("email bob@corp.com")["text"] == "[WORDS] [EMAIL]"


def test_own_rule_can_be_changed_and_deleted():
    rule_id = security.save_custom_rule("Clients", ["Siam Steel"], "mask")
    security.set_custom_action(rule_id, "off")
    assert security.scan_prompt("Siam Steel")["findings"] == []
    security.save_custom_rule("Customers", ["ABC Bank"], "block", rule_id)
    assert security.scan_prompt("ABC Bank")["blocked"] == ["Customers"]
    assert security.delete_custom_rule(rule_id) == "Customers"
    assert security.list_custom_rules() == []
    for call in (lambda: security.delete_custom_rule(rule_id), lambda: security.set_custom_action(rule_id, "mask"),
                 lambda: security.save_custom_rule("Again", ["ABC Bank"], "mask", rule_id)):
        with pytest.raises(users.GovernanceError):
            call()


@pytest.mark.parametrize(("name", "words", "action"), [
    ("ab", ["Siam Steel"], "mask"), ("Bad\nname", ["x" * 200], "mask"), ("\u0e25\u0e31\u0e1a", ["Siam Steel"], "mask"),
    ("Credit card", ["Siam Steel"], "mask"), ("Fine", [], "mask"), ("Fine", ["  ", "a"], "mask"), ("Fine", ["A##"], "mask"),
    ("Fine", ["..."], "mask"), ("Fine", ["Siam Steel"], "explode"), ("Fine", [f"word {i}" for i in range(51)], "mask"),
])
def test_bad_own_rules_are_refused(name, words, action):
    with pytest.raises(users.GovernanceError):
        security.save_custom_rule(name, words, action)
    assert security.list_custom_rules() == []


def test_same_name_twice_and_too_many_rules_are_refused(monkeypatch):
    security.save_custom_rule("Clients", ["Siam Steel"], "mask")
    with pytest.raises(users.GovernanceError):
        security.save_custom_rule("clients", ["ABC Bank"], "mask")
    monkeypatch.setattr(security, "MAX_CUSTOM_RULES", 1)
    with pytest.raises(users.GovernanceError):
        security.save_custom_rule("More", ["ABC Bank"], "mask")


def test_own_rules_work_through_the_gateway(sent):
    security.save_custom_rule("Client names", ["Siam Steel"], "mask")
    r = post("Write to Siam Steel")
    assert r.status_code == 200 and sent["prompt"] == "Write to [CLIENT NAMES]"
    assert r.headers["x-security-filter"] == "masked: Client names x1"
    assert "Siam" not in str(tuple(audit_rows()[0]))
    sent.clear()
    security.save_custom_rule("Secret", ["Project Lotus"], "block")
    r = post("Plan for project lotus")
    assert r.status_code == 400 and "Secret" in r.json()["detail"] and "lotus" not in r.json()["detail"].lower()
    assert sent == {}
