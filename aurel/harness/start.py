"""Start the agent from the command line: read the flags, pick the model, open or resume the session, then REPL or one shot.

  aurel                          interactive agent in this folder
  aurel -p "TASK" [--json]       one task, print the answer (or JSON lines of events) and exit
  aurel -c                       continue the latest conversation of this folder · aurel --resume [ID] the same for any one
  --model provider:model         this run's model (workspace:auto, anthropic:…, openrouter:…, openai:…, ollama:…, lmstudio:…,
                                 custom:…) — `aurel models` lists them, `aurel models default NAME` saves one
  --yes                          file writes inside the project run without asking; shell commands too, but only inside the
                                 sandbox with the network off (otherwise they still ask)
  --workspace / --general        workspace mode (see and set up your Aurel workspaces) or general mode (code, files, shell — the
                                 default; `aurel config set focus workspace` changes it). Files can be read and written in both.
  --rag COLL                     connect a workspace RAG knowledge base collection for this session (e.g. faq, farm, all)
  --sandbox auto|strict|off      shell sandbox (default auto: used when this computer has one — sandbox-exec on macOS,
                                 bubblewrap on Linux; strict = no shell without it; off = none). /sandbox in the REPL
  --no-color                     disable ANSI colors for this run (plain text; also respects NO_COLOR, TERM=dumb, non-TTY)
"""
from __future__ import annotations

import sys
from pathlib import Path

from . import config, oneshot, paths, repl, sandbox, theme
from . import session as sessions
from .models import registry
from .models.base import ModelError

FLAGS = ("-p", "--print", "--json", "--model", "-c", "--continue", "--resume", "--yes", "--sandbox", "--workspace", "--general", "--rag", "--no-color")
USAGE = __doc__.split("\n\n", 1)[1]


def wants_harness(argv: list) -> bool:
    """True for `aurel` with no command, or when the first argument is one of the agent's flags."""
    return not argv or argv[0] in FLAGS


def parse(argv: list) -> dict:
    """The flags as a dict: prompt, json, model, resume (None | '' = latest here | id), yes, rag. Raises ValueError on bad input."""
    o = {"prompt": None, "json": False, "model": "", "resume": None, "yes": False, "sandbox": "", "focus": "", "rag": "", "no_color": False}
    i = 0
    while i < len(argv):
        a = argv[i]
        nxt = argv[i + 1] if i + 1 < len(argv) else None
        if a in ("-p", "--print"):
            if nxt is None:
                raise ValueError('-p needs the task: aurel -p "what to do"')
            o["prompt"], i = nxt, i + 1
        elif a == "--model":
            if not nxt:
                raise ValueError("--model needs provider:model")
            o["model"], i = nxt, i + 1
        elif a == "--sandbox":
            if nxt not in sandbox.MODES:
                raise ValueError("--sandbox needs auto, strict or off")
            o["sandbox"], i = nxt, i + 1
        elif a == "--rag":
            if not nxt:
                raise ValueError("--rag needs a collection name (or 'all')")
            o["rag"], i = nxt, i + 1
        elif a == "--json":
            o["json"] = True
        elif a in ("--workspace", "--general"):
            o["focus"] = a[2:]
        elif a == "--yes":
            o["yes"] = True
        elif a == "--no-color":
            o["no_color"] = True
        elif a in ("-c", "--continue"):
            o["resume"] = ""
        elif a == "--resume":
            o["resume"] = ""
            if nxt and not nxt.startswith("-"):
                o["resume"], i = nxt, i + 1
        else:
            raise ValueError(f"unknown option «{a}»")
        i += 1
    if o["json"] and o["prompt"] is None:
        raise ValueError('--json goes with -p: aurel -p "…" --json')
    return o


def main(argv: list) -> int:
    """Run the agent; returns the exit code."""
    try:
        o = parse(argv)
    except ValueError as e:
        print(f"{e}\n\n{USAGE}", file=sys.stderr)
        return 2
    cfg = config.load()
    if o["no_color"]:
        theme.set_override(False)
    if o["sandbox"]:
        cfg["sandbox"] = o["sandbox"]
    if o["focus"]:
        cfg["_focus_flag"] = o["focus"]
    if o["rag"]:
        cfg["rag_collection"] = o["rag"]
    cwd = str(Path.cwd().resolve())
    session = None
    if o["resume"] is not None:
        path = sessions.find(o["resume"], cwd)
        if not path:
            print("No saved conversation " + (f"«{o['resume']}»" if o["resume"] else "in this folder") + " — `aurel` starts a new one.",
                  file=sys.stderr)
            return 1
        session = sessions.load(path)
    name = o["model"] or (session.model if session and session.model else "") or registry.default_name(cfg, paths.project_root())
    if not name:
        print(registry.NO_MODEL, file=sys.stderr)
        return 1
    try:
        provider = registry.provider(name, cfg)
    except ModelError as e:
        print(f"✗ {e}\n\n{registry.NO_MODEL}", file=sys.stderr)
        return 1
    if session and session.model != provider.info.id:
        session.set_model(provider.info.id)
    if o["prompt"] is not None or not sys.stdin.isatty():
        text = o["prompt"] if o["prompt"] is not None else sys.stdin.read()
        if not text.strip():
            print('Nothing to do: aurel -p "what to do"', file=sys.stderr)
            return 2
        return oneshot.run(provider, cfg, text, o["json"], session, o["yes"])
    app = repl.App(provider, cfg, session, o["yes"])
    return repl.with_history(app.loop)
