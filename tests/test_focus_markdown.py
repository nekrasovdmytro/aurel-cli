"""aurel 0.5: Markdown answers drawn for people (tables, headings, lists, code) — streamed or whole, with or without colour — and
the two modes: general (code, files, shell) and workspace (see and set up the Aurel workspaces; files keep working)."""
from __future__ import annotations

import io
import random

import pytest

from aurel import cli
from aurel.harness import commands, focus, markdown as md, permissions as P, start, ui
from aurel.harness import events as ev
from aurel.harness.tools import wsadmin
from aurel.harness.tools.base import ToolContext
from aurel.harness.tools.registry import Registry
from test_repl_keys import app

ANSWER = """# Team report
Here is **the summary** with `code`, a [link](https://example.org) and *italic*.

## Agents
| Agent | Jobs | Note |
|---|---:|---|
| boss | 12 | leads the team, hands **all** work to specialists and checks the results every evening |
| support | 3 | ok |

- first
  - nested and long enough to wrap across the narrow terminal width we test with here
- [x] done
1. one
2. two
> quoted
---
```python
x = 1 | 2
```
a | b inside a sentence
"""


# ── Markdown ──
def test_markdown_plain_keeps_the_structure_and_drops_the_marks():
    out = md.render(ANSWER, color=False, cols=60)
    assert "**" not in out and "`code`" not in out and "](https" not in out and "|---" not in out
    assert "Team report" in out and "link (https://example.org)" in out
    assert "┌" in out and "│ Agent   │ Jobs │" in out and "└" in out                      # a real table with box lines
    assert all(md.width(line) <= 60 for line in out.splitlines())                         # wrapped to the width
    assert "• first" in out and "  • nested" in out and "☑ done" in out and "1. one" in out
    assert "│ quoted" in out and "  │ x = 1 | 2" in out                                      # code untouched, even its pipe
    assert "a | b inside a sentence" in out                                                # a pipe in a sentence is no table


def test_markdown_numbers_align_right_and_wide_characters_count_double():
    out = md.render("| n | name |\n|--:|---|\n| 5 | Київ |\n| 120 | 東京 |\n", color=False, cols=80)
    rows = [l for l in out.splitlines() if "Київ" in l or "東京" in l]
    assert rows[0].startswith("│   5 │") and rows[1].startswith("│ 120 │")
    assert md.width(rows[0]) == md.width(rows[1])                                          # 東京 is 4 columns wide


def test_markdown_colour_styles_and_streaming_in_any_chunks_equals_whole():
    from aurel.harness import theme
    coloured = md.render(ANSWER, color=True, cols=70)
    assert "\033[1m" in coloured and "\033[" in coloured and "**" not in coloured
    coloured_16 = md.render(ANSWER, color=theme.Theme("16"), cols=70)
    assert "\033[1m" in coloured_16 and "\033[36m" in coloured_16 and "**" not in coloured_16
    rnd = random.Random(7)
    for _ in range(20):
        out = []
        s = md.Stream(out.append, True, 70)
        i = 0
        while i < len(ANSWER):
            k = rnd.randint(1, 9)
            s.feed(ANSWER[i:i + k])
            i += k
        s.flush()
        assert "".join(out).rstrip("\n") == coloured


def test_renderer_draws_markdown_and_flushes_before_a_tool_line():
    out = io.StringIO()
    r = ui.Renderer(out, markdown=True)
    for chunk in ("Let me **check** the ", "table:\n| a | b |\n|---|---|\n| 1 | 2 |"):
        r.handle(ev.TextDelta(chunk))
    r.handle(ev.ToolStart("read_file", {"path": "x"}, ""))
    r.handle(ev.ToolEnd("read_file", True, "read 3 lines"))
    r.handle(ev.TextDelta("Done — *all* good."))
    r.handle(ev.Done())
    text = out.getvalue()
    assert "**" not in text and "| a |" not in text and "│ a │ b │" in text
    assert text.index("│ 1 │ 2 │") < text.index("read_file")                                  # the table came before the tool line
    assert "Done — all good." in text


def test_renderer_on_a_pipe_keeps_the_raw_markdown():
    out = io.StringIO()                                                                     # not a terminal → raw, for scripts
    r = ui.Renderer(out)
    r.handle(ev.TextDelta("**raw** | a |"))
    r.handle(ev.Done())
    assert "**raw** | a |" in out.getvalue()


# ── modes ──
def test_general_is_the_default_and_has_no_workspace_admin_tools(model):
    a, _ = app()
    assert a.focus == focus.GENERAL
    assert not set(wsadmin.NAMES) & set(a.agent.registry.tools)
    assert {"read_file", "write_file", "edit_file"} <= set(a.agent.registry.tools)
    assert "Mode: workspace" not in a.agent.system()["content"]
    assert "workspace mode" not in a.status_line()


def test_workspace_mode_adds_tools_and_guide_and_files_still_work(model):
    a, _ = app(cfg={"sandbox": "off", "focus": "workspace"})
    assert a.focus == focus.WORKSPACE
    reg = a.agent.registry
    assert set(wsadmin.NAMES) <= set(reg.tools) and {"read_file", "write_file", "edit_file", "shell"} <= set(reg.tools)
    assert "Mode: workspace" in a.agent.system()["content"] and "workspace mode" in a.status_line()
    commands.run(a, "/focus general")
    assert a.focus == focus.GENERAL and not set(wsadmin.NAMES) & set(reg.tools) and "write_file" in reg.tools
    commands.run(a, "/wsmode")                                                              # alias
    assert a.focus == focus.WORKSPACE


def test_focus_command_lists_and_rejects_unknown(model):
    a, out = app()
    commands.run(a, "/focus")
    commands.run(a, "/focus nonsense")
    text = out.getvalue()
    assert "* general" in text and "workspace" in text and "Usage: /focus" in text


def test_start_flags_pick_the_mode():
    assert start.parse(["--workspace"])["focus"] == "workspace"
    assert start.parse(["--general", "-p", "x"])["focus"] == "general"
    assert start.wants_harness(["--workspace"])
    assert focus.pick({"focus": "workspace"}) == "workspace" and focus.pick({}, "general") == "general" and focus.pick({"focus": "x"}) == "general"


def test_workspace_tools_read_freely_and_changes_ask(monkeypatch, tmp_path):
    calls = []

    def fake_call(method, path, body=None, timeout=120, url="", key=""):
        calls.append((method, path, body))
        if path == "/v1":
            return {"farm": "Acme", "key": {"scope": "manage"}, "agents": ["boss", "support"], "endpoints": ["GET /v1/agents"]}
        if path.startswith("/v1/agents"):
            return {"agents": [{"name": "boss"}, {"name": "support"}]}
        if method != "GET":
            return {"ok": True, "applied": body}
        return {"items": []}
    monkeypatch.setattr(cli, "call", fake_call)
    monkeypatch.setattr(cli, "current", lambda: ("https://acme.example", "k", "acme"))
    reg = Registry()
    focus.apply(reg, focus.WORKSPACE)
    ctx = ToolContext(tmp_path)
    ov = reg.get("workspace_overview").run({}, ctx)
    assert ov.ok and "Acme" in ov.text and "support" in ov.text and "endpoints" not in ov.text
    g = reg.get("workspace_get").run({"path": "/v1/agents"}, ctx)
    assert g.ok and "boss" in g.text
    assert not reg.get("workspace_get").run({"path": "https://evil.example/v1"}, ctx).ok    # only this workspace's /v1
    assert not reg.get("workspace_get").run({"path": "/v1/../admin"}, ctx).ok
    ch = reg.get("workspace_change").run({"method": "POST", "path": "/v1/setup/plan", "body": {"agents": {}}}, ctx)
    assert ch.ok and ("POST", "/v1/setup/plan", {"agents": {}}) in calls
    perms = P.Permissions(False, tmp_path)
    assert perms.check(reg.get("workspace_get"), {"path": "/v1/agents"}, ctx)[0] == P.ALLOW
    assert perms.check(reg.get("workspace_change"), {"method": "POST", "path": "/v1/setup/apply"}, ctx)[0] == P.ASK
    perms.mode = P.PLAN
    assert perms.check(reg.get("workspace_overview"), {}, ctx)[0] == P.ALLOW               # look-ups work in plan mode
    assert perms.check(reg.get("workspace_change"), {"method": "POST", "path": "/v1/tasks"}, ctx)[0] != P.ALLOW


def test_workspace_use_switches_and_reloads(monkeypatch, tmp_path):
    saved = {"current": "a", "workspaces": {"a": {"url": "https://a"}, "b": {"url": "https://b"}}}
    monkeypatch.setattr(cli, "cfg", lambda: saved)
    monkeypatch.setattr(cli, "save_cfg", lambda c: saved.update(c))
    reg = Registry()
    reg.rewire = lambda: "workspace: 3 tools in 1 connection(s)"
    focus.apply(reg, focus.WORKSPACE)
    r = reg.get("workspace_use").run({"name": "b"}, ToolContext(tmp_path))
    assert r.ok and saved["current"] == "b" and "3 tools" in r.text
    assert not reg.get("workspace_use").run({"name": "zzz"}, ToolContext(tmp_path)).ok
    lst = reg.get("workspaces").run({}, ToolContext(tmp_path))
    assert "* b — https://b" in lst.text


@pytest.mark.parametrize("text", ["", "plain", "| only | one |", "```\nunclosed", "# h\n\n\n"])
def test_markdown_never_breaks_on_odd_input(text):
    md.render(text, color=True, cols=40)
    md.render(text, color=False, cols=40)
