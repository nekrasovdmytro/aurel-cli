"""Allow / ask / deny for local tool calls (DESIGN-0.2 §6).

One question per call: `Permissions.check(tool, args, ctx) → (decision, why)`. The order:
  1. fixed rules nobody can switch off (writes into .git/ or ~/.aurel, reading keys: ~/.ssh, ~/.aws, ~/.aurel/config.json, .env files)
  2. rules from ~/.aurel/permissions.json (the person's, also its `projects["/abs/path"]` part) and <project>/.aurel/permissions.json
     — deny > ask > allow. The project file can only tighten: its allow rules count only after `/permissions trust` (hash-pinned).
  3. --yes: file writes inside the project are allowed; shell runs too when the sandbox is on and the network off (sandbox.py)
  4. defaults by kind: reads inside the project and workspace tools run, everything else asks.
Shell and the sandbox (ctx.sandbox): strict without a sandbox → denied; auto without one → every command asks, allow rules don't count.
The mode (Shift+Tab in the REPL, /mode): normal · accept-edits (file writes inside the project run without asking, like --yes for
files; shell still asks) · plan (read-only: everything but reads is denied until the person leaves plan mode).

A rule is `tool` or `tool(pattern)`: `shell(git status*)`, `edit_file(src/*)`, `read_file(/etc/*)`, `fetch_url(domain:*.python.org)`,
`ws.gmail.*`. Patterns are shell-style (`*` also matches `/`). A file pattern without a leading / or ~ is relative to the project.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
from pathlib import Path

from . import paths

ALLOW, ASK, DENY = "allow", "ask", "deny"
NORMAL, ACCEPT_EDITS, PLAN = "normal", "accept-edits", "plan"
MODES = (NORMAL, ACCEPT_EDITS, PLAN)
MODE_NOTE = {NORMAL: "ask before file edits, shell and web pages", ACCEPT_EDITS: "file edits inside the project run without asking",
             PLAN: "read-only: the AI looks around and proposes a plan"}
PLAN_TOOLS = ("ws_tools", "approvals", "workspaces", "workspace_overview", "workspace_get")   # workspace look-ups that change nothing
KINDS = (DENY, ASK, ALLOW)
DEFAULTS = {"read": ALLOW, "workspace": ALLOW, "write": ASK, "exec": ASK, "net": ASK}
FILE_TOOLS = ("read", "write")
SECRET_DIRS = ("~/.ssh", "~/.aws", "~/.config/gcloud", "~/.gnupg")
SHELL_SPLIT = re.compile(r"\|\||&&|;|\n|\|&?|(?<![<>&])&(?![>&])")
SHELL_RISKY = re.compile(r"\$\(|`|<\(|>\(")
REDIRECT = re.compile(r"(?:^|[^<>&0-9])(?:[0-9]?>>?|&>>?)\s*([^\s;&|<>]+)")


# ── rules files ──
def person_file() -> Path:
    return paths.home() / "permissions.json"


def trusted_file() -> Path:
    return paths.home() / "trusted.json"


def project_file(root: Path) -> Path:
    return root / ".aurel" / "permissions.json"


def read_json(path: Path) -> dict:
    """The file as a dict ({} when it is missing or broken)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict) -> None:
    """Save a private file (mode 600) in a private folder."""
    paths.ensure(path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def rules_of(data: dict) -> dict:
    """{allow|ask|deny: [rule, …]} — only the well-formed string rules of a rules dict."""
    return {k: [r for r in data.get(k) or [] if isinstance(r, str) and r.strip()] for k in KINDS if isinstance(data.get(k) or [], list)}


def file_hash(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


# ── where a path is ──
def inside(path: str, folder: Path) -> bool:
    """True when the (resolved) path is the folder or below it."""
    try:
        Path(path).relative_to(folder)
        return True
    except ValueError:
        return False


def fixed(tool, target: str, root: Path) -> tuple:
    """The rules nobody can switch off: (decision, why) or ('', '')."""
    if tool.kind not in FILE_TOOLS or not target:
        return "", ""
    home = paths.home().resolve()
    p = Path(target)
    if tool.kind == "write":
        if ".git" in p.parts:
            return DENY, "writes inside .git/ are never allowed (hooks run code)"
        if inside(target, home):
            return DENY, "aurel's own folder (~/.aurel: keys, rules) can't be changed by the AI"
    if inside(target, home / "config.json") or any(inside(target, Path(d).expanduser().resolve()) for d in SECRET_DIRS):
        return DENY, "this place holds keys — the AI may not open it"
    if p.name.startswith(".env") and p.name not in (".env.example", ".env.sample"):
        if inside(target, root):
            return ASK, f"the AI wants to open {p.name} — it may contain keys"
        return DENY, ".env files outside the project may hold keys"
    return "", ""


# ── matching one rule ──
def parse(rule: str) -> tuple:
    """'shell(git status*)' → ('shell', 'git status*'); 'ws.gmail.*' → ('ws.gmail.*', None)."""
    rule = rule.strip()
    m = re.match(r"^([^()\s]+)\((.*)\)$", rule, re.S)
    return (m.group(1), m.group(2)) if m else (rule, None)


def match_target(kind: str, pattern: str, target: str, root: Path) -> bool:
    """Does the pattern cover this target? Files: relative patterns are relative to the project (no / = any folder)."""
    if kind not in FILE_TOOLS:
        return fnmatch.fnmatchcase(target, pattern)
    if pattern.startswith(("/", "~")):
        return fnmatch.fnmatchcase(target, str(Path(pattern).expanduser()))
    if not inside(target, root):
        return False
    rel = Path(target).relative_to(root).as_posix()
    return fnmatch.fnmatchcase(rel, pattern) or ("/" not in pattern and fnmatch.fnmatchcase(Path(target).name, pattern))


def matches(rule: str, tool, target: str, root: Path) -> bool:
    name, pattern = parse(rule)
    if not fnmatch.fnmatchcase(tool.name, name):
        return False
    return pattern is None or (bool(target) and match_target(tool.kind, pattern, target, root))


# ── shell lines ──
def shell_parts(command: str) -> list:
    """The single commands of a compound line: 'a && b | c' → ['a', 'b', 'c']."""
    return [p.strip() for p in SHELL_SPLIT.split(command) if p and p.strip()]


def shell_risky(command: str, root: Path) -> str:
    """Why this line must be asked whatever the rules say ('' when nothing): $(…), backticks, redirects out of the project."""
    if SHELL_RISKY.search(command):
        return "the command runs another command inside it ($(…) or backticks)"
    for dest in REDIRECT.findall(command):
        if dest.startswith("&") or dest == "/dev/null":
            continue
        path = Path(os.path.expanduser(dest))
        if not inside(str((root / path).resolve() if not path.is_absolute() else path.resolve()), root):
            return f"the command writes to {dest}, outside the project"
    return ""


def glob_escape(text: str) -> str:
    """The text as a pattern that matches only itself."""
    return re.sub(r"([*?\[])", r"[\1]", text)


class Permissions:
    """Decides one tool call for the project at `root`. `yes` = started with --yes (file writes inside the project run)."""

    def __init__(self, yes: bool = False, root: Path | None = None, mode: str = NORMAL):
        self.yes = yes
        self.mode = mode
        self.root = (root or paths.project_root()).resolve()
        self.load()

    def load(self) -> None:
        """(Re)read the rules files. self.sources = [(kind, rule, where), …] in the order they apply."""
        person = read_json(person_file())
        here = (person.get("projects") or {}).get(str(self.root)) if isinstance(person.get("projects"), dict) else None
        proj = read_json(project_file(self.root))
        self.trusted = self.is_trusted()
        self.sources = []
        for data, where, can_allow in ((person, "~/.aurel/permissions.json", True),
                                       (here if isinstance(here, dict) else {}, "~/.aurel/permissions.json (this project)", True),
                                       (proj, ".aurel/permissions.json", self.trusted)):
            for kind, rules in rules_of(data).items():
                for r in rules:
                    self.sources.append((kind, r, where if kind != ALLOW or can_allow else where + " — ignored until /permissions trust"))
        self.rules = {k: [r for kind, r, w in self.sources if kind == k and "ignored" not in w] for k in KINDS}

    # ── trust of the project file ──
    def is_trusted(self) -> bool:
        h = file_hash(project_file(self.root))
        return bool(h) and read_json(trusted_file()).get(str(self.root)) == h

    def trust(self, on: bool = True) -> str:
        """/permissions trust | untrust — pin (or forget) the project file's SHA-256."""
        data = read_json(trusted_file())
        h = file_hash(project_file(self.root))
        if on and not h:
            return "This project has no .aurel/permissions.json — nothing to trust."
        if on:
            data[str(self.root)] = h
        else:
            data.pop(str(self.root), None)
        write_json(trusted_file(), data)
        self.load()
        return ("Trusted: the allow rules of .aurel/permissions.json now count (until the file changes)." if on
                else "Not trusted: only the deny and ask rules of .aurel/permissions.json count.")

    # ── the decision ──
    def target(self, tool, args: dict, ctx=None) -> str:
        if not tool.target:
            return ""
        try:
            return tool.target(args, ctx) or ""
        except Exception:                       # noqa: BLE001 — a broken target means «ask», never a crash
            return ""

    def check(self, tool, args: dict, ctx=None, person: bool = False) -> tuple:
        """(decision, why) for a call: decision is allow | ask | deny. person=True: the person typed it (`!cmd`) — the mode
        doesn't apply, the rules and the sandbox do."""
        target = self.target(tool, args, ctx)
        decision, why = fixed(tool, target, self.root)
        if decision == DENY:
            return decision, why
        if self.mode == PLAN and not person and tool.kind != "read" and tool.name not in PLAN_TOOLS:
            return DENY, ("plan mode is on: only reading is allowed. Finish the plan and present it; the person leaves plan "
                          "mode (Shift+Tab or /mode) when it should be carried out")
        ruled = self.by_rules(tool, args, target, ctx)
        if ruled[0] in (DENY, ASK):
            return ruled
        if decision == ASK:
            return decision, why
        if ruled[0] == ALLOW:
            return ruled
        return self.default(tool, target)

    def by_rules(self, tool, args: dict, target: str, ctx=None) -> tuple:
        """The strongest matching rule: deny > ask > allow; ('', '') when none matches."""
        if tool.kind == "exec":
            return self.shell(tool, str(args.get("command") or ""), getattr(ctx, "sandbox", None))
        for kind in KINDS:
            for r in self.rules[kind]:
                if matches(r, tool, target, self.root):
                    return kind, f"rule {kind}: {r}"
        return "", ""

    def shell(self, tool, command: str, box=None) -> tuple:
        """A command line: deny/ask if any part matches; allow only when EVERY part matches an allow rule and nothing is risky.
        With a sandbox setting (box): strict without a sandbox denies, auto without one always asks, --yes inside it allows."""
        if box is not None and box.blocked:
            return DENY, box.blocked
        parts = shell_parts(command) or [command]
        for kind in (DENY, ASK):
            for part in parts:
                hit = next((r for r in self.rules[kind] if matches(r, tool, part, self.root)), None)
                if hit:
                    return kind, f"rule {kind}: {hit}"
        if box is not None and box.unguarded:
            return ASK, "no sandbox on this computer — every shell command asks (allow rules count only with --sandbox off)"
        if box is not None and box.active and self.yes and box.net == "off":
            return ALLOW, "--yes: runs inside the sandbox (project folder only, no network)"
        risky = shell_risky(command, self.root)
        if risky:
            return ASK, risky
        allowed = [next((r for r in self.rules[ALLOW] if matches(r, tool, part, self.root)), None) for part in parts]
        if all(allowed):
            return ALLOW, "rule allow: " + ", ".join(dict.fromkeys(allowed))
        return "", ""

    def default(self, tool, target: str) -> tuple:
        if tool.kind == "read" and target and not inside(target, self.root):
            return ASK, "reading outside the project"
        if tool.kind == "write" and (self.yes or self.mode == ACCEPT_EDITS) and target and inside(target, self.root):
            return ALLOW, "--yes: writes inside the project" if self.yes else "accept-edits mode: writes inside the project"
        return DEFAULTS.get(tool.kind, ASK), f"default for {tool.kind} tools"

    # ── «always» ──
    def suggest(self, tool, args: dict, ctx=None) -> str:
        """The allow rule an «always» answer would add ('' when none makes sense)."""
        target = self.target(tool, args, ctx)
        if tool.kind == "exec":
            box = getattr(ctx, "sandbox", None)
            if box is not None and (box.unguarded or box.blocked):
                return ""
            cmd = str(args.get("command") or "").strip()
            if not cmd or len(shell_parts(cmd)) != 1 or shell_risky(cmd, self.root) or "\n" in cmd:
                return ""
            return f"{tool.name}({glob_escape(cmd)})"
        if not target or fixed(tool, target, self.root)[0]:
            return ""
        if tool.kind in FILE_TOOLS:
            shown = Path(target).relative_to(self.root).as_posix() if inside(target, self.root) else target
            return f"{tool.name}({glob_escape(shown)})"
        return f"{tool.name}({glob_escape(target)})"

    def remember(self, rule: str) -> None:
        """Add an allow rule for this project to the person's file (never into the repository)."""
        data = read_json(person_file())
        projects = data.get("projects") if isinstance(data.get("projects"), dict) else {}
        mine = projects.setdefault(str(self.root), {})
        allow = mine.setdefault("allow", [])
        if rule not in allow:
            allow.append(rule)
        data["projects"] = projects
        write_json(person_file(), data)
        self.load()

    def describe(self) -> list:
        """Lines for /permissions: every rule with where it comes from."""
        lines = [f"  {kind:<5} {rule:<40} {where}" for kind, rule, where in self.sources]
        if project_file(self.root).exists():
            lines.append("  project file: " + ("trusted" if self.trusted else "not trusted — /permissions trust makes its allow rules count"))
        return lines
