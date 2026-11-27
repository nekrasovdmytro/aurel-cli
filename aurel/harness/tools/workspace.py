"""The person's Aurel workspace connections as tools: `ws.<connection>.<tool>` (DESIGN-0.2 §7).

At start (and on /tools refresh) GET /v1/tools gives every tool the key may use. The WORKSPACE decides everything that matters:
which tools are visible, the rules, and what is risky — calling a tool that sends, posts, pays or deletes only creates a ✅ draft
there, which the owner approves in Telegram or the panel. aurel can't approve; it only shows what waits (/approvals).

Big catalogs (more than LAZY_AT tools): the model sees an index of connections in the system prompt and loads one connection's
tools with `ws_tools`; a tool called by name before that is loaded on the fly.
"""
from __future__ import annotations

import json

from ... import cli
from ..models import registry as models
from .base import Tool, ToolResult
from .registry import Registry

LAZY_AT = 40
PREFIX = "ws."
DRAFT_NOTE = " (creates a ✅ draft — nothing is sent until the owner approves it in the workspace)"


def reason(e: cli.ApiError) -> str:
    """The workspace's words for a refused call (bodies are {"status":"refused","reason"} or {"detail"})."""
    d = e.detail
    if isinstance(d, str):
        try:
            d = json.loads(d)
        except ValueError:
            return d[:500]
    if isinstance(d, dict):
        return str(d.get("reason") or d.get("detail") or d.get("error") or d)[:500]
    return str(d)[:500]


def text_of(result) -> str:
    return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=1)


class Workspace:
    """One connected workspace: its catalog and the calls."""

    def __init__(self, url: str, key: str):
        self.url, self.key = url, key
        self.connections: list = []
        self.catalog: dict = {}            # dotted name → tool view from /v1/tools
        self.agent = ""
        self.error = ""

    def get(self, path: str, timeout: int = 15):
        return cli.call("GET", path, timeout=timeout, url=self.url, key=self.key)

    def load(self) -> bool:
        """GET /v1/tools. False (and self.error says why) when the workspace can't give tools."""
        try:
            data = self.get("/v1/tools") or {}
        except cli.ApiError as e:
            self.error = ("this key can't use connection tools — tick «🧰 Connection tools» for it in the panel → 🔑 API"
                          if e.status == 403 else "the workspace is paused" if e.status == 423 else reason(e) if e.status else str(e))
            return False
        except OSError as e:
            self.error = f"can't reach the workspace ({e})"
            return False
        self.error = ""
        self.agent = str(data.get("agent") or "")
        self.connections = [c for c in data.get("connections") or [] if isinstance(c, dict) and c.get("name")]
        self.catalog = {}
        for t in data.get("tools") or []:
            if isinstance(t, dict) and t.get("name") and t.get("connection"):
                self.catalog[f"{PREFIX}{t['connection']}.{t['name']}"] = t
        return True

    def of(self, connection: str) -> list:
        """The tool views of one connection (asks the workspace when the catalog doesn't have them)."""
        mine = [n for n, t in self.catalog.items() if t["connection"] == connection]
        if mine:
            return mine
        try:
            data = self.get(f"/v1/tools?connection={connection}") or {}
        except (cli.ApiError, OSError):
            return []
        for t in data.get("tools") or []:
            if isinstance(t, dict) and t.get("name") and t.get("connection") == connection:
                self.catalog[f"{PREFIX}{connection}.{t['name']}"] = t
        return [n for n, t in self.catalog.items() if t["connection"] == connection]

    def find(self, name: str) -> str:
        """The dotted catalog name for a dotted or wire name ('' when unknown)."""
        if name in self.catalog:
            return name
        if name.startswith("ws__"):
            parts = name[4:].split("__", 1)
            dotted = f"{PREFIX}{parts[0]}.{parts[1]}" if len(parts) == 2 else ""
            return dotted if dotted in self.catalog else ""
        return ""

    # ── tools ──
    def tool(self, dotted: str) -> Tool:
        """A Tool for one catalog entry."""
        view = self.catalog[dotted]
        desc = f"[{view['connection']}] {view.get('description') or view['name']}" + (DRAFT_NOTE if view.get("draft") else "")
        params = view.get("params") if isinstance(view.get("params"), dict) else {"type": "object", "properties": {}}
        return Tool(dotted, desc[:1024], params, "workspace", lambda args, ctx: self.call(view, args, ctx),
                    target=lambda args, ctx=None: view["connection"])

    def call(self, view: dict, args: dict, ctx) -> ToolResult:
        """POST /v1/tools/{name}: done | draft | error | refused, told to the model in plain words."""
        try:
            r = cli.call("POST", f"/v1/tools/{view['name']}", {"args": args}, timeout=150, url=self.url, key=self.key) or {}
        except cli.ApiError as e:
            if e.status == 0:
                return ToolResult(False, f"error: {e.detail}", "✗ workspace unreachable")
            why = "the workspace is paused — nothing runs until the owner resumes it" if e.status == 423 else reason(e)
            return ToolResult(False, f"refused by the workspace: {why}\nDon't try to get around this with another tool — tell the "
                              "person what is needed.", "✗ refused: " + why[:80])
        status = r.get("status")
        note = f"\n(ignored arguments: {', '.join(r['ignored_args'])})" if r.get("ignored_args") else ""
        if status == "done":
            return ToolResult(True, text_of(r.get("result")) + note, f"{view['connection']}: done", {"status": "done"})
        if status == "draft":
            return self.drafted(view, r, ctx, note)
        why = str(r.get("error") or r.get("reason") or r)[:2000]
        return ToolResult(False, f"{'refused' if status == 'refused' else 'error'}: {why}{note}", "✗ " + why[:80])

    def drafted(self, view: dict, r: dict, ctx, note: str) -> ToolResult:
        n = r.get("draft")
        ctx.state.setdefault("drafts", []).append({"id": n, "tool": f"{PREFIX}{view['connection']}.{view['name']}",
                                                   "preview": str(r.get("preview") or "")[:300]})
        text = (f"A ✅ draft #{n} was created in the workspace:\n{r.get('preview') or ''}\n\nNOTHING has been sent or done yet. "
                "It waits until the owner approves it in the workspace (Telegram or the panel). Tell the person exactly that — "
                f"never say it was sent.{note}")
        return ToolResult(True, text, f"✅ draft #{n} waits in the workspace", {"status": "draft", "draft": n})

    def approvals(self, ctx=None) -> tuple:
        """(drafts made in this session, the workspace's waiting list, how to approve) — raises cli.ApiError."""
        data = self.get("/v1/approvals", timeout=20) or {}
        mine = list((ctx.state.get("drafts") if ctx else None) or [])
        return mine, data.get("waiting") or [], data.get("how_to_approve") or ""

    def index(self) -> str:
        """The connection list for the system prompt."""
        lines = [f"- {c['name']} — {c.get('emoji', '')} {c.get('label') or c['name']}: {c.get('tools', 0)} tools".replace("  ", " ")
                 for c in self.connections]
        return "\n".join(lines)


# ── attaching to a session's registry ──
def ws_tools_tool(ws: Workspace, reg: Registry) -> Tool:
    def run(args, ctx):
        conn = str(args["connection"]).strip()
        names = ws.of(conn)
        if not names:
            known = ", ".join(c["name"] for c in ws.connections)
            return ToolResult(False, f"no connection «{conn}» — the connections are: {known or '(none)'}", "✗ unknown connection")
        for n in names:
            reg.add(ws.tool(n))
        listing = "\n".join(f"- {n}: {(ws.catalog[n].get('description') or '').splitlines()[0][:150] if ws.catalog[n].get('description') else ''}"
                            for n in names)
        return ToolResult(True, f"Loaded {len(names)} tool(s) of {conn} — call them by these names now:\n{listing}",
                          f"{conn}: {len(names)} tools loaded")
    return Tool("ws_tools", "Load the tools of one workspace connection (see the index in the system prompt) before using them.",
                {"type": "object", "required": ["connection"], "properties": {"connection": {"type": "string"}}}, "workspace", run)


def approvals_tool(ws: Workspace) -> Tool:
    def run(args, ctx):
        try:
            mine, waiting, how = ws.approvals(ctx)
        except (cli.ApiError, OSError) as e:
            return ToolResult(False, f"error: {e}", "✗ can't list drafts")
        ids = {d["id"] for d in mine}
        lines = [f"#{a.get('id')} {a.get('what', '')}{' (made in this conversation)' if a.get('id') in ids else ''}: "
                 f"{str(a.get('preview') or '')[:300]}" for a in waiting]
        return ToolResult(True, ("\n".join(lines) or "No drafts wait for ✅.") + f"\n{how}", f"{len(waiting)} draft(s) wait for ✅")
    return Tool("approvals", "List the workspace drafts that wait for the owner's ✅ (read-only; nobody can approve from here).",
                {"type": "object", "properties": {}}, "workspace", run)


def attach(reg: Registry, ws: Workspace) -> None:
    """Put the workspace's tools into the registry: all of them, or the index + ws_tools for a big catalog."""
    reg.drop(PREFIX)
    reg.workspace = ws
    reg.add(approvals_tool(ws))
    if len(ws.catalog) <= LAZY_AT:
        for n in ws.catalog:
            reg.add(ws.tool(n))
        reg.extra = ("# Workspace connections\nTools named ws.<connection>.<tool> use the person's Aurel workspace "
                     f"(acting as its agent «{ws.agent or 'boss'}»).\n" + ws.index()) if ws.catalog else ""
    else:
        reg.add(ws_tools_tool(ws, reg))
        reg.extra = (f"# Workspace connections ({len(ws.catalog)} tools — too many to list)\nThe person's Aurel workspace has these "
                     "connections. Call ws_tools(connection) to load one connection's tools, then call them as "
                     f"ws.<connection>.<tool>:\n{ws.index()}")
    reg.loader = lambda name: ws.tool(ws.find(name)) if ws.find(name) else None


def connect(reg: Registry) -> str:
    """Add the connected workspace's tools to the registry. Returns a line for the person ('' when no workspace is set up)."""
    url, key = models.workspace()
    if not url:
        return ""
    ws = Workspace(url, key)
    if not ws.load():
        reg.workspace = ws
        return f"workspace tools off: {ws.error}"
    attach(reg, ws)
    lazy = " (loaded per connection on demand)" if len(ws.catalog) > LAZY_AT else ""
    return f"workspace: {len(ws.catalog)} tools in {len(ws.connections)} connection(s){lazy}"


def session_registry() -> tuple:
    """(Registry with the built-in tools + the workspace's, the start-up line about the workspace)."""
    reg = Registry()
    return reg, connect(reg)
