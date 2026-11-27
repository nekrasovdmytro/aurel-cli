"""The person's own AI keys: ANTHROPIC_API_KEY / OPENROUTER_API_KEY / OPENAI_API_KEY from the environment, or saved with
`aurel keys set <provider>` — in the macOS Keychain (service «aurel-ai-<provider>»), elsewhere in ~/.aurel/keys.json (mode 600).

The environment wins over a saved key. A key never goes on a command line: it is typed into a hidden prompt (or piped on stdin),
and handed to the Keychain through `security -i` on stdin, so it never shows up in `ps`.
"""
from __future__ import annotations

import json
import os
import subprocess

from ... import cli
from .. import paths

ENV = {"anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY", "openai": "OPENAI_API_KEY"}


def _file():
    return paths.home() / "keys.json"


def _read_file() -> dict:
    try:
        data = json.loads(_file().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_file(data: dict) -> None:
    f = _file()
    paths.ensure(f.parent)
    f.write_text(json.dumps(data, indent=1))
    os.chmod(f, 0o600)


def _service(provider: str) -> str:
    return f"aurel-ai-{provider}"


def saved(provider: str) -> tuple:
    """(key, where) of a saved key: where = "Keychain" | "~/.aurel/keys.json" | "" when there is none."""
    if cli.MAC:
        r = subprocess.run(["security", "find-generic-password", "-s", _service(provider), "-w"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip(), "Keychain"
    key = str(_read_file().get(provider) or "")
    return (key, "~/.aurel/keys.json") if key else ("", "")


def get(provider: str) -> str:
    """The key to use for a provider ('' when there is none)."""
    env = ENV.get(provider)
    if env and os.environ.get(env):
        return os.environ[env]
    return saved(provider)[0] if provider in ENV else ""


def source(provider: str) -> str:
    """Where the key comes from, for `aurel keys` (never the key itself)."""
    env = ENV[provider]
    if os.environ.get(env):
        return f"${env}"
    return saved(provider)[1]


def check(key: str) -> str:
    """Why this text can't be a key ('' when it looks fine)."""
    if not key:
        return "the key is empty"
    if any(c.isspace() or c in "\"'\\" for c in key) or not key.isprintable():
        return "a key has no spaces, quotes or backslashes — paste just the key"
    return ""


def put(provider: str, key: str) -> str:
    """Save a key; returns where it went."""
    if cli.MAC:
        cmd = f'add-generic-password -U -s {_service(provider)} -a aurel -w "{key}"\n'
        r = subprocess.run(["security", "-i"], input=cmd, capture_output=True, text=True)
        if r.returncode == 0:
            return "Keychain"
    data = _read_file()
    data[provider] = key
    _write_file(data)
    return "~/.aurel/keys.json"


def remove(provider: str) -> bool:
    """Forget a saved key (the environment is the person's own business). True when one was there."""
    had = False
    if cli.MAC:
        r = subprocess.run(["security", "delete-generic-password", "-s", _service(provider)], capture_output=True, text=True)
        had = r.returncode == 0
    data = _read_file()
    if provider in data:
        data.pop(provider)
        _write_file(data)
        had = True
    return had
