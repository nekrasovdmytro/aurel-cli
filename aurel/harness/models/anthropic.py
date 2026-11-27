"""Anthropic's own Messages API (https://api.anthropic.com/v1/messages) with streaming — for `anthropic:<model>` and ANTHROPIC_API_KEY.

The harness speaks OpenAI Chat Completions inside (base.py); this module converts both ways:
  system messages        → the top-level `system` text
  assistant + tool_calls → `text` + `tool_use` blocks          tool messages → one user message of `tool_result` blocks
Thinking: current models think on their own ("adaptive"); the readable summary is shown dim. Every answer's exact content blocks
(thinking with its signature included) are kept on the assistant message under "anthropic" and sent back unchanged to the same
model — the API requires that. If the API still refuses them (it does after the system prompt changed, e.g. a new day), they are
left out once and the call is repeated.
"""
from __future__ import annotations

import json
import os
import re
from typing import Iterator

from .. import events as ev
from . import http
from .base import ModelError, ModelInfo, Provider, explain

BASE = "https://api.anthropic.com"
VERSION = "2023-06-01"
ADAPTIVE = re.compile(r"claude-(fable|mythos|opus-5|sonnet-5|opus-4-[678]|sonnet-4-6)")   # models with adaptive thinking
MIN_TOKENS = 16000                       # thinking counts towards max_tokens; a small cap would cut answers short
ID_OK = re.compile(r"[^a-zA-Z0-9_-]")


class Anthropic(Provider):
    """One Anthropic API key. `base` may point elsewhere (ANTHROPIC_BASE_URL: a proxy, or the tests' fake server)."""

    name = "anthropic"

    def __init__(self, info: ModelInfo, key: str, base: str = "", effort: str = ""):
        super().__init__(info)
        self.key = key
        self.base = (base or os.environ.get("ANTHROPIC_BASE_URL") or BASE).rstrip("/")
        self.effort = effort
        self.no_replay = 0                   # messages before this index go out without their thinking blocks

    def headers(self) -> dict:
        return {"x-api-key": self.key, "anthropic-version": VERSION, "User-Agent": "aurel-cli"}

    def body(self, messages: list, tools: list, max_tokens: int) -> dict:
        """The request body for /v1/messages."""
        system, msgs = convert(messages, self.model, self.no_replay)
        adaptive = bool(ADAPTIVE.search(self.model))
        body = {"model": self.model, "max_tokens": max(max_tokens, MIN_TOKENS) if adaptive else max_tokens, "messages": msgs,
                "stream": True, "cache_control": {"type": "ephemeral"}}
        if system:
            body["system"] = system
        if tools:
            body["tools"] = [tool(t) for t in tools]
        if adaptive:
            body["thinking"] = {"type": "adaptive", "display": "summarized"}
            if self.effort:
                body["output_config"] = {"effort": self.effort}
        return body

    def stream(self, messages: list, tools: list, max_tokens: int = 8000) -> Iterator:
        url = self.base + "/v1/messages"
        try:
            resp = http.post(url, self.body(messages, tools, max_tokens), self.headers(), notice=self.notice)
        except ModelError as e:
            if not (e.status == 400 and "thinking" in str(e).lower() and self.no_replay < len(messages)):
                raise explain(self.kind, self.model, e) from None
            self.no_replay = len(messages)                     # the saved thinking no longer fits: answer without it
            try:
                resp = http.post(url, self.body(messages, tools, max_tokens), self.headers(), notice=self.notice)
            except ModelError as e2:
                raise explain(self.kind, self.model, e2) from None
        try:
            yield from self.read(resp)
        finally:
            resp.close()

    def read(self, resp) -> Iterator:
        """Events from the SSE stream; the finished content blocks are kept for the next call."""
        blocks: dict = {}
        tin = tout = cache_w = cache_r = 0
        stop = ""
        for e in http.sse(resp):
            t = e.get("type")
            if t == "error":
                raise ModelError(str((e.get("error") or {}).get("message") or e)[:300])
            if t == "message_start":
                u = (e.get("message") or {}).get("usage") or {}
                tin = int(u.get("input_tokens") or 0)
                cache_w, cache_r = int(u.get("cache_creation_input_tokens") or 0), int(u.get("cache_read_input_tokens") or 0)
                tout = int(u.get("output_tokens") or 0)
            elif t == "content_block_start":
                b = dict(e.get("content_block") or {})
                if b.get("type") == "tool_use":
                    b["_json"] = ""
                blocks[e.get("index", len(blocks))] = b
            elif t == "content_block_delta":
                yield from self._delta(blocks.get(e.get("index")), e.get("delta") or {})
            elif t == "message_delta":
                stop = (e.get("delta") or {}).get("stop_reason") or stop
                tout = int((e.get("usage") or {}).get("output_tokens") or tout)
        content = [finish(b) for _, b in sorted(blocks.items())]
        text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
        if stop == "refusal":
            note = "\n(the model declined to answer this)"
            text += note
            yield ev.TextDelta(note)
        calls = [ev.ToolCall(b["id"], b["name"], json.dumps(b.get("input") or {})) for b in content if b.get("type") == "tool_use"]
        yield from calls
        yield ev.Usage(tin + cache_w + cache_r, tout, self._cost(tin, cache_w, cache_r, tout))
        yield ev.Done(text=text, tool_calls=calls, keep={"anthropic": {"model": self.model, "content": content}})

    @staticmethod
    def _delta(block, d: dict) -> Iterator:
        """Add one delta to its block; show text and thinking as they arrive."""
        if block is None:
            return
        kind = d.get("type")
        if kind == "text_delta":
            block["text"] = block.get("text", "") + d.get("text", "")
            yield ev.TextDelta(d.get("text", ""))
        elif kind == "thinking_delta":
            block["thinking"] = block.get("thinking", "") + d.get("thinking", "")
            if d.get("thinking"):
                yield ev.Thinking(d["thinking"])
        elif kind == "signature_delta":
            block["signature"] = block.get("signature", "") + d.get("signature", "")
        elif kind == "input_json_delta":
            block["_json"] = block.get("_json", "") + d.get("partial_json", "")

    def _cost(self, tin: int, cache_w: int, cache_r: int, tout: int):
        """USD from the price list: cache writes cost 1.25×, cache reads 0.1× the input price. None when the price is unknown."""
        pin, pout = self.info.price_in, self.info.price_out
        if pin is None or pout is None:
            return None
        return ((tin + cache_w * 1.25 + cache_r * 0.1) * pin + tout * pout) / 1_000_000


def finish(b: dict) -> dict:
    """A streamed block as the API wants it back: tool_use with its parsed input, no helper fields."""
    if b.get("type") == "tool_use":
        raw = b.pop("_json", "")
        try:
            b["input"] = json.loads(raw) if raw else (b.get("input") or {})
        except ValueError:
            b["input"] = {"_unparsed": raw}            # cut off mid-way (max_tokens): the loop reports bad arguments
    return b


def tool(spec: dict) -> dict:
    """An OpenAI function spec → an Anthropic tool."""
    fn = spec.get("function") or spec
    return {"name": fn["name"], "description": fn.get("description", ""),
            "input_schema": fn.get("parameters") or {"type": "object", "properties": {}}}


def convert(messages: list, model: str, no_replay: int = 0) -> tuple:
    """(system text, Anthropic messages) from the harness's OpenAI-style history."""
    system, out = [], []
    for i, m in enumerate(messages):
        role = m.get("role")
        if role == "system":
            system.append(str(m.get("content") or ""))
        elif role == "assistant":
            _add(out, "assistant", assistant_blocks(m, model, keep_thinking=i >= no_replay))
        elif role == "tool":
            _add(out, "user", [{"type": "tool_result", "tool_use_id": safe_id(m.get("tool_call_id")),
                                "content": str(m.get("content") or "(empty)")}])
        else:
            _add(out, "user", [{"type": "text", "text": text_of(m.get("content")) or "(empty)"}])
    return "\n\n".join(s for s in system if s), out


def assistant_blocks(m: dict, model: str, keep_thinking: bool = True) -> list:
    """The assistant turn as blocks: the saved exact blocks when this same model wrote them, else text + tool_use."""
    saved = m.get("anthropic") or {}
    if saved.get("model") == model and saved.get("content"):
        blocks = [b for b in saved["content"] if keep_thinking or b.get("type") not in ("thinking", "redacted_thinking")]
        if blocks:
            return blocks
    blocks = []
    if text_of(m.get("content")):
        blocks.append({"type": "text", "text": text_of(m.get("content"))})
    for c in m.get("tool_calls") or []:
        fn = c.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except ValueError:
            args = {}
        blocks.append({"type": "tool_use", "id": safe_id(c.get("id")), "name": fn.get("name", ""),
                       "input": args if isinstance(args, dict) else {}})
    return blocks or [{"type": "text", "text": "(no answer)"}]


def _add(out: list, role: str, blocks: list) -> None:
    """Append blocks; consecutive messages of one role become one message (tool results go first in a user turn)."""
    if out and out[-1]["role"] == role:
        out[-1]["content"].extend(blocks)
    else:
        out.append({"role": role, "content": list(blocks)})


def text_of(content) -> str:
    """Plain text of an OpenAI content (a string or a list of parts)."""
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return str(content or "")


def safe_id(x) -> str:
    """Tool call ids from other providers may hold characters Anthropic refuses."""
    return ID_OK.sub("_", str(x or "call")) or "call"


def models(key: str, base: str = "") -> list:
    """[(id, context tokens)] from GET /v1/models."""
    root = (base or os.environ.get("ANTHROPIC_BASE_URL") or BASE).rstrip("/")
    data = http.get_json(root + "/v1/models?limit=100", {"x-api-key": key, "anthropic-version": VERSION})
    return [(m["id"], int(m.get("max_input_tokens") or 0)) for m in data.get("data") or [] if isinstance(m, dict) and m.get("id")]
