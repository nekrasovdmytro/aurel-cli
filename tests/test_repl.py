"""The REPL with scripted input: a turn, the slash commands, multi-line input, Ctrl+C at the prompt and while answering."""
from __future__ import annotations

import io

from aurel.harness import repl
from aurel.harness import session as sessions
from aurel.harness.models import registry


def script(*lines):
    """A fake input(): returns the lines; an exception instance is raised instead; then Ctrl+D."""
    items = list(lines)

    def read(prompt=""):
        if not items:
            raise EOFError
        x = items.pop(0)
        if isinstance(x, BaseException):
            raise x
        return x
    return read


def app(*lines, session=None):
    out = io.StringIO()
    a = repl.App(registry.provider("custom:fake", {}), {}, session=session, read=script(*lines), out=out)
    return a, out


def test_turn_and_meter(model):
    model.add({"text": "hello!", "usage": {"prompt_tokens": 10, "completion_tokens": 3, "cost": 0.5}})
    a, out = app("hi")
    assert a.loop() == 0
    text = out.getvalue()
    assert "aurel " in text and "custom:fake" in text and "hello!" in text and "↑ 10 ↓ 3 · $0.500 (session $0.500)" in text


def test_commands(model):
    model.add({"text": "one"})
    a, out = app("/help", "/tools", "/model", "/cost", "/nope", "/approvals", "first", "/model custom:other", "/model bad",
                 "/compact", "/exit", "never reached")
    first_session = a.session.id
    assert a.loop() == 0
    text = out.getvalue()
    for want in ("/resume", "edit_file", "Model: custom:fake", "Session " + first_session, "Unknown command /nope",
                 "No workspace connected", "Model: custom:other", "provider:model", "nothing to compact yet"):
        assert want in text, want
    assert a.agent.provider.info.id == "custom:other" and sessions.load(a.session.path).model == "custom:other"
    assert all(r["body"]["messages"][-1]["content"] != "never reached" for r in model.requests)


def test_clear_and_resume(model):
    model.add({"text": "noted"}, {"text": "it was 7"})
    a, out = app("remember 7", "/clear", "/resume", "/resume 1", "what was it?")
    a.loop()
    text = out.getvalue()
    assert "New conversation" in text and "1. " in text and "remember 7" in text and "Resumed" in text
    users = [m["content"] for m in model.requests[-1]["body"]["messages"] if m["role"] == "user"]
    assert users == ["remember 7", "what was it?"]


def test_multiline_input(model):
    a, _ = app("line one \\", "line two")
    a.loop()
    assert model.requests[-1]["body"]["messages"][-1]["content"] == "line one \nline two"


def test_ctrl_c_at_prompt_needs_two(model):
    a, out = app(KeyboardInterrupt(), "still here", KeyboardInterrupt(), KeyboardInterrupt(), "not sent")
    assert a.loop() == 0
    assert "Ctrl+C again" in out.getvalue() and len(model.requests) == 1


def test_ctrl_c_while_answering_returns_to_the_prompt(model, monkeypatch):
    model.add({"text": "x" * 500, "delay": 0.01}, {"text": "next answer"})
    a, out = app("long", "short")
    calls = {"n": 0}
    real = a.renderer.handle

    def handle(e):
        real(e)
        calls["n"] += 1
        if calls["n"] == 3:
            raise KeyboardInterrupt
    a.renderer.handle = handle
    assert a.loop() == 0
    assert "(stopped)" in out.getvalue() and "next answer" in out.getvalue()


def test_resumed_session_shows_in_banner(model):
    s = sessions.new(".", "custom:fake")
    s.add({"role": "user", "content": "old"})
    a, out = app(session=s)
    a.loop()
    assert "resumed " + s.id in out.getvalue()
