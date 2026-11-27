"""The Provider interface and the internal message format.

Messages are OpenAI Chat Completions dicts: {"role": "system|user|assistant|tool", "content": …, "tool_calls": […], "tool_call_id": …}.
A provider streams events.TextDelta / Thinking / ToolCall / Usage and ends with exactly one events.Done.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

DEFAULT_CONTEXT = 32000


@dataclass
class ModelInfo:
    """What the harness knows about a model."""
    id: str                         # "provider:model" as people type it
    context: int = DEFAULT_CONTEXT  # tokens
    price_in: float | None = None   # USD per 1M input tokens
    price_out: float | None = None  # USD per 1M output tokens


class ModelError(Exception):
    """A model call failed in a way the person should read (the text never contains a key). `status` = HTTP code, 0 = no answer."""

    def __init__(self, text: str, status: int = 0):
        super().__init__(text)
        self.status = status


class Provider:
    """Talks to one AI service. Subclasses implement stream()."""

    name = "base"

    def __init__(self, info: ModelInfo):
        self.info = info
        self.notice = None                     # set by the loop: callable(text) for «retrying …»

    @property
    def kind(self) -> str:
        """The provider prefix: workspace, anthropic, openrouter, openai, ollama, lmstudio or custom."""
        return self.info.id.split(":", 1)[0]

    @property
    def model(self) -> str:
        """The model id without the provider prefix (what goes on the wire)."""
        return self.info.id.split(":", 1)[1] if ":" in self.info.id else self.info.id

    def stream(self, messages: list, tools: list, max_tokens: int = 8000) -> Iterator:
        """Yield events for one call. `tools` are OpenAI function specs ({"type": "function", "function": {…}})."""
        raise NotImplementedError


KEY_HINT = {"workspace": "run `aurel login <workspace URL>` again with a key that has «🧠 AI from the workspace» ticked",
            "custom": "check AUREL_AI_KEY"}


def explain(kind: str, model: str, e: ModelError) -> ModelError:
    """The same error in words that say what to do next. The service's own message stays at the end (it never holds the key)."""
    s, said = e.status, str(e)
    if s == 401 or (s == 403 and kind != "workspace"):
        text = f"the key for {kind} was not accepted — " + KEY_HINT.get(kind, f"aurel keys set {kind}")
    elif s == 403:
        text = ("this workspace key may not use the workspace's AI, or the model isn't offered — tick «🧠 AI from the workspace» "
                "on the key in the panel (🔑 API), and see `aurel models workspace`")
    elif s == 402:
        text = ("the workspace's AI budget for this key is used up for today (or the AI credit is empty) — raise «Daily budget» "
                "on the key in the panel (🔑 API) or top up the credit" if kind == "workspace"
                else f"{kind} says the account is out of credit — top it up, or /model another provider")
    elif s == 404 and kind in ("ollama", "lmstudio"):
        text = f"model «{model}» is not installed in {kind}" + (f" — ollama pull {model}" if kind == "ollama" else "")
    elif s == 404:
        text = f"{kind} doesn't know the model «{model}» — `aurel models {kind}` lists the right names"
    elif s == 429:
        text = f"{kind} keeps saying «too many requests» — wait a minute, then send your message again"
    elif s in (500, 502, 503, 504, 529):
        text = f"{kind} is having trouble right now — try again shortly, or /model another provider"
    else:
        return e
    return ModelError(f"{text} ({said})", s)
