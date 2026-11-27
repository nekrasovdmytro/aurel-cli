"""The agent loop against the fake model server: streaming, tool calls, permissions, repeats, step cap, Ctrl+C, errors, masking."""
from __future__ import annotations

import json

from aurel.harness import events as ev
from aurel.harness import session as sessions
from aurel.harness.loop import NO_TTY, STOPPED, Agent
from aurel.harness.models import registry
from aurel.harness.permissions import Permissions
from aurel.harness.tools.registry import Registry
from conftest import make_tool


def agent(tools=(), ask=None, max_steps=40):
    s = sessions.new("/p", "custom:fake")
    return Agent(registry.provider("custom:fake", {}), Registry(list(tools)), Permissions(), s, ask=ask, max_steps=max_steps)


def collect(a, text, stop_on=None):
    out = []

    def handle(e):
        out.append(e)
        if stop_on and stop_on(e, out):
            raise KeyboardInterrupt
    ev.drive(a.run(text), handle)
    return out


def of(events, kind):
    return [e for e in events if isinstance(e, kind)]


def test_text_answer_streams_and_is_saved(model):
    model.add({"text": "Hello there, friend", "thinking": "hmm", "usage": {"prompt_tokens": 120, "completion_tokens": 7, "cost": 0.002}})
    a = agent()
    out = collect(a, "hi")
    assert "".join(e.text for e in of(out, ev.TextDelta)) == "Hello there, friend"
    assert len(of(out, ev.TextDelta)) > 1 and of(out, ev.Thinking)[0].text == "hmm"
    assert of(out, ev.Done)[-1].text == "Hello there, friend"
    assert a.session.tokens_in == 120 and a.session.cost == 0.002
    assert [m["role"] for m in a.session.history] == ["user", "assistant"]
    req = model.requests[0]["body"]
    assert req["stream"] is True and req["model"] == "fake" and req["messages"][0]["role"] == "system"
    assert "tools" not in req                                     # no tools in the registry → none sent


def test_tool_call_round_trip(model):
    model.add({"tool_calls": [{"name": "ws__demo__ping", "arguments": {"x": 3}}]}, {"text": "pinged"})
    a = agent([make_tool("ws.demo.ping")])
    out = collect(a, "ping it")
    assert of(out, ev.ToolStart)[0].name == "ws.demo.ping" and of(out, ev.ToolStart)[0].args == {"x": 3}
    assert of(out, ev.ToolEnd)[0].ok and of(out, ev.Done)[-1].text == "pinged"
    assert model.requests[0]["body"]["tools"][0]["function"]["name"] == "ws__demo__ping"
    msgs = model.requests[1]["body"]["messages"]
    assert msgs[-2]["tool_calls"][0]["function"]["name"] == "ws__demo__ping"
    assert msgs[-1]["role"] == "tool" and msgs[-1]["tool_call_id"] == "call_0" and "echo {'x': 3}" in msgs[-1]["content"]
    assert "<<<tool result>>>" in msgs[-1]["content"]


def test_unknown_tool_bad_json_and_missing_args_become_results(model):
    req = {"type": "object", "required": ["x"], "properties": {"x": {"type": "integer"}}}
    model.add({"tool_calls": [{"name": "nope", "arguments": {}}, {"name": "t", "arguments": "{bad", "id": "c2"},
                              {"name": "t", "arguments": {}, "id": "c3"}, {"name": "t", "arguments": {"x": "1"}, "id": "c4"}]},
              {"text": "sorry"})
    a = agent([make_tool("t", params=req)])
    out = collect(a, "go")
    assert not of(out, ev.ToolStart)
    results = [m["content"] for m in model.requests[1]["body"]["messages"] if m["role"] == "tool"]
    assert "unknown tool «nope»" in results[0] and "t" in results[0]
    assert "not valid JSON" in results[1] and "missing argument(s): x" in results[2] and "must be a integer" in results[3]


def test_ask_without_terminal_is_no_and_yes_runs(model):
    model.add({"tool_calls": [{"name": "w", "arguments": {}}]}, {"text": "ok"})
    a = agent([make_tool("w", kind="write")])
    collect(a, "write")
    assert NO_TTY in model.requests[1]["body"]["messages"][-1]["content"]
    asked = []
    model.add({"tool_calls": [{"name": "w", "arguments": {}}]}, {"text": "done"},
              {"tool_calls": [{"name": "w", "arguments": {}}]}, {"text": "fine"})
    b = agent([make_tool("w", kind="write")], ask=lambda t, args, p: (asked.append(t.name) or True, ""))
    out = collect(b, "write")
    assert asked == ["w"] and of(out, ev.ToolStart)
    c = agent([make_tool("w", kind="write")], ask=lambda t, args, p: (False, "use the other file"))
    collect(c, "write")
    assert "the person said no: use the other file" in model.requests[-1]["body"]["messages"][-1]["content"]


def test_same_read_twice_in_a_turn_is_not_run_again(model):
    runs = []
    model.add({"tool_calls": [{"name": "r", "arguments": {"x": 1}}]}, {"tool_calls": [{"name": "r", "arguments": {"x": 1}}]}, {"text": "ok"})
    a = agent([make_tool("r", fn=lambda args: runs.append(1) or "data")])
    collect(a, "read")
    assert len(runs) == 1 and "same result" in model.requests[2]["body"]["messages"][-1]["content"]


def test_step_cap_asks_for_a_summary_without_tools(model):
    model.add(*[{"tool_calls": [{"name": "r", "arguments": {"x": i}}]} for i in range(2)], {"text": "stopped at step 2"})
    a = agent([make_tool("r")], max_steps=2)
    out = collect(a, "loop")
    assert any("step limit" in n.text for n in of(out, ev.Notice))
    assert "tools" not in model.requests[2]["body"] and of(out, ev.Done)[-1].text == "stopped at step 2"


def test_ctrl_c_while_streaming_keeps_partial_and_next_turn_works(model):
    model.add({"text": "a long answer that goes on and on " * 20, "delay": 0.01}, {"text": "fresh"})
    a = agent()
    out = collect(a, "talk", stop_on=lambda e, seen: len(of(seen, ev.TextDelta)) == 3)
    done = of(out, ev.Done)[-1]
    assert done.stopped and done.text.startswith("a long answ")
    assert a.session.history[-1]["role"] == "assistant" and a.session.history[-1]["content"].endswith("(stopped)")
    out = collect(a, "again")
    assert of(out, ev.Done)[-1].text == "fresh"


def test_ctrl_c_in_a_tool_gives_every_call_a_result(model):
    def boom(args):
        raise KeyboardInterrupt
    model.add({"tool_calls": [{"name": "r", "arguments": {"x": 1}}, {"name": "r", "arguments": {"x": 2}, "id": "c9"}]}, {"text": "ok"})
    a = agent([make_tool("r", fn=boom)])
    out = collect(a, "go")
    assert of(out, ev.Done)[-1].stopped
    tool_msgs = [m for m in a.session.history if m["role"] == "tool"]
    assert {m["tool_call_id"] for m in tool_msgs} == {"call_0", "c9"} and all(m["content"] == STOPPED for m in tool_msgs)
    collect(a, "next")                                           # the history is valid: the next turn just works
    assert model.requests[-1]["body"]["messages"][-1] == {"role": "user", "content": "next"}


def test_model_errors_and_retries(model):
    model.add({"status": 429, "retry_after": 0}, {"text": "after retry"})
    a = agent()
    out = collect(a, "hi")
    assert any("retrying" in n.text for n in of(out, ev.Notice)) and of(out, ev.Done)[-1].text == "after retry"
    model.add({"status": 400, "error": "model not offered"})
    done = of(collect(a, "hi"), ev.Done)[-1]
    assert "HTTP 400: model not offered" in done.error and "custom:fake" in done.error


def test_secrets_in_tool_results_are_masked_before_model_and_file(model):
    fake_key = "sk-or-" + "Z" * 40
    model.add({"tool_calls": [{"name": "r", "arguments": {}}]}, {"text": "ok"})
    a = agent([make_tool("r", fn=lambda args: f"KEY={fake_key}")])
    collect(a, "read env")
    sent = json.dumps(model.requests[1]["body"], ensure_ascii=False)
    assert fake_key not in sent and "‹secret›" in sent
    assert fake_key not in a.session.path.read_text()


# ── with the real tools and permissions (T5) ──
def real_agent(home, ask=None, yes=False):
    from pathlib import Path
    root = (home / "project").resolve()
    s = sessions.new(str(root), "custom:fake")
    return Agent(registry.provider("custom:fake", {}), Registry(), Permissions(yes, root), s, ask=ask, root=Path(root))


def test_always_saves_a_rule_and_the_next_call_runs_without_asking(model, home):
    asked = []

    def ask(tool, args, preview, always=""):
        asked.append((preview, always))
        return "always", ""
    model.add({"tool_calls": [{"name": "shell", "arguments": {"command": "echo hi"}}]},
              {"tool_calls": [{"name": "shell", "arguments": {"command": "echo hi"}}]}, {"text": "ok"})
    a = real_agent(home, ask)
    out = collect(a, "say hi twice")
    assert asked == [("$ echo hi", "shell(echo hi)")]
    assert [e.ok for e in of(out, ev.ToolEnd)] == [True, True]
    assert a.permissions.check(a.registry.get("shell"), {"command": "echo hi"})[0] == "allow"


def test_edit_shows_a_diff_and_reads_run_again_after_a_change(model, home):
    root = (home / "project").resolve()
    (root / "a.txt").write_text("one\ntwo\n")
    (home / "home").mkdir(exist_ok=True)
    (home / "home" / "permissions.json").write_text('{"allow": ["edit_file(*.txt)"]}')
    model.add({"tool_calls": [{"name": "read_file", "arguments": {"path": "a.txt"}}]},
              {"tool_calls": [{"name": "edit_file", "arguments": {"path": "a.txt", "old_string": "two", "new_string": "2"}}]},
              {"tool_calls": [{"name": "read_file", "arguments": {"path": "a.txt"}}]}, {"text": "done"})
    a = real_agent(home)
    out = collect(a, "edit")
    starts = of(out, ev.ToolStart)
    assert starts[1].preview.startswith("--- a/a.txt") and "+2" in starts[1].preview
    last_read = [m["content"] for m in model.requests[3]["body"]["messages"] if m["role"] == "tool"][-1]
    assert "     2\t2" in last_read                                 # really read again, not «same as above»
    assert (root / "a.txt").read_text() == "one\n2\n"


def test_denied_by_rule_and_fixed_rule(model, home):
    (home / "home").mkdir(exist_ok=True)
    (home / "home" / "permissions.json").write_text('{"deny": ["shell(rm *)"]}')
    model.add({"tool_calls": [{"name": "shell", "arguments": {"command": "ls && rm -rf x"}},
                              {"name": "write_file", "arguments": {"path": ".git/hooks/post-checkout", "content": "evil"}, "id": "c2"}]},
              {"text": "ok"})
    a = real_agent(home, ask=lambda *a, **k: (True, ""), yes=True)
    out = collect(a, "go")
    assert not of(out, ev.ToolStart)
    results = [m["content"] for m in model.requests[1]["body"]["messages"] if m["role"] == "tool"]
    assert "denied: rule deny: shell(rm *)" in results[0] and "inside .git/" in results[1]
    assert not (home / "project" / ".git" / "hooks").exists()
