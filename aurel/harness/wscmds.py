"""Workspace commands — the same in the REPL (/ws, /agents, …) and on the command line (aurel ws, aurel agents, …).

  ws                                    the workspace at a glance: key, agents, connections, workflows, drafts, problems, AI budget
  agents                                the team: who is busy, runs today
  ask AGENT TEXT                        one message to an agent, its answer (the REPL keeps the chat going per agent)
  workflows                             list (--all: drafts too) · show ID · run ID [JSON | name=value …] [--test] [--mock]
                                        · runs ID · watch RUN (live steps until it ends)
  approvals                             drafts waiting for ✅ — the owner approves them in Telegram or the panel, never aurel
  governance [--agent A] [--all]        who decides what: the workspace's controls + every tool's verdict (runs · auto · ✅ · blocked)
  governance connections [--agent A]    an agent's policy per connection, grouped by category (level, daily cap, hours, checks)
  governance set AGENT CONNECTOR k=v …  change one policy: level=inherit|read|ask|auto|block max_day=N hours=HH:MM-HH:MM
                                        checks=a,b allow_to=x,y   (needs a key that may «Also change setup»)
  iam                                   the workspace's agent identities: mode (off · shadow · enforce), issuer, roles, drift
  routines                              automations: when they start, on/off, last run
  connections                           what the workspace is connected to + saved credentials (names only)
  db [TABLE [WORDS]]                    the workspace database: tables, or rows of one table
  rag [bases|search|ask|add|doc|use|guide|mcp|status]
                                        search, answer, manage and bridge workspace RAG knowledge bases
  logs [--all]                          problems the workspace noticed (open ones; --all: solved too) + recent API tasks
  credit                                today's AI budget of this key (workspace AI credit)
  setup plan|apply FILE                 change agents, models, access, routines from a JSON file (see aurel setup export)

Every command is `fn(link, args, say)`: `link` talks to the connected workspace, `say` prints one line. They raise cli.ApiError.
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

from .. import cli
from . import config
from .models import registry
from .tools import rag as rag_tools

USAGE = __doc__.split("\n\n", 2)[1]
NEED_WS = ("«{name}» works with an Aurel workspace, and none is connected.\n"
           "  Connect one: aurel login https://<your-workspace>.ai-agents-farm.de   (inside aurel: /login URL)\n"
           "  Without a workspace aurel still works as a coding agent with your own model key — aurel keys, aurel models.")
ENDED = ("done", "failed", "error", "cancelled", "stopped", "skipped")
WATCH_LIMIT = 600              # seconds `watch` follows a run before it hands back the prompt


class Link:
    """The connected workspace: url + key, and calls that use them."""

    def __init__(self, url: str, key: str):
        self.url, self.key = url, key

    def get(self, path: str, timeout: int = 30):
        return cli.call("GET", path, timeout=timeout, url=self.url, key=self.key)

    def post(self, path: str, body: dict, timeout: int = 120):
        return cli.call("POST", path, body, timeout=timeout, url=self.url, key=self.key)

    def panel(self, where: str) -> str:
        return f"{self.url}/#/{where}"


def link() -> Link | None:
    """The connected workspace, or None."""
    url, key = registry.workspace()
    return Link(url, key) if url else None


def _quiet(fn, *a, default=None):
    """fn(*a), or `default` when the workspace says no (a key without that right, an older workspace)."""
    try:
        return fn(*a)
    except cli.ApiError as e:
        if e.status in (401, 403, 404, 405, 422):
            return default
        raise


def _first(text, n: int = 90) -> str:
    s = str(text or "").strip().splitlines()
    return (s[0][:n] + ("…" if len(s[0]) > n or len(s) > 1 else "")) if s else ""


# ───────────────────────────── commands ─────────────────────────────

def c_ws(ln: Link, a: list, say) -> None:
    me = ln.get("/v1")
    k = me.get("key") or {}
    sc = k.get("scope") or "?"
    say(f"Workspace «{me.get('farm') or 'Aurel'}» · {ln.url}" + (" · PAUSED — nothing runs until the owner resumes it" if me.get("paused") else ""))
    say(f"  access     {cli.ACCESS.get(sc, sc)} ({sc}" + (" + " + ", ".join(k["caps"]) if k.get("caps") else "") + ")")
    say(f"  agents     {', '.join(me.get('agents') or []) or 'none this key may use'}")
    setup = _quiet(ln.get, "/v1/setup")
    if setup:
        conns = [c["name"] for c in (setup.get("options") or {}).get("connections") or [] if c.get("connected") and not c.get("builtin")]
        say(f"  connected  {', '.join(conns) or 'nothing yet'}")
    wfs = (_quiet(ln.get, "/v1/workflows?all=true") or {}).get("workflows")
    if wfs is not None:
        say(f"  workflows  {len(wfs)} ({sum(1 for w in wfs if w.get('on'))} on)")
    ap = _quiet(ln.get, "/v1/approvals")
    if ap is not None:
        say(f"  drafts     {len(ap.get('waiting') or [])} wait for ✅")
    pr = _quiet(ln.get, "/v1/problems")
    if pr is not None:
        say(f"  problems   {len(pr.get('problems') or [])} open" + (" — /logs" if pr.get("problems") else ""))
    b = (_quiet(ln.get, "/v1/llm/models") or {}).get("budget")
    if b:
        say(f"  AI today   ${float(b.get('used') or 0):.2f} of ${float(b.get('day') or 0):.2f} (this key's daily budget)")
    say(f"  panel      {ln.url}")


def c_agents(ln: Link, a: list, say) -> None:
    data = ln.get("/v1/agents")
    for x in data.get("agents") or []:
        busy = f"busy ({x.get('running_tasks')})" if x.get("busy") else "free"
        star = "*" if x.get("default") else " "
        say(f" {star}{x['name']:<14} {busy:<9} {x.get('runs_today') or 0:>3} today  {x.get('title') or ''}")
    say("* = the default agent · ask one: /ask NAME what to do  (aurel ask NAME \"…\")")


def c_ask(ln: Link, a: list, say, chats: dict | None = None) -> None:
    if len(a) < 2:
        say("Usage: ask AGENT what you want — /agents lists them")
        return
    agent, text = a[0], " ".join(a[1:])
    chats = chats if chats is not None else {}
    r = ln.post("/v1/chat", {"text": text, "agent": agent, "session": chats.get(agent), "wait": 90}, timeout=200)
    chats[agent] = r.get("session") or chats.get(agent)
    reply = r.get("reply") or r.get("answer") or r.get("result")
    if not reply and r.get("status") in ("running", "queued"):
        reply = "(still working — ask again in a moment, or see the panel)"
    from . import markdown
    text = reply or json.dumps(r, ensure_ascii=False)
    pretty = markdown.for_terminal(str(text))
    if pretty == text:
        say(f"{r.get('agent') or agent} › {text}")
    else:                                           # a terminal: the agent's Markdown drawn (lists, tables, bold)
        say(f"{r.get('agent') or agent} ›")
        for line in pretty.splitlines():
            say("  " + line)


def _inputs(words: list) -> dict:
    """The run input from JSON or name=value words (numbers and true/false read as such)."""
    if not words:
        return {}
    joined = " ".join(words)
    if joined.lstrip().startswith("{"):
        try:
            v = json.loads(joined)
        except ValueError as e:
            raise ValueError(f"the input is not valid JSON ({e})")
        if not isinstance(v, dict):
            raise ValueError("the input must be a JSON object")
        return v
    out = {}
    for w in words:
        if "=" not in w:
            raise ValueError(f"«{w}»: write inputs as name=value (or one JSON object)")
        k, v = w.split("=", 1)
        try:
            out[k] = json.loads(v) if v in ("true", "false", "null") or v.lstrip("-").replace(".", "", 1).isdigit() else v
        except ValueError:
            out[k] = v
    return out


def _run_line(r: dict) -> str:
    cost = f" · ${float(r.get('cost_usd') or 0):.4f}" if r.get("cost_usd") else ""
    wait = " · waits for ✅ in the workspace" if r.get("waiting_for") == "approval" else ""
    test = " · test run (nothing sent)" if r.get("test") else ""
    return f"run #{r.get('run')} of workflow #{r.get('workflow')}: {r.get('status')}{test}{wait}{cost}"


def c_workflows(ln: Link, a: list, say, sleep=time.sleep) -> None:
    sub = a[0] if a else "list"
    if sub in ("list", "--all"):
        wfs = ln.get("/v1/workflows" + ("?all=true" if "--all" in a else "")).get("workflows") or []
        for w in wfs:
            state = "on " if w.get("on") else "off"
            draft = "" if w.get("approved") else " (draft — not approved)"
            say(f"  #{w['id']:<5} {state} {w['title']}{draft}")
        if not wfs:
            say("No approved workflows yet" + ("." if "--all" in a else " (--all shows drafts too)."))
        say("show ID · run ID [name=value …] [--test] · runs ID · watch RUN")
        return
    if len(a) < 2 or not a[1].lstrip("#").isdigit():
        say("Usage: workflows [list|--all] · workflows show|run|runs ID · workflows watch RUN")
        return
    n = int(a[1].lstrip("#"))
    if sub == "show":
        w = ln.get(f"/v1/workflows/{n}")
        say(f"#{w['id']} {w['title']} · {'on' if w.get('on') else 'off'} · {'approved' if w.get('approved') else 'draft'} · "
            f"{w.get('steps')} steps ({w.get('ai_steps')} with AI)")
        if w.get("description"):
            say("  " + _first(w["description"], 200))
        for f in w.get("input") or []:
            say(f"  input {f['name']:<16} {f.get('about') or ''}" + (f"  e.g. {f['example']}" if f.get("example") not in (None, "") else ""))
        for t in w.get("starts") or []:
            say(f"  starts on {t.get('kind')}{' · ' + t['event'] if t.get('event') else ''}{'' if t.get('active') else ' (off)'}")
        if not w.get("runnable"):
            say("  Only test runs for now (--test): the owner approves it and switches it On in the panel.")
        return
    if sub == "runs":
        runs = ln.get(f"/v1/workflows/{n}/runs?limit=15").get("runs") or []
        for r in runs:
            say("  " + _run_line(r) + f" · {r.get('started_at') or ''}")
        if not runs:
            say("No runs started with this key (a «manage» key sees every run).")
        return
    if sub == "run":
        words = [w for w in a[2:] if w not in ("--test", "--mock")]
        try:
            body = {"input": _inputs(words), "wait": True}
        except ValueError as e:
            say(f"✗ {e}")
            return
        if "--test" in a or "--mock" in a:
            body["test"] = True
        if "--mock" in a:
            body["mock"] = True
        r = ln.post(f"/v1/workflows/{n}/run", body, timeout=60)
        say(_run_line(r))
        if r.get("status") in ("running", "queued"):
            _watch(ln, r["run"], say, sleep)
        else:
            _result(r, say)
        return
    if sub == "watch":
        _watch(ln, n, say, sleep)
        return
    say("Usage: workflows [list|--all] · workflows show|run|runs ID · workflows watch RUN")


def _result(r: dict, say) -> None:
    if r.get("error"):
        say(f"  ✗ {_first(r['error'], 300)}")
    elif r.get("result") not in (None, "", {}):
        out = r["result"] if isinstance(r["result"], str) else json.dumps(r["result"], ensure_ascii=False)
        say("  result: " + out[:1500])


def _watch(ln: Link, run: int, say, sleep=time.sleep) -> None:
    """Print each step of a run as it finishes, until the run ends (or WATCH_LIMIT; Ctrl+C stops watching, not the run)."""
    seen, end, r = 0, time.time() + WATCH_LIMIT, {}
    try:
        while True:
            r = ln.get(f"/v1/workflows/runs/{run}?steps=true")
            for s in (r.get("timeline") or [])[seen:]:
                ms = f" {s['ms']} ms" if s.get("ms") else ""
                err = f" ✗ {_first(s['error'], 120)}" if s.get("error") else ""
                say(f"  {s.get('seq')}. {s.get('title') or s.get('step')} [{s.get('type')}] {s.get('state')}{ms}{err}")
            seen = len(r.get("timeline") or [])
            if r.get("status") in ENDED or r.get("waiting_for") or r.get("status") in ("waiting", "paused") or time.time() > end:
                break
            sleep(2)
    except KeyboardInterrupt:
        say(f"  (stopped watching — the run goes on: workflows watch {run})")
        return
    say(_run_line(r) if r else f"run #{run}")
    if r.get("status") not in ENDED and not r.get("waiting_for"):
        say(f"  still {r.get('status')} — workflows watch {run} follows it again")
    _result(r, say)


def c_approvals(ln: Link, a: list, say) -> None:
    if a and a[0] in ("approve", "reject", "yes", "no"):
        say("aurel can't approve or refuse drafts — on purpose: whatever an agent wants to send, post, pay or delete waits for a")
        say(f"person. Approve it in Telegram or in the panel: {ln.panel('approvals')}")
        return
    data = ln.get("/v1/approvals")
    for x in data.get("waiting") or []:
        say(f"  ✅ #{x.get('id')} {x.get('what', '')} — {_first(x.get('preview'))}")
    if not data.get("waiting"):
        say("No drafts wait for ✅.")
    else:
        say(f"Approve or refuse them in Telegram or the panel: {ln.panel('approvals')}")


MARK = {"ok": "✓", "warn": "!", "bad": "✗"}
VERDICT = {"runs": ("·", "runs now"), "auto": ("*", "runs by itself (agent autonomy, daily cap)"), "approval": ("!", "waits for human approval"),
           "blocked": ("✗", "blocked by the owner's rules")}


def c_governance(ln: Link, a: list, say) -> None:
    """GET /v1/governance — the controls (mapped to EU AI Act, NIST AI RMF, ISO/IEC 42001, OWASP LLM Top 10) and the tool verdicts.
    `connections` and `set` show and change the per-connection policies of one agent."""
    if a[:1] == ["connections"]:
        return c_gov_connections(ln, a[1:], say)
    if a[:1] == ["set"]:
        return c_gov_set(ln, a[1:], say)
    agent = a[a.index("--agent") + 1] if "--agent" in a and a.index("--agent") + 1 < len(a) else ""
    d = ln.get("/v1/governance" + (f"?agent={urllib.parse.quote(agent)}" if agent else ""))
    say(f"Governance — score {d.get('score', '?')}/100" + ("   [ON SAFETY HOLD]" if d.get("held") else ""))
    for c in d.get("controls") or []:
        say(f"  {MARK.get(c.get('status'), '·')} {c.get('title')}" + (f" — {_first(c.get('detail'), 110)}" if c.get("status") != "ok" or "--all" in a else ""))
    tools = d.get("tools")
    if tools is None:
        say("  (this key has no «Connection tools» — tool verdicts are not shown)")
    else:
        n = d.get("counts") or {}
        say(f"\nAgent «{d.get('agent')}»: " + " · ".join(f"{VERDICT[v][0]} {n.get(v, 0)} {v}" for v in VERDICT))
        for v in ("blocked", "approval", "auto") + (("runs",) if "--all" in a else ()):
            rows = [t for t in tools if t.get("verdict") == v]
            if rows:
                say(f"  {VERDICT[v][0]} {VERDICT[v][1]}:")
                for t in rows[:60]:
                    own = " ◆ own rule" if t.get("agent_rule") not in (None, "", "inherit") else ""
                    say(f"     {t.get('connector')}.{t.get('tool'):<28} {t.get('risk', ''):<8} {_first(t.get('why'), 70)}{own}")
                if len(rows) > 60:
                    say(f"     … +{len(rows) - 60} more")
        if "--all" not in a:
            say("  (look-ups that just run are hidden — --all shows them)")
    mine = sum(1 for t in tools or [] if t.get("agent_rule") not in (None, "", "inherit"))
    if mine:
        say(f"◆ {mine} rule(s) set for this agent only — they win over the workspace's rules.")
    say(f"\nFrom this terminal: {d.get('key') or 'look-ups run, everything else becomes an approval draft.'}")
    say(f"Change the rules in the panel: {ln.panel('governance')}")


LEVELS = ("inherit", "read", "ask", "auto", "block")
LEVEL_NOTE = {"inherit": "the workspace's rules", "read": "look-ups only", "ask": "every action waits for approval",
              "auto": "acts by itself (within the caps)", "block": "nothing runs"}
TOO_OLD = "This workspace is too old for {what} — update it (the owner: Settings → Update), or change it in the panel: {panel}"
HOURS = re.compile(r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")


def _agent_arg(a: list) -> str:
    """The agent from `--agent A` or the first plain word."""
    if "--agent" in a:
        i = a.index("--agent")
        return a[i + 1] if i + 1 < len(a) else ""
    return next((w for w in a if not w.startswith("-")), "")


def policy_line(p: dict) -> str:
    """A connection policy in a few words: level · cap · hours · checks · who it may contact."""
    p = p or {}
    bits = [str(p.get("level") or "inherit")]
    if p.get("max_day"):
        bits.append(f"max {p['max_day']}/day")
    if p.get("hours"):
        bits.append(str(p["hours"]))
    if p.get("checks"):
        bits.append("checks " + ",".join(str(c) for c in p["checks"]))
    if p.get("allow_to"):
        bits.append("to " + ",".join(str(c) for c in p["allow_to"]))
    return " · ".join(bits)


def connection_row(c: dict) -> str:
    mark = "✓" if c.get("connected") else "·"
    tools = f"{c.get('tools') or 0} tools"
    return f"    {mark} {str(c.get('name')):<16} {str(c.get('state') or ''):<5} {tools:>9}  {policy_line(c.get('policy'))}"


def c_gov_connections(ln: Link, a: list, say) -> None:
    """GET /v1/governance/connections?agent=A — the agent's policy per connection, grouped by category."""
    agent = _agent_arg(a)
    try:
        d = ln.get("/v1/governance/connections" + (f"?agent={urllib.parse.quote(agent)}" if agent else ""))
    except cli.ApiError as e:
        if e.status in (404, 405):
            say(TOO_OLD.format(what="per-connection policies", panel=ln.panel("governance")))
            return
        raise
    say(f"Connections of «{d.get('agent') or agent or '?'}» — ✓ connected · state · tools · policy (level · caps · hours · checks)")
    n = 0
    for cat in d.get("categories") or []:
        rows = cat.get("connections") or []
        if not rows:
            continue
        say(f"  {cat.get('label') or cat.get('key') or 'Other'}")
        for c in rows:
            say(connection_row(c))
            n += 1
    if not n:
        say("  (no connections)")
    say("Levels: " + " · ".join(f"{k} = {v}" for k, v in LEVEL_NOTE.items()))
    say("Change one: governance set AGENT CONNECTOR level=read max_day=20 hours=08:00-20:00 checks=no_dm,hide_personal")


def parse_policy(words: list) -> dict:
    """key=value words → a policy dict. Raises ValueError in plain words."""
    out: dict = {}
    for w in words:
        if "=" not in w:
            raise ValueError(f"«{w}»: write key=value (level, max_day, hours, checks, allow_to)")
        k, v = w.split("=", 1)
        if k == "level":
            if v not in LEVELS:
                raise ValueError(f"level is one of {', '.join(LEVELS)}")
            out[k] = v
        elif k == "max_day":
            if not v.isdigit():
                raise ValueError("max_day is a whole number (0 = no cap)")
            out[k] = int(v)
        elif k == "hours":
            v = "" if v in ("", "-", "any") else v
            if v and not HOURS.match(v):
                raise ValueError("hours look like 08:00-20:00 (or hours=- for any time)")
            out[k] = v
        elif k in ("checks", "allow_to"):
            out[k] = [x.strip() for x in v.split(",") if x.strip() and x.strip() != "-"]
        else:
            raise ValueError(f"unknown setting «{k}» — level, max_day, hours, checks, allow_to")
    if not out:
        raise ValueError("nothing to change — e.g. level=read max_day=20")
    return out


def c_gov_set(ln: Link, a: list, say) -> None:
    """POST /v1/governance/connections {agent, connector, policy} — needs a key with the «manage» scope."""
    if len(a) < 3:
        say("Usage: governance set AGENT CONNECTOR level=inherit|read|ask|auto|block [max_day=N] [hours=HH:MM-HH:MM] "
            "[checks=a,b] [allow_to=x,y]")
        return
    try:
        policy = parse_policy(a[2:])
    except ValueError as e:
        say(f"✗ {e}")
        return
    try:
        row = ln.post("/v1/governance/connections", {"agent": a[0], "connector": a[1], "policy": policy}, timeout=30)
    except cli.ApiError as e:
        if e.status in (404, 405):
            say(TOO_OLD.format(what="per-connection policies", panel=ln.panel("governance")))
            return
        if e.status == 403:
            say(f"✗ this key may not change policies — it needs «{cli.ACCESS['manage']}» (manage): aurel login again and pick it")
            return
        raise
    say(f"✓ «{a[0]}» · {a[1]}: {policy_line((row or {}).get('policy') or policy)}")
    if isinstance(row, dict) and row.get("name"):
        say(connection_row(row))


def c_iam(ln: Link, a: list, say) -> None:
    """GET /v1/iam — agent identities: whether IAM is on, its mode, the issuer, each agent's client, roles and drift."""
    try:
        d = ln.get("/v1/iam")
    except cli.ApiError as e:
        if e.status in (404, 405):
            say(TOO_OLD.format(what="agent identities (IAM)", panel=ln.panel("governance")))
            return
        raise
    mode = d.get("mode") or "off"
    say(f"IAM {'on' if d.get('enabled') else 'off'} · mode {mode}" + (f" · issuer {d['issuer']}" if d.get("issuer") else ""))
    say("  " + {"off": "agents act with the workspace's own rights only", "shadow": "identities are checked and logged, nothing is blocked",
                "enforce": "an agent may only do what its roles allow"}.get(mode, ""))
    agents = d.get("agents") or []
    for x in agents:
        sync = "✓ synced" if x.get("synced") else "✗ not synced"
        roles = ", ".join(str(r) for r in x.get("roles") or []) or "no roles"
        say(f"  {str(x.get('name')):<14} {sync:<13} {roles}" + (f"  client {x['client_id']}" if x.get("client_id") else ""))
        for dr in x.get("drift") or []:
            say(f"      ! drift: {_first(dr if isinstance(dr, str) else json.dumps(dr, ensure_ascii=False), 110)}")
    if not agents:
        say("  (no agents with an identity yet)")
    drift = sum(1 for x in agents if x.get("drift"))
    if drift:
        say(f"{drift} agent(s) drifted from their identity — fix it in the panel: {ln.panel('governance')}")


def _when(t: dict) -> str:
    kind = t.get("kind") or "?"
    if kind == "event":
        return f"on {t.get('event')}" + (f" ({', '.join(t['keywords'][:3])})" if t.get("keywords") else "")
    if kind == "schedule":
        rest = {k: v for k, v in t.items() if k != "kind" and v not in (None, "", [], {})}
        return "schedule " + " ".join(f"{k}={v}" for k, v in rest.items())[:60]
    return kind


def c_routines(ln: Link, a: list, say) -> None:
    data = ln.get("/v1/automations")
    items = data.get("automations") or []
    for x in items:
        last = f" · last {x['last_at'][:16]} {x.get('last_status') or ''}".rstrip() if x.get("last_at") else ""
        say(f"  #{x['id']:<4} {'on ' if x.get('active') else 'off'} {x.get('title') or '(untitled)'} — {_when(x.get('trig') or {})}"
            f" · ran {x.get('fired') or 0}×{last}")
    if not items:
        say("No routines yet.")
    say("Change routines with setup plan/apply (or in the panel).")


def c_connections(ln: Link, a: list, say) -> None:
    setup = _quiet(ln.get, "/v1/setup")
    conns = (setup or {}).get("options", {}).get("connections") or []
    on = [c for c in conns if c.get("connected") and not c.get("builtin")]
    for c in on:
        say(f"  ✓ {c['name']:<18} {c.get('label') or ''}")
    if setup is not None and not on:
        say("Nothing connected yet.")
    tools = _quiet(ln.get, "/v1/tools")
    if tools:
        say(f"Tools for aurel: {len(tools.get('tools') or [])} in {len(tools.get('connections') or [])} connection(s) — /tools")
    creds = _quiet(ln.get, "/v1/credentials")
    if creds and creds.get("credentials"):
        say("Saved credentials (names only): " + ", ".join(f"{c['name']} ({c['type']})" for c in creds["credentials"]))
    say(f"Connect more in the panel: {ln.panel('connections')}")


def c_db(ln: Link, a: list, say) -> None:
    if not a:
        data = ln.get("/v1/db/tables?samples=0")
        for t in data.get("tables") or []:
            cols = ", ".join(str(c.get("name", "") if isinstance(c, dict) else c) for c in (t.get("columns") or [])[:8])
            say(f"  {t.get('name'):<22} {t.get('rows', '?'):>6} rows  {cols}")
        if not data.get("tables"):
            say("No tables yet.")
        u = data.get("usage") or {}
        if u:
            say("Usage: " + " · ".join(f"{k} {v}" for k, v in u.items() if not isinstance(v, (dict, list))))
        say("Rows: db TABLE [words]")
        return
    q = "&q=" + urllib.parse.quote(" ".join(a[1:])) if a[1:] else ""
    data = ln.get(f"/v1/db/{urllib.parse.quote(a[0])}?limit=20{q}")
    rows = data.get("rows") if isinstance(data, dict) else data
    rows = rows if isinstance(rows, list) else []
    for r in rows:
        say("  " + json.dumps(r, ensure_ascii=False)[:200])
    total = data.get("total") if isinstance(data, dict) else None
    say(f"{len(rows)} row(s)" + (f" of {total}" if total is not None else ""))


RAG_USAGE_HINT = (
    'Usage: rag "QUERY" [-c COLL] [-k N] · rag ask "QUESTION" [-c COLL] · rag use COLL|all|off\n'
    '       rag bases [--json] · rag add FILE|-|--text TEXT [-c COLL] · rag doc REF [-c COLL]\n'
    '       rag guide [--out FILE] · rag mcp [-c COLL] · rag status [--json]'
)


def _rag_coll(explicit: str = "") -> str:
    if explicit:
        return explicit
    return rag_tools.default_collection(config.load().get("rag_collection", ""))


def run_rag_mcp(ln: Link, stdin=None, stdout=None, default_collection: str = "") -> int:
    """Stdio JSON-RPC 2.0 MCP bridge forwarding requests to POST /v1/rag/mcp."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for raw_line in stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError as e:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {e}"}}
            stdout.write(json.dumps(err, ensure_ascii=False, separators=(",", ":")) + "\n")
            stdout.flush()
            continue
        if not isinstance(msg, dict):
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
            stdout.write(json.dumps(err, ensure_ascii=False, separators=(",", ":")) + "\n")
            stdout.flush()
            continue
        if default_collection and msg.get("method") == "tools/call" and isinstance(msg.get("params"), dict):
            params = dict(msg["params"])
            args = dict(params.get("arguments") or {}) if isinstance(params.get("arguments"), dict) else {}
            if not args.get("collection"):
                args["collection"] = default_collection
            params["arguments"] = args
            msg = {**msg, "params": params}
        is_notif = "id" not in msg or msg.get("id") is None
        try:
            resp = ln.post("/v1/rag/mcp", msg, timeout=60)
        except (cli.ApiError, OSError) as e:
            if not is_notif:
                err = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32000, "message": str(e)}}
                stdout.write(json.dumps(err, ensure_ascii=False, separators=(",", ":")) + "\n")
                stdout.flush()
            continue
        if is_notif or resp is None or resp == "" or resp == {}:
            continue
        if isinstance(resp, str):
            try:
                resp = json.loads(resp)
            except ValueError:
                continue
        if isinstance(resp, dict):
            stdout.write(json.dumps(resp, ensure_ascii=False, separators=(",", ":")) + "\n")
            stdout.flush()
    return 0


def _rag_bases(ln: Link, as_json: bool, say, show_hint: bool = True) -> None:
    pinned = str(config.load().get("rag_collection") or "").strip()
    try:
        data = ln.get("/v1/rag", timeout=30) or {}
    except cli.ApiError as e:
        if e.status not in (404, 405):
            raise
        r = ln.post("/v1/tools/knowledge_status", {"args": {}}, timeout=30) or {}
        if r.get("status") != "done":
            say(f"✗ {r.get('reason') or r.get('error') or 'knowledge_status unavailable'}")
            if show_hint and not as_json:
                for line in RAG_USAGE_HINT.splitlines():
                    say(line)
            return
        data = r.get("result") or {}
    if as_json:
        say(json.dumps(data, ensure_ascii=False, indent=1))
        return
    for line in rag_tools.format_bases(data, pinned=pinned):
        say(line)
    if show_hint:
        for line in RAG_USAGE_HINT.splitlines():
            say(line)


def _rag_search(ln: Link, a: list, say) -> None:
    source = explicit_coll = ""
    as_json = False
    k = 8
    words = []
    i = 0
    while i < len(a):
        tok = a[i]
        if tok == "--json":
            as_json = True
            i += 1
        elif tok in ("--source", "-s") and i + 1 < len(a):
            source = a[i + 1]
            i += 2
        elif tok in ("--collection", "-c") and i + 1 < len(a):
            explicit_coll = a[i + 1]
            i += 2
        elif tok in ("-k", "--limit") and i + 1 < len(a):
            try:
                k = max(1, min(20, int(a[i + 1])))
            except ValueError:
                say(f"✗ invalid -k value: {a[i + 1]}")
                return
            i += 2
        else:
            words.append(tok)
            i += 1
    query = " ".join(words).strip()
    if not query:
        for line in RAG_USAGE_HINT.splitlines():
            say(line)
        return

    def _legacy_search():
        args: dict = {"query": query, "k": k}
        if source:
            args["source"] = source
        if explicit_coll:
            args["collection"] = explicit_coll
        r = ln.post("/v1/tools/knowledge_search", {"args": args}, timeout=60) or {}
        if r.get("status") != "done":
            say(f"✗ {r.get('reason') or r.get('error') or 'knowledge_search failed'}")
            return
        hits = r.get("result") or []
        if as_json:
            say(json.dumps(hits, ensure_ascii=False, indent=1))
            return
        if not isinstance(hits, list) or not hits:
            say(f"No RAG matches for «{query}».")
            return
        for idx, h in enumerate(hits, 1):
            if not isinstance(h, dict):
                say(f"  {idx}. {_first(h, 140)}")
                continue
            score = f"[{float(h['score']):.2f}] " if isinstance(h.get("score"), (int, float)) else ""
            title = h.get("title") or h.get("path") or h.get("source") or "match"
            src = f" · {h['source']}" if h.get("source") and h.get("source") != title else ""
            say(f"  {idx}. {score}{title}{src}")
            snippet = _first(h.get("text") or h.get("snippet") or h.get("content") or "", 160)
            if snippet:
                say(f"     {snippet}")

    if source:
        _legacy_search()
        return

    coll = _rag_coll(explicit_coll)
    try:
        res = ln.post("/v1/rag/search", {"query": query, "collection": coll, "k": k}, timeout=60) or {}
    except cli.ApiError as e:
        if e.status == 404:
            _legacy_search()
            return
        raise
    if as_json:
        say(json.dumps(res, ensure_ascii=False, indent=1))
        return
    for line in rag_tools.format_search(res, query, coll):
        say(line)


def c_rag(ln: Link, a: list, say) -> None:
    """rag [bases|status|search|ask|add|doc|use|off|guide|mcp] — direct workspace RAG DB CLI."""
    if not a:
        _rag_bases(ln, as_json=False, say=say, show_hint=True)
        return
    sub = a[0]
    if sub == "bases":
        _rag_bases(ln, as_json="--json" in a[1:], say=say, show_hint=True)
        return
    if sub == "status":
        as_json = "--json" in a
        r = ln.post("/v1/tools/knowledge_status", {"args": {}}, timeout=30) or {}
        if r.get("status") != "done":
            say(f"✗ {r.get('reason') or r.get('error') or 'knowledge_status unavailable'}")
            return
        res = r.get("result") or {}
        if as_json:
            say(json.dumps(res, ensure_ascii=False, indent=1))
            return
        docs = res.get("docs", 0)
        folders = len(res.get("folders") or [])
        mode = res.get("source_mode") or "hybrid"
        say(f"Knowledge base: {docs} document(s) · {folders} folder(s) · mode: {mode}")
        bd = res.get("breakdown")
        if isinstance(bd, dict) and bd:
            say("  sources    " + ", ".join(f"{k} ({v})" for k, v in bd.items()))
        colls = res.get("collections")
        if isinstance(colls, list) and colls:
            say("  collections " + ", ".join(str(c.get("name") if isinstance(c, dict) else c) for c in colls))
        return
    if sub == "off":
        config.save_key("rag_collection", "")
        say("Disconnected RAG collection (rag_collection cleared).")
        return
    if sub in ("use", "connect"):
        if len(a) < 2:
            pinned = str(config.load().get("rag_collection") or "").strip()
            say(f"Current RAG collection: {pinned or '(none)'}")
            say("Usage: rag use <collection|all|off>")
            return
        val = a[1].strip()
        if val.lower() in ("off", "none", "-"):
            config.save_key("rag_collection", "")
            say("Disconnected RAG collection (rag_collection cleared).")
        else:
            config.save_key("rag_collection", val)
            say(f"Connected RAG collection: {val}")
        return
    if sub == "ask":
        explicit_coll = ""
        as_json = False
        words = []
        i = 1
        while i < len(a):
            tok = a[i]
            if tok == "--json":
                as_json = True
                i += 1
            elif tok in ("--collection", "-c") and i + 1 < len(a):
                explicit_coll = a[i + 1]
                i += 2
            else:
                words.append(tok)
                i += 1
        query = " ".join(words).strip()
        if not query:
            say('Usage: rag ask "QUESTION" [-c COLL] [--json]')
            return
        coll = _rag_coll(explicit_coll)
        res = ln.post("/v1/rag/answer", {"query": query, "collection": coll}, timeout=120) or {}
        if as_json:
            say(json.dumps(res, ensure_ascii=False, indent=1))
            return
        for line in rag_tools.format_answer(res):
            say(line)
        return
    if sub == "add":
        explicit_coll = title = ref = text_arg = ""
        has_text = as_json = False
        targets = []
        i = 1
        while i < len(a):
            tok = a[i]
            if tok == "--json":
                as_json = True
                i += 1
            elif tok in ("--collection", "-c") and i + 1 < len(a):
                explicit_coll = a[i + 1]
                i += 2
            elif tok == "--title" and i + 1 < len(a):
                title = a[i + 1]
                i += 2
            elif tok == "--ref" and i + 1 < len(a):
                ref = a[i + 1]
                i += 2
            elif tok == "--text" and i + 1 < len(a):
                text_arg = a[i + 1]
                has_text = True
                i += 2
            else:
                targets.append(tok)
                i += 1
        if has_text:
            text = text_arg
            title = title or "note"
            ref = ref or rag_tools.slugify(title)
        elif targets[:1] == ["-"]:
            text = sys.stdin.read()
            title = title or "stdin"
            ref = ref or rag_tools.slugify(title)
        elif targets:
            p = Path(targets[0])
            try:
                text = p.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as e:
                say(f"✗ can't read {targets[0]}: {e}")
                return
            title = title or p.stem
            ref = ref or rag_tools.slugify(p.stem)
        else:
            say("Usage: rag add <FILE|-|--text TEXT> [-c COLL] [--title TITLE] [--ref REF] [--json]")
            return
        if not text.strip():
            say("✗ nothing to add (empty text)")
            return
        coll = _rag_coll(explicit_coll)
        r = ln.post("/v1/rag/docs", {"collection": coll, "title": title, "text": text, "ref": ref}, timeout=120) or {}
        if as_json:
            say(json.dumps(r, ensure_ascii=False, indent=1))
            return
        say(f"✓ Added doc #{r.get('doc', '?')} «{title}» to {r.get('collection') or coll} ({r.get('chunks', '?')} chunk(s), ref: {ref})")
        return
    if sub == "doc":
        explicit_coll = ""
        as_json = False
        refs = []
        i = 1
        while i < len(a):
            tok = a[i]
            if tok == "--json":
                as_json = True
                i += 1
            elif tok in ("--collection", "-c") and i + 1 < len(a):
                explicit_coll = a[i + 1]
                i += 2
            else:
                refs.append(tok)
                i += 1
        doc_ref = " ".join(refs).strip()
        if not doc_ref:
            say("Usage: rag doc REF [-c COLL] [--json]")
            return
        coll = _rag_coll(explicit_coll)
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "rag_document", "arguments": {"collection": coll, "ref": doc_ref}}}
        resp = ln.post("/v1/rag/mcp", body, timeout=60) or {}
        ok, payload = rag_tools.unwrap_mcp_result(resp)
        if not ok:
            say(f"✗ {payload}")
            return
        if as_json:
            say(json.dumps(payload, ensure_ascii=False, indent=1))
            return
        for line in rag_tools.format_document(payload, ref=doc_ref):
            say(line)
        return
    if sub == "guide":
        out_path = ""
        i = 1
        while i < len(a):
            if a[i] == "--out" and i + 1 < len(a):
                out_path = a[i + 1]
                i += 2
            else:
                i += 1
        raw = ln.get("/v1/rag.md", timeout=30)
        text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False, indent=1)
        if out_path:
            try:
                Path(out_path).write_text(text, encoding="utf-8")
            except OSError as e:
                say(f"✗ can't write {out_path}: {e}")
                return
            say(f"✓ Saved RAG guide to {out_path}")
            return
        for line in text.splitlines():
            say(line)
        return
    if sub == "mcp":
        explicit_coll = ""
        i = 1
        while i < len(a):
            if a[i] in ("--collection", "-c") and i + 1 < len(a):
                explicit_coll = a[i + 1]
                i += 2
            else:
                i += 1
        if not explicit_coll:
            pinned = str(config.load().get("rag_collection") or "").strip()
            explicit_coll = pinned if pinned and pinned != "all" else ""
        run_rag_mcp(ln, sys.stdin, sys.stdout, default_collection=explicit_coll)
        return
    _rag_search(ln, a[1:] if sub == "search" else a, say)


def c_logs(ln: Link, a: list, say) -> None:
    pr = _quiet(ln.get, "/v1/problems" + ("?all=true" if "--all" in a else ""))
    if pr is not None:
        items = pr.get("problems") or []
        for p in items[:20]:
            done = " (solved)" if p.get("resolved") else ""
            say(f"  ! {str(p.get('last') or '')[:16]} {p.get('kind') or ''} «{p.get('title') or p.get('ref') or ''}» ×{p.get('count') or 1}{done}"
                f" — {_first(p.get('error'), 110)}")
            if p.get("fix") and not p.get("resolved"):
                say(f"      fix: {p['fix']}")
        say(f"{len(items)} problem(s)" + ("" if "--all" in a else " open (--all: solved too)"))
    tasks = (_quiet(ln.get, "/v1/tasks?limit=10") or {}).get("tasks") or []
    if tasks:
        say("Recent API tasks:")
        for t in tasks:
            say(f"  #{t['id']:<6} {t.get('agent'):<12} {t.get('status'):<8} {_first(t.get('task'), 70)}")


def c_credit(ln: Link, a: list, say) -> None:
    try:
        data = ln.get("/v1/llm/models")
    except cli.ApiError as e:
        if e.status == 403:
            say("This key has no «AI from the workspace» — run aurel login again and pick «Use agents and tools».")
            return
        raise
    b = data.get("budget") or {}
    say(f"AI for this key today: ${float(b.get('used') or 0):.2f} used of ${float(b.get('day') or 0):.2f} "
        f"(${float(b.get('left') if b.get('left') is not None else 0):.2f} left · resets at midnight UTC)")
    say(f"Models: {len(data.get('data') or [])} · default {data.get('default') or 'none'} — /model workspace:auto uses them")
    say(f"The workspace's AI credit and top-ups: {ln.url} → Billing. Your own key costs nothing here: aurel keys.")


def c_setup(ln: Link, a: list, say, ask=input) -> None:
    """setup export [FILE] · plan FILE · apply FILE [--yes] · backups · undo ID — like `aurel setup`, with `say` and `ask`."""
    sub = a[0] if a else "export"
    if sub in ("plan", "apply"):
        if len(a) < 2:
            say(f"Usage: setup {sub} FILE   (setup export FILE writes one to edit)")
            return
        try:
            spec = json.loads(open(a[1], encoding="utf-8").read())
        except (OSError, ValueError) as e:
            say(f"✗ can't read {a[1]}: {e}")
            return
        spec.pop("options", None)
        p = ln.post("/v1/setup/plan", {"setup": spec})
        for w in p.get("warnings") or []:
            say(f"⚠ {w}")
        for e in p.get("errors") or []:
            say(f"✗ {e}")
        for c in p.get("changes") or []:
            say("• " + " ".join(str(c.get(k, "")) for k in ("kind", "target", "action")) + " "
                + " ".join(f"{k}={v}" for k, v in c.items() if k not in ("kind", "target", "action")))
        say(str(p.get("summary") or ""))
        if sub == "plan" or not p.get("ok") or not p.get("changes"):
            return
        if "--yes" not in a:
            try:
                yes = ask("Apply these changes? [y/N] ").strip().lower() in ("y", "yes")
            except (EOFError, KeyboardInterrupt):
                yes = False
            if not yes:
                say("Nothing changed.")
                return
        r = ln.post("/v1/setup/apply", {"setup": spec, "confirm": True})
        for x in r.get("results") or []:
            say(("✓ " if x.get("ok") else "✗ ") + f"{x.get('kind')} {x.get('target')} {x.get('error', '')}".rstrip())
        say(str(r.get("summary") or "") + (f" · undo: setup undo {r['backup']}" if r.get("backup") else ""))
        return
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            cli.c_setup(a)
    except SystemExit:
        pass
    for line in buf.getvalue().rstrip("\n").splitlines():
        say(line)


COMMANDS = {
    "ws": (c_ws, "the workspace at a glance"),
    "agents": (c_agents, "the team: who is busy"),
    "ask": (c_ask, "one message to an agent (/ask NAME text)"),
    "workflows": (c_workflows, "list · show ID · run ID [name=value] [--test] · runs ID · watch RUN"),
    "approvals": (c_approvals, "drafts waiting for ✅ (approve them in Telegram or the panel)"),
    "governance": (c_governance, "who decides what: controls + tool verdicts (--agent A · --all · connections · set)"),
    "iam": (c_iam, "agent identities: IAM mode, issuer, roles, drift"),
    "routines": (c_routines, "automations: when they run, on/off"),
    "connections": (c_connections, "what the workspace is connected to"),
    "db": (c_db, "the workspace database (/db · /db TABLE [words])"),
    "rag": (c_rag, "RAG knowledge bases (/rag · /rag search · /rag ask · /rag use COLL · /rag add · /rag doc)"),
    "logs": (c_logs, "problems + recent tasks (/logs --all)"),
    "credit": (c_credit, "today's AI budget of this key"),
    "setup": (c_setup, "setup export|plan|apply FILE — change the workspace from a JSON file"),
}


def run(name: str, a: list, say, **kw) -> bool:
    """Run one workspace command. False when no workspace is connected (and `say` told how to connect one)."""
    ln = link()
    if not ln:
        for line in NEED_WS.format(name=name).splitlines():
            say(line)
        return False
    fn = COMMANDS[name][0]
    try:
        fn(ln, a, say, **kw)
    except cli.ApiError as e:
        if e.status == 403:
            say(f"✗ this key may not do that — {e.detail} (aurel login again and pick «Also change setup» for setup changes)")
        elif e.status == 423:
            say("✗ the workspace is paused — nothing runs until the owner resumes it")
        else:
            say(f"✗ {e}")
    return True


def cli_command(name: str):
    """The `aurel NAME …` form of a workspace command."""
    def fn(a: list) -> None:
        if a[:1] in (["-h"], ["--help"]):
            print(USAGE)
            return
        out_say = (lambda s: print(s, file=sys.stderr)) if name == "rag" and a[:1] == ["mcp"] else print
        if not run(name, a, out_say):
            raise SystemExit(1)
    return fn
