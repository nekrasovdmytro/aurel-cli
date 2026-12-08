"""The person's harness settings from ~/.aurel/config.json (the same file `aurel login` uses for workspaces).

Harness keys: "model" (default model, "provider:model"), "projects" {"/abs/project": {"model": …}} (a project's default, set with
`aurel models default X --project` or `/model X --project`), "context" (tokens, overrides the catalogue), "max_steps" (tool rounds
per turn), "effort" (Anthropic: low|medium|high|xhigh|max), "sandbox" (auto|strict|off), "sandbox_net" (off|local|on, true = on),
"sandbox_write" (extra folders shell may write inside the sandbox). A repository's own .aurel/config.json "model" is only shown as a hint —
a cloned repo must not pick (and bill) a model for you.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import paths

DEFAULTS = {"model": "", "context": 0, "max_steps": 40, "effort": "", "sandbox": "auto", "sandbox_net": "off", "sandbox_write": [], "focus": "general", "rag_collection": ""}


def _file() -> Path:
    return paths.home() / "config.json"


def raw() -> dict:
    """The whole file as a dict (a broken or missing file counts as empty)."""
    try:
        data = json.loads(_file().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load() -> dict:
    """The settings merged over the defaults."""
    data = raw()
    out = dict(DEFAULTS)
    for k, default in DEFAULTS.items():
        v = data.get(k)
        if isinstance(v, type(default)) and not isinstance(v, bool):
            out[k] = v
    if isinstance(data.get("sandbox_net"), bool):
        out["sandbox_net"] = "on" if data["sandbox_net"] else "off"
    return out


def project_model(root: Path) -> str:
    """The person's default model for this project ('' when none)."""
    projects = raw().get("projects")
    here = projects.get(str(root)) if isinstance(projects, dict) else None
    return str(here.get("model") or "") if isinstance(here, dict) else ""


def project_hint(root: Path) -> str:
    """The model the repository itself suggests in .aurel/config.json — shown, never used on its own."""
    try:
        data = json.loads((root / ".aurel" / "config.json").read_text())
    except (OSError, ValueError):
        return ""
    return str(data.get("model") or "") if isinstance(data, dict) else ""


def save_model(name: str, root: Path | None = None) -> None:
    """Save the default model: the person's (root None) or this project's. '' forgets it. Every other key stays as it was."""
    data = raw()
    if root is None:
        if name:
            data["model"] = name
        else:
            data.pop("model", None)
    else:
        projects = data.get("projects") if isinstance(data.get("projects"), dict) else {}
        here = projects.get(str(root)) if isinstance(projects.get(str(root)), dict) else {}
        if name:
            here["model"] = name
        else:
            here.pop("model", None)
        if here:
            projects[str(root)] = here
        else:
            projects.pop(str(root), None)
        data["projects"] = projects
    f = _file()
    paths.ensure(f.parent)
    f.write_text(json.dumps(data, indent=1))
    os.chmod(f, 0o600)


def save_key(key: str, value) -> None:
    """Save one setting ('' or 0 forgets it, so the default counts again). Every other key stays as it was."""
    data = raw()
    if value in ("", 0, None):
        data.pop(key, None)
    else:
        data[key] = value
    f = _file()
    paths.ensure(f.parent)
    f.write_text(json.dumps(data, indent=1))
    os.chmod(f, 0o600)
