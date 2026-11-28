"""A fake Aurel workspace API for the workspace commands: a table of routes → JSON answers (or callables).

    api = FakeApi({("GET", "/v1"): {...}, ("POST", "/v1/chat"): lambda body, query: {...}})
    api.url · api.calls → [(method, path with query, body)] · api.routes can be changed while it runs.
Every request needs `Authorization: Bearer bf_test`; unknown routes answer 404. A route's answer may be (status, obj).
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

KEY = "bf_test"


class FakeApi:
    def __init__(self, routes: dict):
        self.routes = dict(routes)
        self.calls: list = []
        api = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, method):
                n = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else None
                api.calls.append((method, self.path, body))
                if self.headers.get("authorization") != f"Bearer {KEY}":
                    return self.send(401, {"detail": "missing or wrong API key"})
                u = urlsplit(self.path)
                r = api.routes.get((method, u.path))
                if r is None:
                    return self.send(404, {"detail": "Not Found"})
                if callable(r):
                    r = r(body, parse_qs(u.query))
                code, obj = r if isinstance(r, tuple) else (200, r)
                self.send(code, obj)

            def send(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                self.answer("GET")

            def do_POST(self):
                self.answer("POST")

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
