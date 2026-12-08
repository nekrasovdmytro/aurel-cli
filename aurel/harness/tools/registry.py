"""Which tools exist in a session, and their wire names.

Providers only accept names like ^[a-zA-Z0-9_-]{1,64}$, so a dotted name ("ws.gmail.gmail_send") goes on the wire as
"ws__gmail__gmail_send"; names longer than 64 characters get a short hash suffix. Everything people see uses the dotted name.
BUILTIN lists the factories of the built-in tools; the workspace's tools are added by workspace.attach() (with a `loader` for
tools of a big catalog that aren't loaded yet, and `extra` = the connection index for the system prompt).
"""
from __future__ import annotations

import hashlib
import re

from . import files, shell, todo, web
from .base import Tool

BUILTIN = [files.read_file_tool, files.list_dir_tool, files.glob_tool, files.grep_tool, files.edit_file_tool,
           files.write_file_tool, shell.shell_tool, web.fetch_url_tool, todo.todo_tool]
WIRE_OK = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def wire_name(name: str) -> str:
    """The provider-safe form of a tool name."""
    w = re.sub(r"[^a-zA-Z0-9_-]", "_", name.replace(".", "__"))
    if len(w) > 64:
        w = w[:55] + "_" + hashlib.sha256(name.encode()).hexdigest()[:8]
    return w


class Registry:
    """The tools of one session: look up by dotted or wire name, and the schemas to send to the model."""

    def __init__(self, tools: list | None = None):
        self.tools: dict = {}
        self.wire: dict = {}
        self.loader = None          # name → Tool | None, for tools that exist but aren't loaded yet
        self.extra = ""             # text for the system prompt (the workspace's connection index)
        self.workspace = None       # tools.workspace.Workspace when one is connected
        self.rag_collection = ""    # pinned RAG collection (--rag / rag use)
        for t in tools if tools is not None else [f() for f in BUILTIN]:
            self.add(t)

    def add(self, tool: Tool) -> None:
        """Add (or replace) a tool."""
        self.tools[tool.name] = tool
        self.wire[wire_name(tool.name)] = tool.name

    def drop(self, prefix: str) -> None:
        """Remove every tool whose name starts with the prefix (before a workspace refresh)."""
        for name in [n for n in self.tools if n.startswith(prefix)]:
            del self.tools[name]
        self.wire = {w: n for w, n in self.wire.items() if n in self.tools}

    def get(self, name: str):
        """The tool for a dotted or wire name (loaded on the fly when the loader knows it), or None."""
        tool = self.tools.get(name) or self.tools.get(self.wire.get(name, ""))
        if tool is None and self.loader:
            tool = self.loader(name)
            if tool:
                self.add(tool)
        return tool

    def names(self) -> list:
        """Dotted names, sorted."""
        return sorted(self.tools)

    def schemas(self) -> list:
        """The tools in the OpenAI `tools` format, with wire names."""
        return [{"type": "function", "function": {"name": wire_name(t.name), "description": t.description, "parameters": t.params}}
                for t in self.tools.values()]
