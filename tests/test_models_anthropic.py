"""The native Anthropic provider against a fake Messages API: streaming, thinking kept and sent back, tools, errors, retries."""
from __future__ import annotations

import pytest

from aurel.harness import events as ev
from aurel.harness import session as sessions
from aurel.harness.loop import Agent
from aurel.harness.models import anthropic, registry
from aurel.harness.models.base import ModelError
from aurel.harness.permissions import Permissions
from aurel.harness.tools.registry import Registry
from conftest import make_tool
from fakes.anthropic_server import FakeAnthropic

KEY = "sk-ant-test"


@pytest.fixture()
def claude(home, monkeypatch):
    srv = FakeAnthropic()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", srv.url)
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    yield srv
    srv.close()


def agent(name="anthropic:claude-opus-5-5", tools=()):
    s = sessions.new("/p", name)
    return Agent(registry.provider(name, {}), Registry(list(tools)), Permissions(), s, ask=lambda *a, **k: (True, ""))


def collect(a, text):
    out = []
    ev.drive(a.run(text), out.append)
    return out


def of(events, kind):
    return [e for e in events if isinstance(e, kind)]


def test_stream_thinking_text_and_usage(claude):
    claude.add({"thinking": "let me see", "text": "Hello from Claude", "usage": {"input_tokens": 1000, "output_tokens": 20,
                                                                                 "cache_read_input_tokens": 9000}})
    a = agent()
    out = collect(a, "hi")
    assert "".join(e.text for e in of(out, ev.TextDelta)) == "Hello from Claude" and of(out, ev.Thinking)[0].text == "let me see"
    u = of(out, ev.Usage)[0]
    assert u.input == 10000 and u.output == 20
    assert u.cost == pytest.approx((1000 * 4 + 9000 * 0.1 * 4 + 20 * 20) / 1e6)       # cache reads at 0.1× the input price
    req = claude.requests[0]
    assert req["path"] == "/v1/messages" and req["headers"]["x-api-key"] == KEY and req["headers"]["anthropic-version"]
    body = req["body"]
    assert body["model"] == "claude-opus-5-5" and body["stream"] is True and body["max_tokens"] >= 16000
    assert body["thinking"] == {"type": "adaptive", "display": "summarized"} and "aurel" in body["system"]
    assert [m["role"] for m in body["messages"]] == ["user"]
    saved = a.session.history[-1]["anthropic"]["content"]
    assert saved[0] == {"type": "thinking", "thinking": "let me see", "signature": "sig=="}


def test_tool_round_trip_sends_thinking_back_unchanged(claude):
    claude.add({"thinking": "", "signature": "abc", "tool_calls": [{"name": "echo", "arguments": {"x": 7}, "id": "toolu_9"}]},
               {"text": "done"})
    a = agent(tools=[make_tool("echo")])
    out = collect(a, "go")
    assert of(out, ev.ToolEnd)[0].ok and of(out, ev.Done)[-1].text == "done"
    first, second = claude.requests[0]["body"], claude.requests[1]["body"]
    assert first["tools"][0]["name"] == "echo" and "input_schema" in first["tools"][0]
    msgs = second["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[1]["content"][0] == {"type": "thinking", "thinking": "", "signature": "abc"}           # empty thinking kept too
    assert msgs[1]["content"][1] == {"type": "tool_use", "id": "toolu_9", "name": "echo", "input": {"x": 7}}
    assert msgs[2]["content"][0]["type"] == "tool_result" and msgs[2]["content"][0]["tool_use_id"] == "toolu_9"


def test_history_from_another_model_is_converted():
    hist = [{"role": "system", "content": "rules"}, {"role": "user", "content": "a"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "call.0", "type": "function",
                                                                 "function": {"name": "t", "arguments": '{"q": 1}'}}]},
            {"role": "tool", "tool_call_id": "call.0", "content": "r1"},
            {"role": "user", "content": "b"},
            {"role": "assistant", "content": "x", "anthropic": {"model": "claude-haiku-4-5", "content": [{"type": "thinking"}]}}]
    system, msgs = anthropic.convert(hist, "claude-opus-5-5")
    assert system == "rules"
    assert msgs[1]["content"] == [{"type": "tool_use", "id": "call_0", "name": "t", "input": {"q": 1}}]
    assert [b["type"] for b in msgs[2]["content"]] == ["tool_result", "text"]          # one user turn, results first
    assert msgs[3]["content"] == [{"type": "text", "text": "x"}]                       # another model's thinking is not sent


def test_older_models_get_no_thinking_parameter(claude):
    list(registry.provider("anthropic:claude-haiku-4-5", {}).stream([{"role": "user", "content": "x"}], [], max_tokens=2000))
    body = claude.requests[0]["body"]
    assert "thinking" not in body and body["max_tokens"] == 2000


def test_effort_from_config(claude):
    list(registry.provider("anthropic:claude-opus-5-5", {"effort": "high"}).stream([{"role": "user", "content": "x"}], []))
    assert claude.requests[0]["body"]["output_config"] == {"effort": "high"}


def test_refused_thinking_is_dropped_once_and_retried(claude):
    claude.add({"thinking": "t1", "text": "one"}, {"status": 400, "error": "Invalid `signature` in `thinking` block"}, {"text": "two"})
    a = agent()
    collect(a, "first")
    out = collect(a, "second")
    assert of(out, ev.Done)[-1].text == "two" and not of(out, ev.Done)[-1].error
    retried = claude.requests[2]["body"]["messages"]
    assert retried[1]["content"] == [{"type": "text", "text": "one"}]


def test_errors_are_plain_and_never_hold_the_key(claude, monkeypatch):
    claude.add({"status": 401, "error": "invalid x-api-key"})
    with pytest.raises(ModelError) as e:
        list(registry.provider("anthropic:claude-opus-5-5", {}).stream([{"role": "user", "content": "x"}], []))
    assert "aurel keys set anthropic" in str(e.value) and KEY not in str(e.value) and len(claude.requests) == 1
    claude.add({"status": 404, "error": "model: nope"})
    with pytest.raises(ModelError, match="aurel models anthropic"):
        list(registry.provider("anthropic:nope", {}).stream([{"role": "user", "content": "x"}], []))


def test_overloaded_is_retried_then_works(claude):
    claude.add({"status": 529, "error": "Overloaded"}, {"status": 529, "error": "Overloaded"}, {"text": "fine"})
    a = agent()
    out = collect(a, "x")
    assert of(out, ev.Done)[-1].text == "fine" and len(claude.requests) == 3
    assert any("retrying" in n.text for n in of(out, ev.Notice))


def test_stream_error_and_cut_connection_end_the_turn_cleanly(claude):
    claude.add({"stream_error": "Overloaded"})
    out = collect(agent(), "x")
    assert "Overloaded" in of(out, ev.Done)[-1].error
    claude.add({"text": "partial answer here", "cut": 5})
    a = agent()
    out = collect(a, "y")
    assert of(out, ev.Done)[-1].text                                                  # what arrived is kept …
    assert a.session.history[-1]["role"] == "assistant"                               # … and the history stays valid


def test_refusal_is_said_plainly(claude):
    claude.add({"text": "I", "stop_reason": "refusal"})
    out = collect(agent(), "x")
    assert "declined" in of(out, ev.Done)[-1].text


def test_no_key_says_how_to_add_one(home):
    with pytest.raises(ModelError, match="aurel keys set anthropic"):
        registry.provider("anthropic:claude-opus-5-5", {})


def test_openai_wire_drops_anthropic_extras(model):
    a = Agent(registry.provider("custom:fake", {}), Registry([]), Permissions(), sessions.new("/p", "custom:fake"))
    a.session.add({"role": "user", "content": "q"})
    a.session.add({"role": "assistant", "content": "x", "anthropic": {"model": "m", "content": []}})
    collect(a, "next")
    assert all("anthropic" not in m for m in model.requests[0]["body"]["messages"])
