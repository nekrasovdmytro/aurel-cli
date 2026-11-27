"""A local fake AI service speaking OpenAI Chat Completions with streaming (SSE), driven by a script of replies.

    srv = FakeModel([{"text": "hi"}, {"tool_calls": [{"name": "echo", "arguments": {"x": 1}}]}, {"status": 429}])
    srv.url   → http://127.0.0.1:PORT/v1     srv.requests → every request body (and headers)
    GET /v1/models → srv.models

A reply may have: text, thinking, tool_calls [{name, arguments (dict or str), id?}], usage {prompt_tokens, completion_tokens, cost},
status + error (an HTTP error instead of a stream), retry_after, delay (seconds between chunks), raw (bytes sent as they are).
When the script is used up, every call answers «ok».
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeModel:
    def __init__(self, script=None):
        self.script = list(script or [])
        self.requests: list = []
        self.models = ["fake"]                  # GET /v1/models answers these ids
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}/v1"

    def add(self, *replies) -> None:
        self.script.extend(replies)

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def _next(self) -> dict:
        return self.script.pop(0) if self.script else {"text": "ok", "usage": {"prompt_tokens": 10, "completion_tokens": 2}}

    def _handler(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                b = json.dumps({"object": "list", "data": [{"id": m} for m in fake.models]}).encode()
                self.send_response(200 if self.path.endswith("/models") else 404)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                fake.requests.append({"path": self.path, "body": body, "auth": self.headers.get("authorization")})
                reply = fake._next()
                if reply.get("status"):
                    return self._error(reply)
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("connection", "close")
                self.end_headers()
                try:
                    for chunk in chunks(reply):
                        self.wfile.write(chunk)
                        self.wfile.flush()
                        if reply.get("delay"):
                            time.sleep(reply["delay"])
                except (BrokenPipeError, ConnectionResetError):
                    pass
                self.close_connection = True

            def _error(self, reply):
                b = json.dumps({"error": {"message": reply.get("error", "busy")}}).encode()
                self.send_response(reply["status"])
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(b)))
                if reply.get("retry_after") is not None:
                    self.send_header("retry-after", str(reply["retry_after"]))
                self.end_headers()
                self.wfile.write(b)

        return H


def _data(obj) -> bytes:
    return b"data: " + json.dumps(obj).encode() + b"\n\n"


def chunks(reply: dict):
    """The SSE byte chunks for one scripted reply."""
    if reply.get("raw") is not None:
        yield reply["raw"]
        return
    if reply.get("thinking"):
        yield _data({"choices": [{"index": 0, "delta": {"reasoning_content": reply["thinking"]}}]})
    text = reply.get("text", "")
    for i in range(0, len(text), 5):
        yield _data({"choices": [{"index": 0, "delta": {"content": text[i:i + 5]}}]})
    for n, tc in enumerate(reply.get("tool_calls") or []):
        args = tc.get("arguments", {})
        args = args if isinstance(args, str) else json.dumps(args)
        half = len(args) // 2                       # arguments arrive in two pieces, like real streams
        yield _data({"choices": [{"index": 0, "delta": {"tool_calls": [
            {"index": n, "id": tc.get("id", f"call_{n}"), "type": "function", "function": {"name": tc["name"], "arguments": args[:half]}}]}}]})
        yield _data({"choices": [{"index": 0, "delta": {"tool_calls": [{"index": n, "function": {"arguments": args[half:]}}]}}]})
    yield _data({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if reply.get("tool_calls") else "stop"}]})
    if reply.get("usage"):
        yield _data({"choices": [], "usage": reply["usage"]})
    yield b"data: [DONE]\n\n"
