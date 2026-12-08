"""The two ways to work: GENERAL (a coding / terminal agent, like a harness) and WORKSPACE (see and set up your Aurel workspaces).

Both read and write files and run shell commands with the same permissions; workspace mode adds the workspace tools
(tools/wsadmin.py) and a short guide in the system prompt. Pick: `aurel --workspace` · `aurel --general` · /focus NAME in the REPL ·
`aurel config set focus workspace` for the default.
"""
from __future__ import annotations

from .tools import rag as rag_tools, wsadmin

GENERAL, WORKSPACE = "general", "workspace"
FOCI = (GENERAL, WORKSPACE)
NOTE = {GENERAL: "code and files in this folder, with your workspace's connection tools when one is connected",
        WORKSPACE: "see and set up your Aurel workspaces: agents, workflows, routines, approvals, tasks and cost — files too"}
LABEL = {GENERAL: "general", WORKSPACE: "workspace mode"}


def pick(cfg: dict, flag: str = "") -> str:
    v = flag or str(cfg.get("focus") or GENERAL)
    return v if v in FOCI else GENERAL


def apply(reg, focus: str, rag_collection: str | None = None) -> str:
    """Put the registry into this focus: workspace tools on or off, RAG tools on/off, the guide for the system prompt. Returns the focus."""
    focus = focus if focus in FOCI else GENERAL
    if rag_collection is not None:
        reg.rag_collection = str(rag_collection or "").strip()
    active_rag = str(getattr(reg, "rag_collection", "") or "").strip()
    if focus == WORKSPACE:
        wsadmin.attach(reg)
    else:
        wsadmin.detach(reg)
    if rag_tools.available(reg) and (focus == WORKSPACE or bool(active_rag)):
        rag_tools.attach(reg)
    else:
        rag_tools.detach(reg)
    reg.focus = focus
    return focus


def guide(reg) -> str:
    return wsadmin.GUIDE if getattr(reg, "focus", GENERAL) == WORKSPACE else ""
