"""Step 7: security filter for prompts.

Each prompt is scanned before it is sent to a provider. A rule can be set to
  mask  - replace the value with a placeholder such as [EMAIL] and send on
  block - refuse the request (HTTP 400), nothing is sent
  off   - ignore this rule
The audit log stores WHO triggered WHICH rule and HOW MANY times - never the
sensitive value and never the prompt.

Three kinds of rule:
  built in    the RULES below that are on by default
  ready-made  the RULES in OPTIONAL: they start as "off" until an admin adds them
  custom      the company's own words and codes (table custom_rules). Admins type plain words, never
              a regex: a badly written regex could freeze the gateway.

This is pattern matching (regex plus checksums for cards, IBANs and Thai ID numbers).
It is fast and offline but only catches well-formed values. Names and
addresses need a smarter detector (e.g. Presidio) later; it can replace
find_matches() without changing the rest.
"""
import os
import re
import sqlite3
from functools import lru_cache

from app.governance.db import get_conn, init_db
from app.governance.users import GovernanceError

ACTIONS = ("mask", "block", "off")

# (rule name, regex, default action, placeholder). Order matters: earlier rules win.
RULES = [
    ("private_key", re.compile(  # without an END line everything after BEGIN is taken: it may be key material
        r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----"
        r"(?:[\s\S]*?-----END [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----|[\s\S]*)"),
     "off", "[PRIVATE_KEY]"),
    ("login_token", re.compile(  # JWT: three base64url parts, the first two are JSON objects ("eyJ")
        r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
     "off", "[LOGIN_TOKEN]"),
    ("database_url", re.compile(
        r"(?i)(?<![a-z0-9])(?:postgres(?:ql)?|mysql|mariadb|mongodb|mssql|oracle|rediss?|amqps?)(?:\+[a-z0-9]{1,20})?"
        r"://[^\s:@/]{0,100}:[^\s]{1,200}@\S+"),
     "off", "[DATABASE_ADDRESS]"),
    ("api_key", re.compile(
        r"(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9_\-]{20,}|AIza[0-9A-Za-z_\-]{35}|gsk_[A-Za-z0-9]{20,}"
        r"|yg-[A-Za-z0-9_\-]{20,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})"),
     "block", "[API_KEY]"),
    ("password", re.compile(r"(?i)(?:password|passwd|pwd|secret|รหัสผ่าน)\s*(?:is\s*)?[:=]\s*\S+"),
     "block", "[PASSWORD]"),
    ("iban", re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}(?![A-Za-z0-9])"), "off", "[IBAN]"),
    ("thai_id", re.compile(r"(?<!\d)\d-?\d{4}-?\d{5}-?\d{2}-?\d(?!\d)"), "mask", "[THAI_ID]"),
    ("credit_card", re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])"), "block", "[CREDIT_CARD]"),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "mask", "[EMAIL]"),
    ("ip_address", re.compile(
        r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\.?\d)"),
     "off", "[IP_ADDRESS]"),
    ("phone", re.compile(
        r"(?<![\d+])(?:(?:\+66|0)[\s-]?[2-9]\d?[\s-]?\d{3}[\s-]?\d{3,4}"
        r"|\+\d{1,3}[\s-]?\d{2,4}[\s-]?\d{3,4}[\s-]?\d{3,4})(?!\d)"),
     "mask", "[PHONE]"),
]
DEFAULTS = {name: action for name, _, action, _ in RULES}
OPTIONAL = [name for name, action in DEFAULTS.items() if action == "off"]


def filter_enabled() -> bool:
    return os.getenv("YANTGUARD_FILTER", "true").strip().lower() not in ("0", "false", "no")


def _luhn_ok(digits: str) -> bool:
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
    return total % 10 == 0


def _thai_id_ok(digits: str) -> bool:
    if len(digits) != 13 or digits[0] == "0":
        return False
    s = sum(int(digits[i]) * (13 - i) for i in range(12))
    return (11 - s % 11) % 10 == int(digits[12])


def _iban_length(text: str) -> int:
    """How many characters of the match are a valid IBAN (0 = none). A capital word after it may be in the match."""
    for end in range(len(text), 14, -1):
        if end < len(text) and text[end] != " ":
            continue
        code = text[:end].replace(" ", "")
        if len(code) >= 15 and int("".join(str(int(c, 36)) for c in code[4:] + code[:4])) % 97 == 1:
            return end
    return 0


def _valid_length(rule: str, text: str) -> int:
    """How many characters of the match to replace (0 = not a real one)."""
    if rule == "iban":
        return _iban_length(text)
    return len(text) if _valid(rule, text) else 0


def _valid(rule: str, text: str) -> bool:
    digits = re.sub(r"\D", "", text)
    if rule == "credit_card":
        return _luhn_ok(digits)
    if rule == "thai_id":
        return _thai_id_ok(digits)
    if rule == "phone":
        return 9 <= len(digits) <= 15
    return True


# ---------------------------------------------------------------- rule settings

def get_rule_actions() -> dict:
    """Default actions, overridden by the security_rules table."""
    init_db()
    actions = dict(DEFAULTS)
    with get_conn() as conn:
        for row in conn.execute("SELECT name, action FROM security_rules"):
            if row["name"] in actions and row["action"] in ACTIONS:
                actions[row["name"]] = row["action"]
    return actions


def set_rule_action(rule: str, action: str) -> None:
    rule, action = (rule or "").strip().lower(), (action or "").strip().lower()
    if rule not in DEFAULTS:
        raise GovernanceError(f"Unknown rule '{rule}'. Rules: {', '.join(DEFAULTS)}.")
    if action not in ACTIONS:
        raise GovernanceError(f"Action must be one of: {', '.join(ACTIONS)}.")
    init_db()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO security_rules (name, action) VALUES (?, ?)
               ON CONFLICT(name) DO UPDATE SET action = excluded.action""",
            (rule, action),
        )


# ---------------------------------------------------------------- the company's own words and codes

# Every message is checked against every word, so the limits also keep the gateway fast.
MAX_CUSTOM_RULES, MAX_WORDS, MAX_WORD_LENGTH = 20, 50, 100
# English letters only: the name travels in an HTTP header (X-Security-Filter). The words may be in any language.
_RULE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{1,38}[A-Za-z0-9]")


def _clean_name(name) -> str:
    name = " ".join(str(name or "").split())
    if not _RULE_NAME.fullmatch(name):
        raise GovernanceError("The name must be 3 to 40 characters: English letters, numbers, spaces, - or _.")
    if re.sub(r"[ -]", "_", name.lower()) in DEFAULTS:
        raise GovernanceError(f"'{name}' is already a built-in type. Choose another name.")
    return name


def clean_words(words) -> list:
    """Tidy the lines an admin typed. Refuses ones so short that they would match far too much."""
    out, seen = [], set()
    for line in words or []:
        word = " ".join(str(line).split())
        if not word or word.casefold() in seen:
            continue
        digits, fixed = word.count("#"), sum(c.isalnum() for c in word)
        if len(word) < 3 or (fixed < 2 and digits < 5):
            raise GovernanceError(f"'{word}' is too short: it would match too much. Use at least 3 characters.")
        if len(word) > MAX_WORD_LENGTH:
            raise GovernanceError(f"Each line can have at most {MAX_WORD_LENGTH} characters.")
        if not word.isprintable():
            raise GovernanceError("Use normal letters, numbers and signs only.")
        seen.add(word.casefold())
        out.append(word)
    if not out:
        raise GovernanceError("Type at least one word or code to look for.")
    if len(out) > MAX_WORDS:
        raise GovernanceError(f"One rule can have at most {MAX_WORDS} words. Split it into two rules.")
    return out


def _clean_action(action) -> str:
    action = str(action or "").strip().lower()
    if action not in ACTIONS:
        raise GovernanceError(f"Action must be one of: {', '.join(ACTIONS)}.")
    return action


def clean_rule(name, words, action) -> dict:
    return {"id": None, "name": _clean_name(name), "words": clean_words(words), "action": _clean_action(action)}


def list_custom_rules() -> list:
    init_db()
    with get_conn() as conn:
        rows = conn.execute("SELECT id, name, words, action FROM custom_rules ORDER BY name").fetchall()
    return [{**dict(r), "words": r["words"].split("\n")} for r in rows]


def save_custom_rule(name, words, action, rule_id: int | None = None) -> int:
    """Add a rule, or change the one with rule_id. Returns its id."""
    rule = clean_rule(name, words, action)
    values = (rule["name"], "\n".join(rule["words"]), rule["action"])
    init_db()
    try:
        with get_conn() as conn:
            if rule_id is not None:
                if not conn.execute("UPDATE custom_rules SET name=?, words=?, action=? WHERE id=?",
                                    (*values, rule_id)).rowcount:
                    raise GovernanceError("That rule no longer exists.")
                return rule_id
            if conn.execute("SELECT COUNT(*) FROM custom_rules").fetchone()[0] >= MAX_CUSTOM_RULES:
                raise GovernanceError(f"There can be at most {MAX_CUSTOM_RULES} rules of your own.")
            return conn.execute("INSERT INTO custom_rules (name, words, action) VALUES (?, ?, ?)", values).lastrowid
    except sqlite3.IntegrityError:
        raise GovernanceError(f"There is already a rule called '{rule['name']}'.") from None


def _change_custom_rule(rule_id: int, sql: str, params: tuple) -> str:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT name FROM custom_rules WHERE id = ?", (rule_id,)).fetchone()
        if row is None:
            raise GovernanceError("That rule no longer exists.")
        conn.execute(sql, (*params, rule_id))
    return row["name"]


def set_custom_action(rule_id: int, action) -> str:
    return _change_custom_rule(rule_id, "UPDATE custom_rules SET action = ? WHERE id = ?", (_clean_action(action),))


def delete_custom_rule(rule_id: int) -> str:
    return _change_custom_rule(rule_id, "DELETE FROM custom_rules WHERE id = ?", ())


def _word_regex(word: str) -> str:
    """Plain word -> safe regex: # is a digit, a space is any gap, everything else is taken literally.

    English letters and digits must be whole words ("ABC" does not match "ABCD"). Thai has no spaces between
    words, so Thai text is found anywhere."""
    body = "".join(r"\d" if c == "#" else r"\s+" if c == " " else re.escape(c) for c in word)
    edge = re.compile(r"[A-Za-z\d#]")
    before = r"(?<![A-Za-z\d])" if edge.match(word[0]) else ""
    after = r"(?![A-Za-z\d])" if edge.match(word[-1]) else ""
    return before + body + after


@lru_cache(maxsize=32)
def _custom_pattern(rules: tuple, skip_placeholders: bool):
    """One regex for all rules (group r0, r1, ... = which rule), so text that was already replaced is never read again."""
    parts = []
    if skip_placeholders:       # "[EMAIL]" was put there by a built-in rule: leave it whole
        parts.append("|".join(re.escape(p) for _, _, _, p in RULES))
    for i, words in enumerate(rules):
        longest_first = sorted(words, key=len, reverse=True)
        parts.append(f"(?P<r{i}>{'|'.join(_word_regex(w) for w in longest_first)})")
    return re.compile("|".join(parts), re.IGNORECASE)


def _scan_custom(original: str, masked: str, rules: list) -> tuple:
    """Stop words are looked for in the original message, so nothing hidden earlier can cover them.
    Hide words are replaced in the text that the built-in rules already cleaned."""
    findings = []
    for action, text in (("block", original), ("mask", masked)):
        active = [r for r in rules if r["action"] == action]
        if not active:
            continue
        counts = [0] * len(active)

        def repl(m, active=active, counts=counts, action=action):
            if m.lastgroup is None:
                return m.group(0)
            i = int(m.lastgroup[1:])
            counts[i] += 1
            return f"[{active[i]['name'].upper()}]"

        replaced = _custom_pattern(tuple(tuple(r["words"]) for r in active), action == "mask").sub(repl, text)
        if action == "mask":
            masked = replaced
        findings += [{"rule": r["name"], "action": action, "count": c} for r, c in zip(active, counts, strict=True) if c]
    return masked, findings


# ---------------------------------------------------------------- scanning

def scan_prompt(text: str, actions: dict | None = None, custom: list | None = None) -> dict:
    """Return {'text': masked text, 'findings': [{rule, action, count}], 'blocked': [rules]}.

    actions and custom default to what the admin saved. "Try it" passes an unsaved rule in custom."""
    actions = actions or get_rule_actions()
    custom = list_custom_rules() if custom is None else custom
    work = text
    counts: dict = {}
    for name, pattern, _, placeholder in RULES:
        action = actions.get(name, "off")
        if action == "off":
            continue

        def repl(m, name=name, placeholder=placeholder):
            length = _valid_length(name, m.group(0))
            if not length:
                return m.group(0)
            counts[name] = counts.get(name, 0) + 1
            return placeholder + m.group(0)[length:]

        work = pattern.sub(repl, work)
    findings = [{"rule": r, "action": actions[r], "count": c} for r, c in counts.items()]
    if custom:
        work, own = _scan_custom(text, work, custom)
        findings += own
    blocked = [f["rule"] for f in findings if f["action"] == "block"]
    return {"text": work, "findings": findings, "blocked": blocked}


# ---------------------------------------------------------------- audit log

def write_audit(user_name, department, provider, findings) -> None:
    if not findings:
        return
    init_db()
    with get_conn() as conn:
        for f in findings:
            conn.execute(
                """INSERT INTO audit_log (user_name, department, provider, rule, action, match_count)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (user_name, department, provider, f["rule"],
                 "blocked" if f["action"] == "block" else "masked", f["count"]),
            )


def recent_audit(limit: int = 20) -> list:
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT id, created_at, user_name, department, provider, rule, action, match_count
               FROM audit_log ORDER BY id DESC LIMIT ?""", (limit,)).fetchall()
    return [dict(r) for r in rows]
