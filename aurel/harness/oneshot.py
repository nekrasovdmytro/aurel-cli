"""`aurel -p "…"`: run one task and print the answer; `--json` prints every event as a JSON line instead.

The answer goes to stdout, tool lines and the meter to stderr (so `aurel -p … > answer.md` works). Without a terminal nobody can
answer a permission question, so «ask» counts as «no». Exit codes: 0 done · 1 the model failed · 130 stopped with Ctrl+C.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import events, paths
from .sandbox import Sandbox
from . import session as sessions
from .loop import Agent
from .permissions import Permissions
from .secrets import mask_obj
from .tools import workspace
from . import markdown, theme
from .ui import Renderer, ask_dialog


def _stdin_ask():
    """The ask dialog on stderr when there is a terminal to answer it, else None (= no)."""
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        return None

    def read(prompt: str) -> str:
        sys.stderr.write(prompt)
        sys.stderr.flush()
        line = sys.stdin.readline()
        if not line:
            raise EOFError
        return line.rstrip("\n")
    return ask_dialog(read, sys.stderr)


def run(provider, cfg: dict, text: str, as_json: bool = False, session=None, yes: bool = False, registry=None,
        out=None, err=None) -> int:
    """Run one task to the end. Returns the exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    cwd = str(Path.cwd().resolve())
    session = session or sessions.new(cwd, provider.info.id)
    if registry is None:
        registry, line = workspace.session_registry()
        if line and not as_json:
            err.write(f"· {line}\n")
    from . import focus
    focus.apply(registry, focus.pick(cfg, cfg.get("_focus_flag", "")), rag_collection=cfg.get("rag_collection", ""))
    root = paths.project_root()
    box = Sandbox.from_config(cfg, root)
    if not as_json and box.mode != "off" and not box.active:
        err.write(f"· {box.describe()}\n")
    agent = Agent(provider, registry, Permissions(yes, root), session, ask=None if as_json else _stdin_ask(),
                  root=root, max_steps=cfg.get("max_steps") or 40, sandbox=box)
    final = {}
    if as_json:
        def handle(e):
            if isinstance(e, events.Done):
                final.update(stopped=e.stopped, error=e.error, text=e.text)
            out.write(json.dumps(mask_obj(events.as_dict(e)), ensure_ascii=False) + "\n")
            out.flush()
    else:
        side = Renderer(err, session)
        pretty = None                                      # a person's terminal: the Markdown answer formatted (piped: raw)
        if hasattr(out, "isatty") and out.isatty() and os.environ.get("AUREL_MARKDOWN", "1") != "0":
            def put(s):
                out.write(s)
                out.flush()
            out_theme = theme.for_stream(out)
            pretty = markdown.Stream(put, out_theme, markdown.term_width(), restyle=out_theme.on)

        def handle(e):
            if isinstance(e, events.TextDelta):
                if side.mode == "think":                   # end the dim thinking line (stderr) before the answer (stdout)
                    side.write("\n")
                    side.mode = ""
                if pretty is not None:
                    pretty.feed(e.text)
                    final["printed"] = "\n" if e.text.endswith("\n") else "x"
                    return
                out.write(e.text)
                out.flush()
                final["printed"] = e.text
                return
            if pretty is not None:
                pretty.flush()
                if final.get("printed") == "x":
                    final["printed"] = "\n"
            if isinstance(e, events.Done):
                final.update(stopped=e.stopped, error=e.error)
            if final.get("printed") and not final["printed"].endswith("\n"):
                out.write("\n")                           # the answer's line ends before anything else is drawn
                out.flush()
                final["printed"] = "\n"
            side.handle(e)
    events.drive(agent.run(text), handle)
    if as_json:
        out.write(json.dumps({"type": "result", "session": session.id, "text": final.get("text", ""), "error": final.get("error", ""),
                              "stopped": bool(final.get("stopped")), "tokens_in": session.tokens_in, "tokens_out": session.tokens_out,
                              "cost": None if session.cost_unknown and not session.cost else round(session.cost, 6)}) + "\n")
    return 130 if final.get("stopped") else 1 if final.get("error") else 0
