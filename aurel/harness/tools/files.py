"""File tools: read_file, write_file, edit_file, list_dir, glob, grep (DESIGN-0.2 §5).

Paths are relative to the project folder (absolute and ~ paths work too) and are resolved through symlinks before any check, so
the permission rules see the real place. A file that exists may only be changed after the AI read it in this session and nobody
changed it on disk since — no silent overwrites of the person's work.
"""
from __future__ import annotations

import difflib
import fnmatch
import os
import re
from pathlib import Path

from .base import Tool, ToolResult

MAX_LINES = 2000
MAX_READ = 256 * 1024
MAX_SEARCH_FILE = 2 * 1024 * 1024
MAX_HITS = 200
MAX_ENTRIES = 500
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache", ".tox", "dist", "build"}


# ── paths ──
def resolve(path: str, ctx) -> Path:
    """The real absolute path (symlinks followed) of a path the AI gave."""
    p = Path(str(path or ".")).expanduser()
    return (p if p.is_absolute() else Path(ctx.root) / p).resolve()


def shown(p: Path, ctx) -> str:
    """The path as people see it: relative inside the project, absolute outside."""
    try:
        return p.relative_to(Path(ctx.root).resolve()).as_posix() or "."
    except ValueError:
        return str(p)


def target(args: dict, ctx) -> str:
    """What permission rules match against: the resolved path."""
    return str(resolve(args.get("path") or ".", ctx))


def is_binary(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return b"\0" in f.read(8192)
    except OSError:
        return False


def read_text(p: Path) -> str:
    """The whole file as text, line endings kept. Raises ValueError for a file that isn't UTF-8 text."""
    if is_binary(p):
        raise ValueError("a binary file")
    with open(p, encoding="utf-8", newline="") as f:
        try:
            return f.read()
        except UnicodeDecodeError:
            raise ValueError("not UTF-8 text") from None


def write_text(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(text)


# ── «read before you change» ──
def remember(p: Path, ctx) -> None:
    """Note the file's modification time: the AI has seen this version."""
    try:
        ctx.state.setdefault("seen_files", {})[str(p)] = p.stat().st_mtime_ns
    except OSError:
        pass


def stale(p: Path, ctx) -> str:
    """'' when the file may be changed, else why not (never read in this session, or changed on disk since)."""
    if not p.exists():
        return ""
    seen = ctx.state.get("seen_files", {}).get(str(p))
    if seen is None:
        return f"{shown(p, ctx)} exists and you haven't read it in this conversation — read_file it first"
    if p.stat().st_mtime_ns != seen:
        return f"{shown(p, ctx)} changed on disk since you read it — read_file it again first"
    return ""


# ── ignore rules (.gitignore, simply) ──
def ignore_patterns(root: Path) -> list:
    try:
        lines = (Path(root) / ".gitignore").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [ln.strip().rstrip("/") for ln in lines if ln.strip() and not ln.startswith(("#", "!"))]


def ignored(rel: str, name: str, patterns: list) -> bool:
    for pat in patterns:
        if "/" in pat.strip("/"):
            if fnmatch.fnmatchcase(rel, pat.lstrip("/")) or rel.startswith(pat.lstrip("/") + "/"):
                return True
        elif fnmatch.fnmatchcase(name, pat.lstrip("/")):
            return True
    return False


def walk(base: Path, ctx):
    """Every file below base (sorted), skipping .git, dependency folders, .gitignore'd paths and .env files."""
    root = Path(ctx.root).resolve()
    patterns = ignore_patterns(root)
    for folder, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not ignored(_rel(Path(folder) / d, root), d, patterns))
        for f in sorted(files):
            p = Path(folder) / f
            if f.startswith(".env") or ignored(_rel(p, root), f, patterns):
                continue
            yield p


def _rel(p: Path, root: Path) -> str:
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return p.as_posix()


# ── read_file ──
def read_file(args: dict, ctx) -> ToolResult:
    p = resolve(args["path"], ctx)
    if not p.is_file():
        return ToolResult(False, f"no file {shown(p, ctx)}" + (" (it is a folder — use list_dir)" if p.is_dir() else ""), "✗ no such file")
    try:
        text = read_text(p)
    except ValueError as e:
        return ToolResult(False, f"can't read {shown(p, ctx)}: {e}", f"✗ {e}")
    remember(p, ctx)
    lines = text.splitlines()
    start = max(1, int(args.get("offset") or 1))
    limit = max(1, min(int(args.get("limit") or MAX_LINES), MAX_LINES))
    out, size, end = [], 0, start - 1
    for n in range(start, min(len(lines), start - 1 + limit) + 1):
        line = lines[n - 1]
        size += len(line) + 8
        if size > MAX_READ:
            break
        out.append(f"{n:>6}\t{line[:2000]}")
        end = n
    more = f"\n…(lines {end + 1}–{len(lines)} not shown — read again with offset={end + 1})" if end < len(lines) else ""
    if not lines:
        return ToolResult(True, "(empty file)", f"read {shown(p, ctx)} (empty)")
    return ToolResult(True, "\n".join(out) + more, f"read {shown(p, ctx)} (lines {start}–{end} of {len(lines)})")


# ── write_file / edit_file ──
def diff(old: str, new: str, name: str) -> str:
    """A unified diff of two texts (what the ask dialog shows, coloured)."""
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(), f"a/{name}", f"b/{name}", n=2, lineterm="")
    return "\n".join(lines)


def counts(d: str) -> str:
    plus = sum(1 for ln in d.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    minus = sum(1 for ln in d.splitlines() if ln.startswith("-") and not ln.startswith("---"))
    return f"+{plus} −{minus}"


def write_preview(args: dict, ctx) -> str:
    p = resolve(args.get("path") or "", ctx)
    try:
        old = read_text(p) if p.is_file() else ""
    except ValueError:
        old = ""
    return diff(old, str(args.get("content") or ""), shown(p, ctx)) or f"(no change to {shown(p, ctx)})"


def write_file(args: dict, ctx) -> ToolResult:
    p = resolve(args["path"], ctx)
    if p.is_dir():
        return ToolResult(False, f"{shown(p, ctx)} is a folder", "✗ a folder")
    why = stale(p, ctx)
    if why:
        return ToolResult(False, why, "✗ read it first")
    new, existed = args["content"], p.exists()
    try:
        old = read_text(p) if existed else ""
    except ValueError:
        old = ""
    try:
        write_text(p, new)
    except OSError as e:
        return ToolResult(False, f"can't write {shown(p, ctx)}: {e}", "✗ can't write")
    remember(p, ctx)
    d = diff(old, new, shown(p, ctx))
    verb = "wrote" if existed else "created"
    return ToolResult(True, f"{verb} {shown(p, ctx)} ({len(new.splitlines())} lines)", f"{verb} {shown(p, ctx)} ({counts(d)})")


def _edited(args: dict, ctx) -> tuple:
    """(path, old text, new text, error) for an edit_file call — shared by the preview and the run."""
    p = resolve(args.get("path") or "", ctx)
    old_s, new_s = str(args.get("old_string") or ""), str(args.get("new_string") or "")
    if not p.is_file():
        return p, "", "", f"no file {shown(p, ctx)} (write_file creates new files)"
    try:
        text = read_text(p)
    except ValueError as e:
        return p, "", "", f"can't edit {shown(p, ctx)}: {e}"
    if not old_s:
        return p, text, text, "old_string is empty — give the exact text to replace"
    if old_s == new_s:
        return p, text, text, "old_string and new_string are the same"
    n = text.count(old_s)
    if n == 0:
        return p, text, text, f"old_string is not in {shown(p, ctx)} — copy it exactly (spaces and line breaks count), without line numbers"
    if n > 1 and not args.get("replace_all"):
        return p, text, text, f"old_string is in {shown(p, ctx)} {n} times — give more surrounding text, or replace_all=true"
    return p, text, text.replace(old_s, new_s) if args.get("replace_all") else text.replace(old_s, new_s, 1), ""


def edit_preview(args: dict, ctx) -> str:
    p, old, new, err = _edited(args, ctx)
    return err or diff(old, new, shown(p, ctx))


def edit_file(args: dict, ctx) -> ToolResult:
    p, old, new, err = _edited(args, ctx)
    if err:
        return ToolResult(False, err, "✗ " + err[:90])
    why = stale(p, ctx)
    if why:
        return ToolResult(False, why, "✗ read it first")
    try:
        write_text(p, new)
    except OSError as e:
        return ToolResult(False, f"can't write {shown(p, ctx)}: {e}", "✗ can't write")
    remember(p, ctx)
    d = diff(old, new, shown(p, ctx))
    n = old.count(str(args["old_string"])) if args.get("replace_all") else 1
    return ToolResult(True, f"edited {shown(p, ctx)} ({n} replacement{'s' if n > 1 else ''})\n{d}", f"edited {shown(p, ctx)} ({counts(d)})")


# ── list_dir / glob / grep ──
def list_dir(args: dict, ctx) -> ToolResult:
    p = resolve(args.get("path") or ".", ctx)
    if not p.is_dir():
        return ToolResult(False, f"no folder {shown(p, ctx)}", "✗ no such folder")
    try:
        items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    except OSError as e:
        return ToolResult(False, f"can't list {shown(p, ctx)}: {e}", "✗ can't list")
    lines = []
    for x in items[:MAX_ENTRIES]:
        if x.is_dir():
            lines.append(x.name + "/")
        else:
            try:
                lines.append(f"{x.name}  ({x.stat().st_size:,} bytes)")
            except OSError:
                lines.append(x.name)
    more = f"\n…({len(items) - MAX_ENTRIES} more)" if len(items) > MAX_ENTRIES else ""
    return ToolResult(True, ("\n".join(lines) or "(empty folder)") + more, f"{shown(p, ctx)}: {len(items)} entries")


def glob_rx(pattern: str):
    """A glob as a regular expression: * and ? stay inside one folder, **/ crosses any number of folders."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        else:
            out += {"*": "[^/]*", "?": "[^/]"}.get(pattern[i], re.escape(pattern[i]))
            i += 1
    return re.compile(out + r"\Z")


def glob_files(args: dict, ctx) -> ToolResult:
    base = resolve(args.get("path") or ".", ctx)
    pattern = str(args["pattern"])
    if not base.is_dir():
        return ToolResult(False, f"no folder {shown(base, ctx)}", "✗ no such folder")
    rx = glob_rx(pattern)
    hits = [p for p in walk(base, ctx) if rx.match(p.relative_to(base).as_posix())]
    hits.sort(key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True)
    lines = [shown(p, ctx) for p in hits[:MAX_ENTRIES]]
    more = f"\n…({len(hits) - MAX_ENTRIES} more — narrow the pattern)" if len(hits) > MAX_ENTRIES else ""
    return ToolResult(True, ("\n".join(lines) or "no files match") + more, f"{len(hits)} file(s) match {pattern}")


def grep(args: dict, ctx) -> ToolResult:
    base = resolve(args.get("path") or ".", ctx)
    try:
        rx = re.compile(str(args["pattern"]), re.IGNORECASE if args.get("ignore_case") else 0)
    except re.error as e:
        return ToolResult(False, f"bad regular expression: {e}", "✗ bad pattern")
    only = str(args.get("glob") or "")
    files = [base] if base.is_file() else list(walk(base, ctx)) if base.is_dir() else []
    if not files:
        return ToolResult(False, f"nothing at {shown(base, ctx)}", "✗ no such path")
    hits, n_files = [], 0
    for p in files:
        if only and not fnmatch.fnmatchcase(p.name, only) or p.stat().st_size > MAX_SEARCH_FILE or is_binary(p):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found = False
        for i, line in enumerate(text.splitlines(), 1):
            if rx.search(line):
                found = True
                hits.append(f"{shown(p, ctx)}:{i}: {line.strip()[:300]}")
                if len(hits) >= MAX_HITS:
                    break
        n_files += found
        if len(hits) >= MAX_HITS:
            break
    more = f"\n…(stopped at {MAX_HITS} matches — narrow the search)" if len(hits) >= MAX_HITS else ""
    return ToolResult(True, ("\n".join(hits) or "no matches") + more, f"{len(hits)} match(es) in {n_files} file(s)")


# ── the tools ──
def _path(desc: str) -> dict:
    return {"type": "string", "description": desc}


def read_file_tool() -> Tool:
    return Tool("read_file", "Read a text file (with line numbers). Long files: use offset and limit.",
                {"type": "object", "required": ["path"], "properties": {
                    "path": _path("file path, relative to the project folder"),
                    "offset": {"type": "integer", "description": "first line to show (1 = the start)"},
                    "limit": {"type": "integer", "description": f"how many lines (max {MAX_LINES})"}}},
                "read", read_file, target=target)


def write_file_tool() -> Tool:
    return Tool("write_file", "Create a file, or replace a whole file you have read. Prefer edit_file for changes.",
                {"type": "object", "required": ["path", "content"], "properties": {
                    "path": _path("file path, relative to the project folder"), "content": {"type": "string"}}},
                "write", write_file, preview=write_preview, target=target)


def edit_file_tool() -> Tool:
    return Tool("edit_file", "Replace an exact piece of text in a file you have read. old_string must appear exactly once "
                "(or set replace_all). Copy it exactly, without the line numbers read_file shows.",
                {"type": "object", "required": ["path", "old_string", "new_string"], "properties": {
                    "path": _path("file path, relative to the project folder"),
                    "old_string": {"type": "string"}, "new_string": {"type": "string"},
                    "replace_all": {"type": "boolean", "description": "replace every occurrence"}}},
                "write", edit_file, preview=edit_preview, target=target)


def list_dir_tool() -> Tool:
    return Tool("list_dir", "List a folder: sub-folders end with /, files show their size.",
                {"type": "object", "properties": {"path": _path("folder, relative to the project (default: the project)")}},
                "read", list_dir, target=target)


def glob_tool() -> Tool:
    return Tool("glob", "Find files by name pattern, e.g. **/*.py or src/*.ts (newest first; .gitignore'd files skipped).",
                {"type": "object", "required": ["pattern"], "properties": {
                    "pattern": {"type": "string"}, "path": _path("folder to search (default: the project)")}},
                "read", glob_files, target=target)


def grep_tool() -> Tool:
    return Tool("grep", "Search file contents with a regular expression; answers file:line: text.",
                {"type": "object", "required": ["pattern"], "properties": {
                    "pattern": {"type": "string", "description": "Python regular expression"},
                    "path": _path("file or folder (default: the project)"),
                    "glob": {"type": "string", "description": "only files whose name matches, e.g. *.py"},
                    "ignore_case": {"type": "boolean"}}},
                "read", grep, target=target)
