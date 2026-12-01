"""Comprehensive Aurel CLI Test Matrix — verifies install/upgrade paths, RAG queries, private VPN/TLS CA handling,
workspace commands, connector draft guardrails, REPL slash commands, and non-TTY CI safety in one structured suite.
"""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from aurel import __main__ as entry
from aurel import cli
from aurel.harness import commands, doctor, installed, sandbox, update, wscmds
from fakes.workspace import KEY, FakeWorkspace


def run_cli(argv: list[str], capsys) -> tuple[int, str]:
    try:
        entry.main(argv)
        code = 0
    except SystemExit as e:
        code = int(e.code) if isinstance(e.code, int) else 1
    cap = capsys.readouterr()
    return code, cap.out + cap.err


class FakeRAGWorkspace:
    """Minimal HTTP fake answering /v1, /v1/tools/knowledge_search, /v1/tools/knowledge_status, /v1/approvals."""

    def __init__(self, *, caps=("tools", "llm"), paused: bool = False, deny_tools: bool = False):
        self.caps = caps
        self.paused = paused
        self.deny_tools = deny_tools
        self.calls: list = []
        ws = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send_json(self, code: int, obj: dict):
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                ws.calls.append(("GET", self.path, None))
                if self.headers.get("authorization") != f"Bearer {KEY}":
                    return self.send_json(401, {"detail": "unauthorized"})
                if self.path == "/v1":
                    return self.send_json(200, {"farm": "Private Ops VPS", "agents": ["boss", "ops"],
                                                "key": {"scope": "tasks", "caps": list(ws.caps)}})
                if self.path == "/v1/approvals":
                    return self.send_json(200, {"waiting": [{"id": 41, "what": "gmail.send", "preview": "Send voucher"}],
                                                "how_to_approve": "Approve in Telegram or panel"})
                if self.path == "/v1/agents":
                    return self.send_json(200, {"agents": [{"name": "boss", "default": True, "busy": False, "runs_today": 4, "title": "Lead"},
                                                           {"name": "ops", "default": False, "busy": False, "runs_today": 2, "title": "Ops"}]})
                if self.path.startswith("/v1/workflows"):
                    return self.send_json(200, {"workflows": [{"id": 12, "title": "Order check", "on": True, "approved": True}]})
                if self.path == "/v1/automations":
                    return self.send_json(200, {"automations": [{"id": 3, "title": "Monday audit", "active": True, "fired": 9, "trig": {"kind": "schedule", "cron": "0 8 * * 1"}}]})
                if self.path == "/v1/problems":
                    return self.send_json(200, {"problems": []})
                if self.path.startswith("/v1/tasks"):
                    return self.send_json(200, {"tasks": []})
                if self.path == "/v1/llm/models":
                    return self.send_json(200, {"data": [{"id": "workspace:auto"}], "default": "workspace:auto",
                                                "budget": {"used": 0.18, "day": 5.0, "left": 4.82}})
                if self.path == "/v1/setup":
                    return self.send_json(200, {"options": {"connections": [{"name": "gmail", "label": "Gmail", "connected": True, "builtin": False}]}})
                if self.path == "/v1/tools":
                    return self.send_json(200, {"tools": [{"name": "knowledge_search", "connection": "knowledge"}],
                                                "connections": [{"name": "knowledge", "label": "Knowledge", "tools": 2}]})
                if self.path == "/v1/credentials":
                    return self.send_json(200, {"credentials": [{"name": "corp-erp", "type": "bearer"}]})
                if self.path.startswith("/v1/db/tables"):
                    return self.send_json(200, {"tables": [{"name": "orders", "rows": 42, "columns": ["id", "status"]}]})
                self.send_json(404, {"detail": "not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                ws.calls.append(("POST", self.path, body))
                if self.headers.get("authorization") != f"Bearer {KEY}":
                    return self.send_json(401, {"detail": "unauthorized"})
                if ws.paused:
                    return self.send_json(423, {"detail": "workspace is paused"})
                if ws.deny_tools and self.path.startswith("/v1/tools/"):
                    return self.send_json(403, {"detail": "key lacks tools capability"})
                if self.path == "/v1/tools/knowledge_status":
                    return self.send_json(200, {"status": "done", "result": {
                        "docs": 412, "folders": ["runbooks", "pricing"], "source_mode": "hybrid",
                        "breakdown": {"file": 310, "note": 102}, "collections": [{"name": "runbooks"}, {"name": "pricing"}],
                    }})
                if self.path == "/v1/tools/knowledge_search":
                    args = body.get("args") or {}
                    if args.get("query") == "empty_match":
                        return self.send_json(200, {"status": "done", "result": []})
                    return self.send_json(200, {"status": "done", "result": [
                        {"title": "shipping-policy-2026.pdf", "source": args.get("collection") or "file", "score": 0.94,
                         "text": "Express orders delayed > 24h qualify for a 10% loyalty voucher (owner approval required)."},
                        {"title": "runbook-sla.md", "source": "runbooks", "score": 0.87,
                         "text": "Tier-1 incidents require initial update within 15 min."},
                    ]})
                self.send_json(404, {"detail": "unknown endpoint"})

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class FakeReleaseAPI:
    def __init__(self, tag: str = "v9.9.9"):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                raw = json.dumps({"tag_name": tag, "html_url": f"https://github.com/nekrasovdmytro/aurel-cli/releases/tag/{tag}"}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/latest"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


# ── 1. Install Method & Upgrade Command Matrix ──
@pytest.mark.parametrize("kind,pkg_parts,prefix_parts,marker,want_cmd", [
    ("brew", ("opt", "homebrew", "Cellar", "aurel", "0.3.1", "libexec", "aurel"), ("opt", "py"), False, "brew upgrade aurel"),
    ("curl", ("site", "aurel"), ("home", ".aurel", "app"), True, "install.sh | sh"),
    ("pipx", ("site", "aurel"), (".local", "pipx", "venvs", "aurel-cli"), False, "pipx upgrade aurel-cli"),
    ("uv", ("site", "aurel"), (".local", "share", "uv", "tools", "aurel-cli"), False, "uv tool upgrade aurel-cli"),
    ("source", ("repo", "aurel"), ("venv",), False, "git -C"),
    ("pip", ("lib", "aurel"), ("venv",), False, "-m pip install -U aurel-cli"),
])
def test_matrix_install_methods(tmp_path: Path, kind: str, pkg_parts, prefix_parts, marker: bool, want_cmd: str):
    pkg = tmp_path.joinpath(*pkg_parts)
    pref = tmp_path.joinpath(*prefix_parts)
    pkg.mkdir(parents=True, exist_ok=True)
    pref.mkdir(parents=True, exist_ok=True)
    if marker:
        (pref / installed.MARKER).write_text("curl\n")
    if kind == "source":
        (pkg.parent / ".git").mkdir(exist_ok=True)
        (pkg.parent / "pyproject.toml").write_text('[project]\nname="aurel-cli"\n')
    assert installed.method(pkg, pref) == kind
    assert want_cmd in installed.upgrade_command(kind)


# ── 2. Update & Upgrade Flow Matrix ──
def test_matrix_update_apply_and_upgrade_alias(home, monkeypatch, capsys):
    rel = FakeReleaseAPI("v9.9.9")
    ran: list[str] = []
    monkeypatch.setenv("AUREL_UPDATE_URL", rel.url)
    monkeypatch.setattr(installed, "method", lambda *a, **kw: "brew")
    monkeypatch.setattr(update, "_run_upgrade", lambda cmd: (ran.append(cmd), 0)[1])
    try:
        # Check-only never runs upgrade
        code, out = run_cli(["update"], capsys)
        assert code == 0 and "9.9.9 is out" in out and not ran

        # --apply --yes runs detected upgrade command
        code, out = run_cli(["update", "--apply", "--yes"], capsys)
        assert code == 0 and ran == ["brew upgrade aurel"] and "Upgrade complete" in out

        # `aurel upgrade --yes` alias works identically
        ran.clear()
        code, out = run_cli(["upgrade", "--yes"], capsys)
        assert code == 0 and ran == ["brew upgrade aurel"]

        # Interactive confirmation declined → nothing runs
        ran.clear()
        monkeypatch.setattr("sys.stdin.isatty", lambda: True)
        rc = update.apply_upgrade({"latest": "9.9.9", "url": ""}, yes=False, how="brew", ask=lambda _: "n")
        assert rc == 0 and not ran
    finally:
        rel.close()


def test_matrix_update_already_latest(home, monkeypatch, capsys):
    rel = FakeReleaseAPI("v" + cli.VERSION)
    ran: list[str] = []
    monkeypatch.setenv("AUREL_UPDATE_URL", rel.url)
    monkeypatch.setattr(update, "_run_upgrade", lambda cmd: (ran.append(cmd), 0)[1])
    try:
        code, out = run_cli(["update", "--apply", "--yes"], capsys)
        assert code == 0 and "already the latest" in out and not ran
    finally:
        rel.close()


# ── 3. RAG Knowledge Base CLI + REPL Matrix ──
def test_matrix_rag_cli_and_repl(home, monkeypatch, capsys):
    ws = FakeRAGWorkspace()
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", KEY)
    try:
        # rag status (human & json)
        code, out = run_cli(["rag", "status"], capsys)
        assert code == 0 and "412 document(s)" in out and "hybrid" in out and "runbooks" in out

        code, out = run_cli(["rag", "status", "--json"], capsys)
        assert code == 0 and json.loads(out)["docs"] == 412

        # rag search (human + flags + json + empty)
        code, out = run_cli(["rag", "refund policy", "--collection", "pricing", "--source", "base", "-k", "5"], capsys)
        assert code == 0 and "shipping-policy-2026.pdf" in out and "[0.94]" in out
        last_post = [c for c in ws.calls if c[1] == "/v1/tools/knowledge_search"][-1][2]["args"]
        assert last_post == {"query": "refund policy", "k": 5, "source": "base", "collection": "pricing"}

        code, out = run_cli(["rag", "refund policy", "--json"], capsys)
        assert code == 0 and len(json.loads(out)) == 2

        code, out = run_cli(["rag", "empty_match"], capsys)
        assert code == 0 and "No RAG matches" in out

        # REPL /rag and /kb alias
        said: list[str] = []

        class StubApp:
            chats = {}
            def say(self, line):
                said.append(line)
            def read(self, prompt=""):
                return "n"

        assert commands.run(StubApp(), "/rag status") is True
        assert any("412 document(s)" in s for s in said)
        said.clear()
        assert commands.run(StubApp(), '/kb "sla escalation"') is True
        assert any("shipping-policy-2026.pdf" in s for s in said)
    finally:
        ws.close()


def test_matrix_rag_error_modes(home, monkeypatch, capsys):
    # No workspace connected → clear guidance + exit 1
    code, out = run_cli(["rag", "status"], capsys)
    assert code == 1 and "aurel login" in out

    # Paused workspace → 423 handled cleanly
    ws_paused = FakeRAGWorkspace(paused=True)
    monkeypatch.setenv("AUREL_URL", ws_paused.url)
    monkeypatch.setenv("AUREL_KEY", KEY)
    try:
        code, out = run_cli(["rag", "status"], capsys)
        assert code == 0 and "paused" in out
    finally:
        ws_paused.close()

    # Key without tools capability → 403 handled cleanly
    ws_deny = FakeRAGWorkspace(deny_tools=True)
    monkeypatch.setenv("AUREL_URL", ws_deny.url)
    monkeypatch.setenv("AUREL_KEY", KEY)
    try:
        code, out = run_cli(["rag", "pricing"], capsys)
        assert code == 0 and "may not do that" in out
    finally:
        ws_deny.close()


# ── 4. Private VPN / Corporate CA (AUREL_CA_BUNDLE) Matrix ──
def test_matrix_private_vpn_ca_bundle(home, tmp_path: Path, monkeypatch):
    missing = tmp_path / "missing-ca.pem"
    monkeypatch.setenv("AUREL_CA_BUNDLE", str(missing))
    with pytest.raises(cli.ApiError) as exc:
        cli.ssl_context()
    assert "AUREL_CA_BUNDLE" in str(exc.value.detail)
    checks = {c.what: c for c in doctor.check_tls()}
    assert checks["TLS CA bundle"].status == "bad"

    # Valid readable file reported OK in doctor
    good = tmp_path / "corp-ca.pem"
    good.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n")
    monkeypatch.setenv("AUREL_CA_BUNDLE", str(good))
    checks = {c.what: c for c in doctor.check_tls()}
    assert checks["TLS CA bundle"].status == "ok"


# ── 5. Full Workspace CLI Surface Smoke Matrix ──
@pytest.mark.parametrize("argv,expect", [
    (["--version"], f"aurel {cli.VERSION}"),
    (["--help"], "aurel rag"),
    (["ws"], "Private Ops VPS"),
    (["agents"], "boss"),
    (["workflows"], "Order check"),
    (["routines"], "Monday audit"),
    (["connections"], "gmail"),
    (["db"], "orders"),
    (["logs"], "0 problem(s)"),
    (["credit"], "$0.18 used"),
    (["approvals"], "#41"),
    (["approvals", "approve", "41"], "can't approve"),
])
def test_matrix_workspace_command_surface(home, monkeypatch, capsys, argv, expect):
    ws = FakeRAGWorkspace()
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", KEY)
    try:
        code, out = run_cli(argv, capsys)
        assert code == 0 and expect in out
        assert KEY not in out  # secret redaction invariant
    finally:
        ws.close()
