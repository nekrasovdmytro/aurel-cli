"""What the REPL's menu offers while you type: slash commands, their arguments, and @files of the project.

`Completer(app)(text, pos)` → (start, [lineedit.Item]) or None. It never waits for the network: model names and the workspace's
agents are loaded once in a background thread, and until then the menu shows what is already known.
"""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

from .lineedit import Item

SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache", ".tox", ".idea", "dist", "build"}
MAX_FILES = 5000
MAX_ITEMS = 50
FILES_TTL = 30.0
MENTION = re.compile(r"(?:^|(?<=\s))@([^\s@]*)$")


def subsequence(q: str, s: str) -> bool:
    it = iter(s)
    return all(c in it for c in q)


def rank(query: str, names: list, key=lambda x: x) -> list:
    """The names that match: exactly first, then those starting with the query, containing it, then fuzzy (letters in order)."""
    q = query.lower()
    if not q:
        return list(names)
    exact, first, inside, fuzzy = [], [], [], []
    for n in names:
        k = key(n).lower()
        (exact if k == q else first if k.startswith(q) else inside if q in k else fuzzy if subsequence(q, k) else []).append(n)
    return exact + first + inside + fuzzy


def list_files(root: Path, limit: int = MAX_FILES) -> list:
    """Project paths (folders end with /), relative, skipping .git, dependency and cache folders. At most `limit`."""
    out = []
    root = Path(root)
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.endswith(".egg-info"))
        rel = Path(folder).relative_to(root).as_posix()
        base = "" if rel == "." else rel + "/"
        out.extend(base + d + "/" for d in dirs)
        out.extend(base + f for f in sorted(files) if f != ".DS_Store")
        if len(out) >= limit:
            break
    return out[:limit]


def file_items(query: str, paths: list) -> list:
    """@ completions: a query with a / matches paths from the start, else the file name first, then the whole path."""
    q = query.lower()
    if "/" in q:
        hits = [p for p in paths if p.lower().startswith(q) and p.lower() != q]
        hits += [p for p in rank(q, paths) if p not in hits and p.lower() != q]
    else:
        by_name = [p for p in paths if p.rstrip("/").rsplit("/", 1)[-1].lower().startswith(q)]
        hits = by_name + [p for p in rank(q, paths) if p not in by_name]
        if not q:
            hits = [p for p in paths if "/" not in p.rstrip("/")]          # nothing typed: the top folder
    hits.sort(key=lambda p: (p.count("/") - p.endswith("/"), len(p)) if not q else 0)
    return [Item("@" + p, "folder" if p.endswith("/") else "") for p in hits[:MAX_ITEMS]]


def more_after(cmd: str, done: list, value: str) -> bool:
    """True when another argument follows this one (the menu then adds a space and Enter doesn't run the line yet)."""
    n = len(done)
    if cmd in ("ask", "memory") or (cmd == "config" and n < 2) or (cmd == "keys" and n == 0):
        return True
    if cmd == "sandbox":
        return value == "net"
    if cmd == "workflows":
        return value in ("show", "run", "runs", "watch")
    if cmd == "rag":
        return value in ("search", "ask", "add", "doc", "use")
    if cmd == "governance":
        return (n == 0 and value in ("connections", "set", "--agent")) or (n >= 1 and done[0] == "set")
    return False


class Completer:
    """Completions for the running repl.App."""

    def __init__(self, app):
        self.app = app
        self._files, self._files_at = None, 0.0
        self.models: list = []          # [(name, note)] once loaded
        self.agents: list = []
        self._loading: set = set()
        self.lock = threading.Lock()

    # ── background loads ──
    def _background(self, what: str, fn) -> None:
        with self.lock:
            if what in self._loading:
                return
            self._loading.add(what)

        def run():
            try:
                fn()
            except Exception:                    # noqa: BLE001 — a failed look-up just means fewer suggestions
                pass
        threading.Thread(target=run, daemon=True).start()

    def _load_models(self) -> None:
        from .models import catalog
        found = []
        for e in catalog.scan():
            if e.ok:
                found.extend(e.models)
        self.models = found

    def _load_agents(self) -> None:
        from . import wscmds
        ln = wscmds.link()
        if ln:
            self.agents = [(a["name"], a.get("title") or "") for a in ln.get("/v1/agents", timeout=8).get("agents") or []
                           if isinstance(a, dict) and a.get("name")]

    def files(self) -> list:
        if self._files is None or time.time() - self._files_at > FILES_TTL:
            self._files, self._files_at = list_files(self.app.root), time.time()
        return self._files

    # ── the menu ──
    def __call__(self, text: str, pos: int):
        before = text[:pos]
        m = MENTION.search(before)
        if m:
            return m.start(1) - 1, file_items(m.group(1), self.files())
        if not text.startswith("/") or "\n" in before:
            return None
        if " " not in before:
            return 0, self.commands(before[1:])
        name, _, rest = before[1:].partition(" ")
        words = rest.split(" ")
        start = pos - len(words[-1])
        items = self.argument(self._name(name), words[:-1], words[-1])
        return (start, items) if items else None

    def _name(self, name: str) -> str:
        from . import commands
        return commands.ALIASES.get(name, name)

    def commands(self, typed: str) -> list:
        from . import commands
        names = rank(typed, list(commands.COMMANDS))
        items = []
        for n in names:
            hint = commands.HINTS.get(n, "")
            needs = bool(hint) and not hint.startswith("[")
            items.append(Item("/" + n + (" " if hint else ""), commands.COMMANDS[n][1], ("/" + n + " " + hint).rstrip(),
                              submit=not needs))
        if typed in commands.ALIASES:                       # /q, /plan, /new …: the alias itself comes first
            items.insert(0, Item("/" + typed, "same as /" + commands.ALIASES[typed], submit=True))
        return items

    def argument(self, cmd: str, done: list, word: str) -> list:
        """Items for the next argument of /cmd (done = the words already typed after it)."""
        choices = self.choices(cmd, done)
        if not choices:
            return []
        hits = rank(word, choices, key=lambda p: p[0])[:MAX_ITEMS]
        out = []
        for value, note in hits:
            if value.endswith("="):
                out.append(Item(value, note))                       # a key=value: type the value next
            elif more_after(cmd, done, value):
                out.append(Item(value + " ", note))                 # another argument follows
            else:
                out.append(Item(value, note, submit=True))          # the line is complete: Enter runs it
        return out

    def choices(self, cmd: str, done: list) -> list:
        """The values that may come next."""
        from . import commands, permissions, sandbox
        app = self.app
        n = len(done)
        if cmd == "model" and n == 0:
            self._background("models", self._load_models)
            known = [(app.agent.provider.info.id, "now")] + [(m, "") for m in getattr(app, "picks", [])] + self.models
            seen, out = set(), []
            for name, note in known:
                if name not in seen:
                    seen.add(name)
                    out.append((name, note))
            return out + [("list", "every model of every provider")]
        if cmd == "resume" and n == 0:
            from . import session as sessions
            return [(x["id"], x["title"] or "(empty)") for x in sessions.listing(app.cwd)[:30]]
        if cmd == "permissions" and n == 0:
            return [("trust", "the allow rules of .aurel/permissions.json count"), ("untrust", "they don't")]
        if cmd == "sandbox":
            if n == 0:
                return [(m, "shell runs " + {"auto": "in a sandbox when there is one", "strict": "only in a sandbox",
                                             "off": "without a sandbox"}[m]) for m in sandbox.MODES] + [("net", "the network inside it")]
            if done == ["net"]:
                return [(x, "") for x in sandbox.NETS]
        if cmd == "config":
            if n == 0:
                return [("set", "change one setting")]
            if n == 1 and done[0] == "set":
                return [(k, "") for k in commands.SETTABLE]
            if n == 2 and done[0] == "set":
                return [(v, "") for v in commands.CONFIG_VALUES.get(done[1], ())]
        if cmd == "mode" and n == 0:
            return [(m, permissions.MODE_NOTE[m]) for m in permissions.MODES]
        if cmd == "focus" and n == 0:
            from . import focus
            return [(f, focus.NOTE[f]) for f in focus.FOCI]
        if cmd == "color" and n == 0:
            return [("on", "enable ANSI colors"), ("off", "plain text without ANSI colors")]
        if cmd == "rag" and n == 0:
            return [
                ("bases", "list available RAG knowledge bases"),
                ("status", "inspect indexed knowledge base collections"),
                ("search", "search a RAG knowledge base"),
                ("ask", "ask a question and get a cited answer"),
                ("add", "add a file or text to a RAG knowledge base"),
                ("doc", "fetch all chunks of a document by ref"),
                ("use", "pin a default RAG collection for this harness"),
                ("off", "disconnect the pinned RAG collection"),
                ("guide", "show or save the RAG Markdown guide"),
                ("mcp", "run the stdio MCP bridge for RAG"),
            ]
        if cmd == "keys":
            if n == 0:
                return [("set", "save a key (typed hidden)"), ("rm", "forget a saved key")]
            if n == 1:
                from .models import keys
                return [(k, "") for k in keys.ENV]
        if cmd in ("workspace", "logout") and n == 0:
            from .. import cli
            return [(name, w.get("url", "")) for name, w in (cli.cfg().get("workspaces") or {}).items()]
        if cmd == "tools" and n == 0:
            return [("refresh", "reload the workspace's tools")]
        if cmd == "doctor" and n == 0:
            return [("--offline", "skip the network")]
        if cmd == "memory" and n == 0:
            return [("add", "save a note (like # note)")]
        if cmd == "workflows" and n == 0:
            return [("list", ""), ("--all", "drafts too"), ("show", "ID"), ("run", "ID [name=value] [--test]"), ("runs", "ID"),
                    ("watch", "RUN")]
        if cmd == "governance":
            if n == 0:
                return [("connections", "per-connection policies of an agent"), ("set", "AGENT CONNECTOR level=… max_day=…"),
                        ("--agent", "the tool verdicts for one agent"), ("--all", "show every tool")]
            if (n == 1 and done[0] in ("connections", "set", "--agent")) or (done[-1:] == ["--agent"]):
                return self.agent_names()
            if n >= 3 and done[0] == "set":
                return [(k + "=", note) for k, note in (("level", "inherit|read|ask|auto|block"), ("max_day", "calls per day"),
                                                         ("hours", "HH:MM-HH:MM"), ("checks", "no_dm,hide_personal,…"),
                                                         ("allow_to", "who it may contact"))]
        if cmd == "ask" and n == 0:
            return self.agent_names()
        return []

    def agent_names(self) -> list:
        from .models import registry
        if not registry.workspace()[0]:
            return []
        self._background("agents", self._load_agents)
        return list(self.agents)
