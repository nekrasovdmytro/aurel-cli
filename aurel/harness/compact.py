"""Shrink a long conversation: the model summarises the old part, the recent messages stay as they are (DESIGN-0.2 §4.4).

Automatic at 75 % of the model's context window (and on /compact). The session file keeps everything; a "compact" line marks the cut.
If the summary call fails, the oldest tool results are shortened instead — compaction never fails a turn.
"""
from __future__ import annotations

import json

from . import events as ev

KEEP = 6                  # recent messages kept word for word
THRESHOLD = 0.75
SUMMARY_HEAD = "[Summary of the earlier conversation, written by aurel to save space]\n"
PROMPT = """Summarise the conversation below so the work can continue without it. Write plain notes with these headings:
Goal · Decisions made · Files read or changed (paths) · Commands run and what they showed · Workspace drafts waiting for ✅ ·
Open todos / next step. Keep exact names, paths, numbers and error texts. Max ~400 words. Do not add anything that is not in it."""


def estimate(history: list) -> int:
    """Rough tokens of a history when the provider hasn't told us (characters / 4)."""
    return sum(len(json.dumps(m, ensure_ascii=False)) for m in history) // 4


def needed(session, context: int) -> bool:
    """True when the conversation fills 75 % of the context window."""
    used = session.last_input or estimate(session.history)
    return used >= context * THRESHOLD and cut_at(session.history) > 0


def cut_at(history: list, keep: int = KEEP) -> int:
    """Where the kept part starts: the last user message at or before len-keep (so no tool result loses its call). 0 = nothing to do."""
    for i in range(len(history) - keep, 0, -1):
        if history[i].get("role") == "user":
            return i
    return 0


def transcript(msgs: list, limit: int = 60_000) -> str:
    """The old messages as readable text for the summary call (long tool results cut, oldest part dropped past `limit`)."""
    lines = []
    for m in msgs:
        role, content = m.get("role", "?"), m.get("content") or ""
        if role == "tool":
            content = content[:2000] + ("…" if len(content) > 2000 else "")
        lines.append(f"[{role}] {content}")
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") or {}
            lines.append(f"[{role} calls {fn.get('name')}] {str(fn.get('arguments'))[:500]}")
    text = "\n".join(lines)
    return text[-limit:]


def summarize(provider, msgs: list, focus: str = "") -> str:
    """Ask the model for the summary (no tools). Raises on failure."""
    ask = PROMPT + (f"\nPay special attention to: {focus}" if focus else "")
    out = []
    for e in provider.stream([{"role": "system", "content": ask}, {"role": "user", "content": transcript(msgs)}], [], max_tokens=2000):
        if isinstance(e, ev.Done):
            out = [e.text]
    text = "".join(out).strip()
    if not text:
        raise ValueError("the model sent an empty summary")
    return text


def compact(session, provider, focus: str = "") -> ev.Notice:
    """Compact the session now. Returns a notice for the person."""
    cut = cut_at(session.history)
    if cut <= 0:
        return ev.Notice("nothing to compact yet")
    try:
        summary = summarize(provider, session.history[:cut], focus)
    except Exception as e:                       # noqa: BLE001 — any failure falls back to shortening
        n = shorten_tool_results(session.history[:cut])
        return ev.Notice(f"summary failed ({str(e)[:120]}); shortened {n} old tool result(s) instead", "warn")
    session.compacted({"role": "user", "content": SUMMARY_HEAD + summary}, cut)
    return ev.Notice(f"compacted: {cut} older message(s) → a summary")


def shorten_tool_results(msgs: list, size: int = 400) -> int:
    """Cut long tool results in place; how many were cut."""
    n = 0
    for m in msgs:
        if m.get("role") == "tool" and len(m.get("content") or "") > size:
            m["content"] = m["content"][:size] + "\n…(shortened to save space)"
            n += 1
    return n
