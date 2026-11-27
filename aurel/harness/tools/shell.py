"""shell: run one command line in the project folder (DESIGN-0.2 §5, §8).

The person approves every command unless an allow rule covers each part of it (permissions.py). The command runs in its own
process group with a timeout; Ctrl+C or the timeout stops the whole group. Key-like environment variables (…KEY, …TOKEN, …SECRET,
…PASSWORD) are not passed on, so a command can't leak them by accident. When the session has an active sandbox (ctx.sandbox, see
sandbox.py) the command runs inside it: writes only in the project and temp folders, no network unless the person allows it.
"""
from __future__ import annotations

import os
import signal
import subprocess

from ..secrets import SECRET_ENV
from .base import Tool, ToolResult

TIMEOUT = 120
MAX_TIMEOUT = 600
MAX_OUT = 30_000


def clean_env() -> dict:
    """This process's environment without key-like variables."""
    return {k: v for k, v in os.environ.items() if not SECRET_ENV.search(k)}


def _stop(proc) -> None:
    """End the command's whole process group (children too)."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=3)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, OSError):
            pass
    proc.wait()


def tail(text: str) -> str:
    """Long output: keep the start and the end (errors are usually at the end)."""
    if len(text) <= MAX_OUT:
        return text
    head = MAX_OUT // 3
    return text[:head] + f"\n…({len(text) - MAX_OUT} characters cut)…\n" + text[-(MAX_OUT - head):]


def run(args: dict, ctx) -> ToolResult:
    command = str(args["command"])
    limit = max(1, min(int(args.get("timeout") or TIMEOUT), MAX_TIMEOUT))
    box = getattr(ctx, "sandbox", None)
    if box and box.blocked:
        return ToolResult(False, f"denied: {box.blocked}. Tell the person — don't try another way.", "✗ no sandbox (strict)")
    argv = box.wrap(["/bin/sh", "-c", command]) if box else ["/bin/sh", "-c", command]
    try:
        proc = subprocess.Popen(argv, cwd=str(ctx.root), env=clean_env(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        return ToolResult(False, f"can't start the command: {e}", "✗ can't start")
    try:
        out, _ = proc.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        _stop(proc)
        out = proc.communicate()[0] or b""
        text = tail(out.decode(errors="replace"))
        return ToolResult(False, f"{text}\n(stopped after {limit} s — the timeout)", f"✗ timed out after {limit} s")
    except KeyboardInterrupt:
        _stop(proc)
        raise
    text = tail(out.decode(errors="replace")).rstrip()
    lines = len(text.splitlines())
    body = (text or "(no output)") + f"\n(exit code {proc.returncode})"
    hint = box.hint(text) if box and proc.returncode != 0 else ""
    if hint:
        body += "\n" + hint
    return ToolResult(proc.returncode == 0, body, f"exit {proc.returncode} · {lines} line{'s' if lines != 1 else ''}")


def preview(args: dict, ctx=None) -> str:
    """'$ command' and, when the session has a sandbox setting, how it will run."""
    box = getattr(ctx, "sandbox", None)
    tag = box.tag() if box else ""
    return "$ " + str(args.get("command") or "") + (f"   {tag}" if tag else "")


def shell_tool() -> Tool:
    return Tool("shell", "Run a shell command in the project folder (/bin/sh). Output = stdout and stderr together, then the exit code. "
                "Use it for tests, builds, git and the like; use the file tools to read and change files.",
                {"type": "object", "required": ["command"], "properties": {
                    "command": {"type": "string"},
                    "timeout": {"type": "integer", "description": f"seconds (default {TIMEOUT}, max {MAX_TIMEOUT})"}}},
                "exec", run, preview=preview,
                target=lambda a, ctx=None: str(a.get("command") or ""))
