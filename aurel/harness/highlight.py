"""Stdlib syntax highlighting for fenced code blocks, JSON tool results and unified diffs.

Languages: python, js, ts, json, bash, sql, yaml, diff (plus common aliases like py, sh, yml, jsx, tsx, patch).
Tokenizes keywords, strings (including triple-quoted and template literals), numbers, comments and keys using Python's `re`
module in linear time — zero dependencies.
"""
from __future__ import annotations

import json
import re

from . import theme as th

ALIASES = {
    "py": "python", "python": "python", "python3": "python",
    "js": "js", "javascript": "js", "jsx": "js", "mjs": "js", "cjs": "js",
    "ts": "ts", "typescript": "ts", "tsx": "ts",
    "json": "json", "jsonc": "json",
    "sh": "bash", "bash": "bash", "shell": "bash", "zsh": "bash",
    "sql": "sql",
    "yaml": "yaml", "yml": "yaml",
    "diff": "diff", "patch": "diff",
}

KEYWORDS = {
    "python": frozenset({
        "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class", "continue", "def", "del",
        "elif", "else", "except", "finally", "for", "from", "global", "if", "import", "in", "is", "lambda", "match",
        "nonlocal", "not", "or", "pass", "raise", "return", "try", "while", "with", "yield", "case", "type",
    }),
    "js": frozenset({
        "async", "await", "break", "case", "catch", "class", "const", "continue", "debugger", "default", "delete",
        "do", "else", "export", "extends", "finally", "for", "from", "function", "if", "import", "in", "instanceof",
        "let", "new", "of", "return", "static", "super", "switch", "this", "throw", "try", "typeof", "var", "void",
        "while", "with", "yield",
    }),
    "ts": frozenset({
        "abstract", "as", "async", "await", "break", "case", "catch", "class", "const", "continue", "debugger",
        "declare", "default", "delete", "do", "else", "enum", "export", "extends", "finally", "for", "from",
        "function", "if", "implements", "import", "in", "infer", "instanceof", "interface", "is", "keyof", "let",
        "module", "namespace", "new", "of", "override", "private", "protected", "public", "readonly", "return",
        "satisfies", "static", "super", "switch", "this", "throw", "try", "type", "typeof", "var", "void", "while",
        "with", "yield",
    }),
    "bash": frozenset({
        "case", "do", "done", "elif", "else", "esac", "export", "fi", "for", "function", "if", "in", "local",
        "readonly", "return", "select", "set", "shift", "source", "then", "unset", "until", "while",
    }),
    "sql": frozenset({
        "add", "all", "alter", "and", "as", "asc", "between", "by", "case", "check", "column", "commit", "constraint",
        "create", "cross", "default", "delete", "desc", "distinct", "drop", "else", "end", "exists", "foreign", "from",
        "full", "group", "having", "in", "index", "inner", "insert", "into", "is", "join", "key", "left", "like",
        "limit", "not", "null", "offset", "on", "or", "order", "outer", "primary", "references", "returning", "right",
        "rollback", "select", "set", "table", "then", "union", "unique", "update", "values", "view", "when", "where",
        "with",
    }),
}

BOOLEANS = {
    "python": frozenset({"True", "False", "None"}),
    "js": frozenset({"true", "false", "null", "undefined", "NaN", "Infinity"}),
    "ts": frozenset({"true", "false", "null", "undefined", "NaN", "Infinity"}),
    "json": frozenset({"true", "false", "null"}),
    "bash": frozenset({"true", "false"}),
    "sql": frozenset({"true", "false", "null"}),
    "yaml": frozenset({"true", "false", "null", "yes", "no", "on", "off", "~"}),
}

_PY_RX = re.compile(
    r"(?P<comment>#[^\n]*)"
    r"|(?P<str>[rRbBuUfF]{0,2}(?:\"\"\"[\s\S]*?\"\"\"|'''[\s\S]*?'''|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'))"
    r"|(?P<num>\b(?:0[xXbBoO][0-9a-fA-F_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)\b)"
    r"|(?P<ident>\b[A-Za-z_]\w*\b)"
)

_JS_RX = re.compile(
    r"(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)"
    r"|(?P<str>`(?:\\.|[^`\\])*`|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*')"
    r"|(?P<num>\b(?:0[xXbBoO][0-9a-fA-F_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?n?)\b)"
    r"|(?P<ident>\b[A-Za-z_$][\w$]*\b)"
)

_BASH_RX = re.compile(
    r"(?P<comment>(?:^|(?<=\s))#[^\n]*)"
    r"|(?P<str>\"(?:\\.|[^\"\\])*\"|'[^']*')"
    r"|(?P<var>\$\{[^}\n]+\}|\$[A-Za-z_]\w*|\$[0-9@*#?$!-])"
    r"|(?P<num>\b\d+(?:\.\d+)?\b)"
    r"|(?P<ident>\b[A-Za-z_][\w-]*\b)"
)

_SQL_RX = re.compile(
    r"(?P<comment>--[^\n]*|/\*[\s\S]*?\*/)"
    r"|(?P<str>'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\")"
    r"|(?P<num>\b\d+(?:\.\d+)?\b)"
    r"|(?P<ident>\b[A-Za-z_]\w*\b)"
)

_JSON_RX = re.compile(
    r"(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)"
    r"|(?P<key>\"(?:\\.|[^\"\\\n])*\"(?=\s*:))"
    r"|(?P<str>\"(?:\\.|[^\"\\\n])*\")"
    r"|(?P<num>-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)"
    r"|(?P<bool>\b(?:true|false|null)\b)"
)

_YAML_LINE_RX = re.compile(r"^(\s*(?:-\s+)?)([^:#\n][^:\n]*?)(:)(\s*)(.*)$")
_YAML_NUM_RX = re.compile(r"^-?(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)$")


def normalize_lang(lang: str) -> str:
    """Canonical language name (or '' if unknown)."""
    return ALIASES.get((lang or "").strip().lower(), "")


def highlight_code(code: str, lang: str, t: th.Theme) -> str:
    """Highlight a whole code block (preserving newlines). Plain text when `t.on` is False."""
    if not t.on or not code:
        return code
    canon = normalize_lang(lang)
    if canon == "diff":
        return highlight_diff(code, t, max_lines=0)
    if canon == "yaml":
        return "\n".join(_yaml_line(ln, t) for ln in code.split("\n"))
    if canon == "json":
        return _sub_tokens(code, _JSON_RX, "json", t)
    if canon == "python":
        return _sub_tokens(code, _PY_RX, "python", t)
    if canon in ("js", "ts"):
        return _sub_tokens(code, _JS_RX, canon, t)
    if canon == "bash":
        return _sub_tokens(code, _BASH_RX, "bash", t)
    if canon == "sql":
        return _sub_tokens(code, _SQL_RX, "sql", t)
    return "\n".join(t(ln, "code") if ln else "" for ln in code.split("\n"))


def _paint_multiline(text: str, role: str, t: th.Theme) -> str:
    """Style a token that may span multiple lines so every line is self-contained (for safe prefixing/wrapping)."""
    if "\n" not in text:
        return t(text, role)
    return "\n".join(t(part, role) if part else "" for part in text.split("\n"))


def _sub_tokens(code: str, rx: re.Pattern, lang: str, t: th.Theme) -> str:
    kws = KEYWORDS.get(lang, frozenset())
    bools = BOOLEANS.get(lang, frozenset())
    ci = lang == "sql"

    def repl(m: re.Match) -> str:
        kind = m.lastgroup
        tok = m.group(0)
        if kind == "comment":
            return _paint_multiline(tok, "syn_comment", t)
        if kind == "str":
            return _paint_multiline(tok, "json_str" if lang == "json" else "syn_str", t)
        if kind == "key":
            return t(tok, "json_key")
        if kind == "var":
            return t(tok, "syn_key")
        if kind == "num":
            return t(tok, "json_num" if lang == "json" else "syn_num")
        if kind == "bool":
            return t(tok, "json_null" if tok == "null" else "json_bool")
        if kind == "ident":
            probe = tok.lower() if ci else tok
            if probe in bools:
                return t(tok, "syn_bool")
            if probe in kws:
                return t(tok, "syn_kw")
        return tok

    return rx.sub(repl, code)


def _yaml_line(line: str, t: th.Theme) -> str:
    stripped = line.lstrip()
    if not stripped:
        return line
    if stripped.startswith("#"):
        return t(line, "syn_comment")
    if stripped in ("---", "..."):
        return t(line, "border")
    m = _YAML_LINE_RX.match(line)
    if not m:
        return _yaml_val(line, t)
    prefix, key, colon, space, rest = m.groups()
    out = prefix + t(key, "syn_key") + colon + space
    if not rest:
        return out
    return out + _yaml_val(rest, t)


def _yaml_val(val: str, t: th.Theme) -> str:
    # Split trailing inline comment outside quotes
    comment = ""
    in_q = ""
    for i, ch in enumerate(val):
        if in_q:
            if ch == in_q and (i == 0 or val[i - 1] != "\\"):
                in_q = ""
        elif ch in ("'", '"'):
            in_q = ch
        elif ch == "#" and (i == 0 or val[i - 1].isspace()):
            comment = val[i:]
            val = val[:i]
            break
    core = val.rstrip()
    tail_ws = val[len(core):]
    if not core:
        styled = ""
    elif (core[0] == core[-1] and core[0] in ("'", '"') and len(core) >= 2):
        styled = t(core, "syn_str")
    elif core.lower() in BOOLEANS["yaml"]:
        styled = t(core, "syn_bool")
    elif _YAML_NUM_RX.match(core):
        styled = t(core, "syn_num")
    elif core.startswith(("[", "{")):
        styled = _sub_tokens(core, _JSON_RX, "json", t)
    else:
        styled = t(core, "syn_str")
    return styled + tail_ws + (t(comment, "syn_comment") if comment else "")


def highlight_diff(text: str, t: th.Theme, max_lines: int = 60) -> str:
    """Colorize a unified diff: +++ / --- bold, + green, - red, @@ cyan. max_lines=0 means no truncation."""
    lines = text.splitlines()
    shown = lines[:max_lines] if max_lines and len(lines) > max_lines else lines
    out = []
    for ln in shown:
        if ln.startswith(("+++", "---", "diff --git ", "index ")):
            role = "diff_hdr"
        elif ln.startswith("+"):
            role = "diff_add"
        elif ln.startswith("-"):
            role = "diff_del"
        elif ln.startswith("@@"):
            role = "diff_hunk"
        else:
            role = ""
        out.append(t(ln, role) if role else ln)
    if max_lines and len(lines) > max_lines:
        out.append(t(f"… {len(lines) - max_lines} more lines", "dim"))
    return "\n".join(out)


def is_diff(text: str) -> bool:
    """True when `text` looks like a unified diff."""
    if not text:
        return False
    lines = text.splitlines()
    if lines[0].startswith(("--- ", "diff --git ")):
        return True
    has_hdr = any(ln.startswith("+++ ") for ln in lines[:6])
    has_hunk = any(ln.startswith("@@ ") for ln in lines[:12])
    return has_hdr and has_hunk


def format_json(value, t: th.Theme, max_lines: int = 0) -> str:
    """Pretty-print and colorize JSON (a Python object or a JSON string). Non-JSON strings are returned as-is."""
    if isinstance(value, str):
        raw = value.strip()
        if not raw or raw[0] not in "{[":
            return value
        try:
            obj = json.loads(raw)
        except ValueError:
            return value
    else:
        obj = value
    pretty = json.dumps(obj, ensure_ascii=False, indent=2)
    lines = pretty.splitlines()
    truncated = max_lines and len(lines) > max_lines
    body = "\n".join(lines[:max_lines]) if truncated else pretty
    styled = highlight_code(body, "json", t) if t.on else body
    if truncated:
        styled += "\n" + t(f"… {len(lines) - max_lines} more lines", "dim")
    return styled
