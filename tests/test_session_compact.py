"""Sessions on disk (save, replay, list, find, privacy) and compaction (automatic, on demand, fallback, resume after it)."""
from __future__ import annotations

import os
import stat

from aurel.harness import compact, paths
from aurel.harness import events as ev
from aurel.harness import session as sessions
from aurel.harness.loop import Agent
from aurel.harness.models import registry
from aurel.harness.permissions import Permissions
from aurel.harness.tools.registry import Registry
from conftest import make_tool


def test_session_round_trip_and_privacy(home):
    s = sessions.new("/proj", "custom:fake")
    s.add({"role": "user", "content": "hello"})
    s.add({"role": "assistant", "content": "hi"})
    s.usage(100, 5, 0.01)
    s.usage(50, 5, None)
    s.set_model("ollama:qwen3:8b")
    back = sessions.load(s.path)
    assert back.history == s.history and back.model == "ollama:qwen3:8b" and back.cwd == "/proj"
    assert (back.tokens_in, back.tokens_out, back.cost, back.cost_unknown) == (150, 10, 0.01, True)
    assert stat.S_IMODE(os.stat(s.path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(paths.sessions()).st_mode) == 0o700


def test_secrets_never_reach_the_session_file(home):
    s = sessions.new("/proj", "m:x")
    secret = "bf_" + "k" * 32
    s.add({"role": "user", "content": f"my key is {secret}"})
    assert secret not in s.path.read_text() and "‹secret›" in s.path.read_text()


def test_listing_puts_this_folder_first_and_find(home):
    a = sessions.new("/other", "m:x")
    a.add({"role": "user", "content": "elsewhere"})
    b = sessions.new("/here", "m:x")
    b.add({"role": "user", "content": "first line\nsecond"})
    sessions.new("/other", "m:x")                               # no message yet → not listed
    items = sessions.listing("/here")
    assert items[0]["id"] == b.id and items[0]["title"] == "first line"
    assert [x["id"] for x in items[1:]] == [a.id]
    assert sessions.find("", "/here") == b.path and sessions.find("", "/nowhere") is None
    assert sessions.find("1", "/here") == b.path and sessions.find(b.id[-6:], "/here") == b.path
    assert sessions.find("zzz", "/here") is None


def test_cut_never_separates_a_tool_result_from_its_call():
    h = [{"role": "user"}, {"role": "assistant"}, {"role": "user"}, {"role": "assistant", "tool_calls": [1]},
         {"role": "tool"}, {"role": "tool"}, {"role": "assistant"}, {"role": "user"}, {"role": "assistant"}]
    assert compact.cut_at(h, keep=6) == 2
    assert compact.cut_at(h, keep=3) == 2 and compact.cut_at(h, keep=2) == 7
    assert compact.cut_at(h[:3], keep=6) == 0


def _agent(model_name="custom:fake", tools=()):
    s = sessions.new("/p", model_name)
    return Agent(registry.provider(model_name, {"context": 1000}), Registry(list(tools)), Permissions(), s)


def _turn(a, text):
    out = []
    ev.drive(a.run(text), out.append)
    return out


def test_automatic_compaction_at_75_percent_and_resume_sees_the_same(model):
    big = {"prompt_tokens": 900, "completion_tokens": 10}
    for i in range(4):
        model.add({"text": f"answer {i}", "usage": big})
    model.add({"text": "SUMMARY: goal is X"}, {"text": "after compaction"})
    a = _agent()
    for i in range(4):
        _turn(a, f"question {i}")
    out = _turn(a, "question 4")
    assert any("compacted" in n.text for n in out if isinstance(n, ev.Notice))
    summary_req = model.requests[4]["body"]
    assert "tools" not in summary_req and "Summarise the conversation" in summary_req["messages"][0]["content"]
    assert "question 0" in summary_req["messages"][1]["content"]
    assert a.session.history[0]["content"].startswith(compact.SUMMARY_HEAD) and "goal is X" in a.session.history[0]["content"]
    sent = model.requests[5]["body"]["messages"]
    assert not any(m.get("content") == "question 0" for m in sent) and sent[-1]["content"] == "question 4"
    assert sessions.load(a.session.path).history == a.session.history          # replay = what the model saw


def test_compact_failure_shortens_old_tool_results_instead(model):
    model.add({"tool_calls": [{"name": "r", "arguments": {}}]}, {"text": "a"}, {"text": "b"}, {"text": "c"}, {"text": "d"},
              {"status": 400, "error": "no"})
    a = _agent(tools=[make_tool("r", fn=lambda args: "x" * 5000)])
    for t in ("one", "two", "three", "four"):
        _turn(a, t)
    note = compact.compact(a.session, a.provider)
    assert note.level == "warn" and "shortened 1" in note.text
    assert len(a.session.history[2]["content"]) < 600


def test_nothing_to_compact_on_a_short_conversation(model):
    a = _agent()
    _turn(a, "hi")
    assert compact.compact(a.session, a.provider).text == "nothing to compact yet"
