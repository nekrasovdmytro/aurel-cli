"""The small events a model stream and the agent loop emit.

The REPL, `aurel -p`, `--json` and the tests are all consumers of the same events. Each event can turn itself into a plain dict
(`as_dict`) for JSON lines.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class TextDelta:
    """A piece of the answer text, as it streams."""
    text: str


@dataclass
class Thinking:
    """A piece of the model's reasoning (shown dim, never sent back as the answer)."""
    text: str


@dataclass
class ToolCall:
    """The model asks for a tool (the stream emits it once its arguments are complete)."""
    id: str
    name: str
    arguments: str


@dataclass
class ToolStart:
    """The loop is about to run a tool."""
    name: str
    args: dict
    preview: str = ""


@dataclass
class ToolEnd:
    """A tool finished; `summary` is the one line people see."""
    name: str
    ok: bool
    summary: str


@dataclass
class Usage:
    """Tokens (and the cost in USD when known) of one model call."""
    input: int = 0
    output: int = 0
    cost: float | None = None


@dataclass
class Notice:
    """Something the person should know (compacted, retrying, stopped, …)."""
    text: str
    level: str = "info"          # info | warn | error


@dataclass
class Done:
    """The turn (or one model call) is over. `stopped` = the person pressed Ctrl+C. `keep` = provider extras the loop stores on
    the assistant message (Anthropic: the exact content blocks, so thinking goes back unchanged)."""
    text: str = ""
    stopped: bool = False
    error: str = ""
    tool_calls: list = field(default_factory=list)
    keep: dict = field(default_factory=dict)


def as_dict(ev) -> dict:
    """{"type": "text_delta", …} for --json output."""
    name = "".join("_" + c.lower() if c.isupper() else c for c in type(ev).__name__).lstrip("_")
    return {"type": name, **asdict(ev)}


def drive(gen, handle) -> None:
    """Feed every event of `gen` to `handle`. Ctrl+C anywhere is passed into the generator, which ends the turn cleanly."""
    try:
        for ev in gen:
            handle(ev)
    except KeyboardInterrupt:
        try:
            handle(gen.throw(KeyboardInterrupt))
            for ev in gen:
                handle(ev)
        except (StopIteration, KeyboardInterrupt):
            gen.close()
