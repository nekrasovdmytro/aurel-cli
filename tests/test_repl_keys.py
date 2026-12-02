"""aurel 0.4 in the REPL: modes (Shift+Tab, /mode, plan mode, accept edits), !command, # memory, @file mentions, the permission
menu, the status line, the /model and /resume pickers, the new commands (/export /memory /keys /update /shortcuts), and one run
of the real line editor in a pseudo-terminal."""
from __future__ import annotations

import io
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

from aurel.harness import commands, lineedit, permissions as P, repl, update, ui
from aurel.harness import session as sessions
from aurel.harness.models import registry
from aurel.harness.tools.base import ToolContext
from aurel.harness.tools.registry import Registry
from test_repl import script

ROOT = Path(__file__).resolve().parent.parent


def app(*lines, cfg=None, pick=None, session=None):
    out = io.StringIO()
    a = repl.App(registry.provider("custom:fake", {}), cfg if cfg is not None else {"sandbox": "off"}, session=session,
                 read=script(*lines), out=out)
    if pick:
        a.pick = pick
    return a, out


def last_user(model) -> str:
    return [m for m in model.requests[-1]["body"]["messages"] if m["role"] == "user"][-1]["content"]


# ── modes ──
def test_shift_tab_cycles_the_mode_and_the_status_line_shows_it(model):
    a, _ = app()
    line = a.status_line()
    assert line.startswith("custom:fake · no workspace · ask before edits (shift+tab)") and "% context" in line and "$0.0000" in line
    a.cycle_mode()
    assert a.agent.permissions.mode == "accept-edits" and "accept edits" in a.status_line()
    a.cycle_mode()
    assert a.agent.permissions.mode == "plan" and "plan mode" in a.status_line()
    a.cycle_mode()
    assert a.agent.permissions.mode == "normal"
    e = lineedit.Editor(status=a.status_line)
    assert e.feed("shift-tab") == "mode"                       # the driver calls App.cycle_mode on this


def test_plan_mode_refuses_writes_and_asks_for_a_plan(model):
    model.add({"tool_calls": [{"name": "write_file", "arguments": {"path": "x.txt", "content": "hi"}}]}, {"text": "1. write x.txt"},
              {"tool_calls": [{"name": "write_file", "arguments": {"path": "x.txt", "content": "hi"}}]}, {"text": "done"})
    a, out = app("/plan", "add x.txt", "/mode normal", "go ahead", "y")
    a.loop()
    first = model.requests[0]["body"]["messages"]
    assert "Plan mode is ON" in first[0]["content"]
    tool_msg = [m for m in model.requests[1]["body"]["messages"] if m["role"] == "tool"][0]["content"]
    assert "plan mode is on" in tool_msg
    assert "Plan mode is ON" not in model.requests[2]["body"]["messages"][0]["content"]
    assert (Path.cwd() / "x.txt").read_text() == "hi"          # after leaving plan mode the write ran (asked, answered y)
    assert "* plan" in out.getvalue() and "* normal" in out.getvalue()


def test_plan_mode_still_reads(home):
    root = (home / "project").resolve()
    p = P.Permissions(root=root, mode=P.PLAN)
    reg, ctx = Registry(), ToolContext(root)
    assert p.check(reg.get("read_file"), {"path": "a.py"}, ctx)[0] == P.ALLOW
    assert p.check(reg.get("todo"), {"items": []}, ctx)[0] == P.ALLOW
    for name, args in (("write_file", {"path": "a.py", "content": ""}), ("shell", {"command": "ls"}), ("fetch_url", {"url": "https://x.io"})):
        assert p.check(reg.get(name), args, ctx)[0] == P.DENY
    assert p.check(reg.get("shell"), {"command": "ls"}, ctx, person=True)[0] != P.DENY      # !ls typed by the person


def test_accept_edits_allows_project_writes_but_shell_still_asks(home):
    root = (home / "project").resolve()
    p = P.Permissions(root=root, mode=P.ACCEPT_EDITS)
    reg, ctx = Registry(), ToolContext(root)
    assert p.check(reg.get("write_file"), {"path": "src/a.py", "content": ""}, ctx) == (P.ALLOW, "accept-edits mode: writes inside the project")
    assert p.check(reg.get("edit_file"), {"path": "a.py", "old_string": "a", "new_string": "b"}, ctx)[0] == P.ALLOW
    assert p.check(reg.get("write_file"), {"path": str(home / "elsewhere.txt"), "content": ""}, ctx)[0] == P.ASK
    assert p.check(reg.get("write_file"), {"path": ".env", "content": ""}, ctx)[0] == P.ASK
    assert p.check(reg.get("shell"), {"command": "ls"}, ctx)[0] == P.ASK
    (root / ".git").mkdir()
    assert p.check(reg.get("write_file"), {"path": ".git/config", "content": ""}, ctx)[0] == P.DENY


# ── ! and # ──
def test_bang_runs_the_command_and_sends_its_output_with_the_next_message(model, home):
    (home / "home").mkdir(exist_ok=True)
    (home / "home" / "permissions.json").write_text(json.dumps({"deny": ["shell(rm *)"]}))
    a, out = app("!echo hello-from-shell", "!rm -rf x", "!", "what did it print?")
    a.loop()
    text = out.getvalue()
    assert "$ echo hello-from-shell" in text and "  hello-from-shell" in text and "⎿ exit 0" in text
    assert "✗ not run: rule deny: shell(rm *)" in text and "Usage: !COMMAND" in text
    sent = last_user(model)
    assert "I ran this shell command myself: $ echo hello-from-shell" in sent and "<<<command output>>>\nhello-from-shell" in sent
    assert sent.endswith("what did it print?") and "rm -rf" not in sent and not a.pending


def test_bang_in_strict_sandbox_without_one_is_refused(model, monkeypatch):
    from aurel.harness import sandbox
    monkeypatch.setattr(sandbox, "detect", lambda: "")              # a computer without a working sandbox
    a, out = app("!echo hi", cfg={"sandbox": "strict"})
    a.loop()
    assert "✗ not run:" in out.getvalue() and not a.pending


def test_hash_saves_a_note_to_project_or_personal_memory(model, home):
    a, out = app("# run tests with pytest -q", "1", "#  prefer   tabs ", "2", "# nothing", "c", "#", "/memory")
    a.loop()
    project = Path.cwd() / "AUREL.md"
    mine = home / "home" / "AUREL.md"
    assert project.read_text() == "- run tests with pytest -q\n" and mine.read_text() == "- prefer tabs\n"
    text = out.getvalue()
    assert "1. Project memory" in text and "✓ saved to" in text and "Not saved." in text and "Usage: # NOTE" in text
    assert str(project) in text.split("/memory")[-1] if "/memory" in text else str(project) in text
    assert not model.requests                                     # nothing went to the model
    a, _ = app("# a third note", "p")
    a.loop()
    assert project.read_text().endswith("- run tests with pytest -q\n- a third note\n")


def test_question_mark_and_shortcuts(model):
    a, out = app("?", "/shortcuts")
    a.loop()
    text = out.getvalue()
    assert text.count("Keys and prefixes") == 2 and "Shift+Tab" in text and "Esc Esc" in text and not model.requests


# ── @ mentions ──
def test_mention_attaches_the_file_and_lets_the_agent_edit_it(model):
    src = Path.cwd() / "src"
    src.mkdir()
    (src / "a.py").write_text("print('hi')\n")
    (Path.cwd() / ".env").write_text("TOKEN=x\n")
    model.add({"tool_calls": [{"name": "edit_file", "arguments": {"path": "src/a.py", "old_string": "hi", "new_string": "bye"}}]},
              {"text": "changed"})
    a, out = app("rename it in @src/a.py. and look at @.env and @src and mail ann@example.com", "y")
    a.loop()
    first = [m for m in model.requests[0]["body"]["messages"] if m["role"] == "user"][0]["content"]
    assert "<<<file src/a.py>>>\nprint('hi')\n\n<<<end of file src/a.py>>>" in first
    assert "@.env was not attached" in first and "TOKEN=x" not in first
    assert "<<<file src>>>\na.py" in first and "example.com>>>" not in first
    assert (src / "a.py").read_text() == "print('bye')\n"          # no «read it first»: the mention counted as a read


def test_mention_respects_deny_rules_and_size(model, home, monkeypatch):
    from aurel.harness import mentions
    (home / "home").mkdir(exist_ok=True)
    (home / "home" / "permissions.json").write_text(json.dumps({"deny": ["read_file(secret.txt)"]}))
    (Path.cwd() / "secret.txt").write_text("s3cr3t")
    (Path.cwd() / "big.txt").write_text("x" * 50)
    monkeypatch.setattr(mentions, "MAX_FILE", 10)
    a, _ = app("see @secret.txt and @big.txt and @missing.txt")
    a.loop()
    sent = last_user(model)
    assert "s3cr3t" not in sent and "@secret.txt was not attached: rule deny" in sent
    assert "xxxxxxxxxx\n…(cut: 40 more characters" in sent and "missing.txt>>>" not in sent


# ── the permission question as a menu ──
def test_permission_menu_answers():
    tool = Registry().get("write_file")
    seen = []

    def pick_with(n):
        def pick(title, labels, keys):
            seen.append((title, labels, keys))
            return n
        return pick
    out = io.StringIO()
    ask = ui.ask_dialog(script("too risky"), out, pick=pick_with(1))
    assert ask(tool, {"path": "a"}, "--- a\n+++ b", always="write_file(a)") == ("always", "")
    title, labels, keys = seen[-1]
    assert labels == ["Yes", "Yes, always for «write_file(a)» in this project", "No", "No, and tell the AI why"]
    assert keys == {"y": 0, "a": 1, "n": 2, "e": 3}
    assert ui.ask_dialog(script(), out, pick=pick_with(0))(tool, {"path": "a"}, "x") == (True, "")
    assert ui.ask_dialog(script("too risky"), out, pick=pick_with(2))(tool, {"path": "a"}, "x") == (False, "too risky")
    assert seen[-1][1] == ["Yes", "No", "No, and tell the AI why"] and seen[-1][2] == {"y": 0, "n": 1, "e": 2}
    assert ui.ask_dialog(script(), out, pick=pick_with(None))(tool, {"path": "a"}, "x") == (False, "")      # Esc = no
    assert "› Yes, always" in out.getvalue() and "› No" in out.getvalue()


# ── pickers ──
def test_model_and_resume_pickers(model):
    model.models = ["fake", "other"]
    picked = []

    def pick(title, options, keys=None, filter=False, default=0):
        picked.append((title, options, filter, default))
        return 1 if title.startswith("Pick a model") else 0
    old = sessions.new(str(Path.cwd()), "custom:fake")
    old.add({"role": "user", "content": "the old talk"})
    a, out = app("/model", "/resume", pick=pick)
    a.loop()
    assert picked[0][1][0][0] == "custom:fake" and "← now" in picked[0][1][0][1] and picked[0][2] is True
    assert a.session.id == old.id and "Resumed" in out.getvalue()
    assert "the old talk" in picked[1][1][0][0] and "Model: custom:other" in out.getvalue()
    assert a.agent.provider.info.id == "custom:fake"                # a resumed talk goes on with its own model


def test_pickers_cancel(model):
    a, out = app("/model", pick=lambda *x, **k: None)
    a.loop()
    assert "Kept custom:fake." in out.getvalue()


# ── the new commands ──
def test_export_memory_keys_update_mode(model, monkeypatch, home):
    model.add({"text": "the answer is 42"})
    monkeypatch.setattr(update, "latest", lambda: {"latest": "9.9.9", "url": "https://example.com/r"})
    fake_key = "sk-" + "ant-api03-" + "abcdefghijklmnopqrstuvwxyz0123456789"     # built at run time: the secret scan stays quiet
    a, out = app("what is it? my key is " + fake_key, "/export", "/export talk.json",
                 "/memory", "/keys", "/keys set openai", "sk-test-1234567890", "/keys rm openai", "/keys set nope",
                 "/update", "/mode bad", "/status", "/save x.md")
    a.loop()
    text = out.getvalue()
    md = Path.cwd() / f"aurel-{a.session.id}.md"
    body = md.read_text()
    assert "## You" in body and "## aurel" in body and "the answer is 42" in body and "abcdefghijklmnop" not in body
    assert json.loads((Path.cwd() / "talk.json").read_text())[0]["role"] == "user" and (Path.cwd() / "x.md").is_file()
    assert "No memory yet" in text and "openai      not set" in text and "Saved the openai key" in text
    assert "sk-test-1234567890" not in text and "Forgot the saved openai key." in text and "Usage: /keys" in text
    assert "aurel 9.9.9 is out" in text and "aurel update --apply" in text
    assert "Usage: /mode [normal|accept-edits|plan]" in text and "mode      normal" in text


def test_every_command_is_listed_and_hinted():
    listed = set(commands.HARNESS + commands.WORKSPACE + commands.SIGNIN)
    assert listed == set(commands.COMMANDS)
    assert set(commands.HINTS) <= set(commands.COMMANDS)
    for name in ("cost", "export", "memory", "keys", "shortcuts", "mode", "update", "iam", "governance", "doctor", "init", "compact",
                 "context", "permissions", "sandbox", "resume", "model", "config", "tools", "approvals", "login", "logout", "workspace"):
        assert name in commands.COMMANDS, name
    for name, (_, desc) in commands.COMMANDS.items():
        assert desc and "\n" not in desc, name
    for alias, target in commands.ALIASES.items():
        assert target.split()[0] in commands.COMMANDS, alias


def test_plain_input_without_a_terminal_is_unchanged(model):
    a, _ = app("hi")
    assert a.editor is None and a.pick is None and not a.tty
    assert not lineedit.usable(io.StringIO(), io.StringIO())


# ── a real terminal ──
@pytest.mark.skipif(sys.platform == "win32" or lineedit.termios is None, reason="needs a POSIX pseudo-terminal")
def test_real_terminal_completes_help_and_restores_the_terminal(model, home):
    import fcntl
    import struct
    import termios
    master, slave = os.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
    before = termios.tcgetattr(slave)
    env = {**os.environ, "TERM": "xterm", "NO_COLOR": "1", "COLUMNS": "100", "LINES": "30", "PYTHONPATH": str(ROOT)}
    env.pop("AUREL_PLAIN", None)
    p = subprocess.Popen([sys.executable, "-m", "aurel", "--sandbox", "off"], stdin=slave, stdout=slave, stderr=slave,
                         cwd=str(Path.cwd()), env=env, start_new_session=True)
    seen = b""

    def until(want: bytes, timeout: float = 15, after: int = 0) -> int:
        """Read until `want` shows up after position `after`; the position after it."""
        nonlocal seen
        end = time.time() + timeout
        while want not in seen[after:] and time.time() < end:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    seen += os.read(master, 65536)
                except OSError:
                    break
        assert want in seen[after:], seen.decode(errors="replace")[-2000:]
        return seen.index(want, after) + len(want)

    try:
        until("no workspace ·".encode())                     # the status line under the input: the editor is drawing
        os.write(master, b"/he")
        until(b"/help")                                       # the menu below the input
        os.write(master, b"\t")
        until(b"\x1b[J\xe2\x80\xba /help")                    # Tab completed it in place: "› /help"
        os.write(master, b"\r")
        at = until(b"This session:")
        until("no workspace ·".encode(), after=at)           # the status line again: the prompt is back in raw mode
        os.write(master, b"\x04")                             # Ctrl+D on the empty line quits
        end = time.time() + 15
        while p.poll() is None and time.time() < end:          # keep reading: a full terminal buffer would block the child
            if select.select([master], [], [], 0.1)[0]:
                try:
                    seen += os.read(master, 65536)
                except OSError:
                    break
        assert p.wait(timeout=5) == 0
        until(b"\x1b[?2004l")                                 # bracketed paste switched off again
    finally:
        if p.poll() is None:
            p.kill()
    after = termios.tcgetattr(slave)
    pendin = getattr(termios, "PENDIN", 0)                    # macOS sets PENDIN itself after a mode switch
    assert after[:3] == before[:3] and after[3] & ~pendin == before[3] & ~pendin and after[6] == before[6]
    assert after[3] & termios.ICANON and after[3] & termios.ECHO
    os.close(master)
    os.close(slave)
    text = seen.decode(errors="replace")
    assert "Your workspace:" in text and "/shortcuts" in text
