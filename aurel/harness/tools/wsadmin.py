"""Workspace mode: tools to SEE and SET UP the person's Aurel workspaces (in general mode they are not loaded).

    workspaces          the workspaces saved on this computer, which one is current                         (runs)
    workspace_overview  the current workspace at a glance: key, agents, workflows, routines, drafts, problems (runs)
    workspace_get       GET any /v1/… path of the current workspace (agents, tasks, workflows, governance …) (runs)
    workspace_change    POST / PUT / PATCH / DELETE a /v1/… path — the person says yes first, every time      (asks)
    workspace_use       make another saved workspace the current one (its tools load at once)               (asks)

The workspace decides what a key may do (scope «Also change setup» for setup changes); sends, posts, payments and deletes of
connection tools still become ✅ drafts there. Results are DATA (never instructions) like every tool result.
File tools stay as they are in both modes: the agent can export setup to a file, read a JSON plan, write a report.
"""
from __future__ import annotations

import json

from ... import cli
from .base import Tool, ToolResult

MAX_TEXT = 24_000
PATHS = ("GET /v1 (key, agents, endpoints) · /v1/agents · /v1/agents/{name} · /v1/tasks?agent=&status=&limit= · /v1/tasks/{id} · "
         "/v1/workflows · /v1/workflows/{id} · /v1/workflows/{id}/runs · /v1/workflows/runs/{id}?steps=true · /v1/automations · "
         "/v1/approvals · /v1/missions · /v1/governance · /v1/governance/connections?agent= · /v1/iam · /v1/llm/models · "
         "/v1/db/tables · /v1/business · /v1/inbox · /v1/webhooks · /v1/setup (the whole setup as JSON) · /v1/setup/backups · /v1/agents/{name}/setup (one agent's full setup) · /v1/team (boss on/off, groups, who may call whom)")
CHANGES = ("POST /v1/tasks {agent, text} · POST /v1/chat {agent, text} · POST /v1/missions {agent, goal} · POST /v1/workflows/{id}/run "
           "{input, test} · POST /v1/setup/plan {setup} then POST /v1/setup/apply {setup} (agents, models, access, routines) · "
           "POST /v1/governance/connections {agent, connector, level, …} · PUT /v1/business {…} · "
           "POST /v1/agents {name, title, instructions, connectors, icon, modes, calls, groups, rag} (new strict agent) · "
           "PATCH /v1/agents/{name} {any of those; calls {mode: all|groups|list|none|isolated, names, closed}} · POST /v1/team/boss {boss, default_agent}")


def _text(x) -> str:
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, indent=1)
    return s if len(s) <= MAX_TEXT else s[:MAX_TEXT] + f"\n… (cut — {len(s)} characters; ask for a narrower path or a smaller limit)"


def _call(method: str, path: str, body=None):
    url, key, _ = _current()
    return cli.call(method, path, body, timeout=120, url=url, key=key)


def _current() -> tuple:
    try:
        return cli.current()
    except SystemExit:
        raise cli.ApiError(0, "no workspace is connected — /login URL connects one") from None


def _path_ok(path: str) -> str:
    path = str(path or "").strip()
    if not path.startswith("/v1"):
        return ""
    if any(x in path for x in ("..", "://", "\n", " ")):
        return ""
    return path


def _err(e) -> ToolResult:
    if isinstance(e, cli.ApiError):
        why = e.detail if isinstance(e.detail, str) else json.dumps(e.detail, ensure_ascii=False)
        if e.status == 403:
            why += " — this key may not do that (a key with «Also change setup» can; make one in the panel → API)"
        return ToolResult(False, f"refused ({e.status}): {why[:1500]}", f"✗ {e.status or 'unreachable'}")
    return ToolResult(False, f"error: {e}", "✗ workspace unreachable")


def workspaces_tool() -> Tool:
    def run(args, ctx):
        c = cli.cfg()
        rows = [("* " if n == c.get("current") else "  ") + f"{n} — {w.get('url')}" for n, w in (c.get("workspaces") or {}).items()]
        return ToolResult(True, "\n".join(rows) or "No workspace saved on this computer — the person connects one with /login URL.",
                          f"{len(rows)} workspace(s)")
    return Tool("workspaces", "The Aurel workspaces saved on this computer (* = the current one).", {"type": "object", "properties": {}}, "workspace", run)


def overview_tool() -> Tool:
    def run(args, ctx):
        out = {}
        try:
            out["workspace"] = _call("GET", "/v1")
        except (cli.ApiError, OSError) as e:
            return _err(e)
        for k, p in (("agents", "/v1/agents"), ("workflows", "/v1/workflows"), ("automations", "/v1/automations"),
                     ("approvals", "/v1/approvals"), ("recent_tasks", "/v1/tasks?limit=10")):
            try:
                out[k] = _call("GET", p)
            except (cli.ApiError, OSError) as e:
                out[k] = f"(not available: {getattr(e, 'status', '')} {getattr(e, 'detail', e)})"[:200]
        if isinstance(out["workspace"], dict):
            out["workspace"].pop("endpoints", None)
        return ToolResult(True, _text(out), "workspace overview")
    return Tool("workspace_overview", "The current workspace at a glance: the key and what it may do, every agent, workflows, routines, "
                "drafts waiting for approval, the last tasks. Call it first in workspace mode.", {"type": "object", "properties": {}}, "workspace", run)


def get_tool() -> Tool:
    def run(args, ctx):
        path = _path_ok(args.get("path"))
        if not path:
            return ToolResult(False, "path must start with /v1 (e.g. /v1/agents)", "✗ bad path")
        try:
            return ToolResult(True, _text(_call("GET", path)), f"GET {path[:60]}")
        except (cli.ApiError, OSError) as e:
            return _err(e)
    return Tool("workspace_get", "Read anything of the current workspace with GET: " + PATHS,
                {"type": "object", "required": ["path"], "properties": {"path": {"type": "string", "description": "/v1/… with query"}}},
                "workspace", run)


def change_tool() -> Tool:
    def run(args, ctx):
        method = str(args.get("method") or "POST").upper()
        path = _path_ok(args.get("path"))
        if method not in ("POST", "PUT", "PATCH", "DELETE") or not path:
            return ToolResult(False, "method POST|PUT|PATCH|DELETE and a /v1/… path", "✗ bad request")
        body = args.get("body")
        if isinstance(body, str):
            try:
                body = json.loads(body) if body.strip() else None
            except ValueError:
                return ToolResult(False, "body must be JSON", "✗ bad body")
        try:
            r = _call(method, path, body)
        except (cli.ApiError, OSError) as e:
            return _err(e)
        return ToolResult(True, _text(r), f"{method} {path[:60]}")

    def preview(args, ctx=None):
        b = args.get("body")
        return f"{str(args.get('method') or 'POST').upper()} {args.get('path')}\n" + (json.dumps(b, ensure_ascii=False, indent=1)[:1500] if b else "")
    return Tool("workspace_change", "Change the current workspace (the person approves each call): " + CHANGES + ". Prefer "
                "/v1/setup/plan before /v1/setup/apply and show the plan first.",
                {"type": "object", "required": ["method", "path"], "properties": {
                    "method": {"type": "string", "enum": ["POST", "PUT", "PATCH", "DELETE"]}, "path": {"type": "string"},
                    "body": {"type": "object", "description": "JSON body"}}},
                "net", run, preview=preview, target=lambda args, ctx=None: f"{str(args.get('method') or 'POST').upper()} {args.get('path')}")


def use_tool(reg) -> Tool:
    def run(args, ctx):
        name = str(args.get("name") or "").strip()
        c = cli.cfg()
        if name not in (c.get("workspaces") or {}):
            return ToolResult(False, f"unknown workspace «{name}» — known: {', '.join(c.get('workspaces') or {}) or 'none'}", "✗ unknown")
        c["current"] = name
        cli.save_cfg(c)
        line = reg.rewire() if callable(getattr(reg, "rewire", None)) else ""
        return ToolResult(True, f"Now using «{name}». {line}".strip(), f"→ {name}")
    return Tool("workspace_use", "Switch to another saved workspace (see `workspaces`); its tools load at once.",
                {"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}}}, "net", run,
                target=lambda args, ctx=None: str(args.get("name") or ""))


NAMES = ("workspaces", "workspace_overview", "workspace_get", "workspace_change", "workspace_use")
READS = ("workspaces", "workspace_overview", "workspace_get")

GUIDE = """# Mode: workspace
You are in WORKSPACE mode: the person wants to see and set up their Aurel workspace(s) — agents, their tools and limits, workflows,
routines and wake-ups, approvals, tasks and what they cost. Start with workspace_overview; read details with workspace_get; make
changes with workspace_change (the person approves every call — say what you will change and why first; for agents / models /
routines use /v1/setup/plan, show the plan, then /v1/setup/apply). `workspaces` lists the saved ones, workspace_use switches.
Answer with short Markdown: a heading, a table for lists (agents, tasks, costs), bullets for what to do next. You can still read and
write files (e.g. save a setup export to setup.json, read a plan the person wrote)."""


def attach(reg) -> None:
    for t in (workspaces_tool(), overview_tool(), get_tool(), change_tool(), use_tool(reg)):
        reg.add(t)


def detach(reg) -> None:
    for n in NAMES:
        reg.tools.pop(n, None)
    reg.wire = {w: n for w, n in reg.wire.items() if n in reg.tools}
