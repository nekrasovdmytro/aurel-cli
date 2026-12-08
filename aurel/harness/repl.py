"""The interactive terminal: prompt, input history, slash commands, Ctrl+C; draws the agent's events through ui.Renderer.

On a real terminal the prompt is aurel's own line editor (lineedit.py): a menu of /commands and their arguments, @file completion,
history with Ctrl+R, multi-line input, Shift+Tab for the mode, a status line under the input, arrow-key menus for questions.
Anywhere else (pipes, tests, TERM=dumb, AUREL_PLAIN=1) it is input() with readline, and a line ending with \\ continues.

Ctrl+C while the agent works stops that answer (the conversation stays usable). At an empty prompt the first Ctrl+C prints a hint,
the second quits. Ctrl+D quits. `!cmd` runs a shell command (rules + sandbox like the shell tool; the output goes with the next
message), `# note` saves a note to AUREL.md, `?` shows the keys.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .. import cli
from . import commands, compact, events, lineedit, memory, menu, paths
from . import session as sessions
from .complete import Completer
from .loop import Agent
from .models import registry
from .models.base import ModelError
from .permissions import DENY, MODES, NORMAL, Permissions
from .sandbox import Sandbox
from .secrets import mask
from .tools import workspace
from . import focus, theme
from .ui import Renderer, ask_dialog, money, paint, use_color

BANG_SHOW = 200            # lines of a !command's output shown
BANG_KEEP = 12_000         # characters of it that go into the conversation
MODE_LABEL = {"normal": "ask before edits", "accept-edits": "accept edits", "plan": "plan mode"}


class App:
    """One REPL run: the agent, its session and the terminal. tty None = use the line editor when this is a real terminal."""

    def __init__(self, provider, cfg: dict, session=None, yes: bool = False, read=input, out=None, tty=None):
        self.cfg, self.read = cfg, read
        self.cwd = str(Path.cwd().resolve())
        self.root = paths.project_root()
        self.renderer = Renderer(out)
        self.out = self.renderer.out
        self.tty = (read is input and lineedit.usable(sys.stdin, self.out)) if tty is None else tty
        self.pick = self._pick if self.tty else None
        self.session = session or sessions.new(self.cwd, provider.info.id)
        registry, self.ws_line = workspace.session_registry()
        registry.rewire = self.rewire_workspace                 # workspace_use (workspace mode) switches and reloads the tools
        self.agent = Agent(provider, registry, Permissions(yes, self.root), self.session,
                           ask=ask_dialog(read, self.out, pick=self.pick), root=self.root, max_steps=cfg.get("max_steps") or 40,
                           sandbox=Sandbox.from_config(cfg, self.root))
        self.renderer.session = self.session
        self.chats: dict = {}          # /ask: agent → the workspace chat session, so a talk goes on
        self.picks: list = []          # /model: the numbered list last shown
        self.pending: list = []        # !command output that goes along with the next message
        self._used = (-1, 0)           # (history length, estimated tokens) for the status line
        self.ws_name = self._ws_name()
        self.focus = focus.apply(registry, focus.pick(cfg, cfg.get("_focus_flag", "")),
                                 rag_collection=cfg.get("rag_collection", ""))
        self.completer = Completer(self)
        self.editor = lineedit.Editor(load_history(), self.completer, self.status_line, self.renderer.color) if self.tty else None

    def set_color(self, on: bool | None) -> None:
        """/color on|off: switch ANSI colors for this session across renderer, prompt and menus."""
        theme.set_override(on)
        self.renderer.set_color(on)
        if self.editor is not None:
            self.editor.color = self.renderer.color

    def say(self, text: str) -> None:
        self.renderer.line(text)

    # ── menus ──
    def _pick(self, title: str, options: list, keys=None, filter: bool = False, default: int = 0):
        return menu.select(title, options, keys, filter, default, tty=True, out=self.out)

    def choose(self, title: str, options: list, keys=None):
        """A small menu on a terminal, a numbered list and a typed answer elsewhere. The index or None."""
        if self.pick:
            return self.pick(title, options, keys)
        return menu.typed(title, options, keys, self.read, self.say)

    # ── sessions ──
    def new_session(self) -> None:
        """/clear: a fresh conversation with the same model."""
        self.open_session(sessions.new(self.cwd, self.agent.provider.info.id))

    def open_session(self, s) -> None:
        """Make `s` the current conversation (and switch to its model when it can be used here)."""
        self.session = self.agent.session = self.renderer.session = s
        self.agent.ctx.session_id = s.id
        self.pending = []
        if s.model and s.model != self.agent.provider.info.id:
            try:
                self.agent.provider = registry.provider(s.model, self.cfg)
                self.agent._wire(self.agent.provider)
            except ModelError as e:
                self.say(f"· keeping {self.agent.provider.info.id}: the saved model can't be used here ({e})")

    # ── modes and the status line ──
    def set_mode(self, mode: str) -> None:
        self.agent.permissions.mode = mode

    def cycle_mode(self) -> None:
        """Shift+Tab: normal → accept-edits → plan → normal."""
        now = getattr(self.agent.permissions, "mode", NORMAL)
        self.set_mode(MODES[(MODES.index(now) + 1) % len(MODES)])

    def _ws_name(self) -> str:
        url, _ = registry.workspace()
        if not url:
            return ""
        if os.environ.get("AUREL_URL") and os.environ.get("AUREL_KEY"):
            return url.split("//", 1)[-1]
        return cli.cfg().get("current") or url

    def set_focus(self, name: str) -> None:
        """/focus general|workspace — the tools and the guide change for the next message; the conversation stays."""
        self.focus = focus.apply(self.agent.registry, name)

    def rewire_workspace(self) -> str:
        """Another workspace became current: its connection tools replace the old ones. Returns a line for the person."""
        reg = self.agent.registry
        reg.drop(workspace.PREFIX)
        for name in ("approvals", "ws_tools"):
            reg.tools.pop(name, None)
        reg.wire = {w: n for w, n in reg.wire.items() if n in reg.tools}
        reg.workspace, reg.loader, reg.extra = None, None, ""
        line = workspace.connect(reg)
        focus.apply(reg, getattr(self, "focus", focus.GENERAL))
        self.refresh_workspace()
        return line

    def refresh_workspace(self) -> None:
        """After /login, /logout, /workspace: the name in the status line, the agents the menu offers."""
        self.ws_name = self._ws_name()
        self.completer.agents = []
        self.completer._loading.discard("agents")

    def context_used(self) -> int:
        """Tokens in the context window now: measured by the last call, else estimated (cached per history length)."""
        s = self.session
        if s.last_input:
            return s.last_input
        if self._used[0] != len(s.history):
            self._used = (len(s.history), compact.estimate(s.history))
        return self._used[1]

    def status_line(self) -> str:
        """model · workspace · mode · context % · cost — the dim line under the input."""
        info, s = self.agent.provider.info, self.session
        mode = getattr(self.agent.permissions, "mode", NORMAL)
        parts = [info.id, self.ws_name or "no workspace"] + (["workspace mode"] if self.focus == focus.WORKSPACE else []) + \
            [MODE_LABEL.get(mode, mode) + " (shift+tab)"]
        if info.context:
            parts.append(f"{min(100, self.context_used() * 100 // info.context)}% context")
        parts.append(money(s.cost) + ("+?" if s.cost_unknown else ""))
        if self.pending:
            parts.append(f"{len(self.pending)} shell output(s) go with your next message")
        return " · ".join(parts)

    # ── the screen ──
    def banner(self) -> None:
        t = self.renderer.theme
        mem = memory.files()
        self.say(t(f"aurel {cli.VERSION}", "bold") + t(f" · {self.agent.provider.info.id} · {self.root}", "meta"))
        if mem:
            self.say(t("memory: " + ", ".join(str(p) for p in mem), "dim"))
        box = self.agent.ctx.sandbox
        self.say(t(box.describe(), "dim" if box.active else "warning"))
        if self.ws_line:
            self.say(t(self.ws_line, "warning" if "off:" in self.ws_line else "dim"))
        if self.session.history:
            self.say(t(f"resumed {self.session.id}: {len(self.session.history)} message(s)", "dim"))
        keys = (" · / commands · @ files · ! shell · # memory · ? keys · Shift+Tab mode" if self.editor else "")
        self.say(t("/help for commands" + (" · /ws your workspace" if self.ws_line and "off:" not in self.ws_line else "")
                   + keys + " · Ctrl+C stops an answer · Ctrl+D quits", "dim"))

    def turn(self, text: str) -> None:
        """Send one message (with any pending !command output) and draw the answer as it streams."""
        if self.pending:
            text = "\n\n".join(self.pending + [text])
            self.pending = []
        events.drive(self.agent.run(text), self.renderer.handle)

    def prompt(self) -> str:
        """One message from the person (joined continuation lines). Raises EOFError / KeyboardInterrupt."""
        if self.editor:
            return lineedit.read_line(self.editor, on_mode=self.cycle_mode, out=self.out).strip()
        lines = [self.read("› ")]
        while lines[-1].endswith("\\"):
            lines[-1] = lines[-1][:-1]
            lines.append(self.read("  "))
        return "\n".join(lines).strip()

    # ── ! and # ──
    def bang(self, command: str) -> None:
        """!command: run it like the shell tool would (deny rules and the sandbox apply; typing it is the person's yes)."""
        if not command:
            self.say("Usage: !COMMAND — runs it in the project folder; the output goes along with your next message")
            return
        tool = self.agent.registry.get("shell")
        args = {"command": command}
        ctx = self.agent.ctx
        decision, why = self.agent.permissions.check(tool, args, ctx, person=True)
        t = self.renderer.theme
        if decision == DENY:
            self.say(t(f"✗ not run: {why}", "tool_error"))
            return
        tag = ctx.sandbox.tag() if ctx.sandbox else ""
        self.say(t("$ " + mask(command), "user") + (t("   " + tag, "dim") if tag else ""))
        try:
            result = tool.run(args, ctx)
        except KeyboardInterrupt:
            self.say(t("(stopped)", "warning"))
            return
        text = mask(result.text)
        lines = text.splitlines()
        if len(lines) > BANG_SHOW:
            self.say(t(f"  … {len(lines) - BANG_SHOW} lines above", "dim"))
        for line in lines[-BANG_SHOW:]:
            self.say("  " + line)
        self.say("  ⎿ " + t(result.summary, "tool_ok" if result.ok else "tool_error"))
        kept = text if len(text) <= BANG_KEEP else "…" + text[-BANG_KEEP:]
        self.pending.append(f"(I ran this shell command myself: $ {mask(command)}\n<<<command output>>>\n{kept}\n"
                            "<<<end of command output>>>)")
        self.say(t("· the output goes along with your next message", "dim"))

    def note(self, text: str) -> None:
        """# note: append it to the project's or the person's AUREL.md."""
        if not text:
            self.say("Usage: # NOTE — saves the note to AUREL.md (project or yours); the agent reads it from then on")
            return
        project, mine = self.root / memory.NAME, paths.home() / memory.NAME
        n = self.choose("Save the note to:", [("Project memory", str(project)), ("Your memory", f"{mine} (every project)"),
                                               ("Cancel", "")], {"p": 0, "u": 1, "y": 1, "c": 2})
        if n not in (0, 1):
            self.say("Not saved.")
            return
        path = memory.append(project if n == 0 else mine, text)
        self.say(f"✓ saved to {path} — the agent reads it from the next message on")

    # ── the loop ──
    def loop(self) -> int:
        """Read → run, until /exit, Ctrl+D or two Ctrl+C. Returns the exit code."""
        self.banner()
        try:
            return self._loop()
        finally:
            if self.editor:
                save_history(self.editor.history)

    def _loop(self) -> int:
        armed = False
        while True:
            try:
                text = self.prompt()
            except EOFError:
                self.say("")
                return 0
            except KeyboardInterrupt:
                if armed:
                    self.say("")
                    return 0
                armed = True
                self.say("\n(Ctrl+C again or /exit to quit)")
                continue
            armed = False
            if not text:
                continue
            if text == "?":
                commands.run(self, "/shortcuts")
            elif text.startswith("/"):
                if not commands.run(self, text):
                    return 0
            elif text.startswith("!"):
                self.bang(text[1:].strip())
            elif text.startswith("#") and "\n" not in text:
                self.note(text[1:].strip())
            else:
                self.turn(text)


# ───────────────────────────── history ─────────────────────────────

def with_history(fn):
    """Run fn() with readline line editing and ~/.aurel/history (masked, mode 600) when readline exists. On a terminal the line
    editor keeps the history itself (App.loop), so readline is left alone."""
    if lineedit.usable():
        return fn()
    try:
        import readline
    except ImportError:
        return fn()
    hist = paths.history_file()
    try:
        readline.read_history_file(str(hist))
    except OSError:
        pass
    try:
        return fn()
    finally:
        _save_history(readline, hist)


def _save_history(readline, hist: Path) -> None:
    n = readline.get_current_history_length()
    _write_history(hist, [readline.get_history_item(i) or "" for i in range(max(1, n - 999), n + 1)])


def load_history() -> list:
    """The last 1000 lines typed (one per line in ~/.aurel/history)."""
    try:
        return [ln for ln in paths.history_file().read_text(encoding="utf-8", errors="replace").splitlines() if ln][-1000:]
    except OSError:
        return []


def save_history(items: list) -> None:
    _write_history(paths.history_file(), items[-1000:])


def _write_history(hist: Path, items: list) -> None:
    items = [mask(i) for i in items]
    try:
        paths.ensure(hist.parent)
        fd = os.open(hist, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(i.replace("\n", " ") + "\n" for i in items if i))
    except OSError:
        pass
