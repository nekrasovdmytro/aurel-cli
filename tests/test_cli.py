"""The aurel CLI against a fake workspace (no network): env auth, setup export/plan/apply, retries, errors, the package entry point."""
import io
import json
import threading
from contextlib import redirect_stdout, redirect_stderr
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from aurel import cli

SETUP = {"version": 1, "business": {"name": "Shop"}, "models": {"agents_default": ""},
         "agents": [{"name": "boss", "kind": "boss", "on": True, "model": "", "title": "Boss", "instructions": "", "access": {}}],
         "options": {"models": [{"id": "openrouter:qwen/qwen3", "group": "OpenRouter", "label": "Qwen 3"}],
                     "connections": [{"name": "telegram", "connected": True, "builtin": False}]}}
CALLS = []


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        CALLS.append(("GET", self.path, self.headers.get("authorization")))
        if self.headers.get("authorization") != "Bearer bf_test":
            return self._send(401, {"detail": "missing or wrong API key"})
        if self.path == "/v1":
            return self._send(200, {"key": {"name": "t", "scope": "manage"}})
        if self.path == "/v1/setup":
            return self._send(200, SETUP)
        self._send(404, {"detail": "nope"})

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        CALLS.append(("POST", self.path, body))
        if self.path == "/v1/setup/plan":
            bad = body["setup"].get("agents", [{}])[0].get("name") == "Bad!"
            return self._send(200, {"ok": not bad, "errors": ["agents[0]: bad name"] if bad else [], "warnings": [],
                                    "changes": [] if bad else [{"kind": "agent", "target": "support", "action": "create"}], "summary": "1 change(s)"})
        if self.path == "/v1/setup/apply":
            assert body["confirm"] is True
            return self._send(200, {"results": [{"kind": "agent", "target": "support", "ok": True}], "summary": "1 of 1 change(s) done", "backup": "b1"})
        self._send(404, {"detail": "nope"})


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("AUREL_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("AUREL_KEY", "bf_test")
    monkeypatch.setenv("AUREL_HOME", str(tmp_path / "home"))
    CALLS.clear()
    yield tmp_path
    srv.shutdown()


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with redirect_stdout(out), redirect_stderr(err):
        try:
            cli.main(list(args))
        except SystemExit as e:
            code = e.code or 0
    return code, out.getvalue(), err.getvalue()


def test_export_plan_apply(ws):
    f = ws / "setup.json"
    assert run("setup", "export", str(f))[0] == 0
    spec = json.loads(f.read_text())
    assert spec["business"]["name"] == "Shop"
    spec["agents"] = [{"name": "support", "instructions": "Answer.", "connectors": ["telegram"]}]
    f.write_text(json.dumps(spec))
    code, out, _ = run("setup", "plan", str(f))
    assert code == 0 and "agent support create" in out
    assert "options" not in CALLS[-1][2]["setup"]                                # options are never sent back
    code, out, _ = run("setup", "apply", str(f), "--yes")
    assert code == 0 and "1 of 1" in out and CALLS[-1][1] == "/v1/setup/apply"


def test_plan_problems_exit_2_and_nothing_applied(ws):
    f = ws / "bad.json"
    f.write_text(json.dumps({"agents": [{"name": "Bad!"}]}))
    code, out, _ = run("setup", "apply", str(f), "--yes")
    assert code == 2 and "✗ agents[0]: bad name" in out and all(c[1] != "/v1/setup/apply" for c in CALLS)


def test_wrong_key_is_reported(ws, monkeypatch):
    monkeypatch.setenv("AUREL_KEY", "bf_wrong")
    code, _, err = run("agents")
    assert code == 1 and "401" in err


def test_models_agents_and_help(ws):
    assert "openrouter:qwen/qwen3" in run("models", "--workspace")[1]    # the 0.1 list (the package adds the harness one)
    assert "boss" in run("agents")[1]
    assert "aurel setup plan" in run("help")[1]
    assert run("nope")[0] == 1


def test_package_entry_adds_link_and_harness():
    import aurel.__main__ as m
    assert {"link", "harness", "setup", "do"} <= set(m.cli.CMDS)
