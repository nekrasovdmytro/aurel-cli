"""The sandbox for `shell` (DESIGN-0.2 §8): a command may write only inside the project and the temp folders, and reach no network.

  macOS   sandbox-exec with a generated profile (allow by default, then deny writes, key folders and the network)
  Linux   bubblewrap (bwrap): the whole disk read-only, the project and temp folders writable, its own network namespace

Modes (`--sandbox`, config "sandbox"):
  auto    (default) use the OS sandbox when it works here; without one every shell command asks and allow rules don't count
  strict  the sandbox is required; without one `shell` is denied
  off     no sandbox; the normal permission rules

Network (`/sandbox net …`, config "sandbox_net"): off (default) · local (only this computer: test servers on localhost) · on.
Key places (~/.ssh, ~/.aws, ~/.aurel, the Keychain, token files …) can't be read or written from inside, whatever the network says.
Writes into the project's .git/hooks and .git/config are blocked too: they would run code later, outside the sandbox.
Extra writable folders: config "sandbox_write": ["~/go/pkg", …] (only in your ~/.aurel/config.json — never from a repository).
"""
from __future__ import annotations

import functools
import os
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import paths

MODES = ("auto", "strict", "off")
NETS = ("off", "local", "on")
CACHES = ("~/.cache", "~/Library/Caches", "~/.npm")
KEY_PLACES = ("~/.ssh", "~/.aws", "~/.gnupg", "~/.config/gcloud", "~/.config/gh", "~/.kube", "~/.docker/config.json", "~/.netrc",
              "~/.git-credentials", "~/.npmrc", "~/.pypirc", "~/Library/Keychains")
DEVICES = ("/dev/null", "/dev/zero", "/dev/tty", "/dev/dtracehelper")
BLOCKED = re.compile(r"Operation not permitted|Read-only file system|Could not resolve host|nodename nor servname|"
                     r"Temporary failure in name resolution|Network is unreachable|getaddrinfo|Device or resource busy")


# ── what this computer has ──
@functools.lru_cache(maxsize=None)
def detect() -> str:
    """'sandbox-exec' | 'bwrap' when it is installed AND works here (one quick test run), else ''."""
    system = platform.system()
    if system == "Darwin" and shutil.which("sandbox-exec"):
        probe = ["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"]
        name = "sandbox-exec"
    elif system == "Linux" and shutil.which("bwrap"):
        probe = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--unshare-all", "--die-with-parent", "true"]
        name = "bwrap"
    else:
        return ""
    try:
        ok = subprocess.run(probe, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    return name if ok else ""


def real(path) -> str:
    """The path with ~ expanded and links resolved (sandbox rules see real paths: /tmp is /private/tmp on macOS)."""
    return os.path.realpath(os.path.expanduser(str(path)))


def temp_dirs() -> list:
    """The temp folders a command may write: /tmp, /var/tmp, $TMPDIR (and on macOS its per-user cache sibling …/C)."""
    out = ["/tmp", "/var/tmp", tempfile.gettempdir()]
    t = Path(real(tempfile.gettempdir()))
    if t.name == "T" and (t.parent / "C").is_dir():
        out.append(str(t.parent / "C"))
    return out


def key_places() -> list:
    """Where keys live: never readable or writable from inside the sandbox (aurel's own folder too)."""
    return [real(p) for p in KEY_PLACES] + [real(paths.home())]


class Sandbox:
    """How shell commands run in one session. `kind` = the tool used ('' = none works here)."""

    def __init__(self, mode: str = "auto", root: Path | None = None, net: str = "off", extra=(), kind: str | None = None,
                 writable=None):
        self.mode = mode if mode in MODES else "auto"
        self.net = net if net in NETS else "off"
        self.root = Path(real(root or paths.project_root()))
        self.kind = detect() if kind is None else kind
        self.writable = list(writable) if writable is not None else temp_dirs() + list(CACHES)
        self.writable += [str(p) for p in extra or () if isinstance(p, str) and p.strip()]

    @classmethod
    def from_config(cls, cfg: dict, root: Path | None = None) -> "Sandbox":
        return cls(cfg.get("sandbox") or "auto", root, cfg.get("sandbox_net") or "off", cfg.get("sandbox_write") or ())

    # ── state ──
    @property
    def active(self) -> bool:
        """Commands really run inside the sandbox."""
        return self.mode != "off" and bool(self.kind)

    @property
    def blocked(self) -> str:
        """Why shell may not run at all ('' = it may): strict mode on a computer without a working sandbox."""
        if self.mode == "strict" and not self.kind:
            return ("--sandbox strict: this computer has no working sandbox (" +
                    ("sandbox-exec" if platform.system() == "Darwin" else "bubblewrap — install the «bubblewrap» package") +
                    "), so shell commands are off")
        return ""

    @property
    def unguarded(self) -> bool:
        """auto mode without a sandbox: every command must be asked."""
        return self.mode == "auto" and not self.kind

    def describe(self) -> str:
        """One line for the banner, /sandbox and the system prompt."""
        if self.mode == "off":
            return "sandbox off — shell commands run with your normal rights (the permission rules still apply)"
        if self.blocked:
            return self.blocked
        if not self.kind:
            return "no sandbox on this computer — every shell command asks first"
        net = {"off": "no network", "local": "network only to this computer (localhost)", "on": "network on"}[self.net]
        return f"sandbox on ({self.kind}{', strict' if self.mode == 'strict' else ''}): shell writes only in the project and temp folders · {net}"

    def tag(self) -> str:
        """A short note for the shell preview."""
        if not self.active:
            return "" if self.mode == "off" else "(no sandbox)"
        return {"off": "(sandbox · no network)", "local": "(sandbox · localhost only)", "on": "(sandbox · network on)"}[self.net]

    def hint(self, output: str) -> str:
        """For a failed sandboxed command whose output looks like the sandbox said no: what the model should know."""
        if not self.active or not BLOCKED.search(output or ""):
            return ""
        net = "" if self.net == "on" else (", no network" if self.net == "off" else ", network only to localhost")
        return (f"(note: this ran in aurel's sandbox — writes only inside the project and temp folders, key folders unreadable{net}. "
                "If the command really needs more, don't work around it: tell the person; they can "
                + ("allow the network (/sandbox net on) or " if self.net != "on" else "") + "start aurel with --sandbox off.)")

    # ── the wrapped command ──
    def wrap(self, argv: list) -> list:
        """The argv that runs `argv` inside the sandbox (unchanged when the sandbox isn't active)."""
        if not self.active:
            return list(argv)
        if self.kind == "sandbox-exec":
            return ["sandbox-exec", "-p", self.profile(), *argv]
        return self.bwrap_args() + ["--", *argv]

    def profile(self) -> str:
        """The macOS sandbox profile. Later rules win, so the denials for keys and .git come after the allowed folders."""
        root = str(self.root)
        lines = ["(version 1)", "(allow default)", "(deny file-write*)",
                 "(allow file-write*", f"  (subpath {q(root)})"]
        lines += [f"  (subpath {q(real(d))})" for d in dict.fromkeys(self.writable)]
        lines += [f"  (literal {q(d)})" for d in DEVICES] + ['  (regex #"^/dev/fd/")', '  (regex #"^/dev/ttys[0-9]+$"))']
        lines += [f"(deny file-write* (subpath {q(root + '/.git/hooks')}) (literal {q(root + '/.git/config')}))",
                  "(deny file-read* file-write*"] + [f"  (subpath {q(p)})" for p in key_places()] + [")"]
        lines.append("(deny network*)")
        if self.net in ("local", "on"):
            lines += ['(allow network-bind (local ip "localhost:*"))', '(allow network-inbound (local ip "localhost:*"))',
                      '(allow network-outbound (remote ip "localhost:*"))']
        if self.net == "on":
            lines += ['(allow network-outbound (remote ip "*:*"))',
                      '(allow network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))']
        return "\n".join(lines)

    def bwrap_args(self) -> list:
        """The bubblewrap options: disk read-only, project + temp writable, keys hidden, own network unless net is on."""
        root = str(self.root)
        args = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
        for d in dict.fromkeys(real(d) for d in self.writable):
            if os.path.isdir(d) and d != "/tmp":                    # the sandbox's /tmp is its own, empty one
                args += ["--bind", d, d]
        args += ["--bind", root, root]
        for p in (root + "/.git/hooks", root + "/.git/config"):
            if os.path.exists(p):
                args += ["--ro-bind", p, p]
        for p in key_places():
            if os.path.isdir(p):
                args += ["--tmpfs", p]
            elif os.path.exists(p):
                args += ["--ro-bind", "/dev/null", p]
        args += ["--unshare-all"] + (["--share-net"] if self.net == "on" else [])
        return args + ["--die-with-parent", "--new-session", "--chdir", root]


def q(text: str) -> str:
    """A string literal for the macOS profile."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'
