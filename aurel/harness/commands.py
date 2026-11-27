"""The slash commands of the REPL: /help /model /tools /approvals /permissions /sandbox /clear /compact /resume /cost /exit.

Each command is `fn(app, arg) -> None` where `app` is the running repl.App (agent, session, printing). `run()` returns False when the
REPL should end.
"""
from __future__ import annotations

from pathlib import Path

from .. import cli
from . import compact, config, modelcmds, permissions, sandbox, session as sessions
from .models import catalog, registry
from .models.base import ModelError
from .tools import workspace
from .ui import money, short


def c_help(app, arg: str) -> None:
    app.say("Commands:")
    for name, (_, text) in COMMANDS.items():
        app.say(f"  /{name:<10} {text}")
    app.say("Keys: Enter sends · a line ending with \\ continues on the next line · Ctrl+C stops the answer · Ctrl+D or /exit quits")
    app.say("Memory: put notes for the agent in AUREL.md (project root) or ~/.aurel/AUREL.md")


def c_model(app, arg: str) -> None:
    words = arg.split()
    if not words:
        info = app.agent.provider.info
        app.say(f"Model: {info.id} (context {short(info.context)} tokens)")
        for line in modelcmds.describe_default(app.cfg, app.root):
            app.say(line)
        app.say("/model NAME switches · /model NAME --save keeps it as your default · --project as this project's · "
                "/model list [provider] shows what you can use")
        return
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


def c_exit(app, arg: str) -> None:
    raise SystemExit(0)


COMMANDS = {
    "help": (c_help, "this list"),
    "model": (c_model, "show or switch the model (/model NAME [--save|--project] · /model list)"),
    "tools": (c_tools, "the tools the agent can use (/tools refresh reloads the workspace's)"),
    "approvals": (c_approvals, "workspace drafts waiting for ✅"),
    "permissions": (c_permissions, "the allow / ask / deny rules (/permissions trust|untrust for the project file)"),
    "sandbox": (c_sandbox, "how shell commands run (/sandbox auto|strict|off · /sandbox net off|local|on)"),
    "clear": (c_clear, "start a new conversation (the old one stays saved)"),
    "compact": (c_compact, "summarise the conversation to free space (/compact [what to keep])"),
    "resume": (c_resume, "list saved conversations or continue one (/resume N)"),
    "cost": (c_cost, "tokens and cost of this conversation"),
    "exit": (c_exit, "quit (Ctrl+D works too)"),
}
ALIASES = {"quit": "exit", "q": "exit", "h": "help", "?": "help"}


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
