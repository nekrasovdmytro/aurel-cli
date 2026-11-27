"""todo: the AI's own task list for the current job, kept for the session and shown to the person.

The AI always sends the whole list; each item is {"text", "status": "pending" | "in_progress" | "done"}.
"""
from __future__ import annotations

from .base import Tool, ToolResult

MARKS = {"pending": "☐", "in_progress": "◐", "done": "☑"}
MAX_ITEMS = 50


def render(items: list) -> str:
    return "\n".join(f"{MARKS[i['status']]} {i['text']}" for i in items) or "(empty list)"


def run(args: dict, ctx) -> ToolResult:
    items = []
    for raw in args["items"][:MAX_ITEMS]:
        if not isinstance(raw, dict) or not str(raw.get("text") or "").strip():
            return ToolResult(False, 'every item needs {"text": "…", "status": "pending|in_progress|done"}', "✗ bad item")
        status = raw.get("status") or "pending"
        if status not in MARKS:
            return ToolResult(False, f"status «{status}» — use pending, in_progress or done", "✗ bad status")
        items.append({"text": str(raw["text"]).strip()[:200], "status": status})
    ctx.state["todo"] = items
    done = sum(1 for i in items if i["status"] == "done")
    return ToolResult(True, render(items), f"todo: {done}/{len(items)} done", {"todo": items})


def todo_tool() -> Tool:
    return Tool("todo", "Keep a short task list for multi-step work: send the WHOLE list every time, mark one item in_progress "
                "while you work on it and done when it is finished.",
                {"type": "object", "required": ["items"], "properties": {"items": {"type": "array", "items": {
                    "type": "object", "required": ["text", "status"], "properties": {
                        "text": {"type": "string"}, "status": {"type": "string", "enum": list(MARKS)}}}}}},
                "read", run)
