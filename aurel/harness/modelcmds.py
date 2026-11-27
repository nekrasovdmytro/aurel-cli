"""`aurel models` and `aurel keys`: see which AI models can be used, pick the default, save your own provider keys.

  aurel models                          every provider: usable now or what is missing, its models, and the default + why
  aurel models PROVIDER [WORD]          all models of one provider (only those containing WORD)
  aurel models default NAME [--project] save the default model — yours, or only for this project ('-' forgets it)
  aurel models --workspace              the models the workspace's own agents use (the older `aurel models`)
  aurel keys                            which own AI keys are set and where they come from (never the keys)
  aurel keys set anthropic|openrouter|openai    save a key (typed hidden, or piped: … | aurel keys set openai)
  aurel keys rm PROVIDER                forget a saved key
"""
from __future__ import annotations

import getpass
import sys
from pathlib import Path

from .. import cli
from . import config, paths
from .models import catalog, keys, registry
from .models.base import ModelError

SHOW = 8                                  # models per provider in the overview
USAGE = __doc__.split("\n\n", 1)[1]


def describe_default(cfg: dict, root: Path) -> list:
    """Lines about the default model: which one, why, and a repo's own suggestion when it differs."""
    name, why = registry.choose(cfg, root)
    lines = [f"Default: {name} — {why}" if name else "Default: none yet — every ✗ line below says how to add one"]
    hint = config.project_hint(root)
    if hint and hint != name:
        lines.append(f"This repository suggests {hint} (.aurel/config.json) — use it with: aurel models default {hint} --project")
    return lines


def overview(entries: list, show: int = SHOW) -> list:
    """The lines of the provider list."""
    out = []
    for e in entries:
        out.append(f"{'✓' if e.ok else '✗'} {e.kind:<10} {e.note}" + (f" · {len(e.models)} models" if len(e.models) > show else ""))
        for name, note in e.models[:show]:
            out.append(f"    {name:<52} {note}".rstrip())
        if len(e.models) > show:
            out.append(f"    … {len(e.models) - show} more — aurel models {e.kind} [word]")
    return out


def c_models(a: list) -> None:
    root = paths.project_root()
    if a[:1] == ["--workspace"]:
        cli.c_models([])
        return
    if a[:1] == ["default"]:
        _set_default(a[1:], root)
        return
    if a and a[0] not in registry.PROVIDERS:
        cli.die(f"Unknown provider «{a[0]}». Providers: {', '.join(registry.PROVIDERS)}\n\n{USAGE}")
    if a:
        e = catalog.scan((a[0],))[0]
        word = " ".join(a[1:]).lower()
        models = [m for m in e.models if word in m[0].lower() or word in m[1].lower()]
        print(f"{'✓' if e.ok else '✗'} {e.kind} {e.note}")
        for name, note in models:
            print(f"    {name:<52} {note}".rstrip())
        if e.ok and word and not models:
            print(f"    (no model contains «{word}»)")
        return
    cfg = config.load()
    for line in describe_default(cfg, root) + [""] + overview(catalog.scan()):
        print(line)
    print("\nUse one: aurel --model NAME · /model NAME inside aurel · aurel models default NAME [--project]")


def _set_default(a: list, root: Path) -> None:
    project = "--project" in a
    names = [x for x in a if x != "--project"]
    if len(names) != 1:
        cli.die("aurel models default NAME [--project]   (NAME '-' forgets the saved default)")
    name = "" if names[0] == "-" else names[0]
    if name:
        try:
            registry.provider(name, config.load())
        except ModelError as e:
            cli.die(f"✗ {e}")
    config.save_model(name, root if project else None)
    where = f"for {root}" if project else "for you"
    print(f"Default model {where}: {name}" if name else f"Forgot the default model {where}.")


def c_keys(a: list) -> None:
    if not a:
        for kind, env in keys.ENV.items():
            src = keys.source(kind)
            print(f"  {kind:<11} {'set — ' + src if src else 'not set — aurel keys set ' + kind}")
        print("The environment ($…_API_KEY) wins over a saved key. Keys are never shown.")
        return
    if a[0] not in ("set", "rm") or len(a) != 2 or a[1] not in keys.ENV:
        cli.die(f"aurel keys · aurel keys set|rm {'|'.join(keys.ENV)}")
    kind = a[1]
    if a[0] == "rm":
        print(f"Forgot the saved {kind} key." if keys.remove(kind) else f"No saved {kind} key.")
        return
    key = (getpass.getpass(f"Paste the {kind} key (hidden): ") if sys.stdin.isatty() else sys.stdin.readline()).strip()
    bad = keys.check(key)
    if bad:
        cli.die(f"✗ {bad}")
    print(f"Saved the {kind} key in {keys.put(kind, key)}.")
