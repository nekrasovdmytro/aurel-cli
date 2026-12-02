"""AUREL.md project memory: notes the person keeps for the agent, added to the system prompt.

Read in this order: ~/.aurel/AUREL.md (personal), the project's AUREL.md (git root), then the current folder's AUREL.md when it is a
sub-folder of the project. Max 20 KB each. A project file is context, not authority: it can't change permissions or approve anything.
"""
from __future__ import annotations

from pathlib import Path

from . import paths

MAX_BYTES = 20_000
NAME = "AUREL.md"


def files(cwd: Path | None = None) -> list:
    """The AUREL.md files that exist, in the order they are read."""
    cwd = (cwd or Path.cwd()).resolve()
    root = paths.project_root(cwd)
    found = []
    for p in (paths.home() / NAME, root / NAME, cwd / NAME):
        if p.is_file() and p.resolve() not in [f.resolve() for f in found]:
            found.append(p)
    return found


def read(p: Path) -> str:
    """The file's text, cut at MAX_BYTES (with a note when cut)."""
    raw = p.read_bytes()
    text = raw[:MAX_BYTES].decode("utf-8", errors="replace")
    return text + ("\n…(cut: the file is longer than 20 KB)" if len(raw) > MAX_BYTES else "")


def block(cwd: Path | None = None) -> str:
    """All AUREL.md files as one block for the system prompt ('' when there are none)."""
    parts = []
    for p in files(cwd):
        try:
            parts.append(f"## {p}\n{read(p).strip()}")
        except OSError:
            continue
    return "\n\n".join(parts)


def append(p: Path, note: str) -> Path:
    """Add one note as a `- …` line at the end of the file (created when missing; secrets never written)."""
    from .secrets import mask
    p.parent.mkdir(parents=True, exist_ok=True)
    old = p.read_text(encoding="utf-8") if p.is_file() else ""
    lead = "" if not old or old.endswith("\n") else "\n"
    with open(p, "a", encoding="utf-8") as f:
        f.write(lead + "- " + mask(" ".join(note.split())) + "\n")
    return p
