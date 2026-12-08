"""The slash commands of the REPL — the harness's own (/model /config /status /context /compact /resume /export /memory /mode
/keys /init /doctor /update /shortcuts …), the workspace's (/ws /agents /ask /workflows /approvals /governance /iam /routines
/connections /db /logs /credit /setup — see wscmds.py) and the sign-in ones (/login /logout /workspace).

Each command is `fn(app, arg) -> None` where `app` is the running repl.App (agent, session, printing). `run()` returns False when the
REPL should end. HINTS holds each command's arguments as the menu shows them ("[…]" = optional; Enter on it runs at once).
On a terminal `app.pick(title, options, keys, filter)` is the arrow-key menu (None without one: the numbered lists stay).
"""
from __future__ import annotations

import contextlib
import getpass
import io
import json
import shlex
import time
from pathlib import Path

from .. import cli
from . import compact, config, doctor, lineedit, memory, modelcmds, paths, permissions, sandbox, session as sessions, update, wscmds
from .models import catalog, keys, registry
from .models.base import ModelError
from .secrets import mask
from .tools import workspace
from .ui import money, short

PICK_PER_PROVIDER = 6
SETTABLE = {"max_steps": int, "context": int, "effort": str, "sandbox": str, "sandbox_net": str, "focus": str, "rag_collection": str}
CONFIG_VALUES = {"effort": ("low", "medium", "high", "xhigh", "max", "-"), "sandbox": sandbox.MODES, "sandbox_net": sandbox.NETS,
                 "focus": ("general", "workspace")}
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
    app.say("Also: !command runs a shell command · # note saves to AUREL.md · @path attaches a file · ? or /shortcuts lists the keys")
    app.say("Memory: put notes for the agent in AUREL.md (project root) or ~/.aurel/AUREL.md")


def c_shortcuts(app, arg: str) -> None:
    wide = max(len(k) for k, _ in lineedit.SHORTCUTS)
    app.say("Keys and prefixes" + ("" if getattr(app, "editor", None) else " (the menus and keys need a real terminal; "
                                                                           "here: /commands, !, #, @ and \\ work)") + ":")
    for k, v in lineedit.SHORTCUTS:
        app.say(f"  {k:<{wide}}  {v}")


def c_model(app, arg: str) -> None:
    words = arg.split()
    if not words and getattr(app, "pick", None):
        info = app.agent.provider.info
        app.say(f"Model: {info.id} (context {short(info.context)} tokens) · looking up the models you can use …")
        opts = [(name, (note + "  ← now" if name == info.id else note).strip()) for e in catalog.scan() if e.ok for name, note in e.models]
        if not opts:
            app.say("No other model is ready to use — aurel keys set openrouter|openai|anthropic, or start Ollama.")
            return
        now = next((i for i, (name, _) in enumerate(opts) if name == info.id), 0)
        n = app.pick("Pick a model (type to filter · Enter switches · Esc keeps the current one):", opts, None, True, now)
        if n is None:
            app.say(f"Kept {info.id}.")
            return
        words = [opts[n][0]]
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
    if not arg and getattr(app, "pick", None):
        items = sessions.listing(app.cwd)[:50]
        if not items:
            app.say("No saved conversations yet.")
            return
        opts = [(f"{x['id']}  {x['title'] or '(empty)'}", "" if x["cwd"] == app.cwd else (Path(x["cwd"]).name or x["cwd"])) for x in items]
        n = app.pick("Resume which conversation? (type to filter)", opts, None, True)
        if n is None:
            return
        arg = items[n]["id"]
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
        if key == "max_steps" and v < 1:
            app.say("✗ max_steps must be at least 1")
            return
        if key == "context" and v < 0:
            app.say("✗ context must be 0 (default) or a positive number")
            return
        ok = CONFIG_VALUES.get(key)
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
        if key == "rag_collection":
            from . import focus
            app.agent.registry.rag_collection = app.cfg["rag_collection"]
            focus.apply(app.agent.registry, getattr(app, "focus", focus.GENERAL))
        app.say(f"Saved {key} = {v} in {paths.home() / 'config.json'}")
        return
    if words:
        app.say(f"Usage: /config · /config set KEY VALUE   (KEY: {', '.join(SETTABLE)})")
        return
    cfg = config.load()
    app.say(f"Settings ({paths.home() / 'config.json'}):")
    app.say(f"  model        {cfg['model'] or '(none saved — chosen on start)'}" +
            (f" · this project: {config.project_model(app.root)}" if config.project_model(app.root) else ""))
    for k in ("focus", "rag_collection", "max_steps", "context", "effort", "sandbox", "sandbox_net"):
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
    mode = getattr(app.agent.permissions, "mode", permissions.NORMAL)
    app.say(f"  mode      {mode} — {permissions.MODE_NOTE[mode]} · /mode or Shift+Tab")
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


def c_mode(app, arg: str) -> None:
    perms = app.agent.permissions
    if arg:
        if arg not in permissions.MODES:
            app.say(f"Usage: /mode [{'|'.join(permissions.MODES)}]   (Shift+Tab cycles them on a terminal)")
            return
        app.set_mode(arg)
    for m in permissions.MODES:
        app.say(("* " if m == perms.mode else "  ") + f"{m:<13} {permissions.MODE_NOTE[m]}")
    app.say("Shift+Tab cycles the mode · /mode NAME sets it (this session only)")


def c_focus(app, arg: str) -> None:
    from . import focus
    if arg:
        if arg not in focus.FOCI:
            app.say(f"Usage: /focus [{'|'.join(focus.FOCI)}]")
            return
        app.set_focus(arg)
        if arg == focus.WORKSPACE and not app.ws_name:
            app.say("· no workspace connected yet — /login URL connects one; files and shell keep working")
    for f in focus.FOCI:
        app.say(("* " if f == app.focus else "  ") + f"{f:<10} {focus.NOTE[f]}")
    app.say("/focus NAME switches (the conversation stays) · aurel --workspace / --general at start · /config set focus NAME for the default")


def c_color(app, arg: str) -> None:
    """Turn ANSI colors on or off for this session (/color [on|off])."""
    a = arg.strip().lower()
    if a in ("on", "off"):
        on = a == "on"
        if hasattr(app, "set_color"):
            app.set_color(on)
        else:
            from . import theme
            theme.set_override(on)
            if hasattr(app, "renderer"):
                app.renderer.set_color(on)
    elif a:
        app.say("Usage: /color [on|off]")
        return
    t = getattr(getattr(app, "renderer", None), "theme", None)
    if t is not None and t.on:
        hl = "on" if t.hyperlinks else "off"
        app.say(f"Color: on (tier: {t.tier}, hyperlinks: {hl}) · /color off disables")
    else:
        app.say("Color: off · /color on enables")


def c_export(app, arg: str) -> None:
    """The conversation as Markdown (or JSON when the file ends with .json), secrets masked."""
    path = Path(arg).expanduser() if arg else Path(app.cwd) / f"aurel-{app.session.id}.md"
    path = path if path.is_absolute() else Path(app.cwd) / path
    unmask = getattr(app.agent.shield, "unmask", lambda t: t)
    if path.suffix == ".json":
        text = json.dumps(app.session.history, ensure_ascii=False, indent=1)
    else:
        text = transcript_md(app.session, app.agent.provider.info.id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(mask(unmask(text)), encoding="utf-8")
    except OSError as e:
        app.say(f"✗ can't write {path}: {e}")
        return
    app.say(f"Exported {len(app.session.history)} message(s) to {path}")


def transcript_md(session, model: str) -> str:
    """A readable Markdown transcript of a session's history."""
    out = [f"# aurel conversation {session.id}", "", f"model {model} · exported {time.strftime('%Y-%m-%d %H:%M')}", ""]
    for m in session.history:
        role, content = m.get("role"), m.get("content")
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False) if content else ""
        if role == "user":
            out += ["## You", "", text, ""]
        elif role == "assistant":
            out += ["## aurel", ""] + ([text, ""] if text else [])
            for c in m.get("tool_calls") or []:
                fn = c.get("function") or {}
                out.append(f"- tool `{fn.get('name')}` {str(fn.get('arguments') or '')[:300]}")
            if m.get("tool_calls"):
                out.append("")
        elif role == "tool":
            body = text.replace("<<<tool result>>>\n", "").replace("\n<<<end of tool result>>>", "")
            out += ["```", body[:3000] + ("\n…" if len(body) > 3000 else ""), "```", ""]
    return "\n".join(out)


def c_memory(app, arg: str) -> None:
    words = arg.split(None, 1)
    if words[:1] == ["add"]:
        app.note(words[1] if len(words) > 1 else "")
        return
    if words:
        app.say("Usage: /memory · /memory add TEXT   (# TEXT does the same)")
        return
    found = memory.files(Path(app.cwd))
    for p in found:
        try:
            size = p.stat().st_size
            lines = len(p.read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            size, lines = 0, 0
        app.say(f"  {p}  ({lines} lines, {size:,} bytes)")
    if not found:
        app.say("No memory yet — /init writes the project's AUREL.md, or add a note with # TEXT.")
    app.say(f"Read in this order: {paths.home() / memory.NAME} (yours) → {app.root / memory.NAME} (the project) → the current "
            "folder's · # TEXT adds a note · edit the files in any editor")


def c_keys(app, arg: str) -> None:
    words = arg.split()
    if not words:
        for kind in keys.ENV:
            src = keys.source(kind)
            app.say(f"  {kind:<11} {'set — ' + src if src else 'not set — /keys set ' + kind}")
        app.say("The environment ($…_API_KEY) wins over a saved key. Keys are never shown.")
        return
    if words[0] not in ("set", "rm") or len(words) != 2 or words[1] not in keys.ENV:
        app.say(f"Usage: /keys · /keys set|rm {'|'.join(keys.ENV)}")
        return
    kind = words[1]
    if words[0] == "rm":
        app.say(f"Forgot the saved {kind} key." if keys.remove(kind) else f"No saved {kind} key.")
        return
    try:
        key = (getpass.getpass(f"Paste the {kind} key (hidden): ") if getattr(app, "editor", None) else app.read("key: ")).strip()
    except (EOFError, KeyboardInterrupt):
        app.say("(nothing saved)")
        return
    bad = keys.check(key)
    if bad:
        app.say(f"✗ {bad}")
        return
    app.say(f"Saved the {kind} key in {keys.put(kind, key)}. /model {kind}:… uses it.")


def c_update(app, arg: str) -> None:
    try:
        info = update.latest()
    except ModelError as e:
        app.say(f"✗ couldn't ask GitHub for the latest version ({e})")
        return
    for line in update.summary(info).splitlines():
        app.say(line)
    if update.newer(info["latest"]):
        app.say("Upgrade from your shell: aurel update --apply (then start aurel again)")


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
    if hasattr(app, "refresh_workspace"):
        app.refresh_workspace()
    reg = app.agent.registry
    reg.drop(workspace.PREFIX)
    for name in ("approvals", "ws_tools"):
        reg.tools.pop(name, None)
    reg.wire = {w: n for w, n in reg.wire.items() if n in reg.tools}
    reg.workspace, reg.loader, reg.extra = None, None, ""
    line = workspace.connect(reg)
    from . import focus
    focus.apply(reg, getattr(app, "focus", focus.GENERAL))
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


def c_rag_repl(app, arg: str) -> None:
    """Run /rag and refresh attached RAG tools in the active session if rag_collection changed."""
    ws_command("rag")(app, arg)
    if hasattr(app, "agent") and hasattr(app.agent, "registry"):
        from . import focus
        rag_coll = config.load().get("rag_collection", "")
        if hasattr(app, "cfg") and isinstance(app.cfg, dict):
            app.cfg["rag_collection"] = rag_coll
        app.agent.registry.rag_collection = rag_coll
        focus.apply(app.agent.registry, getattr(app, "focus", focus.GENERAL))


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
    "mode": (c_mode, "normal · accept-edits · plan (read-only, the AI proposes a plan) — Shift+Tab cycles"),
    "focus": (c_focus, "general (code, files, shell) · workspace (see and set up your workspaces) — files work in both"),
    "color": (c_color, "turn terminal colors on or off (/color on|off)"),
    "clear": (c_clear, "start a new conversation (the old one stays saved)"),
    "compact": (c_compact, "summarise the conversation to free space (/compact [what to keep])"),
    "resume": (c_resume, "pick a saved conversation and continue it (/resume N|ID)"),
    "export": (c_export, "save this conversation as Markdown (or .json) — secrets masked"),
    "memory": (c_memory, "the AUREL.md notes the agent reads (/memory add TEXT · # TEXT)"),
    "init": (c_init, "write (or improve) AUREL.md — the project notes the agent reads first"),
    "keys": (c_keys, "your own AI keys: which are set (never shown) · /keys set|rm PROVIDER"),
    "doctor": (c_doctor, "is everything in order (/doctor --offline skips the network)"),
    "update": (c_update, "is there a newer aurel"),
    "shortcuts": (c_shortcuts, "the keys, menus and ! # @ prefixes"),
    "exit": (c_exit, "quit (Ctrl+D works too)"),
    "ws": (ws_command("ws"), "the workspace at a glance"),
    "agents": (ws_command("agents"), "the workspace's agents: who is busy"),
    "ask": (ws_command("ask"), "talk to one agent (/ask NAME text — the chat goes on per agent)"),
    "workflows": (ws_command("workflows"), "list · show ID · run ID [name=value] [--test] · runs ID · watch RUN"),
    "approvals": (c_approvals, "drafts waiting for ✅ (the owner approves them in Telegram or the panel)"),
    "governance": (ws_command("governance"), "who decides what: controls + tool verdicts · connections [AGENT] · set AGENT CONNECTOR k=v"),
    "iam": (ws_command("iam"), "agent identities: IAM mode (off · shadow · enforce), issuer, roles, drift"),
    "routines": (ws_command("routines"), "automations: when they run, on/off, last run"),
    "connections": (ws_command("connections"), "what the workspace is connected to"),
    "db": (ws_command("db"), "the workspace database (/db · /db TABLE [words])"),
    "rag": (c_rag_repl, "RAG knowledge bases (/rag · /rag search · /rag ask · /rag use COLL · /rag add · /rag doc)"),
    "logs": (ws_command("logs"), "problems the workspace noticed + recent tasks (/logs --all)"),
    "credit": (ws_command("credit"), "today's AI budget of this key"),
    "setup": (ws_command("setup"), "change agents, models, routines from a JSON file (/setup export|plan|apply FILE)"),
    "login": (c_login, "connect a workspace (/login URL — approve the code in the panel)"),
    "logout": (c_logout, "forget a workspace on this computer (/logout [NAME])"),
    "workspace": (c_workspace, "list connected workspaces or switch (/workspace NAME)"),
}
HARNESS = ("help", "model", "config", "status", "context", "cost", "tools", "permissions", "sandbox", "mode", "focus", "color", "clear", "compact",
           "resume", "export", "memory", "init", "keys", "doctor", "update", "shortcuts", "exit")
WORKSPACE = ("ws", "agents", "ask", "rag", "workflows", "approvals", "governance", "iam", "routines", "connections", "db", "logs",
             "credit", "setup")
SIGNIN = ("login", "logout", "workspace")
ALIASES = {"quit": "exit", "q": "exit", "h": "help", "?": "help", "new": "clear", "reset": "clear", "continue": "resume",
           "settings": "config", "usage": "cost", "wf": "workflows", "switch": "workspace", "kb": "rag", "gov": "governance",
           "plan": "mode plan", "keys-help": "shortcuts", "save": "export", "upgrade": "update", "general": "focus general",
           "wsmode": "focus workspace", "manage": "focus workspace"}
HINTS = {"focus": "[general|workspace]", "color": "[on|off]", "model": "[NAME|N|list] [--save|--project]", "config": "[set KEY VALUE]", "tools": "[refresh]", "permissions": "[trust|untrust]",
         "sandbox": "[auto|strict|off|net off|local|on]", "mode": "[normal|accept-edits|plan]", "compact": "[what to keep]",
         "resume": "[N|ID]", "export": "[FILE.md|FILE.json]", "memory": "[add TEXT]", "keys": "[set|rm PROVIDER]",
         "doctor": "[--offline]", "ask": "AGENT TEXT", "rag": "[bases|search|ask|add|doc|use|off|guide|mcp|status]", "workflows": "[list|show|run|runs|watch] [ID]",
         "governance": "[connections [AGENT] | set AGENT CONNECTOR k=v … | --agent A | --all]", "db": "[TABLE [WORDS]]",
         "logs": "[--all]", "setup": "[export|plan FILE|apply FILE]", "login": "URL [--key] [--name NAME]", "logout": "[NAME]",
         "workspace": "[NAME]"}


def run(app, line: str) -> bool:
    """Run one /command line. False = quit."""
    head, *rest = line[1:].strip().split(None, 1)
    name, arg = head, (rest[0] if rest else "")
    name = ALIASES.get(name, name)
    if " " in name:                                   # an alias with an argument: /plan = /mode plan
        name, _, more = name.partition(" ")
        arg = (more + " " + arg).strip()
    if name not in COMMANDS:
        app.say(f"Unknown command /{name} — /help lists them.")
        return True
    try:
        COMMANDS[name][0](app, arg.strip())
    except SystemExit:
        return False
    return True
