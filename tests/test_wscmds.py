"""aurel 0.3: the workspace commands (REPL /ws … and `aurel ws` …) against a fake workspace API, the new harness slash commands
(/model picker, /config, /status, /context, /init, /doctor, /login /logout /workspace), and the same REPL without any workspace."""
from __future__ import annotations

import io
import json

import pytest

from aurel import __main__ as entry
from aurel import cli
from aurel.harness import config, repl, wscmds
from aurel.harness.models import registry
from fakes.api import KEY, FakeApi
from test_repl import script

RUN = {"run": 9, "workflow": 3, "status": "running", "test": False, "cost_usd": 0, "result": None, "error": None}


def routes():
    chats = {"n": 0}
    polls = {"n": 0}

    def chat(body, q):
        chats["n"] += 1
        return {"agent": body["agent"], "session": "s-1", "reply": f"reply {chats['n']} to {body['text']} (session {body['session']})"}

    def run_get(body, q):
        polls["n"] += 1
        steps = [{"seq": 1, "step": "a", "title": "Read the form", "type": "input", "state": "done", "ms": 3},
                 {"seq": 2, "step": "b", "title": "Write the answer", "type": "ai", "state": "done", "ms": 900}]
        done = polls["n"] >= 2
        return {**RUN, "status": "done" if done else "running", "timeline": steps[:polls["n"]],
                "result": {"answer": 42} if done else None, "cost_usd": 0.0012 if done else 0}

    return {
        ("GET", "/v1"): {"farm": "Acme", "paused": False, "agents": ["boss", "sales"],
                         "key": {"name": "cli", "scope": "tasks", "caps": ["tools", "llm"]}},
        ("GET", "/v1/tools"): {"agent": "boss", "tools": [], "connections": []},
        ("GET", "/v1/setup"): {"agents": [], "models": {}, "options": {"connections": [
            {"name": "gmail", "label": "Gmail", "connected": True, "builtin": False},
            {"name": "web", "label": "Web", "connected": True, "builtin": True},
            {"name": "stripe", "label": "Stripe", "connected": False, "builtin": False}]}},
        ("POST", "/v1/setup/plan"): {"ok": True, "warnings": ["careful"], "errors": [], "summary": "1 change",
                                     "changes": [{"kind": "agent", "target": "sales", "action": "update", "model": "x"}]},
        ("POST", "/v1/setup/apply"): {"results": [{"ok": True, "kind": "agent", "target": "sales"}], "summary": "applied", "backup": "b7"},
        ("GET", "/v1/agents"): {"agents": [{"name": "boss", "busy": True, "running_tasks": 2, "runs_today": 5, "title": "Boss", "default": True},
                                           {"name": "sales", "busy": False, "runs_today": 0, "title": "Sales"}]},
        ("POST", "/v1/chat"): chat,
        ("GET", "/v1/workflows"): lambda b, q: {"workflows": [{"id": 3, "title": "Quote", "on": True, "approved": True}] +
                                               ([{"id": 4, "title": "Draft one", "on": False, "approved": False}] if q.get("all") else [])},
        ("GET", "/v1/workflows/3"): {"id": 3, "title": "Quote", "on": True, "approved": True, "steps": 2, "ai_steps": 1, "runnable": True,
                                     "description": "Makes a quote", "input": [{"name": "qty", "about": "how many", "example": 5}],
                                     "starts": [{"kind": "api", "active": True}]},
        ("GET", "/v1/workflows/3/runs"): {"runs": [{**RUN, "status": "done", "started_at": "2026-11-28 10:00"}]},
        ("POST", "/v1/workflows/3/run"): lambda b, q: {**RUN, "test": bool(b.get("test"))},
        ("GET", "/v1/workflows/runs/9"): run_get,
        ("GET", "/v1/approvals"): {"waiting": [{"id": 41, "what": "gmail_send", "preview": "To: ann@example.com\nHello"}],
                                   "how_to_approve": "a person taps ✅"},
        ("GET", "/v1/automations"): {"automations": [{"id": 2, "title": "Morning digest", "active": 1, "fired": 12,
                                                      "trig": {"kind": "schedule", "every": "day", "at": "08:00"},
                                                      "last_at": "2026-11-28 08:00:01", "last_status": "ok"}]},
        ("GET", "/v1/credentials"): {"credentials": [{"name": "crm_token", "type": "bearer"}]},
        ("GET", "/v1/db/tables"): {"tables": [{"name": "leads", "rows": 3, "columns": [{"name": "email"}, {"name": "stage"}]}],
                                   "usage": {"tables": 1, "rows": 3}},
        ("GET", "/v1/db/leads"): lambda b, q: {"table": "leads", "rows": [{"id": 1, "email": "a@b.c", "q": q.get("q")}], "count": 1, "total": 3},
        ("GET", "/v1/problems"): {"problems": [{"kind": "workflow", "title": "Quote", "count": 3, "last": "2026-11-28 09:00",
                                                "error": "401 from crm", "fix": "update the credential"}]},
        ("GET", "/v1/tasks"): {"tasks": [{"id": 77, "agent": "sales", "status": "done", "task": "Call back Ann"}]},
        ("GET", "/v1/llm/models"): {"data": [{"id": "auto"}, {"id": "m1"}], "default": "m1", "budget": {"day": 5, "used": 1.25, "left": 3.75}},
    }


@pytest.fixture()
def api(model, monkeypatch):
    srv = FakeApi(routes())
    monkeypatch.setenv("AUREL_URL", srv.url)
    monkeypatch.setenv("AUREL_KEY", KEY)
    monkeypatch.setattr(wscmds.time, "sleep", lambda s: None)
    yield srv
    srv.close()


def run_repl(*lines):
    out = io.StringIO()
    a = repl.App(registry.provider("custom:fake", {}), {}, read=script(*lines), out=out)
    a.loop()
    return a, out.getvalue()


def test_overview_agents_and_ask_keep_the_chat(api):
    _, text = run_repl("/ws", "/agents", '/ask sales "price for 5?"', "/ask sales and for 6?")
    for want in ("Workspace «Acme»", "Use agents and tools (tasks + tools, llm)", "agents     boss, sales", "connected  gmail",
                 "workflows  2 (1 on)", "drafts     1 wait", "problems   1 open", "AI today   $1.25 of $5.00",
                 "*boss", "busy (2)", "sales ›  reply 1".replace("  ", " ") , "reply 2 to and for 6? (session s-1)"):
        assert want in text, want
    assert "web" not in text.split("connected", 1)[1].splitlines()[0]          # built-ins are not «connected»


def test_workflows_list_show_run_with_inputs_and_watch(api):
    _, text = run_repl("/workflows", "/workflows --all", "/workflows show 3", "/workflows run 3 qty=5 note=hi --test", "/workflows runs 3",
                       "/workflows run 3 {bad")
    for want in ("#3     on  Quote", "Draft one (draft — not approved)", "input qty", "e.g. 5", "starts on api",
                 "run #9 of workflow #3: running · test run", "1. Read the form [input] done 3 ms", "2. Write the answer [ai] done 900 ms",
                 "run #9 of workflow #3: done", '"answer": 42', "✗ the input is not valid JSON"):
        assert want in text, want
    runs = [c for c in api.calls if c[0] == "POST" and c[1] == "/v1/workflows/3/run"]
    assert runs[0][2] == {"input": {"qty": 5, "note": "hi"}, "wait": True, "test": True}
    assert len(runs) == 1                                         # the bad JSON never reached the workspace


def test_approvals_cannot_be_approved_from_aurel(api):
    _, text = run_repl("/approvals", "/approvals approve 41")
    assert "#41 gmail_send" in text and "aurel can't approve" in text and f"{api.url}/#/approvals" in text
    assert not [c for c in api.calls if c[0] == "POST"]


def test_routines_connections_db_logs_credit(api):
    _, text = run_repl("/routines", "/connections", "/db", "/db leads ann smith", "/logs", "/credit")
    for want in ("#2    on  Morning digest — schedule every=day at=08:00 · ran 12× · last 2026-11-28 08:00 ok", "✓ gmail",
                 "crm_token (bearer)", "leads", "3 rows  email, stage", '"q": ["ann smith"]', "1 row(s) of 3",
                 "workflow «Quote» ×3 — 401 from crm", "fix: update the credential", "#77", "Call back Ann",
                 "$1.25 used of $5.00 ($3.75 left", "default m1"):
        assert want in text, want
    assert "stripe" not in text


def test_setup_plan_and_apply_asks(api, tmp_path):
    f = tmp_path / "setup.json"
    f.write_text(json.dumps({"agents": [], "options": {"big": 1}}))
    _, text = run_repl(f"/setup plan {f}", f"/setup apply {f}", "y")
    assert "⚠ careful" in text and "• agent sales update model=x" in text and "✓ agent sales" in text and "undo: setup undo b7" in text
    applied = [c for c in api.calls if c[1] == "/v1/setup/apply"]
    assert len(applied) == 1 and applied[0][2] == {"setup": {"agents": []}, "confirm": True}


def test_setup_apply_no_changes_nothing(api, tmp_path):
    f = tmp_path / "s.json"
    f.write_text("{}")
    _, text = run_repl(f"/setup apply {f}", "n")
    assert "Nothing changed." in text and not [c for c in api.calls if c[1] == "/v1/setup/apply"]


def test_refused_and_paused_in_plain_words(api):
    api.routes[("GET", "/v1/automations")] = (403, {"detail": "needs manage"})
    api.routes[("GET", "/v1/agents")] = (423, {"detail": "paused"})
    _, text = run_repl("/routines", "/agents")
    assert "✗ this key may not do that — needs manage" in text and "workspace is paused" in text


def test_cli_forms(api, capsys):
    entry.main(["ws"])
    entry.main(["workflows", "run", "3", "qty=2"])
    entry.main(["approvals"])
    out = capsys.readouterr().out
    assert "Workspace «Acme»" in out and "run #9 of workflow #3: done" in out and "#41 gmail_send" in out


def test_without_a_workspace(model, capsys):
    _, text = run_repl("/ws", "/workflows run 3", "/credit", "/help", "/status")
    assert text.count("works with an Aurel workspace, and none is connected") == 3
    assert "aurel login https://" in text and "own model key" in text
    assert "This session:" in text and "Your workspace:" in text and "no workspace connected" in text
    assert "workspace none — /login URL" in text
    with pytest.raises(SystemExit) as e:
        entry.main(["logs"])
    assert e.value.code == 1 and "none is connected" in capsys.readouterr().out


def test_model_picker_config_context_doctor(model):
    model.models = ["fake", "other"]
    a, text = run_repl("/model", "/model 2", "/model 9", "/config", "/config set max_steps 7", "/config set effort loud",
                       "/config set sandbox_net local", "/context", "/doctor --offline", "/settings")
    assert "1. custom:fake" in text and "← now" in text and "2. custom:other" in text and "Model: custom:other" in text
    assert "✗ no such number" in text and a.agent.provider.info.id == "custom:other"
    assert "Saved max_steps = 7" in text and "effort: one of" in text and a.agent.max_steps == 7
    assert config.load()["max_steps"] == 7 and config.load()["sandbox_net"] == "local" and a.agent.ctx.sandbox.net == "local"
    assert "max_steps    7" in text                               # /settings = /config shows the saved value
    assert "Context: about" in text and "tool definitions" in text and "conversation" in text
    assert "model" in text and ("All good." in text or "broken" in text or "Worth a look" in text)


def test_init_asks_the_agent_to_write_aurel_md(model):
    model.add({"text": "I would write it now."})
    _, text = run_repl("/init")
    assert "Writing" in text and "AUREL.md" in text
    asked = model.requests[-1]["body"]["messages"][-1]["content"]
    assert "AUREL.md" in asked and "exact commands" in asked


def test_login_logout_workspace(api, monkeypatch, home):
    monkeypatch.delenv("AUREL_URL")
    monkeypatch.delenv("AUREL_KEY")
    c = {"current": "acme", "workspaces": {"acme": {"url": api.url, "key": KEY}, "beta": {"url": "http://127.0.0.1:9", "key": "x"}}}
    cli.save_cfg(c)
    a, text = run_repl("/login", "/workspace", "/workspace nope", "/workspace beta", "/logout beta", "/workspace")
    assert "Usage: /login https://" in text and "* acme" in text and "Known: acme, beta" in text and "✓ Using «beta»" in text
    assert "Logged out of «beta»" in text and "/#/api" in text and "now using «acme»" in text
    assert cli.cfg()["workspaces"].keys() == {"acme"} and cli.cfg()["current"] == "acme"
    assert a.agent.registry.workspace and a.agent.registry.workspace.url == api.url     # tools rewired to acme


def test_inputs_parsing():
    assert wscmds._inputs(["a=1", "b=x y", "c=true", "d=-2.5", "e="]) == {"a": 1, "b": "x y", "c": True, "d": -2.5, "e": ""}
    assert wscmds._inputs(['{"a":', '[1]}']) == {"a": [1]}
    with pytest.raises(ValueError):
        wscmds._inputs(["oops"])
    with pytest.raises(ValueError):
        wscmds._inputs(["[1]"])
