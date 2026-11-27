# Contributing to aurel

Thank you! aurel is meant to be **super clear to read**: someone new should understand any module in a few minutes. Changes that
make it simpler are as welcome as new features.

## Get going

```bash
git clone https://github.com/nekrasovdmytro/aurel-cli && cd aurel-cli
python3 -m venv .venv && .venv/bin/pip install pytest      # pytest is for the tests only — aurel itself needs nothing
.venv/bin/python -m pytest -q tests                        # all tests, a few seconds, no network, no real keys
.venv/bin/python -m aurel                                   # run your checkout
scripts/secret-scan.sh                                      # before every commit
```

`scripts/test-install.sh` (needs `pip install build`) builds the wheel and installs it with the curl installer and pipx in a temp
folder — run it when you touch packaging. `scripts/e2e/local.py` runs the real aurel against a throwaway bots_farm
workspace (draft → owner's ✅ → sent) — run it when you touch the workspace tools, the loop or the REPL ([docs/E2E.md](docs/E2E.md)).

## The rules of the code

- **Python's standard library only, Python 3.9+.** No dependencies, ever (`from __future__ import annotations`; no `match`, no
  `X | Y` outside annotations).
- **One module = one job, short functions, docstrings in plain words.** Say what something is for, not how Python works. A module
  starts with a docstring that tells a newcomer what lives there.
- **Errors in words people can act on:** what happened + what to do («the key was refused — make a new one in the panel → 🔑 API»).
- **`aurel/cli.py` is the single file** that also ships in every workspace's setup kit (`bots_farm/setup_kit/aurel.py`). Keep it
  0.1-sized; new things go into `aurel/harness/`. If you must change it, change both copies (`scripts/sync-from-farm.sh`).
- **Safety rules are not optional:** no secrets in argv, logs, the repo or tests (tests use fake keys like `bf_test` that don't
  match the scan); anything that sends, pays, posts or deletes is a ✅ draft in the workspace or asks on the computer; nothing is
  deleted. The full checklist: [docs/DESIGN-0.2.md §11](docs/DESIGN-0.2.md).
- **Every change comes with tests** in `tests/test_<module>.py`, against the fakes in `tests/fakes/` (a model server speaking
  OpenAI + Anthropic SSE, a workspace). Tests never reach the internet or a real service.

Where everything lives and why: [docs/DESIGN-0.2.md](docs/DESIGN-0.2.md) (section 14 lists decisions already made).

## Adding a tool

A tool is a `Tool(name, description, params, kind, run, preview=None, target=None)` from `aurel/harness/tools/base.py`:

```python
# aurel/harness/tools/clock.py
"""clock: the current date and time on this computer."""
from __future__ import annotations

import time

from .base import Tool, ToolResult


def run(args: dict, ctx) -> ToolResult:
    now = time.strftime(args.get("format") or "%Y-%m-%d %H:%M")
    return ToolResult(True, now, f"clock: {now}")          # text → the model · summary → the one line people see


def clock_tool() -> Tool:
    return Tool("clock", "The current local date and time.",
                {"type": "object", "properties": {"format": {"type": "string", "description": "strftime format"}}},
                "read", run)
```

1. `kind` decides the default permission: `read` runs inside the project; `write`, `exec`, `net` ask; `workspace` is decided by
   the workspace. `target(args)` returns what the rules match (a path, a command, a URL) and `preview(args)` what is shown before
   the person says yes (e.g. a diff).
2. `run` never raises on purpose: return `ToolResult(False, "what went wrong and how to fix it")` — the model reads it and tries again.
3. Add the factory to `BUILTIN` in `aurel/harness/tools/registry.py`.
4. Tests: `tests/test_tools_<name>.py` — the result, the permission it gets, and its errors.
5. Mention it in README «What it can do».

Workspace tools are not written here: they come from the workspace's `/v1/tools` and appear as `ws.<connection>.<tool>`.

## Adding a model provider

Providers live in `aurel/harness/models/`. If the service speaks OpenAI Chat Completions, it is a few lines in `registry.py`
(`CLOUD` / `LOCAL` + `provider()`); otherwise write a `Provider` like `anthropic.py` that converts at the edge (the loop's
message format stays OpenAI's). Add it to `catalog.py` so `aurel models` lists it, and test against `tests/fakes/`.

## Pull requests

- One topic per PR, with a line in `CHANGELOG.md` under «Unreleased».
- CI must be green: tests on macOS + Linux × Python 3.9–3.13, the secret scan, the install checks.
- Security problems: not in a PR or issue — see [SECURITY.md](SECURITY.md).

By contributing you agree that your contribution is licensed under the [MIT licence](LICENSE).
