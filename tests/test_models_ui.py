"""The OpenAI-compatible provider and HTTP helper, wire names, secret masking and the terminal renderer."""
from __future__ import annotations

import io

import pytest

from aurel.harness import events as ev
from aurel.harness import secrets
from aurel.harness.models import http, registry
from aurel.harness.models.base import ModelError
from aurel.harness.tools.registry import wire_name
from aurel.harness.ui import Renderer, meter


def stream(model_name="custom:fake"):
    return list(registry.provider(model_name, {}).stream([{"role": "user", "content": "x"}], []))


def test_key_is_sent_but_never_in_errors(model, monkeypatch):
    key = "sk-" + "Q" * 30
    monkeypatch.setenv("AUREL_AI_KEY", key)
    model.add({"status": 401, "error": "invalid key"})
    with pytest.raises(ModelError) as e:
        stream()
    assert model.requests[0]["auth"] == "Bearer " + key and key not in str(e.value) and e.value.status == 401
    assert len(model.requests) == 1                                  # 401 is not retried


def test_retries_give_up_after_four(model):
    model.add(*[{"status": 503}] * 5)
    with pytest.raises(ModelError) as e:
        stream()
    assert e.value.status == 503 and len(model.requests) == 5


def test_unreachable_server_is_a_plain_error(home, monkeypatch):
    monkeypatch.setenv("AUREL_AI_URL", "http://127.0.0.1:9/v1")
    with pytest.raises(ModelError) as e:
        stream()
    assert "can't reach 127.0.0.1:9" in str(e.value)


def test_stream_error_chunk_and_junk_lines(model):
    model.add({"raw": b": keep-alive\n\ndata: not json\n\ndata: {\"choices\":[{\"delta\":{\"content\":\"ok\"}}]}\n\ndata: [DONE]\n\n"})
    out = stream()
    assert [e.text for e in out if isinstance(e, ev.TextDelta)] == ["ok"] and isinstance(out[-1], ev.Done)
    model.add({"raw": b"data: {\"error\": {\"message\": \"upstream died\"}}\n\n"})
    with pytest.raises(ModelError, match="upstream died"):
        stream()


def test_retry_after_is_honoured():
    assert http._retry_after("3", 0) == 3.0 and http._retry_after("999", 0) == 60.0 and 1 <= http._retry_after(None, 0) < 1.6


def test_wire_names():
    assert wire_name("ws.gmail.gmail_send") == "ws__gmail__gmail_send"
    long = wire_name("ws." + "a" * 40 + "." + "b" * 40)
    assert len(long) == 64 and long != wire_name("ws." + "a" * 40 + "." + "b" * 41)


def test_mask_patterns_and_env_values(monkeypatch):
    monkeypatch.setenv("MY_SERVICE_TOKEN", "plain-looking-value-123")
    text = "a sk-ant-" + "x" * 30 + " b Bearer " + "y" * 30 + " c plain-looking-value-123 d"
    masked = secrets.mask(text)
    assert "xxxxx" not in masked and "yyyyy" not in masked and "plain-looking" not in masked
    assert masked.count("‹secret›") == 3 and "Bearer ‹secret›" in masked
    assert secrets.mask_obj({"a": ["bf_" + "z" * 30]}) == {"a": ["‹secret›"]}


def test_renderer_layout():
    out = io.StringIO()
    r = Renderer(out)
    for e in (ev.Thinking("plan"), ev.TextDelta("Hi"), ev.ToolStart("read_file", {"path": "a.py"}), ev.ToolEnd("read_file", True, "read 3 lines"),
              ev.Usage(1234, 56, None), ev.Done(text="Hi")):
        r.handle(e)
    assert out.getvalue() == '✻ plan\nHi\n⏺ read_file {"path": "a.py"}\n  ⎿ read 3 lines\n↑ 1.2k ↓ 56\n'
    assert "\033[" not in out.getvalue()                               # not a terminal → no colours


def test_meter_with_session_totals():
    class S:
        cost, cost_unknown = 0.34, True
    assert meter(12300, 800, 0.021, S()) == "↑ 12.3k ↓ 800 · $0.021 (session $0.340+?)"
