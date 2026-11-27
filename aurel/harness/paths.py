"""Where things live: ~/.aurel (or $AUREL_HOME) and the project root of the current folder.

Computed on every call (not at import time), so tests can point AUREL_HOME at a temp folder.
"""
from __future__ import annotations

import os
from pathlib import Path


def home() -> Path:
    """~/.aurel, or $AUREL_HOME when set."""
    return Path(os.environ.get("AUREL_HOME") or Path.home() / ".aurel")


def ensure(folder: Path) -> Path:
    """Create a private folder (mode 700) if it is missing and return it."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def sessions() -> Path:
    """Saved conversations: one .jsonl file each."""
    return home() / "sessions"


def history_file() -> Path:
    """What was typed at the REPL prompt (for the up arrow)."""
    return home() / "history"


def project_root(start: Path | None = None) -> Path:
    """The git root above the folder, or the folder itself when it is not in a git repository."""
    here = (start or Path.cwd()).resolve()
    for p in (here, *here.parents):
        if (p / ".git").exists():
            return p
    return here


def git_branch(root: Path) -> str:
    """The checked-out branch name, read from .git/HEAD ('' when unknown)."""
    try:
        head = (root / ".git" / "HEAD").read_text().strip()
    except OSError:
        return ""
    return head.rsplit("/", 1)[-1] if head.startswith("ref:") else head[:8]
