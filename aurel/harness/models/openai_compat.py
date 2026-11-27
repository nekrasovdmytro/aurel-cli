"""OpenAI Chat Completions with streaming (SSE): the workspace AI credit, OpenRouter, OpenAI, Ollama, LM Studio, any AUREL_AI_URL.

Turns the stream into events: answer text, reasoning ("thinking"), complete tool calls, usage (with `cost` when the service
reports it, e.g. the workspace or OpenRouter) and one final Done.
"""
from __future__ import annotations

import json
from typing import Iterator

from .. import events as ev
from . import http
from .base import ModelError, ModelInfo, Provider, explain

WIRE_KEYS = ("role", "content", "tool_calls", "tool_call_id", "name")      # what an OpenAI message may carry


class OpenAICompat(Provider):
    """One OpenAI-compatible endpoint: `base` like https://openrouter.ai/api/v1, `key` may be empty (Ollama)."""

    name = "openai"

    def __init__(self, info: ModelInfo, base: str, key: str = "", extra_headers: dict | None = None):
        super().__init__(info)
        self.base = base.rstrip("/")
        self.key = key
        self.extra_headers = extra_headers or {}

    def _headers(self) -> dict:
        h = {"User-Agent": "aurel-cli", **self.extra_headers}
        if self.key:
            h["Authorization"] = "Bearer " + self.key
        return h

    def stream(self, messages: list, tools: list, max_tokens: int = 8000) -> Iterator:
        body = {"model": self.model, "messages": [wire(m) for m in messages], "stream": True, "max_tokens": max_tokens,
                "stream_options": {"include_usage": True}}
        if tools:
            body["tools"] = tools
        try:
            resp = http.post(self.base + "/chat/completions", body, self._headers(), notice=self.notice)
        except ModelError as e:
            raise explain(self.kind, self.model, e) from None
        try:
            yield from self._read(resp)
        finally:
            resp.close()

    def _read(self, resp) -> Iterator:
        """Events from the SSE chunks; tool call pieces are joined by their index."""
        text, calls, usage = [], {}, None
        for chunk in http.sse(resp):
            if chunk.get("error"):
                raise ModelError(str((chunk["error"] or {}).get("message", chunk["error"]))[:300])
            if chunk.get("usage"):
                usage = chunk["usage"]
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                think = delta.get("reasoning_content") or delta.get("reasoning")
                if think:
                    yield ev.Thinking(think)
                if delta.get("content"):
                    text.append(delta["content"])
                    yield ev.TextDelta(delta["content"])
                for tc in delta.get("tool_calls") or []:
                    slot = calls.setdefault(tc.get("index", len(calls)), {"id": "", "name": "", "arguments": ""})
                    fn = tc.get("function") or {}
                    slot["id"] = tc.get("id") or slot["id"]
                    slot["name"] += fn.get("name") or ""
                    slot["arguments"] += fn.get("arguments") or ""
        done = [ev.ToolCall(c["id"] or f"call_{i}", c["name"], c["arguments"] or "{}") for i, c in sorted(calls.items())]
        for call in done:
            yield call
        if usage:
            yield ev.Usage(int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0), _cost(usage))
        yield ev.Done(text="".join(text), tool_calls=done)


def wire(msg: dict) -> dict:
    """A message without the extras other providers keep on it (e.g. Anthropic's thinking blocks)."""
    return {k: v for k, v in msg.items() if k in WIRE_KEYS}


def _cost(usage: dict):
    """USD the service says this call cost (workspace and OpenRouter send `cost`), else None."""
    try:
        return float(usage["cost"]) if usage.get("cost") is not None else None
    except (TypeError, ValueError):
        return None


def tool_spec(name: str, description: str, params: dict) -> dict:
    """One tool in the OpenAI `tools` format."""
    return {"type": "function", "function": {"name": name, "description": description, "parameters": params}}


def parse_args(arguments: str):
    """The tool arguments as a dict, or an error text the model can act on."""
    try:
        args = json.loads(arguments or "{}")
    except ValueError as e:
        return None, f"the arguments are not valid JSON ({e}); send a JSON object"
    if not isinstance(args, dict):
        return None, "the arguments must be a JSON object"
    return args, ""
