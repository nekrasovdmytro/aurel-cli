"""The slash commands of the REPL — the harness's own (/model /config /status /context /compact /resume /init /doctor …), the
workspace's (/ws /agents /ask /workflows /approvals /routines /connections /db /logs /credit /setup — see wscmds.py) and the
sign-in ones (/login /logout /workspace).

Each command is `fn(app, arg) -> None` where `app` is the running repl.App (agent, session, printing). `run()` returns False when the
REPL should end.
"""
from __future__ import annotations

import contextlib
import io
import json
import shlex
from pathlib import Path

from .. import cli
from . import compact, config, doctor, memory, modelcmds, paths, permissions, sandbox, session as sessions, wscmds
from .models import catalog, registry
from .models.base import ModelError
from .tools import workspace
from .ui import money, short

PICK_PER_PROVIDER = 6
SETTABLE = {"max_steps": int, "context": int, "effort": str, "sandbox": str, "sandbox_net": str}
INIT_PROMPT = """Look at this project and write {name} in its root: the notes a new teammate (or agent) needs before changing anything.
Read the README, the build/test files and the main folders first. Keep it short (≤ 80 lines), plain and exact:
- what the project is, in two lines
- how to set it up, run it, test it and lint it (exact commands)
- the layout: main folders and what lives where
- rules and habits the code follows (naming, style, things never to do), only those you actually see
Don't invent anything you didn't read. Then show me what you wrote."""
INIT_AGAIN = """{name} exists. Read it, then read the project, and improve it: fix what is out of date, add exact commands or rules
that are missing, cut what doesn't help. Keep it short. Show me the changes."""


def c_help(app, arg: str) -> None:
    groups = (("This session", HARNESS), ("Your workspace", WORKSPACE), ("Sign-in", SIGNIN))
    for title, names in groups:
        app.say(f"{title}:")
        for name in names:
            app.say(f"  /{name:<12} {COMMANDS[name][1]}")
    if not registry.workspace()[0]:
        app.say("(no workspace connected — the workspace commands say how to connect one; everything else works without it)")
    app.say("Keys: Enter sends · a line ending with \\ continues on the next line · Ctrl+C stops the answer · Ctrl+D or /exit quits")
    app.say("Memory: put notes for the agent in AUREL.md (project root) or ~/.aurel/AUREL.md")


def c_model(app, arg: str) -> None:
    words = arg.split()
    if not words:
        info = app.agent.provider.info
        app.say(f"Model: {info.id} (context {short(info.context)} tokens)")
        for line in modelcmds.describe_default(app.cfg, app.root):
            app.say(line)
        app.picks = []
        for e in catalog.scan():
            if e.ok and e.models:
                for name, note in e.models[:PICK_PER_PROVIDER]:
                    app.picks.append(name)
                    here = "  ← now" if name == info.id else ""
                    app.say(f"  {len(app.picks):>2}. {name:<48} {note}".rstrip() + here)
        if not app.picks:
            app.say("No other model is ready to use — aurel keys set openrouter|openai|anthropic, or start Ollama.")
        app.say("/model N picks one · /model NAME [--save|--project] · /model list [provider] shows every model")
        return
    if words[0].isdigit():
        picks = getattr(app, "picks", [])
        n = int(words[0])
        if not 1 <= n <= len(picks):
            app.say("✗ no such number — /model shows the list")
            return
        words[0] = picks[n - 1]
    if words[0] == "list":
        entries = catalog.scan(tuple(words[1:2]) if words[1:2] and words[1] in registry.PROVIDERS else registry.PROVIDERS)
        for line in modelcmds.overview(entries, show=40 if words[1:2] else 5):
            app.say(line)
        return
    name = words[0]
    try:
        app.agent.set_provider(registry.provider(name, app.cfg))
    except ModelError as e:
        app.say(f"✗ {e}")
        return
    if "--save" in words:
        config.save_model(name)
    if "--project" in words:
        config.save_model(name, app.root)
    saved = " · saved as your default" if "--save" in words else " · saved as this project's default" if "--project" in words else ""
    app.say(f"Model: {name}{saved}")


def c_tools(app, arg: str) -> None:
    reg = app.agent.registry
    if arg == "refresh":
        app.say("· " + (workspace.connect(reg) or "No workspace connected (aurel login <URL>)."))
        return
    for n in reg.names():
        t = reg.get(n)
        app.say(f"  {n:<28} {t.kind:<9} {t.description.splitlines()[0][:70]}")
    ws = reg.workspace
    if ws and ws.error:
        app.say(f"Workspace tools off: {ws.error} (/tools refresh tries again)")
    elif ws:
        loaded = sum(1 for n in reg.names() if n.startswith(workspace.PREFIX))
        app.say(f"Workspace: {len(ws.catalog)} tools in {len(ws.connections)} connection(s), {loaded} loaded · /tools refresh reloads")


def c_approvals(app, arg: str) -> None:
    ws = app.agent.registry.workspace
    if not ws:
        app.say("No workspace connected (aurel login <URL>).")
        return
    if arg.split()[:1] and arg.split()[0] in ("approve", "reject", "yes", "no"):
        wscmds.c_approvals(wscmds.Link(ws.url, ws.key), ["approve"], app.say)
        return
    try:
        mine, waiting, how = ws.approvals(app.agent.ctx)
    except (cli.ApiError, OSError) as e:
        app.say(f"✗ {e}")
        return
    ids = {d["id"] for d in mine}
    for d in mine:
        state = "waits for ✅" if any(a.get("id") == d["id"] for a in waiting) else "no longer waiting (approved or declined)"
        app.say(f"  ✅ #{d['id']} {d['tool']} — made in this conversation, {state}")
    for a in waiting:
        if a.get("id") not in ids:
            first = str(a.get("preview") or "").splitlines()[0][:90] if a.get("preview") else ""
            app.say(f"  ✅ #{a.get('id')} {a.get('what', '')} — {first}")
    if not mine and not waiting:
        app.say("No drafts wait for ✅.")
    app.say(how or "Approve them in the workspace (Telegram or the panel) — aurel cannot approve.")


def c_permissions(app, arg: str) -> None:
    perms = app.agent.permissions
    if arg in ("trust", "untrust"):
        app.say(perms.trust(arg == "trust"))
        return
    if arg:
        app.say("Usage: /permissions · /permissions trust · /permissions untrust")
        return
    perms.load()
    app.say("Rules (deny > ask > allow; then the defaults):")
    for line in perms.describe() or ["  (no rules yet — answer «a» in a permission question, or edit ~/.aurel/permissions.json)"]:
        app.say(line)
    app.say("Defaults: reads inside the project and workspace tools run; file writes, shell and web pages ask"
            + (" (--yes: writes inside the project run, and shell inside the sandbox with no network)." if perms.yes else "."))
    app.say("Shell: " + app.agent.ctx.sandbox.describe() + " — /sandbox")
    app.say("Never allowed: writes into .git/ or ~/.aurel, reading keys (~/.ssh, ~/.aws, ~/.aurel/config.json); .env files always ask.")
    app.say(f"Files: {permissions.person_file()} (yours, also per project) · {permissions.project_file(perms.root)} (the project's: "
            "its allow rules count only after /permissions trust)")


def c_sandbox(app, arg: str) -> None:
    box = app.agent.ctx.sandbox
    words = arg.split()
    if words[:1] == ["net"] and len(words) == 2 and words[1] in sandbox.NETS:
        box.net = words[1]
    elif len(words) == 1 and words[0] in sandbox.MODES:
        box.mode = words[0]
    elif words:
        app.say("Usage: /sandbox · /sandbox auto|strict|off · /sandbox net off|local|on   (this session only; "
                'config.json "sandbox" / "sandbox_net" keep it)')
        return
    app.say(box.describe())
    if box.active:
        app.say("  writable: the project, " + ", ".join(dict.fromkeys(box.writable)))
        app.say("  never readable: " + ", ".join(sandbox.KEY_PLACES) + ", ~/.aurel · blocked: the project's .git/hooks and .git/config")
    if box.mode != "off" and not box.kind:
        app.say("  " + ("install bubblewrap (apt/dnf install bubblewrap) to get one" if sandbox.platform.system() == "Linux"
                        else "this OS has no sandbox aurel can use"))


def c_clear(app, arg: str) -> None:
    app.new_session()
    app.say(f"New conversation ({app.session.id}). The old one is saved — /resume brings it back.")


def c_compact(app, arg: str) -> None:
    app.say(compact.compact(app.session, app.agent.provider, arg).text)


def c_resume(app, arg: str) -> None:
    if not arg:
        items = sessions.listing(app.cwd)[:15]
        if not items:
            app.say("No saved conversations yet.")
        for i, x in enumerate(items, 1):
            here = "" if x["cwd"] == app.cwd else f"  ({Path(x['cwd']).name or x['cwd']})"
            app.say(f"  {i:>2}. {x['id']}  {x['title'] or '(empty)'}{here}")
        if items:
            app.say("Resume: /resume <number or id>")
        return
    path = sessions.find(arg, app.cwd)
    if not path:
        app.say(f"✗ no single saved conversation matches «{arg}» — /resume lists them")
        return
    app.open_session(sessions.load(path))
    app.say(f"Resumed {app.session.id}: {len(app.session.history)} message(s).")


def c_cost(app, arg: str) -> None:
    s = app.session
    cost = money(s.cost) + (" + unknown (some calls had no price)" if s.cost_unknown else "")
    app.say(f"Session {s.id}: ↑ {short(s.tokens_in)} ↓ {short(s.tokens_out)} tokens · {cost}")


def c_config(app, arg: str) -> None:
    words = arg.split()
    if words[:1] == ["set"] and len(words) == 3 and words[1] in SETTABLE:
        key, value = words[1], words[2]
        try:
            v = SETTABLE[key](value)
        except ValueError:
            app.say(f"✗ {key} is a number")
            return
        ok = {"effort": ("low", "medium", "high", "xhigh", "max", "-"), "sandbox": sandbox.MODES, "sandbox_net": sandbox.NETS}.get(key)
        if ok and v not in ok:
            app.say(f"✗ {key}: one of {', '.join(ok)}")
            return
        config.save_key(key, "" if v == "-" else v)
        app.cfg = {**app.cfg, key: config.load()[key]}
        if key == "max_steps":
            app.agent.max_steps = v
        if key == "sandbox":
            app.agent.ctx.sandbox.mode = v
        if key == "sandbox_net":
            app.agent.ctx.sandbox.net = v
        app.say(f"Saved {key} = {v} in {paths.home() / 'config.json'}")
        return
    if words:
        app.say(f"Usage: /config · /config set KEY VALUE   (KEY: {', '.join(SETTABLE)})")
        return
    cfg = config.load()
    app.say(f"Settings ({paths.home() / 'config.json'}):")
    app.say(f"  model        {cfg['model'] or '(none saved — chosen on start)'}" +
            (f" · this project: {config.project_model(app.root)}" if config.project_model(app.root) else ""))
    for k in ("max_steps", "context", "effort", "sandbox", "sandbox_net"):
        app.say(f"  {k:<12} {cfg[k] if cfg[k] not in ('', 0) else '(default)'}")
    app.say(f"  sandbox_write {', '.join(cfg['sandbox_write']) or '(none)'}")
    app.say("Change: /config set KEY VALUE · the model: /model NAME --save · rules: /permissions · keys: aurel keys")


def c_status(app, arg: str) -> None:
    info, s = app.agent.provider.info, app.session
    app.say(f"aurel {cli.VERSION} · model {info.id} · conversation {s.id}")
    branch = paths.git_branch(app.root)
    app.say(f"  project   {app.root}" + (f" (git: {branch})" if branch else ""))
    mem = memory.files()
    app.say("  memory    " + (", ".join(str(p) for p in mem) if mem else "none — /init writes AUREL.md"))
    app.say("  shell     " + app.agent.ctx.sandbox.describe())
    app.say("  asking    " + ("--yes: writes inside the project run without asking" if app.agent.permissions.yes else
                             "file writes, shell and web pages ask") + " · /permissions")
    url, _ = registry.workspace()
    ws = app.agent.registry.workspace
    if not url:
        app.say("  workspace none — /login URL connects one (optional)")
    else:
        name = cli.cfg().get("current") or "env"
        tools = f"{len(ws.catalog)} tools" if ws and not ws.error else (f"tools off: {ws.error}" if ws else "tools not loaded")
        app.say(f"  workspace «{name}» {url} · {tools}")
    app.say(f"  used      ↑ {short(s.tokens_in)} ↓ {short(s.tokens_out)} tokens · {money(s.cost)} · /context · /cost")


def c_context(app, arg: str) -> None:
    window = app.agent.provider.info.context or 0
    system = len(json.dumps(app.agent.system(), ensure_ascii=False)) // 4
    tools = len(json.dumps(app.agent.registry.schemas(), ensure_ascii=False)) // 4
    hist = compact.estimate(app.session.history)
    used = app.session.last_input or system + tools + hist
    pct = f" ({used * 100 // window} % of {short(window)})" if window else ""
    app.say(f"Context: about {short(used)} tokens{pct}" + (" — measured by the last call" if app.session.last_input else " — estimated"))
    app.say(f"  system prompt + memory  ~{short(system)}")
    app.say(f"  tool definitions        ~{short(tools)} ({len(app.agent.registry.names())} tools)")
    app.say(f"  conversation            ~{short(hist)} ({len(app.session.history)} messages)")
    if window:
        bar = int(min(used / window, 1) * 30)
        app.say("  [" + "#" * bar + "." * (30 - bar) + f"]  aurel compacts by itself at {int(compact.THRESHOLD * 100)} % · /compact now")


def c_init(app, arg: str) -> None:
    target = app.root / memory.NAME
    app.say(f"{'Improving' if target.is_file() else 'Writing'} {target} — the agent reads the project first; you approve the write.")
    app.turn((INIT_AGAIN if target.is_file() else INIT_PROMPT).format(name=target))


def c_doctor(app, arg: str) -> None:
    checks = doctor.run(offline=arg == "--offline")
    for c in checks:
        app.say(f"{doctor.MARK[c.status]} {c.what:<17} {c.found}")
    bad = sum(c.status == doctor.BAD for c in checks)
    app.say("All good." if not bad and all(c.status == doctor.OK for c in checks) else f"{bad} broken." if bad else "Worth a look, nothing broken.")


def _quietly(fn, a: list) -> str:
    """Run a single-file CLI command; its output (and a die() message) as text."""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            fn(a)
    except SystemExit:
        pass
    return buf.getvalue().rstrip("\n")


def _rewire(app) -> None:
    """After the workspace changed: drop the old one's tools, load the new one's."""
    reg = app.agent.registry
    reg.drop(workspace.PREFIX)
    for name in ("approvals", "ws_tools"):
        reg.tools.pop(name, None)
    reg.wire = {w: n for w, n in reg.wire.items() if n in reg.tools}
    reg.workspace, reg.loader, reg.extra = None, None, ""
    line = workspace.connect(reg)
    app.say("· " + (line or "no workspace connected — aurel works with your own model keys"))


def c_login(app, arg: str) -> None:
    words = arg.split()
    if not any(w.startswith("http") for w in words):
        app.say("Usage: /login https://<your-workspace>.ai-agents-farm.de [--key] [--name NAME]")
        app.say("You get a code here and approve it in the workspace panel; the key comes back to this terminal only.")
        return
    try:
        cli.c_login(words)                 # prints the code and waits for the approval (Ctrl+C stops waiting)
    except SystemExit:
        return
    except KeyboardInterrupt:
        app.say("(stopped — nothing was saved)")
        return
    _rewire(app)


def c_logout(app, arg: str) -> None:
    for line in _quietly(cli.c_logout, arg.split()[:1]).splitlines():
        app.say(line)
    _rewire(app)


def c_workspace(app, arg: str) -> None:
    c = cli.cfg()
    if not arg:
        if not c["workspaces"]:
            app.say("No workspace connected — /login URL connects one.")
        for n, w in c["workspaces"].items():
            app.say(("* " if n == c.get("current") else "  ") + f"{n:<16} {w.get('url')}")
        if c["workspaces"]:
            app.say("/workspace NAME switches · /login URL adds one · /logout [NAME] forgets one")
        return
    out = _quietly(cli.c_use, [arg.strip()])
    app.say(out)
    if out.startswith("✓"):
        _rewire(app)


def ws_command(name: str):
    """A workspace command (wscmds) as a slash command: arguments split like a shell would."""
    def fn(app, arg: str) -> None:
        try:
            words = shlex.split(arg)
        except ValueError:
            words = arg.split()
        kw = {"ask": {"chats": app.chats}, "setup": {"ask": app.read}}.get(name, {})
        wscmds.run(name, words, app.say, **kw)
    return fn


def c_exit(app, arg: str) -> None:
    raise SystemExit(0)


COMMANDS = {
    "help": (c_help, "this list"),
    "model": (c_model, "pick or switch the model (/model · /model N · /model NAME [--save|--project] · /model list)"),
    "config": (c_config, "your settings (/config set KEY VALUE)"),
    "status": (c_status, "model, project, memory, sandbox, workspace, usage"),
    "context": (c_context, "how full the context window is, and with what"),
    "cost": (c_cost, "tokens and cost of this conversation"),
    "tools": (c_tools, "the tools the agent can use (/tools refresh reloads the workspace's)"),
    "permissions": (c_permissions, "the allow / ask / deny rules (/permissions trust|untrust for the project file)"),
    "sandbox": (c_sandbox, "how shell commands run (/sandbox auto|strict|off · /sandbox net off|local|on)"),
    "clear": (c_clear, "start a new conversation (the old one stays saved)"),
    "compact": (c_compact, "summarise the conversation to free space (/compact [what to keep])"),
    "resume": (c_resume, "list saved conversations or continue one (/resume N)"),
    "init": (c_init, "write (or improve) AUREL.md — the project notes the agent reads first"),
    "doctor": (c_doctor, "is everything in order (/doctor --offline skips the network)"),
    "exit": (c_exit, "quit (Ctrl+D works too)"),
    "ws": (ws_command("ws"), "the workspace at a glance"),
    "agents": (ws_command("agents"), "the workspace's agents: who is busy"),
    "ask": (ws_command("ask"), "talk to one agent (/ask NAME text — the chat goes on per agent)"),
    "workflows": (ws_command("workflows"), "list · show ID · run ID [name=value] [--test] · runs ID · watch RUN"),
    "approvals": (c_approvals, "drafts waiting for ✅ (the owner approves them in Telegram or the panel)"),
    "governance": (ws_command("governance"), "who decides what: the workspace's controls + every tool's verdict (--agent A · --all)"),
    "routines": (ws_command("routines"), "automations: when they run, on/off, last run"),
    "connections": (ws_command("connections"), "what the workspace is connected to"),
    "db": (ws_command("db"), "the workspace database (/db · /db TABLE [words])"),
    "rag": (ws_command("rag"), "search workspace RAG knowledge (/rag QUERY · /rag status)"),
    "logs": (ws_command("logs"), "problems the workspace noticed + recent tasks (/logs --all)"),
    "credit": (ws_command("credit"), "today's AI budget of this key"),
    "setup": (ws_command("setup"), "change agents, models, routines from a JSON file (/setup export|plan|apply FILE)"),
    "login": (c_login, "connect a workspace (/login URL — approve the code in the panel)"),
    "logout": (c_logout, "forget a workspace on this computer (/logout [NAME])"),
    "workspace": (c_workspace, "list connected workspaces or switch (/workspace NAME)"),
}
HARNESS = ("help", "model", "config", "status", "context", "cost", "tools", "permissions", "sandbox", "clear", "compact", "resume",
           "init", "doctor", "exit")
WORKSPACE = ("ws", "agents", "ask", "rag", "workflows", "approvals", "governance", "routines", "connections", "db", "logs", "credit", "setup")
SIGNIN = ("login", "logout", "workspace")
ALIASES = {"quit": "exit", "q": "exit", "h": "help", "?": "help", "new": "clear", "reset": "clear", "continue": "resume",
           "settings": "config", "usage": "cost", "wf": "workflows", "switch": "workspace", "kb": "rag", "gov": "governance"}


def run(app, line: str) -> bool:
    """Run one /command line. False = quit."""
    name, _, arg = line[1:].strip().partition(" ")
    name = ALIASES.get(name, name)
    if name not in COMMANDS:
        app.say(f"Unknown command /{name} — /help lists them.")
        return True
    try:
        COMMANDS[name][0](app, arg.strip())
    except SystemExit:
        return False
    return True
