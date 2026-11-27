"""A fake Aurel workspace for the tool tests: GET /v1 (the key), GET /v1/tools (+ ?connection=), POST /v1/tools/{name}, GET /v1/approvals.

`FakeWorkspace(tools)` — tools are views like the real /v1/tools gives ({name, connection, description, params, risk, draft}).
Calls of a `draft` tool make a draft; a tool named `*_refuse` is refused (403); everything else answers done. Key: bf_test.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

KEY = "bf_test"


def view(conn: str, name: str, draft: bool = False, **params) -> dict:
    return {"name": name, "connection": conn, "description": f"{name} of {conn}", "risk": "send" if draft else "read", "draft": draft,
            "params": {"type": "object", "properties": {k: {"type": v} for k, v in params.items()}, "required": list(params)}}


class FakeWorkspace:
    def __init__(self, tools: list, caps=("tools",), paused: bool = False):
        self.tools, self.caps, self.paused = tools, caps, paused
        self.calls: list = []
        self.drafts: list = []
        ws = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                ws.calls.append(("GET", self.path, None))
                if self.headers.get("authorization") != f"Bearer {KEY}":
                    return self.send(401, {"detail": "missing or wrong API key"})
                u = urlsplit(self.path)
                if u.path == "/v1":
                    return self.send(200, {"key": {"scope": "tasks", "caps": list(ws.caps)}})
                if u.path == "/v1/tools":
                    if "tools" not in ws.caps:
                        return self.send(403, {"detail": "this key can't use connection tools"})
                    conn = (parse_qs(u.query).get("connection") or [""])[0]
                    picked = [t for t in ws.tools if not conn or t["connection"] == conn]
                    counts: dict = {}
                    for t in ws.tools:
                        counts[t["connection"]] = counts.get(t["connection"], 0) + 1
                    return self.send(200, {"agent": "boss", "etag": "e1", "tools": picked,
                                           "connections": [{"name": c, "label": c.title(), "emoji": "🔌", "tools": n} for c, n in counts.items()]})
                if u.path == "/v1/approvals":
                    return self.send(200, {"waiting": [{"id": d, "what": "send", "preview": f"draft {d}"} for d in ws.drafts],
                                           "how_to_approve": "a person taps ✅ in Telegram or in the panel — the API cannot approve"})
                self.send(404, {"detail": "nope"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                ws.calls.append(("POST", self.path, body))
                if ws.paused:
                    return self.send(423, {"status": "refused", "reason": "the workspace is paused"})
                name = self.path.rsplit("/", 1)[-1]
                t = next((t for t in ws.tools if t["name"] == name), None)
                if not t:
                    return self.send(404, {"status": "refused", "reason": f"no tool {name!r} for this key"})
                if name.endswith("_refuse"):
                    return self.send(403, {"status": "refused", "reason": "🛡 AI rules: not to this person"})
                if t["draft"]:
                    ws.drafts.append(40 + len(ws.drafts) + 1)
                    return self.send(200, {"status": "draft", "draft": ws.drafts[-1], "preview": f"{name} {body['args']}",
                                           "message": "waits for ✅ in the workspace"})
                return self.send(200, {"status": "done", "result": {"tool": name, "args": body["args"]}, "ignored_args": ["_x"] if "_x" in body["args"] else []})

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
