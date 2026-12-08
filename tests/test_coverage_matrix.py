"""Full coverage matrix tests: every CLI command, slash command, flag, mode, permission path, tool edge case,
workspace command error path, and model provider (workspace, anthropic, openrouter, openai, ollama, lmstudio, custom)
using only local fakes — never real network.
"""
from __future__ import annotations

import io
import json
import threading
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from aurel import __main__ as entry
from aurel import cli
from aurel.harness import commands, config, events as ev, focus, loop, markdown as md, oneshot, permissions as P, repl, sandbox, session as sessions, start, theme, wscmds
from aurel.harness.models import catalog, prices, registry
from aurel.harness.models.base import ModelError
from aurel.harness.tools import files, shell, todo, web, workspace as ws_tools_mod, wsadmin
from aurel.harness.tools.base import ToolContext
from aurel.harness.tools.registry import Registry
from fakes.model_server import FakeModel
from fakes.workspace import KEY as WS_KEY, FakeWorkspace, view


class FakePipe(io.StringIO):
    def isatty(self):
        return False


class FakeTTY(io.StringIO):
    def isatty(self):
        return True


def run_entry(*argv, stdin: str = "") -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with redirect_stdout(out), redirect_stderr(err), pytest.MonkeyPatch.context() as mp:
        mp.setattr("sys.stdin", FakePipe(stdin))
        try:
            entry.main(list(argv))
        except SystemExit as e:
            code = int(e.code) if isinstance(e.code, int) else (0 if e.code is None else 1)
    return code, out.getvalue(), err.getvalue()


def run_cli(*argv) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with redirect_stdout(out), redirect_stderr(err):
        try:
            cli.main(list(argv))
        except SystemExit as e:
            code = int(e.code) if isinstance(e.code, int) else (0 if e.code is None else 1)
    return code, out.getvalue(), err.getvalue()


class FullFakeWorkspace:
    """Local HTTP fake covering all 0.1 + 0.2 workspace endpoints for CLI and harness tests."""

    def __init__(self, *, agents_404: bool = False):
        self.agents_404 = agents_404
        self.calls: list = []
        ws = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send_json(self, code: int, obj):
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                ws.calls.append(("GET", self.path, None))
                if self.headers.get("authorization") != f"Bearer {WS_KEY}":
                    return self.send_json(401, {"detail": "unauthorized"})
                if self.path == "/v1":
                    return self.send_json(200, {"farm": "TestFarm", "key": {"name": "k", "scope": "manage", "caps": ["tools", "llm"]},
                                                "agents": ["boss", "ops"]})
                if self.path == "/v1/setup":
                    return self.send_json(200, {
                        "version": 1, "business": {"name": "Shop"}, "models": {"agents_default": "openrouter:qwen/qwen3"},
                        "agents": [{"name": "boss", "kind": "boss", "on": True, "model": "", "title": "Boss"},
                                   {"name": "ops", "kind": "worker", "on": False, "model": "gpt-4.1", "title": "Ops"}],
                        "options": {"models": [{"id": "openrouter:qwen/qwen3", "group": "OpenRouter", "label": "Qwen 3"}],
                                    "connections": [{"name": "gmail", "connected": True, "builtin": False}]},
                    })
                if self.path == "/v1/setup/backups":
                    return self.send_json(200, {"backups": [{"id": "b1", "at": "2026-12-01"}]})
                if self.path == "/v1/agents":
                    if ws.agents_404:
                        return self.send_json(404, {"detail": "old workspace"})
                    return self.send_json(200, {"agents": [{"name": "boss", "default": True, "busy": False, "runs_today": 3, "title": "Boss"}]})
                if self.path.startswith("/v1/workflows"):
                    return self.send_json(200, {"workflows": [{"id": 12, "title": "Sync", "status": "on", "on": True, "approved": True}]})
                if self.path.startswith("/v1/db/orders"):
                    return self.send_json(200, {"rows": [{"id": 1, "item": "coffee"}], "total": 1})
                if self.path.startswith("/v1/problems"):
                    return self.send_json(200, {"problems": [
                        {"last": "2026-12-03T10:00", "kind": "conn", "title": "gmail", "count": 2, "resolved": False,
                         "error": "token expired", "fix": "reconnect gmail"},
                        {"last": "2026-12-02T09:00", "kind": "wf", "title": "sync", "count": 1, "resolved": True, "error": "timeout"},
                    ]})
                if self.path.startswith("/v1/tasks"):
                    return self.send_json(200, {"tasks": [{"id": 9, "agent": "boss", "status": "done", "task": "check mail"}]})
                if self.path == "/v1/llm/models":
                    return self.send_json(200, {
                        "data": [{"id": "auto", "is": "openrouter:qwen/qwen3"}, {"id": "openrouter:qwen/qwen3", "label": "Qwen 3", "price": {"in": 0.2, "out": 0.6}}],
                        "default": "openrouter:qwen/qwen3", "budget": {"day": 5.0, "used": 0.25, "left": 4.75},
                    })
                self.send_json(404, {"detail": "not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                ws.calls.append(("POST", self.path, body))
                if self.headers.get("authorization") != f"Bearer {WS_KEY}":
                    return self.send_json(401, {"detail": "unauthorized"})
                if self.path == "/v1/tasks":
                    return self.send_json(200, {"id": 5, "result": f"handled: {body.get('text')} by {body.get('agent')}"})
                if self.path == "/v1/chat":
                    if body.get("text") == "slow":
                        return self.send_json(200, {"status": "running", "session": "s1"})
                    return self.send_json(200, {"agent": body.get("agent") or "boss", "session": "chat-1",
                                                "reply": f"echo:{body.get('text')}:{body.get('session')}"})
                if self.path == "/v1/workflows/12/run":
                    return self.send_json(200, {"run": 77, "workflow": 12, "status": "done", "test": body.get("test", False),
                                                "result": {"ok": True, "got": body}})
                if self.path == "/v1/setup/undo":
                    return self.send_json(200, {"restored": body.get("backup")})
                if self.path == "/v1/tools/knowledge_search":
                    return self.send_json(200, {"status": "error", "error": "index rebuilding"})
                if self.path == "/v1/tools/knowledge_status":
                    return self.send_json(200, {"status": "refused", "reason": "scope too low"})
                if self.path == "/v1/forbidden":
                    return self.send_json(403, {"detail": "manage key required"})
                self.send_json(404, {"detail": "not found"})

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


# ── 1. Single-file CLI commands & error paths ──

def test_cli_status_mcp_key_workspaces_use_logout(home, monkeypatch):
    ws = FullFakeWorkspace()
    try:
        cli.save_cfg({"current": "prod", "workspaces": {
            "prod": {"url": ws.url, "key": WS_KEY},
            "stage": {"url": ws.url, "key": WS_KEY},
        }})

        code, out, _ = run_cli("status")
        assert code == 0 and "Workspace «prod»" in out and "boss" in out and "ops (off)" in out and "gmail" in out

        code, out, _ = run_cli("mcp")
        assert code == 0 and f"{ws.url}/v1/mcp" in out and "aurel-prod" in out

        code, out, _ = run_cli("key")
        assert code == 0 and out.strip() == WS_KEY

        code, out, _ = run_cli("workspaces")
        assert code == 0 and "* prod" in out and "  stage" in out

        code, out, _ = run_cli("use", "stage")
        assert code == 0 and "Using «stage»" in out and cli.cfg()["current"] == "stage"

        code, _, err = run_cli("use", "missing")
        assert code == 1 and "Known:" in err

        code, out, _ = run_cli("logout", "stage")
        assert code == 0 and "Logged out of «stage»" in out and "now using «prod»" in out

        code, _, err = run_cli("logout", "nope")
        assert code == 1 and "Nothing to log out of" in err
    finally:
        ws.close()


def test_cli_task_chat_api_run_setup_backups_undo_and_errors(home, monkeypatch):
    ws = FullFakeWorkspace()
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", WS_KEY)
    try:
        # task: preserves words even when same word appears as --agent value
        code, out, _ = run_cli("task", "tell", "boss", "now", "--agent", "boss", "--wait", "15")
        assert code == 0 and "handled: tell boss now by boss" in out
        assert run_cli("task")[0] == 1
        assert run_cli("task", "hi", "--wait", "abc")[0] == 1

        # chat: multi-turn keeps session, empty line exits
        turns = iter(["hello", "again", ""])
        monkeypatch.setattr("builtins.input", lambda _="": next(turns))
        code, out, _ = run_cli("chat", "boss")
        assert code == 0 and "echo:hello:None" in out and "echo:again:chat-1" in out

        # api GET / POST + error paths
        code, out, _ = run_cli("api", "GET", "/v1/agents")
        assert code == 0 and "boss" in out
        code, out, _ = run_cli("api", "POST", "/v1/tasks", '{"text": "ping"}')
        assert code == 0 and "handled: ping" in out
        assert run_cli("api", "GET")[0] == 1
        code, _, err = run_cli("api", "POST", "/v1/tasks", "{bad json")
        assert code == 1 and "invalid JSON" in err

        # run workflow + error paths
        code, out, _ = run_cli("run", "12", '{"x": 1}', "--test")
        assert code == 0 and '"run": 77' in out and '"test": true' in out
        code, _, err = run_cli("run")
        assert code == 1 and "aurel run ID" in err
        code, _, err = run_cli("run", "12", "{bad")
        assert code == 1 and "invalid JSON" in err

        # setup export (stdout), backups, undo, error paths
        code, out, _ = run_cli("setup", "export")
        assert code == 0 and '"Shop"' in out
        code, out, _ = run_cli("setup", "backups")
        assert code == 0 and '"b1"' in out
        code, out, _ = run_cli("setup", "undo", "b1")
        assert code == 0 and '"b1"' in out
        assert run_cli("setup", "bogus")[0] == 1
        code, _, err = run_cli("setup", "plan", "does-not-exist.json")
        assert code == 1 and "can't read" in err
        bad_file = Path.cwd() / "broken.json"
        bad_file.write_text("{not json")
        code, _, err = run_cli("setup", "plan", str(bad_file))
        assert code == 1 and "can't read" in err

        # agents 404 fallback to /v1/setup
        ws.agents_404 = True
        code, out, _ = run_cli("agents")
        assert code == 0 and "boss" in out and "worker" in out
    finally:
        ws.close()


def test_cli_single_file_do_tool_gating_and_inside_cwd(home, model, monkeypatch):
    ws = FullFakeWorkspace()
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", WS_KEY)
    try:
        # _inside_cwd checks
        assert cli._inside_cwd("a.txt") is True
        assert cli._inside_cwd("sub/b.txt") is True
        assert cli._inside_cwd("../outside.txt") is False
        assert cli._inside_cwd(".git/hooks/pre-commit") is False

        # _tool gating with non-TTY (input raises EOFError -> False)
        monkeypatch.setattr("builtins.input", lambda _="": (_ for _ in ()).throw(EOFError()))
        assert "boss" in cli._tool("workspace_api", {"method": "GET", "path": "/v1/agents"}, yes=False)
        assert cli._tool("workspace_api", {"method": "POST", "path": "/v1/tasks", "body": {"text": "x"}}, yes=True) == "the person said no"
        assert cli._tool("write_file", {"path": "ok.txt", "content": "hi"}, yes=True) == "written"
        assert Path("ok.txt").read_text() == "hi"
        assert cli._tool("write_file", {"path": "../nope.txt", "content": "x"}, yes=True) == "the person said no"
        assert cli._tool("write_file", {"path": ".git/hooks/x", "content": "x"}, yes=True) == "the person said no"
        assert cli._tool("shell", {"command": "echo hi"}, yes=True) == "the person said no"
        assert cli._tool("read_file", {"path": "ok.txt"}, yes=False) == "hi"
        assert "ok.txt" in cli._tool("list_dir", {"path": "."}, yes=False)
        assert cli._tool("unknown_tool", {}, yes=False) == "unknown tool"

        # Single-file c_do empty goal -> exit 1
        assert run_cli("do")[0] == 1
    finally:
        ws.close()


def test_entry_do_empty_harness_missing_farm_dir_and_no_color_ws(home, monkeypatch):
    assert run_entry("do")[0] == 1

    monkeypatch.delenv("AUREL_FARM_DIR", raising=False)
    code, _, err = run_entry("harness")
    assert code == 1 and "AUREL_FARM_DIR" in err

    ws = FullFakeWorkspace()
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", WS_KEY)
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.delenv("NO_COLOR", raising=False)
    try:
        code, out, _ = run_entry("--no-color", "ws")
        assert code == 0 and "TestFarm" in out and theme.get_override() is False
    finally:
        ws.close()


# ── 2. Start flags & oneshot TTY / --yes / --workspace / --general ──

def test_start_flags_yes_workspace_general_sandbox_and_errors(model, monkeypatch):
    # Flag validation errors
    with pytest.raises(ValueError, match="sandbox"):
        start.parse(["--sandbox", "invalid"])
    with pytest.raises(ValueError, match="--model"):
        start.parse(["--model"])
    assert run_entry(stdin="   \n")[0] == 2

    # --yes allows write_file inside project without asking
    model.add(
        {"tool_calls": [{"name": "write_file", "arguments": {"path": "created.txt", "content": "hello\n"}}]},
        {"text": "wrote it"},
    )
    code, out, _ = run_entry("-p", "create file", "--yes")
    assert code == 0 and out.strip() == "wrote it" and Path("created.txt").read_text() == "hello\n"

    # --workspace attaches wsadmin tools; --general does not
    model.add({"text": "ws ok"})
    assert run_entry("--workspace", "-p", "check")[0] == 0
    ws_tools = {t["function"]["name"] for t in model.requests[-1]["body"]["tools"]}
    assert "workspace_overview" in ws_tools and "workspace_change" in ws_tools

    model.add({"text": "gen ok"})
    assert run_entry("--general", "-p", "check")[0] == 0
    gen_tools = {t["function"]["name"] for t in model.requests[-1]["body"]["tools"]}
    assert "workspace_overview" not in gen_tools

    # oneshot on TTY formats Markdown unless AUREL_MARKDOWN=0
    out_tty, err_tty = FakeTTY(), FakeTTY()
    model.add({"text": "# Heading\n**bold**"})
    oneshot.run(registry.provider("custom:fake", {}), {}, "hi", out=out_tty, err=err_tty)
    assert "Heading" in out_tty.getvalue() and "**" not in out_tty.getvalue()

    monkeypatch.setenv("AUREL_MARKDOWN", "0")
    out_raw = FakeTTY()
    model.add({"text": "**kept raw**"})
    oneshot.run(registry.provider("custom:fake", {}), {}, "hi", out=out_raw, err=FakePipe())
    assert "**kept raw**" in out_raw.getvalue()


# ── 3. Slash commands, aliases, validation & completion ──

def test_slash_commands_validation_aliases_and_completer(model, tmp_path):
    buf = io.StringIO()
    answers = iter(["1"])
    app = repl.App(registry.provider("custom:fake", {}), {"sandbox": "off"}, read=lambda _="": next(answers, ""), out=buf, tty=False)

    # /config validation (including regression test for negative/zero max_steps & negative context)
    commands.run(app, "/config set max_steps 0")
    commands.run(app, "/config set max_steps -3")
    commands.run(app, "/config set max_steps abc")
    commands.run(app, "/config set context -1")
    commands.run(app, "/config set focus invalid")
    commands.run(app, "/config bogus")
    assert app.agent.max_steps == 40

    # /permissions edge paths
    commands.run(app, "/permissions bogus")
    commands.run(app, "/permissions trust")
    commands.run(app, "/permissions untrust")

    # /memory add & bogus
    commands.run(app, "/memory add keep tests green")
    commands.run(app, "/memory bogus")
    assert (app.root / "AUREL.md").is_file() and "keep tests green" in (app.root / "AUREL.md").read_text()

    # /init when AUREL.md already exists -> Improving ...
    model.add({"text": "improved"})
    commands.run(app, "/init")

    # /export to unwritable path (directory as file target)
    d = tmp_path / "adir"
    d.mkdir()
    commands.run(app, f"/export {d}")

    # /login without URL, /tools refresh without workspace, /focus workspace without workspace
    commands.run(app, "/login")
    commands.run(app, "/tools refresh")
    commands.run(app, "/focus workspace")

    # Aliases
    commands.run(app, "/general")
    assert app.focus == focus.GENERAL
    commands.run(app, "/manage")
    assert app.focus == focus.WORKSPACE
    commands.run(app, "/settings")
    commands.run(app, "/usage")
    commands.run(app, "/h")
    commands.run(app, "/keys-help")
    commands.run(app, "/new")
    assert commands.run(app, "/q") is False

    text = buf.getvalue()
    assert "max_steps must be at least 1" in text
    assert "max_steps is a number" in text
    assert "context must be 0" in text
    assert "Usage: /config" in text
    assert "Usage: /permissions" in text
    assert "nothing to trust" in text
    assert "Usage: /memory" in text
    assert "Improving" in text
    assert "can't write" in text
    assert "Usage: /login" in text
    assert "No workspace connected" in text
    assert "no workspace connected yet" in text

    # Completer for /focus, /color, /rag
    comp = app.completer
    assert [it.value for it in comp("/focus ", 7)[1]] == ["general", "workspace"]
    assert [it.value for it in comp("/color ", 7)[1]] == ["on", "off"]
    assert [it.value.strip() for it in comp("/rag ", 5)[1]] == [
        "bases", "status", "search", "ask", "add", "doc", "use", "off", "guide", "mcp"
    ]


def test_repl_approvals_approve_refused(model, monkeypatch):
    ws = FakeWorkspace([view("gmail", "gmail_send", draft=True, to="string")])
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", WS_KEY)
    try:
        buf = io.StringIO()
        app = repl.App(registry.provider("custom:fake", {}), {"sandbox": "off"}, read=lambda _="": "", out=buf, tty=False)
        commands.run(app, "/approvals approve 41")
        assert "can't approve" in buf.getvalue()
    finally:
        ws.close()


# ── 4. Workspace mode (wsadmin) preview fix & error paths ──

def test_wsadmin_preview_and_error_paths(model, monkeypatch, tmp_path):
    ws = FullFakeWorkspace()
    try:
        reg = Registry()
        focus.apply(reg, focus.WORKSPACE)
        ctx = ToolContext(tmp_path)

        # Without a workspace connected
        assert not reg.get("workspace_overview").run({}, ctx).ok
        assert "No workspace saved" in reg.get("workspaces").run({}, ctx).text

        # With workspace connected
        monkeypatch.setenv("AUREL_URL", ws.url)
        monkeypatch.setenv("AUREL_KEY", WS_KEY)

        # Regression test: workspace_change.preview(args, ctx) takes 2 args and is shown by Agent loop
        seen_previews = []

        def fake_ask(tool, args, preview, always=""):
            seen_previews.append((tool.name, preview))
            return True, ""

        model.add(
            {"tool_calls": [{"name": "workspace_change", "arguments": {"method": "POST", "path": "/v1/tasks", "body": {"text": "go"}}}]},
            {"text": "done"},
        )
        sess = sessions.new(str(tmp_path), "custom:fake")
        agent = loop.Agent(registry.provider("custom:fake", {}), reg, P.Permissions(False, tmp_path), sess, ask=fake_ask, root=tmp_path)
        list(agent.run("run a task"))
        assert seen_previews and seen_previews[0][0] == "workspace_change"
        assert "POST /v1/tasks" in seen_previews[0][1] and '"text": "go"' in seen_previews[0][1]

        # Validation & error paths in workspace_change
        ch = reg.get("workspace_change")
        assert ch.run({"method": "POST", "path": "/v1/tasks", "body": '{"text": "from-str"}'}, ctx).ok
        assert not ch.run({"method": "POST", "path": "/v1/tasks", "body": "{bad"}, ctx).ok
        assert not ch.run({"method": "GET", "path": "/v1/tasks"}, ctx).ok
        r403 = ch.run({"method": "POST", "path": "/v1/forbidden", "body": {}}, ctx)
        assert not r403.ok and "403" in r403.text and "Also change setup" in r403.text

        # workspace_overview tolerates sub-endpoint 404 gracefully
        ws.agents_404 = True
        ov = reg.get("workspace_overview").run({}, ctx)
        assert ov.ok and "TestFarm" in ov.text and "not available" in ov.text
    finally:
        ws.close()


# ── 5. Permission edge cases ──

def test_permissions_env_shell_risky_ws_rules_fetch_domain_and_person_plan(home, tmp_path):
    root = (home / "project").resolve()
    (root / ".env").write_text("SECRET=1\n")
    (root / ".env.example").write_text("SECRET=\n")
    outside_env = tmp_path / ".env"
    outside_env.write_text("SECRET=2\n")

    read_t = files.read_file_tool()
    shell_t = shell.shell_tool()
    fetch_t = web.fetch_url_tool()
    ctx = ToolContext(root, sandbox=sandbox.Sandbox("off", root, kind=""))

    P.write_json(P.person_file(), {
        "allow": ["shell(echo *)", "fetch_url(domain:*.python.org)"],
        "deny": ["ws.gmail.*"],
    })
    perms = P.Permissions(False, root)

    # .env rules
    assert perms.check(read_t, {"path": ".env"}, ctx)[0] == P.ASK
    assert perms.check(read_t, {"path": ".env.example"}, ctx)[0] == P.ALLOW
    assert perms.check(read_t, {"path": str(outside_env)}, ctx)[0] == P.DENY

    # shell_risky: subshells, process substitution, redirects outside project force ASK
    assert perms.check(shell_t, {"command": "echo $(whoami)"}, ctx)[0] == P.ASK
    assert perms.check(shell_t, {"command": "echo `id`"}, ctx)[0] == P.ASK
    assert perms.check(shell_t, {"command": "echo <(ls)"}, ctx)[0] == P.ASK
    assert perms.check(shell_t, {"command": "echo hi > /tmp/leak.txt"}, ctx)[0] == P.ASK
    assert perms.check(shell_t, {"command": "echo hi > /dev/null"}, ctx)[0] == P.ALLOW
    assert perms.check(shell_t, {"command": "echo hi >&2"}, ctx)[0] == P.ALLOW

    # fetch_url domain rule
    assert perms.check(fetch_t, {"url": "https://docs.python.org/3/"}, ctx)[0] == P.ALLOW
    assert perms.check(fetch_t, {"url": "https://other.example/"}, ctx)[0] == P.ASK

    # ws.<connector>.* deny rule
    ws_dummy = type("T", (), {"name": "ws.gmail.gmail_send", "kind": "workspace", "target": None})()
    assert perms.check(ws_dummy, {}, ctx)[0] == P.DENY

    # person=True (!cmd) in PLAN mode is NOT blocked by plan mode
    perms.mode = P.PLAN
    assert perms.check(shell_t, {"command": "echo ok"}, ctx, person=False)[0] == P.DENY
    assert perms.check(shell_t, {"command": "echo ok"}, ctx, person=True)[0] == P.ALLOW


# ── 6. Tool error & edge paths ──

def test_tools_files_shell_web_todo_workspace_edge_cases(home, monkeypatch):
    root = Path.cwd().resolve()
    ctx = ToolContext(root)

    # read_file: missing, dir, binary, empty
    assert not files.read_file({"path": "nope.txt"}, ctx).ok
    (root / "sub").mkdir()
    assert "folder" in files.read_file({"path": "sub"}, ctx).text
    (root / "bin.dat").write_bytes(b"\x00\x01\x02")
    assert not files.read_file({"path": "bin.dat"}, ctx).ok
    (root / "empty.txt").write_text("")
    assert files.read_file({"path": "empty.txt"}, ctx).text == "(empty file)"

    # write_file to directory
    assert not files.write_file({"path": "sub", "content": "x"}, ctx).ok

    # edit_file edge cases: empty old_string, same string, multiple matches, replace_all, missing file
    (root / "dup.txt").write_text("foo bar foo\n")
    files.read_file({"path": "dup.txt"}, ctx)
    assert not files.edit_file({"path": "missing.txt", "old_string": "a", "new_string": "b"}, ctx).ok
    assert not files.edit_file({"path": "dup.txt", "old_string": "", "new_string": "x"}, ctx).ok
    assert not files.edit_file({"path": "dup.txt", "old_string": "foo", "new_string": "foo"}, ctx).ok
    assert not files.edit_file({"path": "dup.txt", "old_string": "foo", "new_string": "baz"}, ctx).ok
    r_all = files.edit_file({"path": "dup.txt", "old_string": "foo", "new_string": "baz", "replace_all": True}, ctx)
    assert r_all.ok and (root / "dup.txt").read_text() == "baz bar baz\n"

    # list_dir missing & empty
    assert not files.list_dir({"path": "nope"}, ctx).ok
    assert files.list_dir({"path": "sub"}, ctx).text == "(empty folder)"

    # grep invalid regex & no matches
    assert not files.grep({"pattern": "[unclosed"}, ctx).ok
    assert files.grep({"pattern": "definitely_not_here_xyz"}, ctx).text == "no matches"

    # todo validation & empty list
    assert not todo.run({"items": [{"text": "", "status": "pending"}]}, ctx).ok
    assert not todo.run({"items": [{"text": "x", "status": "bogus"}]}, ctx).ok
    assert todo.run({"items": []}, ctx).text == "(empty list)"

    # fetch_url non-text content-type & redirect loop
    class WebH(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/img":
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.end_headers()
                self.wfile.write(b"\x89PNG")
            else:
                self.send_response(302)
                self.send_header("Location", "/loop")
                self.end_headers()

    srv = HTTPServer(("127.0.0.1", 0), WebH)
    port = srv.server_port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(web, "CHECK", lambda u: ("http", "127.0.0.1", port, "127.0.0.1"))
    try:
        r_img = web.fetch({"url": f"http://127.0.0.1:{port}/img"}, ctx)
        assert not r_img.ok and "not a text page" in r_img.text
        r_loop = web.fetch({"url": f"http://127.0.0.1:{port}/loop"}, ctx)
        assert not r_loop.ok and "redirects" in r_loop.text
    finally:
        srv.shutdown()
        srv.server_close()

    # ws_tools unknown connection & ignored_args
    fws = FakeWorkspace([view("gmail", "gmail_list", q="string")])
    try:
        w = ws_tools_mod.Workspace(fws.url, WS_KEY)
        assert w.load()
        reg = Registry()
        ws_tools_mod.attach(reg, w)
        t_load = ws_tools_mod.ws_tools_tool(w, reg)
        assert not t_load.run({"connection": "missing"}, ctx).ok
        r_ign = w.call(w.catalog["ws.gmail.gmail_list"], {"q": "a", "_x": 1}, ctx)
        assert r_ign.ok and "ignored arguments: _x" in r_ign.text
    finally:
        fws.close()


# ── 7. All model providers & prices ──

def test_all_model_providers_and_prices(home, monkeypatch):
    srv = FakeModel()
    srv.models = ["gpt-4.1-mini", "text-embedding-3-small", "anthropic/claude-sonnet-4.5", "local-qwen"]
    monkeypatch.setattr(registry, "workspace", lambda: ("", ""))
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:9")
    monkeypatch.setenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:9/v1")
    try:
        # 1. OpenAI provider + catalog filters out non-chat models (text-embedding-3-small)
        monkeypatch.setenv("OPENAI_BASE_URL", srv.url)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-test")
        srv.add({"text": "from openai", "usage": {"prompt_tokens": 100, "completion_tokens": 50}})
        evs = list(registry.provider("openai:gpt-4.1-mini", {}).stream([{"role": "user", "content": "hi"}], []))
        assert any(isinstance(e, ev.Done) and e.text == "from openai" for e in evs)
        oa_entry = catalog.cloud("openai")
        assert oa_entry.ok and any("gpt-4.1-mini" in m[0] for m in oa_entry.models)
        assert all("embedding" not in m[0] for m in oa_entry.models)

        # 2. OpenRouter provider
        monkeypatch.setenv("OPENROUTER_BASE_URL", srv.url)
        monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
        srv.add({"text": "from openrouter", "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.002}})
        evs = list(registry.provider("openrouter:anthropic/claude-sonnet-4.5", {}).stream([{"role": "user", "content": "hi"}], []))
        assert any(isinstance(e, ev.Usage) and e.cost == 0.002 for e in evs)

        # 3. Ollama provider (OLLAMA_HOST without scheme & without /v1; no auth header)
        host_port = srv.url.rsplit("/v1", 1)[0].split("://", 1)[1]
        monkeypatch.setenv("OLLAMA_HOST", host_port)
        assert registry.base_url("ollama") == srv.url
        srv.add({"text": "from ollama"})
        evs = list(registry.provider("ollama:qwen3:8b", {}).stream([{"role": "user", "content": "hi"}], []))
        assert any(isinstance(e, ev.Done) and e.text == "from ollama" for e in evs)
        assert srv.requests[-1]["auth"] is None

        # 4. LM Studio provider + choose fallback when Ollama is down and no keys
        monkeypatch.delenv("OPENAI_API_KEY")
        monkeypatch.delenv("OPENROUTER_API_KEY")
        monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:9")
        monkeypatch.setenv("LMSTUDIO_BASE_URL", srv.url)
        assert registry.choose({}) == ("lmstudio:gpt-4.1-mini", "lmstudio runs on this computer")
        lm_entry = catalog.local("lmstudio")
        assert lm_entry.ok and any(m[0] == "lmstudio:local-qwen" for m in lm_entry.models)
        srv.add({"text": "from lmstudio"})
        evs = list(registry.provider("lmstudio:local-qwen", {}).stream([{"role": "user", "content": "hi"}], []))
        assert any(isinstance(e, ev.Done) and e.text == "from lmstudio" for e in evs)

        # 5. Workspace provider (base + /v1/llm) + catalog.workspace() + streaming via workspace:auto
        ws_llm = FullFakeWorkspace()
        try:
            monkeypatch.setattr(registry, "workspace", lambda: (ws_llm.url, WS_KEY))
            w_entry = catalog.workspace()
            assert w_entry.ok and any(m[0] == "workspace:auto" for m in w_entry.models) and "$4.75 left" in w_entry.note
        finally:
            ws_llm.close()

        # Stream end-to-end through workspace:auto (OpenAICompat pointed at FakeModel)
        ws_root = srv.url.rsplit("/v1", 1)[0]
        monkeypatch.setattr(registry, "workspace", lambda: (ws_root, WS_KEY))
        p_ws = registry.provider("workspace:auto", {})
        assert p_ws.base == ws_root + "/v1/llm"
        srv.add({"text": "from workspace credit", "usage": {"prompt_tokens": 20, "completion_tokens": 5, "cost": 0.001}})
        evs = list(p_ws.stream([{"role": "user", "content": "hi"}], []))
        assert any(isinstance(e, ev.Done) and e.text == "from workspace credit" for e in evs)
        assert srv.requests[-1]["path"] == "/v1/llm/chat/completions" and srv.requests[-1]["auth"] == "Bearer " + WS_KEY

        # 6. Custom missing AUREL_AI_URL and unknown provider errors
        with pytest.raises(ModelError, match="AUREL_AI_URL"):
            registry.provider("custom:fake", {})
        with pytest.raises(ModelError, match="unknown provider"):
            registry.provider("bogus:model", {})

        # 7. Prices lookup & cost calculation
        assert prices.lookup("openai:gpt-4.1-mini") == (1000000, 0.4, 1.6)
        assert prices.lookup("anthropic:claude-opus-5-5") == (1000000, 4.0, 20.0)
        assert prices.lookup("custom:unknown-xyz") == (0, None, None)
        assert prices.cost(4.0, 20.0, 1_000_000, 500_000) == pytest.approx(14.0)
        assert prices.cost(None, None, 100, 100) is None
    finally:
        srv.close()


# ── 8. Workspace commands error & edge paths ──

def test_wscmds_error_and_edge_paths(home, monkeypatch):
    ws = FullFakeWorkspace()
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", WS_KEY)
    try:
        ln = wscmds.Link(ws.url, WS_KEY)
        lines: list[str] = []

        # workflows bad ID, bad subcommand, bad JSON, bad name=value
        wscmds.c_workflows(ln, ["show", "notanumber"], lines.append)
        wscmds.c_workflows(ln, ["bogus", "12"], lines.append)
        wscmds.c_workflows(ln, ["run", "12", "{bad json"], lines.append)
        wscmds.c_workflows(ln, ["run", "12", "missingequals"], lines.append)

        # rag empty, invalid -k, non-done status (error & refused)
        wscmds.c_rag(ln, [], lines.append)
        wscmds.c_rag(ln, ["query", "-k", "nope"], lines.append)
        wscmds.c_rag(ln, ["status"], lines.append)
        wscmds.c_rag(ln, ["anything"], lines.append)

        # ask missing text & still-running status
        wscmds.c_ask(ln, ["boss"], lines.append)
        wscmds.c_ask(ln, ["boss", "slow"], lines.append)

        # db table with filter query
        wscmds.c_db(ln, ["orders", "coffee"], lines.append)

        # logs --all with open + resolved problems and fix hint
        wscmds.c_logs(ln, ["--all"], lines.append)

        # governance set validation errors
        for bad in (
            ["boss", "gmail", "level=bogus"],
            ["boss", "gmail", "max_day=abc"],
            ["boss", "gmail", "hours=99:99-00:00"],
            ["boss", "gmail", "nope=1"],
            ["boss", "gmail", "noequals"],
        ):
            wscmds.c_gov_set(ln, bad, lines.append)

        joined = "\n".join(lines)
        assert "Usage: workflows" in joined
        assert "not valid JSON" in joined
        assert "name=value" in joined
        assert "Usage: rag" in joined
        assert "invalid -k value" in joined
        assert "scope too low" in joined
        assert "index rebuilding" in joined
        assert "Usage: ask" in joined
        assert "still working" in joined
        assert "coffee" in joined and "1 row(s) of 1" in joined
        assert "reconnect gmail" in joined and "(solved)" in joined
        assert "level is one of" in joined
        assert "max_day is a whole number" in joined
        assert "hours look like" in joined
        assert "unknown setting" in joined
    finally:
        ws.close()
