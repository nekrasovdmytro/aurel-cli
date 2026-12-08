"""Markdown → terminal: the model answers in Markdown, the person reads formatted text, not asterisks and pipes.

Streaming-safe: `Stream.feed(text)` takes the answer as it arrives and prints finished blocks without flicker:
  - paragraphs, headings, lists, block quotes and rules print per completed line
  - tables wait until the last row so columns align cleanly
  - fenced code blocks stream raw lines on live terminals (`restyle=True`) and re-highlight once the closing fence arrives
    (when the block fits on screen); otherwise they highlight the full block on close so streamed output equals `render(text)`

  # Heading                  bold + color (H1 also underlined)       **bold** __bold__   *italic* _italic_   ~~gone~~
  - item / * item / 1. item  • item / 1. item, nested by indent      `code`              [text](url) → link + dim url (OSC-8)
  > quote                    │ quote (styled)                        ---                 a thin rule
  ```lang … ```              language label + syntax highlighting    | a | b |           box-drawing table, wrapped to fit

Without colour (NO_COLOR, TERM=dumb, --no-color, non-TTY) the structure stays (bullets, aligned tables, rules) and ANSI is off.
Standard library only. No emoji anywhere.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import unicodedata

from . import highlight, theme as th

RESET = th.RESET
ANSI = th.ANSI_RE
FENCE = re.compile(r"^(\s*)(```|~~~)\s*([\w+#.-]*)\s*$")
HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
BULLET = re.compile(r"^(\s*)([-*+])\s+(\[[ xX]\]\s+)?(.*)$")
NUMBER = re.compile(r"^(\s*)(\d{1,3})[.)]\s+(.*)$")
QUOTE = re.compile(r"^\s*>\s?(.*)$")
RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
CODE = re.compile(r"`([^`\n]+)`")
LINK = re.compile(r"\[([^\]\n]+)\]\((\S+?)\)")
BOLD = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
ITALIC = re.compile(r"(?<![\w*])([*_])(?=\S)([^*_\n]+?)(?<=\S)\1(?![\w*])")
STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")


def strip_ansi(s: str) -> str:
    """Remove all ANSI CSI and OSC escape sequences."""
    return th.strip_ansi(s)


def char_width(ch: str) -> int:
    """Display columns of one Unicode character: 0 for controls/combining, 2 for wide CJK/fullwidth, else 1."""
    if ch < " " or ch == "\x7f" or unicodedata.combining(ch) or ch in "\u200b\u200d\ufe0f":
        return 0
    if unicodedata.category(ch) in ("Cc", "Cf", "Mn", "Me"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def width(s: str) -> int:
    """Columns the text takes on a terminal (wide CJK count 2, Cyrillic 1, combining marks 0, ANSI/OSC-8 0)."""
    return sum(char_width(ch) for ch in strip_ansi(s))


def term_width(default: int = 100) -> int:
    try:
        return max(40, min(160, shutil.get_terminal_size((default, 24)).columns))
    except OSError:
        return default


def term_height(default: int = 24) -> int:
    try:
        return max(10, shutil.get_terminal_size((100, default)).lines)
    except OSError:
        return default


class Painter:
    """Backwards-compatible style helper backed by a `theme.Theme`."""

    def __init__(self, color: bool | th.Theme = True):
        self.theme = th.resolve(color)
        self.color = self.theme.on

    def __call__(self, text: str, *styles: str) -> str:
        if not self.color or not text:
            return text
        return self.theme(text, *styles)


def inline(text: str, p: Painter) -> str:
    """**bold**, *italic*, `code`, [link](url), ~~strike~~ — code spans and links are protected from the other rules."""
    keep: list = []

    def stash(s: str) -> str:
        keep.append(s)
        return f"\x00{len(keep) - 1}\x00"

    text = CODE.sub(lambda m: stash(p(m.group(1), "code")), text)
    text = LINK.sub(lambda m: stash(p.theme.link(m.group(1), m.group(2))), text)
    text = BOLD.sub(lambda m: p(m.group(2), "bold"), text)
    text = STRIKE.sub(lambda m: p(m.group(1), "strike"), text)
    text = ITALIC.sub(lambda m: p(m.group(2), "italic"), text)
    return re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], text)


def _tokenize_ansi(text: str) -> list:
    """Split `text` into atomic tokens: ('ansi', seq, 0) | ('space', ch, 1) | ('char', ch, width)."""
    tokens = []
    pos = 0
    for m in ANSI.finditer(text):
        if m.start() > pos:
            for ch in text[pos:m.start()]:
                tokens.append(("space", ch, 1) if ch in " \t" else ("char", ch, char_width(ch)))
        tokens.append(("ansi", m.group(0), 0))
        pos = m.end()
    if pos < len(text):
        for ch in text[pos:]:
            tokens.append(("space", ch, 1) if ch in " \t" else ("char", ch, char_width(ch)))
    return tokens


def _group_runs(tokens: list) -> list:
    """Group atomic tokens into alternating ('word'|'space', [tokens], visible_width) runs."""
    runs = []
    i, n = 0, len(tokens)
    while i < n:
        if tokens[i][0] == "space":
            seg, w = [], 0
            while i < n and tokens[i][0] == "space":
                seg.append(tokens[i])
                w += tokens[i][2]
                i += 1
            runs.append(("space", seg, w))
        else:
            seg, w = [], 0
            while i < n and tokens[i][0] != "space":
                seg.append(tokens[i])
                w += tokens[i][2]
                i += 1
            runs.append(("word", seg, w))
    return runs


def wrap(text: str, cols: int) -> list:
    """Wrap styled text to at most `cols` visible columns without breaking words or ANSI/OSC-8 sequences.

    Active SGR styles and OSC-8 hyperlinks are cleanly closed at the end of a wrapped line and reopened on the next.
    Wide CJK characters are never sliced mid-column and never overflow `cols`.
    """
    cols = max(1, cols)
    if width(text) <= cols:
        return [text]

    sgr: list = []
    osc8 = ""

    def track(seq: str) -> None:
        nonlocal osc8
        if seq in ("\033[0m", "\033[m"):
            sgr.clear()
        elif seq.startswith("\033[") and seq.endswith("m"):
            sgr.append(seq)
        elif seq.startswith("\033]8;"):
            osc8 = "" if seq in ("\033]8;;\033\\", "\033]8;;\x07") else seq

    def close_active() -> str:
        return (th.OSC8_END if osc8 else "") + (RESET if sgr else "")

    def reopen_active() -> str:
        return "".join(sgr) + osc8

    out: list = []
    cur: list = []
    cur_w = 0
    pending_space: list = []
    pending_w = 0

    def flush_line() -> None:
        nonlocal cur, cur_w, pending_space, pending_w
        line = "".join(cur)
        if line or not out:
            out.append(line + close_active())
        cur = [reopen_active()] if (sgr or osc8) else []
        cur_w = 0
        pending_space = []
        pending_w = 0

    for kind, seg, rw in _group_runs(_tokenize_ansi(text)):
        if kind == "space":
            if cur_w > 0:
                pending_space.extend(seg)
                pending_w += rw
            continue

        # Pure ANSI-only run (e.g. trailing reset after spaces): emit in place without wrapping
        if rw == 0:
            for _, raw, _ in seg:
                cur.append(raw)
                track(raw)
            continue

        # If this word does not fit on the current line and the line already has content, wrap first
        if cur_w > 0 and cur_w + pending_w + rw > cols:
            flush_line()

        # Commit buffered spaces when staying on the same line
        if cur_w > 0 and pending_space:
            for _, raw, sw in pending_space:
                cur.append(raw)
                cur_w += sw
            pending_space, pending_w = [], 0

        if cur_w + rw <= cols:
            for tk, raw, tw in seg:
                cur.append(raw)
                if tk == "ansi":
                    track(raw)
                else:
                    cur_w += tw
        else:
            # Single word wider than `cols` (e.g. long URL or CJK run): hard break by visible width
            for tk, raw, tw in seg:
                if tk == "ansi":
                    cur.append(raw)
                    track(raw)
                else:
                    if cur_w > 0 and cur_w + tw > cols:
                        flush_line()
                    cur.append(raw)
                    cur_w += tw

    if cur_w > 0 or (cur and not out):
        out.append("".join(cur) + close_active())
    elif cur and out:
        # Attach any trailing closing ANSI sequences to the previous line
        tail = "".join(cur)
        if strip_ansi(tail) == "" and tail:
            out[-1] = out[-1] + tail
    return out or [""]


def table(rows: list, p: Painter, cols: int, align: list | None = None) -> list:
    """Rows of cell strings (the first is the header) → aligned lines with box drawing, wrapped to fit `cols`.
    align: per column "l" | "r" | "c" (from the separator row's colons)."""
    n = max(len(r) for r in rows)
    align = (align or []) + ["l"] * n
    rows = [r + [""] * (n - len(r)) for r in rows]
    cells = [[inline(c.strip(), p) for c in r] for r in rows]
    if not p.color:
        cells = [[strip_ansi(c) for c in r] for r in cells]
    want = [max(1, max(width(r[i]) for r in cells)) for i in range(n)]
    room = max(n, cols - (3 * n + 1))
    widths = list(want)
    while sum(widths) > room and max(widths) > 4:           # shrink the widest column until it fits
        i = widths.index(max(widths))
        widths[i] -= 1
    while sum(widths) > room and max(widths) > 1:
        i = widths.index(max(widths))
        widths[i] -= 1
    v, h = "│", "─"

    def border(l: str, m: str, r: str) -> str:
        return p(l + m.join(h * (w + 2) for w in widths) + r, "border")

    out = [border("┌", "┬", "┐")]
    for ri, r in enumerate(cells):
        parts = [wrap(c, widths[i]) for i, c in enumerate(r)]
        for li in range(max(len(x) for x in parts)):
            seg = []
            for i, x in enumerate(parts):
                s = x[li] if li < len(x) else ""
                s = p(strip_ansi(s), "table_head") if ri == 0 else s
                gap = max(0, widths[i] - width(s))
                a = align[i] if ri else "l"
                left = gap if a == "r" else gap // 2 if a == "c" else 0
                seg.append(" " + " " * left + s + " " * (gap - left) + " ")
            out.append(p(v, "border") + p(v, "border").join(seg) + p(v, "border"))
        if ri == 0:
            out.append(border("├", "┼", "┤"))
    out.append(border("└", "┴", "┘"))
    return out


def split_row(line: str) -> list:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


class Stream:
    """Feed Markdown as it streams; finished blocks come out formatted through `write`.

    `restyle=True` (live TTY): fenced code blocks stream raw lines immediately and redraw syntax-highlighted
    once the closing fence arrives (only if the block fits in the viewport).
    `restyle=False` (default): fenced code blocks buffer until closing fence (or flush) so chunked streaming
    matches `render()` identically.
    """

    def __init__(self, write, color: bool | th.Theme = True, cols: int | None = None,
                 restyle: bool = False, max_restyle_rows: int | None = None):
        self.write = write
        self.p = Painter(color)
        self.cols = cols or term_width()
        self.restyle = bool(restyle) and self.p.color
        self.max_restyle_rows = max_restyle_rows if max_restyle_rows is not None else max(8, term_height() - 4)
        self.buf = ""
        self.fence = ""                    # inside ``` … ``` (the fence marker)
        self.fence_lang = ""
        self.code_lines: list = []         # raw lines inside current fence
        self.raw_rows = 0                  # physical terminal rows printed raw while streaming this fence
        self.tbl: list = []                # held table lines
        self.started = False

    def feed(self, text: str) -> None:
        self.buf += text
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            self._line(line)

    def flush(self) -> None:
        """End of the answer (or a tool line comes): print any remaining partial line, open code fence or held table."""
        if self.buf:
            line, self.buf = self.buf, ""
            self._line(line)
        if self.fence:
            self._end_code(closed=False)
        self._end_table()

    # ── output helpers ──
    def _out(self, s: str) -> None:
        self.write(s + "\n")
        self.started = True

    def _code_border_lines(self, styled_lines: list) -> list:
        p = self.p
        prefix = p("  │ ", "border")
        inner = max(10, self.cols - 4)
        out = []
        for ln in styled_lines:
            if not ln:
                out.append(prefix.rstrip())
                continue
            for seg in wrap(ln, inner):
                out.append(prefix + seg)
        return out

    def _end_code(self, closed: bool) -> None:
        p = self.p
        lang = self.fence_lang
        raw = "\n".join(self.code_lines)
        self.fence = ""
        self.fence_lang = ""
        self.code_lines = []
        raw_rows, self.raw_rows = self.raw_rows, 0
        footer = p("  └" + "─" * 3, "border")
        if self.restyle:
            if raw and raw_rows > 0 and raw_rows <= self.max_restyle_rows:
                hl = highlight.highlight_code(raw, lang, p.theme).split("\n")
                rendered = self._code_border_lines(hl)
                if closed:
                    rendered.append(footer)
                # Atomic cursor-up + clear + highlighted redraw (zero flicker)
                self.write(f"\033[{raw_rows}A\r\033[J" + "\n".join(rendered) + "\n")
                self.started = True
                return
            if closed:
                self._out(footer)
            return
        if raw:
            hl = highlight.highlight_code(raw, lang, p.theme).split("\n") if p.color else raw.split("\n")
            for out_line in self._code_border_lines(hl):
                self._out(out_line)
        if closed:
            self._out(footer)

    # ── one line ──
    def _line(self, line: str) -> None:
        p = self.p
        m = FENCE.match(line)
        if self.fence:
            if m and m.group(2) == self.fence:
                self._end_code(closed=True)
                return
            self.code_lines.append(line)
            if self.restyle:
                # Stream raw line immediately; track physical wrapped rows for safe redraw on close
                rows = self._code_border_lines([line])
                self.raw_rows += len(rows)
                for r in rows:
                    self._out(r)
            return
        if m:
            self._end_table()
            self.fence = m.group(2)
            self.fence_lang = m.group(3) or ""
            self.code_lines = []
            self.raw_rows = 0
            label = self.fence_lang or "code"
            self._out(p("  ┌─ ", "border") + p(label, "code_label"))
            return
        if self.tbl:
            if len(self.tbl) == 1:                         # a candidate header: a table only when the separator row follows
                if TABLE_SEP.match(line):
                    self.tbl.append(line)
                    return
                held, self.tbl = self.tbl[0], []
                self._plain(held)
            elif "|" in line and line.strip():
                self.tbl.append(line)
                return
            else:
                self._end_table()
        if "|" in line and not self.tbl and len(split_row(line)) >= 2:
            self.tbl = [line]
            return
        self._plain(line)

    def _end_table(self) -> None:
        if not self.tbl:
            return
        held, self.tbl = self.tbl, []
        if len(held) < 2 or not TABLE_SEP.match(held[1]):
            for x in held:
                self._plain(x)
            return
        rows = [split_row(held[0])] + [split_row(x) for x in held[2:] if x.strip()]
        align = ["c" if c.strip().startswith(":") and c.strip().endswith(":") else "r" if c.strip().endswith(":") else "l"
                 for c in split_row(held[1])]
        for s in table(rows, self.p, self.cols, align):
            self._out(s)

    def _plain(self, line: str) -> None:
        p = self.p
        if not line.strip():
            self._out("")
            return
        if RULE.match(line):
            self._out(p("─" * min(self.cols, 60), "border"))
            return
        m = HEAD.match(line)
        if m:
            lvl, txt = len(m.group(1)), inline(m.group(2), p)
            text = strip_ansi(txt) if not p.color else txt
            role = "h1" if lvl == 1 else "h2" if lvl == 2 else "h3" if lvl == 3 else "heading"
            for seg in wrap(p(text, role), self.cols):
                self._out(seg)
            return
        m = QUOTE.match(line)
        if m:
            qcode = p.theme.code("quote")
            body = inline(m.group(1), p)
            if p.color and qcode:
                # Re-apply quote styling after any inner reset (e.g. inline code or bold inside a quote)
                body = qcode + body.replace(RESET, RESET + qcode) + RESET
            for x in wrap(body, max(10, self.cols - 4)):
                self._out(p("│ ", "border") + x)
            return
        m = BULLET.match(line)
        if m:
            pad = " " * (len(m.group(1).expandtabs(2)) // 2 * 2)
            box = m.group(3)
            mark = ("☑ " if box.strip()[1:2].lower() == "x" else "☐ ") if box else "• "
            self._lines(pad + "  ", p(mark, "bullet") if not box else p(mark, "success" if "☑" in mark else "dim"),
                        inline(m.group(4), p))
            return
        m = NUMBER.match(line)
        if m:
            pad = " " * (len(m.group(1).expandtabs(2)) // 2 * 2)
            self._lines(pad + "  ", p(m.group(2) + ".", "bullet") + " ", inline(m.group(3), p))
            return
        self._lines("", "", inline(line, p))

    def _lines(self, pad: str, mark: str, text: str) -> None:
        first = pad[:-2] + mark if mark else pad
        hang = " " * width(first)
        for i, x in enumerate(wrap(text, max(20, self.cols - width(first)))):
            self._out((first if i == 0 else hang) + x)


def render(text: str, color: bool | th.Theme = True, cols: int | None = None) -> str:
    """A whole Markdown text formatted for the terminal."""
    out: list = []
    s = Stream(out.append, color, cols, restyle=False)
    s.feed(text)
    s.flush()
    return "".join(out).rstrip("\n")


def for_terminal(text: str, stream=None) -> str:
    """Formatted when it goes to a person's terminal, the raw Markdown when piped (scripts get what the model wrote)."""
    stream = stream or sys.stdout
    if not (hasattr(stream, "isatty") and stream.isatty()) or os.environ.get("AUREL_MARKDOWN", "1") == "0":
        return text
    return render(text, color=th.for_stream(stream), cols=term_width())
