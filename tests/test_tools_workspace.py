"""Workspace connection tools against the fake workspace: catalog → ws.<connection>.<tool>, done / draft / refused / paused,
lazy loading for big catalogs, no `tools` capability, /tools, /approvals, and the whole loop (a send becomes a ✅ draft)."""
from __future__ import annotations

import io
from pathlib import Path

import pytest

from aurel.harness import events as ev
from aurel.harness import repl
from aurel.harness import session as sessions
from aurel.harness.loop import Agent
from aurel.harness.models import registry as models
from aurel.harness.permissions import Permissions
from aurel.harness.tools import workspace
from aurel.harness.tools.base import ToolContext
from fakes.workspace import KEY, FakeWorkspace, view

SMALL = [view("mail", "mail_search", query="string"), view("mail", "mail_send", draft=True, to="string", text="string"),
         view("crm", "crm_refuse"), view("crm", "crm_list")]


@pytest.fixture()
def fake(home, monkeypatch):
    made = []

    def start(tools=SMALL, **kw):
        ws = FakeWorkspace(tools, **kw)
        made.append(ws)
        monkeypatch.setenv("AUREL_URL", ws.url)
        monkeypatch.setenv("AUREL_KEY", KEY)
        return ws
    yield start
    for ws in made:
        ws.close()


def test_small_catalog_becomes_dotted_tools(fake):
    fake()
    reg, line = workspace.session_registry()
    assert line == "workspace: 4 tools in 2 connection(s)"
    names = reg.names()
    assert {"ws.mail.mail_search", "ws.mail.mail_send", "ws.crm.crm_list", "approvals", "read_file", "shell"} <= set(names)
    send = reg.get("ws__mail__mail_send")                       # the wire name finds it too
    assert send.kind == "workspace" and "creates a ✅ draft" in send.description
    assert send.params["required"] == ["to", "text"]
    assert "- mail — 🔌 Mail: 2 tools" in reg.extra and "ws.<connection>.<tool>" in reg.extra


def test_done_draft_refused_paused(fake):
    ws = fake()
    reg, _ = workspace.session_registry()
    ctx = ToolContext(Path("."))
    r = reg.get("ws.mail.mail_search").run({"query": "invoices", "_x": 1}, ctx)
    assert r.ok and '"query": "invoices"' in r.text and "ignored arguments: _x" in r.text
    assert ws.calls[-1] == ("POST", "/v1/tools/mail_search", {"args": {"query": "invoices", "_x": 1}})
    r = reg.get("ws.mail.mail_send").run({"to": "a@b.c", "text": "hi"}, ctx)
    assert r.ok and r.summary == "✅ draft #41 waits in the workspace" and "NOTHING has been sent" in r.text
    assert ctx.state["drafts"] == [{"id": 41, "tool": "ws.mail.mail_send", "preview": "mail_send {'to': 'a@b.c', 'text': 'hi'}"}]
    r = reg.get("ws.crm.crm_refuse").run({}, ctx)
    assert not r.ok and "refused by the workspace: 🛡 AI rules" in r.text and "Don't try to get around" in r.text
    ws.paused = True
    r = reg.get("ws.crm.crm_list").run({}, ctx)
    assert not r.ok and "paused" in r.text
    r = reg.get("approvals").run({}, ctx)
    assert "#41 send (made in this conversation)" in r.text and "cannot approve" in r.text


def test_big_catalog_loads_lazily(fake, monkeypatch):
    monkeypatch.setattr(workspace, "LAZY_AT", 3)
    fake(SMALL + [view("big", f"big_{i}") for i in range(5)])
    reg, line = workspace.session_registry()
    assert "loaded per connection on demand" in line
    assert not [n for n in reg.names() if n.startswith("ws.")] and "ws_tools" in reg.names()
    assert "Call ws_tools(connection)" in reg.extra and "- big — 🔌 Big: 5 tools" in reg.extra
    ctx = ToolContext(Path("."))
    r = reg.get("ws_tools").run({"connection": "mail"}, ctx)
    assert r.ok and "ws.mail.mail_send" in r.text and "ws.mail.mail_search" in reg.names()
    assert "the connections are: mail, crm, big" in reg.get("ws_tools").run({"connection": "nope"}, ctx).text
    assert reg.get("ws__big__big_3").name == "ws.big.big_3"     # called before loading: found on the fly
    assert "ws.big.big_3" in reg.names() and reg.get("ws__big__nope") is None


def test_key_without_tools_capability(fake):
    fake(caps=())
    reg, line = workspace.session_registry()
    assert line.startswith("workspace tools off:") and "Use agents and tools" in line
    assert not [n for n in reg.names() if n.startswith("ws")] and reg.workspace.error


def test_no_workspace_means_no_line(home):
    reg, line = workspace.session_registry()
    assert line == "" and reg.workspace is None and "read_file" in reg.names()


def test_loop_send_becomes_a_draft(fake, model):
    fake()
    model.add({"tool_calls": [{"name": "ws__mail__mail_send", "arguments": {"to": "a@b.c", "text": "hi"}}]},
              {"text": "Drafted — waits for your ✅."})
    reg, _ = workspace.session_registry()
    s = sessions.new("/p", "custom:fake")
    a = Agent(models.provider("custom:fake", {}), reg, Permissions(), s)
    out = []
    ev.drive(a.run("email a@b.c hi"), out.append)
    end = [e for e in out if isinstance(e, ev.ToolEnd)][0]
    assert end.ok and end.summary == "✅ draft #41 waits in the workspace"
    sent = model.requests[1]["body"]["messages"]
    assert "NOTHING has been sent" in sent[-1]["content"]
    assert "# Workspace connections" in model.requests[0]["body"]["messages"][0]["content"]
    assert any(t["function"]["name"] == "ws__mail__mail_send" for t in model.requests[0]["body"]["tools"])


def test_repl_tools_and_approvals(fake, model):
    ws = fake()
    model.add({"tool_calls": [{"name": "ws__mail__mail_send", "arguments": {"to": "x@y.z", "text": "yo"}}]}, {"text": "ok"})
    lines = ["send it", "/approvals", "/tools", "/tools refresh", "/permissions"]
    out = io.StringIO()
    app = repl.App(models.provider("custom:fake", {}), {}, read=lambda p="": lines.pop(0) if lines else (_ for _ in ()).throw(EOFError()),
                   out=out)
    assert app.loop() == 0
    text = out.getvalue()
    assert "workspace: 4 tools in 2 connection(s)" in text                       # the banner line
    assert "✅ #41 ws.mail.mail_send — made in this conversation, waits for ✅" in text
    assert "the API cannot approve" in text
    assert "ws.mail.mail_send" in text and "Workspace: 4 tools in 2 connection(s), 4 loaded" in text
    assert "Rules (deny > ask > allow" in text and "no rules yet" in text
    assert sum(1 for c in ws.calls if c[1] == "/v1/tools") == 2                  # start + refresh
