"""Save, load and list conversations: ~/.aurel/sessions/<YYYYMMDD-HHMMSS>-<id>.jsonl (folder 700, files 600).

One JSON object per line, written as it happens (a crash loses nothing):
  {"t": "meta", "cwd", "model", "started"}   first line; a later meta line records a /model switch
  {"t": "msg", "msg": {…}}                   one chat message (secrets masked)
  {"t": "usage", "input", "output", "cost"}  one model call
  {"t": "compact", "summary": {…}, "dropped": N}   the first N messages of the history were replaced by the summary message
Loading replays the lines, so a resumed session has exactly the history the model saw last.
"""
from __future__ import annotations

import json
import os
import secrets as _random
import time
from pathlib import Path

from . import paths
from .secrets import mask_obj


class Session:
    """One conversation: the history the model sees, the token/cost totals, and its file."""

    def __init__(self, path: Path, cwd: str = "", model: str = ""):
        self.path = path
        self.id = path.stem
        self.cwd = cwd
        self.model = model
        self.history: list = []
        self.tokens_in = self.tokens_out = 0
        self.cost = 0.0
        self.cost_unknown = False
        self.last_input = 0          # prompt tokens of the latest call ≈ how full the context is

    # ── writing ──
    def _write(self, obj: dict) -> None:
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(mask_obj(obj), ensure_ascii=False) + "\n")

    def add(self, msg: dict) -> None:
        """Append a message to the history and the file."""
        self.history.append(msg)
        self._write({"t": "msg", "msg": msg})

    def set_model(self, model: str) -> None:
        """Remember a /model switch."""
        self.model = model
        self._write({"t": "meta", "cwd": self.cwd, "model": model, "started": self.started_at()})

    def usage(self, tokens_in: int, tokens_out: int, cost) -> None:
        """Count one model call."""
        self._count(tokens_in, tokens_out, cost)
        self._write({"t": "usage", "input": tokens_in, "output": tokens_out, "cost": cost})

    def compacted(self, summary: dict, dropped: int) -> None:
        """Replace the first `dropped` messages by the summary message (the file keeps everything)."""
        self.history = [summary] + self.history[dropped:]
        self.last_input = 0
        self._write({"t": "compact", "summary": summary, "dropped": dropped})

    def _count(self, tokens_in: int, tokens_out: int, cost) -> None:
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
        self.last_input = tokens_in + tokens_out
        if cost is None:
            self.cost_unknown = True
        else:
            self.cost += cost

    def started_at(self) -> str:
        """The start time from the file name (YYYYMMDD-HHMMSS)."""
        return self.id[:15]


def new(cwd: str, model: str) -> Session:
    """A fresh session file for this folder."""
    folder = paths.ensure(paths.sessions())
    sid = time.strftime("%Y%m%d-%H%M%S") + "-" + _random.token_hex(3)
    s = Session(folder / f"{sid}.jsonl", cwd, model)
    s._write({"t": "meta", "cwd": cwd, "model": model, "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    return s


def load(path: Path) -> Session:
    """Replay a session file."""
    s = Session(path)
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        t = obj.get("t")
        if t == "meta":
            s.cwd, s.model = obj.get("cwd") or s.cwd, obj.get("model") or s.model
        elif t == "msg":
            s.history.append(obj["msg"])
        elif t == "usage":
            s._count(int(obj.get("input") or 0), int(obj.get("output") or 0), obj.get("cost"))
        elif t == "compact":
            s.history = [obj["summary"]] + s.history[int(obj.get("dropped") or 0):]
            s.last_input = 0
    return s


def listing(cwd: str = "") -> list:
    """Saved sessions with at least one message, most recently used first; those of `cwd` come before the others.
    Items: {"id", "path", "cwd", "model", "title"}."""
    folder = paths.sessions()
    items = []
    files = folder.glob("*.jsonl") if folder.is_dir() else []
    for p in sorted(files, key=lambda f: (f.stat().st_mtime_ns, f.name), reverse=True):
        meta, title = _peek(p)
        if title is None:
            continue
        items.append({"id": p.stem, "path": p, "cwd": meta.get("cwd", ""), "model": meta.get("model", ""), "title": title})
    return sorted(items, key=lambda x: x["cwd"] != cwd)          # stable: keeps newest-first inside each group


def _peek(p: Path) -> tuple:
    """(first meta line, first user text) of a session file, read lazily. title None = no message yet."""
    meta, title = {}, None
    try:
        with p.open(encoding="utf-8") as f:
            for i, line in enumerate(f):
                obj = json.loads(line)
                if obj.get("t") == "meta" and not meta:
                    meta = obj
                if obj.get("t") == "msg" and obj["msg"].get("role") == "user" and isinstance(obj["msg"].get("content"), str):
                    text = obj["msg"]["content"].strip()
                    title = text.splitlines()[0][:70] if text else ""
                    break
                if i > 400:
                    break
    except (OSError, ValueError, KeyError):
        pass
    return meta, title


def find(ref: str, cwd: str = "") -> Path | None:
    """A session by id (or a unique prefix / its number in listing()), or the latest of `cwd` when ref is ''."""
    items = listing(cwd)
    if not ref:
        mine = [x for x in items if x["cwd"] == cwd]
        return mine[0]["path"] if mine else None
    if ref.isdigit() and 0 < int(ref) <= len(items) and len(ref) < 4:
        return items[int(ref) - 1]["path"]
    hits = [x for x in items if x["id"] == ref or x["id"].startswith(ref) or x["id"].endswith(ref)]
    return hits[0]["path"] if len(hits) == 1 else None
