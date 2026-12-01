"""`aurel doctor`: is everything aurel needs in order? One line per check, and what to do when something isn't.

  ✓ fine   ! works, but worth a look   ✗ broken (exit code 1)

Checks: aurel + Python + how it was installed (and whether `aurel` is on PATH), a newer release (GitHub, at most once a day),
the workspace (reachable, key access, 🧰 connection tools / 🧠 AI credit), the AI model that would be used and whether it answers,
the shell sandbox, the config and permission files, old saved conversations. Nothing is changed, nothing costs money: only lists
are read. `aurel doctor --offline` skips everything that goes over the network.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import stat
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .. import cli
from . import config, installed, paths, permissions, sandbox, update
from .models import catalog, registry
from .models.base import ModelError

OK, WARN, BAD = "ok", "warn", "bad"
MARK = {OK: "✓", WARN: "!", BAD: "✗"}
OLD_DAYS = 30
USAGE = "aurel doctor [--offline]"


@dataclass
class Check:
    """One result: status (ok | warn | bad), what was checked, what was found (+ what to do)."""
    status: str
    what: str
    found: str


# ── the checks; each returns a list of Check ──
def check_install() -> list:
    how = installed.method()
    py = sys.version_info
    out = [Check(OK, "aurel", f"{cli.VERSION} · installed with {how} · {installed.PACKAGE}"),
           Check(OK if py >= (3, 9) else BAD, "Python", f"{platform.python_version()} ({sys.executable})" +
                 ("" if py >= (3, 9) else " — aurel needs Python 3.9 or newer"))]
    on_path = shutil.which("aurel")
    if not on_path:
        hint = " — add ~/.local/bin to PATH (e.g. in ~/.zshrc: export PATH=\"$HOME/.local/bin:$PATH\")" if how == "curl" else ""
        out.append(Check(WARN, "PATH", "the `aurel` command is not on PATH" + hint))
    return out


def check_update() -> list:
    try:
        info = update.latest()
    except ModelError as e:
        return [Check(WARN, "updates", f"couldn't ask GitHub ({e})")]
    if update.newer(info["latest"]):
        return [Check(WARN, "updates", f"aurel {info['latest']} is out — {installed.upgrade_command()}")]
    return [Check(OK, "updates", f"{cli.VERSION} is the latest")]


def check_workspace() -> list:
    url, key = registry.workspace()
    if not url:
        return [Check(WARN, "workspace", "none connected (optional) — aurel login <workspace URL> for connection tools and the AI credit")]
    try:
        me = cli.call("GET", "/v1", timeout=8, url=url, key=key) or {}
    except cli.ApiError as e:
        why = "the key was refused — run aurel login again (you approve a new key in the panel)" if e.status in (401, 403) else f"{e.status}: {e.detail}"
        return [Check(BAD, "workspace", f"{url}: {why}")]
    except OSError as e:
        return [Check(BAD, "workspace", f"can't reach {url} ({e})")]
    k = me.get("key") or {}
    caps = k.get("caps") or []
    out = [Check(OK, "workspace", f"{url} · key access «{k.get('scope') or '?'}»")]
    out.append(Check(OK, "connection tools", "on (🧰)") if "tools" in caps else
               Check(WARN, "connection tools", "off for this key — run aurel login again and pick «Use agents and tools»"))
    out.append(Check(OK, "AI credit", "on (🧠)") if "llm" in caps else
               Check(WARN, "AI credit", "off — tick «🧠 AI from the workspace» on the key to use the workspace's AI credit"))
    return out


def check_model(cfg: dict, root: Path, offline: bool) -> list:
    name, why = registry.choose(cfg, root) if not offline else (config.project_model(root) or cfg.get("model"), "saved default")
    if not name:
        if offline:
            return [Check(WARN, "model", "no saved default — run without --offline to see what would be used")]
        return [Check(BAD, "model", registry.NO_MODEL.replace("\n", "\n    "))]
    try:
        registry.provider(name, cfg)
    except ModelError as e:
        return [Check(BAD, "model", f"{name}: {e}")]
    if offline:
        return [Check(OK, "model", f"{name} — {why} (not asked: --offline)")]
    kind = name.split(":", 1)[0]
    e = catalog.scan((kind,))[0]
    if not e.ok:
        return [Check(BAD, "model", f"{name} — {why}, but: {e.note}")]
    if kind in ("ollama", "lmstudio") and e.models and name not in [m[0] for m in e.models]:
        return [Check(WARN, "model", f"{name} — {why}, but it is not installed there" +
                      (f" — ollama pull {name.split(':', 1)[1]}" if kind == "ollama" else ""))]
    return [Check(OK, "model", f"{name} — {why} · {e.note}")]


def check_sandbox(cfg: dict, root: Path) -> list:
    box = sandbox.Sandbox.from_config(cfg, root)
    if box.active or box.mode == "off":
        return [Check(OK if box.active else WARN, "sandbox", box.describe())]
    how = "sandbox-exec is missing from macOS (it ships with it — is /usr/bin on PATH?)" if platform.system() == "Darwin" else \
        "install the «bubblewrap» package (bwrap)" if platform.system() == "Linux" else "no sandbox for this system"
    return [Check(BAD if box.blocked else WARN, "sandbox", f"{box.describe()} — {how}")]


def json_problem(path: Path, kind: str) -> str:
    """What is wrong with a settings file ('' = fine or missing). kind: config | rules."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return ""
    except ValueError as e:
        return f"not valid JSON ({e}) — it is ignored until fixed"
    if not isinstance(data, dict):
        return "must be a JSON object { … } — it is ignored"
    if kind == "rules":
        sections = [data] + [v for v in (data.get("projects") or {}).values() if isinstance(v, dict)]
        for sec in sections:
            for k in permissions.KINDS:
                rules = sec.get(k, [])
                if not isinstance(rules, list) or any(not isinstance(r, str) or not r.strip() for r in rules):
                    return f"«{k}» must be a list of rules like \"shell(git status*)\" — the broken ones are ignored"
    return ""


def private_problem(path: Path) -> str:
    """'' when only you can read the file (or it is missing), else what to run."""
    try:
        mode = path.stat().st_mode
    except OSError:
        return ""
    return f"others can read it — chmod 600 {path}" if mode & (stat.S_IRWXG | stat.S_IRWXO) else ""


def check_files(root: Path) -> list:
    out = []
    files = ((paths.home() / "config.json", "config", True), (permissions.person_file(), "rules", True),
             (permissions.project_file(root), "rules", False), (root / ".aurel" / "config.json", "config", False))
    for path, kind, private in files:
        if not path.is_file():
            continue
        bad = json_problem(path, kind) or (private_problem(path) if private else "")
        out.append(Check(WARN if bad else OK, path.name if private else f".aurel/{path.name}",
                         f"{path}" + (f" — {bad}" if bad else "")))
    if not out:
        out.append(Check(OK, "settings", f"no settings files yet ({paths.home()})"))
    return out


def check_sessions() -> list:
    folder = paths.sessions()
    files = list(folder.glob("*.jsonl")) if folder.is_dir() else []
    cutoff = time.time() - OLD_DAYS * 86400
    old = [f for f in files if f.stat().st_mtime < cutoff]
    note = f"{len(files)} saved in {folder}" + (f" · {len(old)} older than {OLD_DAYS} days (kept — delete them yourself if you "
                                                 f"don't need them)" if old else "")
    return [Check(OK, "conversations", note)]


def check_tls() -> list:
    ca = os.environ.get("AUREL_CA_BUNDLE") or ""
    if not ca:
        return []
    p = Path(ca)
    if p.is_file() and os.access(p, os.R_OK):
        return [Check(OK, "TLS CA bundle", str(p))]
    return [Check(BAD, "TLS CA bundle", f"{ca} — file not found or unreadable (check AUREL_CA_BUNDLE)")]


def run(offline: bool = False) -> list:
    """Every check, in the order they are printed."""
    cfg, root = config.load(), paths.project_root()
    out = check_install() + check_tls()
    if not offline:
        out += check_update() + check_workspace()
    out += check_model(cfg, root, offline) + check_sandbox(cfg, root) + check_files(root) + check_sessions()
    return out


def c_doctor(a: list) -> None:
    if a not in ([], ["--offline"]):
        cli.die(USAGE)
    checks = run(offline=bool(a))
    for c in checks:
        print(f"{MARK[c.status]} {c.what:<17} {c.found}")
    bad = sum(c.status == BAD for c in checks)
    warn = sum(c.status == WARN for c in checks)
    print("\n" + ("All good." if not bad and not warn else f"{bad} broken, {warn} worth a look." if bad else f"{warn} worth a look, nothing broken."))
    if bad:
        sys.exit(1)
