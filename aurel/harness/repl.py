"""The interactive terminal: prompt, input history, slash commands, Ctrl+C; draws the agent's events through ui.Renderer.

Ctrl+C while the agent works stops that answer (the conversation stays usable). At an empty prompt the first Ctrl+C prints a hint,
the second quits. Ctrl+D quits. A line ending with \\ continues on the next line.
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import cli
from . import commands, events, memory, paths
from . import session as sessions
from .loop import Agent
from .models import registry
from .models.base import ModelError
from .permissions import Permissions
from .sandbox import Sandbox
from .secrets import mask
from .tools import workspace
from .ui import Renderer, ask_dialog, paint, use_color


class App:
    """One REPL run: the agent, its session and the terminal."""

    def __init__(self, provider, cfg: dict, session=None, yes: bool = False, read=input, out=None):
        self.cfg, self.read = cfg, read
        self.cwd = str(Path.cwd().resolve())
        self.root = paths.project_root()
        self.renderer = Renderer(out)
        self.out = self.renderer.out
        self.session = session or sessions.new(self.cwd, provider.info.id)
        registry, self.ws_line = workspace.session_registry()
        self.agent = Agent(provider, registry, Permissions(yes, self.root), self.session, ask=ask_dialog(read, self.out),
                           root=self.root, max_steps=cfg.get("max_steps") or 40, sandbox=Sandbox.from_config(cfg, self.root))
        self.renderer.session = self.session
        self.chats: dict = {}          # /ask: agent → the workspace chat session, so a talk goes on
        self.picks: list = []          # /model: the numbered list last shown

    def say(self, text: str) -> None:
        self.renderer.line(text)

    def new_session(self) -> None:
        """/clear: a fresh conversation with the same model."""
        self.open_session(sessions.new(self.cwd, self.agent.provider.info.id))

    def open_session(self, s) -> None:
        """Make `s` the current conversation (and switch to its model when it can be used here)."""
        self.session = self.agent.session = self.renderer.session = s
        self.agent.ctx.session_id = s.id
        if s.model and s.model != self.agent.provider.info.id:
            try:
                self.agent.provider = registry.provider(s.model, self.cfg)
                self.agent._wire(self.agent.provider)
            except ModelError as e:
                self.say(f"· keeping {self.agent.provider.info.id}: the saved model can't be used here ({e})")

    def banner(self) -> None:
        on = use_color(self.out)
        mem = memory.files()
        self.say(paint(f"aurel {cli.VERSION}", "bold", on) + paint(f" · {self.agent.provider.info.id} · {self.root}", "dim", on))
        if mem:
            self.say(paint("memory: " + ", ".join(str(p) for p in mem), "dim", on))
        box = self.agent.ctx.sandbox
        self.say(paint(box.describe(), "dim" if box.active else "yellow", on))
        if self.ws_line:
            self.say(paint(self.ws_line, "yellow" if "off:" in self.ws_line else "dim", on))
        if self.session.history:
            self.say(paint(f"resumed {self.session.id}: {len(self.session.history)} message(s)", "dim", on))
        self.say(paint("/help for commands" + (" · /ws your workspace" if self.ws_line and "off:" not in self.ws_line else "")
                       + " · Ctrl+C stops an answer · Ctrl+D quits", "dim", on))

    def turn(self, text: str) -> None:
        """Send one message and draw the answer as it streams."""
        events.drive(self.agent.run(text), self.renderer.handle)

    def prompt(self) -> str:
        """One message from the person (joined continuation lines). Raises EOFError / KeyboardInterrupt."""
        lines = [self.read("› ")]
        while lines[-1].endswith("\\"):
            lines[-1] = lines[-1][:-1]
            lines.append(self.read("  "))
        return "\n".join(lines).strip()

    def loop(self) -> int:
        """Read → run, until /exit, Ctrl+D or two Ctrl+C. Returns the exit code."""
        self.banner()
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
            if text.startswith("/"):
                if not commands.run(self, text):
                    return 0
                continue
            self.turn(text)


def with_history(fn):
    """Run fn() with readline line editing and ~/.aurel/history (masked, mode 600) when readline exists."""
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
    items = [mask(readline.get_history_item(i) or "") for i in range(max(1, n - 999), n + 1)]
    try:
        paths.ensure(hist.parent)
        fd = os.open(hist, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(i.replace("\n", " ") + "\n" for i in items if i))
    except OSError:
        pass
