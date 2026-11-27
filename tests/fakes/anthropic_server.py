"""A local fake of Anthropic's Messages API (streaming SSE) and GET /v1/models, driven by a script of replies.

    srv = FakeAnthropic([{"thinking": "hm", "text": "hi"}, {"tool_calls": [{"name": "echo", "arguments": {"x": 1}}]}])
    srv.url → http://127.0.0.1:PORT (use as ANTHROPIC_BASE_URL)     srv.requests → every request (path, body, headers)

A reply may have: thinking (+ signature), text, tool_calls [{name, arguments dict, id?}], usage {input_tokens, output_tokens,
cache_read_input_tokens, …}, stop_reason, status + error (an HTTP error instead of a stream), stream_error (an `error` event
mid-stream), cut (close the connection after N events). When the script is used up, every call answers «ok».
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODELS = [{"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", "max_input_tokens": 1000000},
          {"id": "claude-haiku-4-5", "display_name": "Claude Haiku 4.5", "max_input_tokens": 200000}]


class FakeAnthropic:
    def __init__(self, script=None):
        self.script = list(script or [])
        self.requests: list = []
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"

    def add(self, *replies) -> None:
        self.script.extend(replies)

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def _handler(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _json(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                fake.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}})
                if self.headers.get("x-api-key") != "sk-ant-test":
                    return self._json(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
                self._json(200, {"data": MODELS, "has_more": False})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                fake.requests.append({"path": self.path, "body": body, "headers": {k.lower(): v for k, v in self.headers.items()}})
                reply = fake.script.pop(0) if fake.script else {"text": "ok"}
                if reply.get("status"):
                    return self._json(reply["status"], {"type": "error", "error": {"type": "x", "message": reply.get("error", "busy")}})
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("connection", "close")
                self.end_headers()
                try:
                    for n, chunk in enumerate(events(reply, body.get("model", ""))):
                        if reply.get("cut") is not None and n >= reply["cut"]:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                self.close_connection = True

        return H


def _ev(obj) -> bytes:
    return f"event: {obj['type']}\ndata: {json.dumps(obj)}\n\n".encode()


def events(reply: dict, model: str):
    """The SSE chunks of one scripted reply, shaped like the real API."""
    u = {"input_tokens": 100, "output_tokens": 1, **(reply.get("usage") or {})}
    yield _ev({"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "model": model,
                                                    "content": [], "usage": {k: v for k, v in u.items() if k != "output_tokens"}}})
    yield _ev({"type": "ping"})
    i = 0
    if reply.get("thinking") is not None:
        yield _ev({"type": "content_block_start", "index": i, "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
        yield _ev({"type": "content_block_delta", "index": i, "delta": {"type": "thinking_delta", "thinking": reply["thinking"]}})
        yield _ev({"type": "content_block_delta", "index": i, "delta": {"type": "signature_delta", "signature": reply.get("signature", "sig==")}})
        yield _ev({"type": "content_block_stop", "index": i})
        i += 1
    if reply.get("stream_error"):
        yield _ev({"type": "error", "error": {"type": "overloaded_error", "message": reply["stream_error"]}})
        return
    if reply.get("text"):
        yield _ev({"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}})
        for k in range(0, len(reply["text"]), 4):
            yield _ev({"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": reply["text"][k:k + 4]}})
        yield _ev({"type": "content_block_stop", "index": i})
        i += 1
    for n, tc in enumerate(reply.get("tool_calls") or []):
        args = json.dumps(tc.get("arguments", {}))
        yield _ev({"type": "content_block_start", "index": i,
                   "content_block": {"type": "tool_use", "id": tc.get("id", f"toolu_{n}"), "name": tc["name"], "input": {}}})
        half = len(args) // 2
        yield _ev({"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": args[:half]}})
        yield _ev({"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": args[half:]}})
        yield _ev({"type": "content_block_stop", "index": i})
        i += 1
    stop = reply.get("stop_reason") or ("tool_use" if reply.get("tool_calls") else "end_turn")
    yield _ev({"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": u["output_tokens"]}})
    yield _ev({"type": "message_stop"})
