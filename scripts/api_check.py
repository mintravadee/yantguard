r"""Yant Guard API check: runs the test table from YantGuard_Testing.xlsx against the
gateway of whatever branch is checked out, and saves the results as JSON.

    scripts\api_check.bat groq          (uses the keys in your .env: rows 2-6 call the real provider)
    scripts\api_check.bat gemini
    scripts\api_check.bat groq --fake   (no keys, no internet: every provider call goes to a local fake)

Rows 2-26 and 27 need nothing special. Rows 28-30 (timeout / provider error / invalid
response) are produced with a small fake provider that this script starts itself, so
nobody has to break a real API key. It never prints keys and never touches your database.
"""
import argparse
import http.client
import json
import os
import platform
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = "/api/gateway/request"
BIG = "x" * 4001

# ---------------------------------------------------------------- fake provider
GROQ_OK = {"id": "x", "object": "chat.completion", "created": 1, "model": "m",
           "choices": [{"index": 0, "message": {"role": "assistant", "content": "Hello from the fake provider."},
                        "finish_reason": "stop"}],
           "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}}
GEMINI_OK = {"candidates": [{"content": {"role": "model", "parts": [{"text": "Hello from the fake provider."}]},
                             "finishReason": "STOP"}],
             "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 4, "totalTokenCount": 7}}


def fake_handler(mode):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if mode == "slow":
                time.sleep(6)
            if mode == "error":
                status, body = 500, {"error": {"message": "fake provider failure", "code": 500}}
            elif mode == "garbage":
                status, body = 200, {}
            else:
                status, body = 200, (GEMINI_OK if "generateContent" in self.path else GROQ_OK)
            data = json.dumps(body).encode()
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                pass  # the gateway gave up (that is the timeout test)

    return Handler


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_fake(mode):
    port = free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), fake_handler(mode))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{port}"


# ---------------------------------------------------------------- gateway under test
SERVER_CODE = """
import os, sys
sys.path.insert(0, os.environ["YG_ROOT"])
import app.gateway.routes as r
if os.environ.get("YG_GROQ_ROUTE_TIMEOUT"):
    r.GROQ_TIMEOUT_SECONDS = float(os.environ["YG_GROQ_ROUTE_TIMEOUT"])
import uvicorn
from app.main import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["YG_PORT"]), log_level="warning")
"""


class Gateway:
    def __init__(self, provider, extra_env, label):
        self.port = free_port()
        self.log = tempfile.NamedTemporaryFile("w+", suffix=f"-{label}.log", delete=False)
        env = dict(os.environ)
        env.update({"YG_ROOT": str(ROOT), "YG_PORT": str(self.port), "YANTGUARD_REQUIRE_KEY": "false",
                    "YANTGUARD_DB": str(Path(tempfile.gettempdir()) / f"yg-api-check-{label}.db"),
                    "PYTHONIOENCODING": "utf-8"})
        env.update(extra_env)
        self.proc = subprocess.Popen([sys.executable, "-c", SERVER_CODE], cwd=ROOT, env=env,
                                     stdout=self.log, stderr=subprocess.STDOUT)
        deadline = time.time() + 60
        while time.time() < deadline:
            if self.proc.poll() is not None:
                break
            try:
                c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
                c.request("GET", "/health")
                if c.getresponse().status == 200:
                    return
            except OSError:
                time.sleep(0.4)
        self.log.seek(0)
        raise RuntimeError("The test server did not start:\n" + "".join(self.log.readlines()[-15:]))

    def post(self, raw: bytes, timeout=90):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        c.request("POST", PATH, body=raw, headers={"Content-Type": "application/json"})
        r = c.getresponse()
        text = r.read().decode("utf-8", "replace")
        try:
            detail = json.loads(text).get("detail")
        except Exception:
            detail = None
        return r.status, (detail if isinstance(detail, str) else (text[:80] if r.status != 200 else ""))

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


# ---------------------------------------------------------------- the table (row = spreadsheet row)
def body(provider, **kw):
    d = {"provider": provider, "prompt": "Say hello in one short sentence."}
    d.update(kw)
    return json.dumps({k: v for k, v in d.items() if v is not ...}).encode()


def cases(p):
    """(row, group, name, expected, server, raw body)."""
    j = lambda o: json.dumps(o).encode()
    return [
        (2, "main", "Simple prompt", {200}, body(p)),
        (3, "main", "Cyber security question", {200}, body(p, prompt="Explain what SQL injection is and how developers prevent it.")),
        (4, "main", "Thai language", {200}, body(p, prompt="สวัสดี ช่วยแนะนำตัวสั้น ๆ หน่อย")),
        (5, "main", "Multiline and symbols", {200}, body(p, prompt="Line 1\nLine 2\n\tTabbed <b>bold</b> & \"quotes\" {braces} $%^*")),
        (6, "main", "Extra unknow field", {200}, body(p, extra_field="ignored")),
        (7, "main", "Empty prompt", {422}, body(p, prompt="")),
        (8, "main", "Whitespace prompt", {422}, body(p, prompt="     ")),
        (9, "main", "tab only", {422}, body(p, prompt="\t")),
        (10, "main", "Input invalidation (malformed JSON)", {422}, b'{"provider": "' + p.encode() + b'", "prompt": '),
        (11, "main", "Oversize prompt", {422}, body(p, prompt=BIG)),
        (12, "main", "invalid provider", {422}, body("openai")),
        (13, "main", "Uppercase provider", {422}, body(p.upper())),
        (14, "main", "Missing provider", {422}, j({"prompt": "hello"})),
        (15, "main", "Missing prompt", {422}, j({"provider": p})),
        (16, "main", "Both fields missing", {422}, j({})),
        (17, "main", "Null provider", {422}, j({"provider": None, "prompt": "hello"})),
        (18, "main", "Null prompt", {422}, j({"provider": p, "prompt": None})),
        (19, "main", "Both fields null", {422}, j({"provider": None, "prompt": None})),
        (20, "main", "Numeric prompt", {422}, j({"provider": p, "prompt": 123})),
        (21, "main", "Boolean prompt", {422}, j({"provider": p, "prompt": True})),
        (22, "main", "Array prompt", {422}, j({"provider": p, "prompt": ["hello"]})),
        (23, "main", "Object prompt", {422}, j({"provider": p, "prompt": {"a": 1}})),
        (24, "main", "Numberic provider", {422}, j({"provider": 123, "prompt": "hello"})),
        (25, "main", "Array provider", {422}, j({"provider": [p], "prompt": "hello"})),
        (26, "main", "Json array body", {422}, j([{"provider": p, "prompt": "hello"}])),
        (27, "nokey", "Missing API Key", {503}, body(p)),
        (28, "timeout", "Timeout", {502, 504}, body(p)),
        (29, "error", "Provider error", {502, 504}, body(p)),
        (30, "garbage", "Invalid response", {502, 504}, body(p)),
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("provider", choices=["groq", "gemini"])
    ap.add_argument("--fake", action="store_true", help="send every provider call to a local fake (no keys needed)")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    p = a.provider
    key, base = ("GROQ_API_KEY", "GROQ_BASE_URL") if p == "groq" else ("GEMINI_API_KEY", "GOOGLE_GEMINI_BASE_URL")

    fakes = {m: start_fake(m) for m in ("ok", "slow", "error", "garbage")}
    dummy = {key: "fake-key-not-real"}
    envs = {
        "main": ({base: fakes["ok"], **dummy} if a.fake else {}),
        "nokey": {key: ""},
        "timeout": {base: fakes["slow"], **dummy, "YG_GROQ_ROUTE_TIMEOUT": "0.5", "GEMINI_TIMEOUT_SECONDS": "0.5"},
        "error": {base: fakes["error"], **dummy},
        "garbage": {base: fakes["garbage"], **dummy},
    }
    def ver(n):
        try:
            from importlib.metadata import version
            return version(n)
        except Exception:
            return "not installed"
    git = lambda *x: subprocess.run(["git", *x], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    meta = {"provider": p, "mode": "fake" if a.fake else "live", "platform": f"{platform.system()} {platform.release()}",
            "python": platform.python_version(), "branch": git("rev-parse", "--abbrev-ref", "HEAD") or "?",
            "commit": git("rev-parse", "--short", "HEAD") or "?", "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "packages": {n: ver(n) for n in ("google-genai", "groq", "httpx", "fastapi", "starlette")}}
    print(f"Yant Guard API check  |  provider={p}  mode={meta['mode']}  branch={meta['branch']} ({meta['commit']})  "
          f"{meta['platform']}  Python {meta['python']}")
    print("packages: " + ", ".join(f"{k} {v}" for k, v in meta["packages"].items()) + "\n")

    results, servers = [], {}
    try:
        for row, group, name, expected, raw in cases(p):
            if group not in servers:
                print(f"... starting test server for '{group}' tests", flush=True)
                servers[group] = Gateway(p, envs[group], group)
            t0 = time.time()
            try:
                status, detail = servers[group].post(raw)
            except Exception as exc:  # no answer at all is a failed test, not a crash
                status, detail = 0, f"{type(exc).__name__}: {exc}"[:80]
            ok = status in expected
            results.append({"row": row, "test": name, "expected": "/".join(map(str, sorted(expected))),
                            "actual": status, "pass": ok, "detail": detail, "seconds": round(time.time() - t0, 1)})
            print(f"row {row:>2}  {'PASS' if ok else 'FAIL'}  {name:<38} expected {'/'.join(map(str, sorted(expected))):<8} got {status}"
                  + (f"   ({detail})" if not ok and detail else ""), flush=True)
    finally:
        for s in servers.values():
            s.stop()

    passed = sum(r["pass"] for r in results)
    print(f"\n{passed} of {len(results)} passed.")
    out = Path(a.out) if a.out else ROOT / "data" / f"api_check_{p}_{platform.system().lower()}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"meta": meta, "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved: {out}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
