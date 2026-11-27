"""`aurel login`: device pairing (code → approve in the panel → the key comes back to this terminal only), refused / ended codes,
the paste-a-key fallback (--key, or a workspace without pairing). Fake workspace, no network, no Keychain."""
import io
import json
import threading
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from aurel import cli

STATE = {"polls": [], "answers": [], "pairing": True, "calls": []}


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
        STATE["calls"].append(("GET", self.path, self.headers.get("authorization")))
        if self.path == "/v1" and self.headers.get("authorization") == "Bearer bf_pasted":
            return self._send(200, {"key": {"name": "pasted", "scope": "tasks", "caps": ["tools", "llm"]}})
        self._send(401, {"detail": "missing or wrong API key"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        STATE["calls"].append(("POST", self.path, self.headers.get("authorization"), body))
        if not STATE["pairing"]:
            return self._send(404, {"detail": "Not Found"})
        base = f"http://127.0.0.1:{self.server.server_port}"
        if self.path == "/v1/cli/pair":
            return self._send(200, {"code": "ABCD-EFGH", "poll_token": "cp_secret", "interval": 1, "expires_in": 600,
                                    "verify_url": base + "/#/cli/ABCD-EFGH", "enter_url": base + "/#/cli"})
        if self.path == "/v1/cli/pair/poll":
            assert body == {"poll_token": "cp_secret"}
            STATE["polls"].append(body)
            return self._send(200, STATE["answers"].pop(0) if STATE["answers"] else {"status": "pending"})
        self._send(404, {"detail": "nope"})


@pytest.fixture()
def ws(home, monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    STATE.update(polls=[], answers=[], pairing=True, calls=[])
    monkeypatch.setattr(cli.time, "sleep", lambda s: None)
    monkeypatch.setenv("AUREL_NO_BROWSER", "1")
    yield f"http://127.0.0.1:{srv.server_port}"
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


def test_pairing_saves_the_key_from_the_poll(ws):
    STATE["answers"] = [{"status": "pending"}, {"status": "ok", "key": "bf_paired", "scope": "tasks", "caps": ["tools", "llm"],
                                               "url": ws, "name": "aurel CLI · mac"}]
    code, out, err = run("login", ws, "--name", "shop", "--device", "my mac")
    assert code == 0, err
    assert "ABCD-EFGH" in out and "/#/cli/ABCD-EFGH" in out and "Use agents and tools" in out
    assert "bf_paired" not in out + err                                     # the key is never printed
    assert cli.key_get("shop") == "bf_paired" and cli.cfg()["current"] == "shop"
    assert len(STATE["polls"]) == 2
    pair = STATE["calls"][0]
    assert pair[1] == "/v1/cli/pair" and pair[2] is None and pair[3] == {"device": "my mac"}    # no key is sent while pairing


def test_refused_and_ended_codes_save_nothing(ws):
    STATE["answers"] = [{"status": "denied"}]
    code, _, err = run("login", ws, "--name", "shop")
    assert code == 1 and "Refused" in err and not cli.key_get("shop")
    STATE["answers"] = [{"status": "expired"}]
    code, _, err = run("login", ws, "--name", "shop")
    assert code == 1 and "ended" in err and not cli.key_get("shop")


def test_paste_a_key_with_the_exact_panel_path(ws, monkeypatch):
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "bf_pasted")
    code, out, err = run("login", ws, "--name", "shop", "--key")
    assert code == 0, err
    assert f"{ws}/#/cli" in out and "Make a key to paste" in out and "«Use agents and tools»" in out
    assert cli.key_get("shop") == "bf_pasted" and not any(c[1].startswith("/v1/cli/") for c in STATE["calls"])


def test_old_workspace_without_pairing_falls_back_to_paste(ws, monkeypatch):
    STATE["pairing"] = False
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "bf_pasted")
    code, out, err = run("login", ws, "--name", "old")
    assert code == 0, err and "Make a key to paste" in out
    assert cli.key_get("old") == "bf_pasted"


def test_wrong_pasted_key_is_not_saved(ws, monkeypatch):
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "bf_wrong")
    code, _, err = run("login", ws, "--name", "shop", "--key")
    assert code == 1 and "didn't accept" in err and not cli.key_get("shop")


def test_address_must_be_a_url(ws, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt="": "acme.example")
    code, _, err = run("login")
    assert code == 1 and "https://" in err
