"""Tool, ToolResult and ToolContext — the three shapes every tool uses (DESIGN-0.2 §5).

A tool's `run(args, ctx)` never raises on purpose: errors are results (ok=False) the model can read and fix.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

KINDS = ("read", "write", "exec", "net", "workspace")


@dataclass
class ToolResult:
    """What a tool gives back: `text` goes to the model, `summary` is the one line people see."""
    ok: bool
    text: str
    summary: str = ""
    data: Optional[dict] = None


@dataclass
class ToolContext:
    """What a tool may know about the session it runs in."""
    root: Path                                  # the project folder
    session_id: str = ""
    state: dict = field(default_factory=dict)   # per-session scratch space (files read, todo list, …)
    sandbox: Optional[object] = None            # sandbox.Sandbox for shell (None = run commands as they are)


@dataclass
class Tool:
    """One tool: its name people see, a short description and a JSON schema for the model, and how to run it."""
    name: str
    description: str
    params: dict
    kind: str
    run: Callable[[dict, ToolContext], ToolResult]
    preview: Optional[Callable[[dict], str]] = None
    target: Optional[Callable[[dict], str]] = None


def check_args(args: dict, schema: dict) -> str:
    """'' when the arguments fit the schema's required fields and simple types, else what is wrong (in words for the model)."""
    props = schema.get("properties") or {}
    missing = [k for k in schema.get("required") or [] if k not in args]
    if missing:
        return "missing argument(s): " + ", ".join(missing)
    types = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict, "array": list}
    for k, v in args.items():
        want = types.get((props.get(k) or {}).get("type", ""))
        if want and (not isinstance(v, want) or (want is int and isinstance(v, bool))):
            return f"argument «{k}» must be a {props[k]['type']}"
    return ""
