import json
from http.server import BaseHTTPRequestHandler

API = "/dashboard/api"
SECRET = "sk-test-SECRET-1234567890"


# ------------------------------------------------------------ a tiny fake OpenAI-style server
class Fake(BaseHTTPRequestHandler):
    status = 200
    code = None
    list_status = 200
    seen = []
    seen_get = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        Fake.seen_get.append({"path": self.path, "auth": self.headers.get("Authorization")})
        ok = Fake.list_status == 200
        data = json.dumps({"data": [{"id": "fake-model-1"}, {"id": "fake-model-2"}]} if ok
                          else {"error": "nope " + SECRET}).encode()
        self.send_response(Fake.list_status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        Fake.seen.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        data = json.dumps({"choices": [{"message": {"content": "OK from fake"}}],
                           "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}
                          if Fake.status == 200 else {"error": {"message": "nope " + SECRET, "code": Fake.code}}).encode()
        self.send_response(Fake.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
