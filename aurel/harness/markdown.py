"""Markdown → terminal: the model answers in Markdown, the person reads formatted text, not asterisks and pipes.

Streaming-safe: `Stream.feed(text)` takes the answer as it arrives and prints only whole lines; a table is held until its last row
(so its columns can be measured), a fenced code block is printed line by line. `Stream.flush()` prints what is left (end of the
answer, or before a tool line). `render(text)` does a whole text at once.

  # Heading                bold (level 1 also underlined)          **bold** __bold__   *italic* _italic_   ~~gone~~
  - item / * item / 1. item  • item / 1. item, nested by indent      `code`              [text](url) → text (url)
  > quote                  │ quote (dim)                             ---                 a thin rule
  ```lang … ```            the code as is, indented, coloured       | a | b |             a table with box lines, cells wrapped to fit

Without colour (NO_COLOR, not a terminal) the structure stays (bullets, aligned tables, rules) and the styles are dropped.
Standard library only.
"""
from __future__ import annotations

import re
import shutil
import unicodedata

STYLE = {"bold": "\033[1m", "dim": "\033[2m", "italic": "\033[3m", "under": "\033[4m", "strike": "\033[9m", "cyan": "\033[36m",
         "green": "\033[32m", "yellow": "\033[33m", "blue": "\033[34m", "magenta": "\033[35m"}
RESET = "\033[0m"
ANSI = re.compile(r"\033\[[0-9;]*m")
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


def width(s: str) -> int:
    """Columns the text takes on a terminal (wide CJK / emoji count 2, combining marks 0, colour codes 0)."""
    n = 0
    for ch in ANSI.sub("", s):
        if unicodedata.combining(ch) or ch in "​‍️":
            continue
        n += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return n


def term_width(default: int = 100) -> int:
    try:
        return max(40, min(160, shutil.get_terminal_size((default, 24)).columns))
    except OSError:
        return default


class Painter:
    def __init__(self, color: bool):
        self.color = color

    def __call__(self, text: str, *styles: str) -> str:
        if not self.color or not text:
            return text
        return "".join(STYLE[s] for s in styles) + text + RESET


def inline(text: str, p: Painter) -> str:
    """**bold**, *italic*, `code`, [link](url), ~~strike~~ — code spans are protected from the other rules."""
    keep: list = []

    def stash(s: str) -> str:
        keep.append(s)
        return f"\x00{len(keep) - 1}\x00"
    text = CODE.sub(lambda m: stash(p(m.group(1), "cyan")), text)
    text = LINK.sub(lambda m: stash(p(m.group(1), "under") + ("" if m.group(2) == m.group(1) else p(f" ({m.group(2)})", "dim"))), text)
    text = BOLD.sub(lambda m: p(m.group(2), "bold"), text)
    text = STRIKE.sub(lambda m: p(m.group(1), "strike"), text)
    text = ITALIC.sub(lambda m: p(m.group(2), "italic"), text)
    return re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], text)


def wrap(text: str, cols: int) -> list:
    """Split styled text into lines of at most `cols` visible columns (on spaces when possible). Styles are re-opened per line."""
    if width(text) <= cols:
        return [text]
    out, line, w = [], "", 0
    for word in re.split(r"(\s+)", text):
        ww = width(word)
        if w + ww > cols and line.strip():
            out.append(line.rstrip())
            line, w = "", 0
            if not word.strip():
                continue
        while ww > cols:                                  # a single very long word (URL): hard cut
            vis = ANSI.sub("", word)
            out.append(vis[:cols])
            word, ww = vis[cols:], width(vis[cols:])
        line += word
        w += ww
    if line.strip():
        out.append(line.rstrip())
    return [_reopen(x) for x in out] or [""]


def _reopen(line: str) -> str:
    """A wrapped piece that starts inside a style keeps working: close it at the end so colours don't bleed."""
    return line + RESET if "\033[" in line and not line.endswith(RESET) else line


def table(rows: list, p: Painter, cols: int, align: list | None = None) -> list:
    """Rows of cell strings (the first is the header) → aligned lines with box drawing, wrapped to fit `cols`.
    align: per column "l" | "r" | "c" (from the separator row's colons)."""
    n = max(len(r) for r in rows)
    align = (align or []) + ["l"] * n
    rows = [r + [""] * (n - len(r)) for r in rows]
    cells = [[inline(c.strip(), p) for c in r] for r in rows]
    if not p.color:
        cells = [[ANSI.sub("", c) for c in r] for r in cells]
    want = [max(width(r[i]) for r in cells) for i in range(n)]
    room = cols - (3 * n + 1)
    widths = list(want)
    while sum(widths) > room and max(widths) > 6:           # shrink the widest column until it fits
        i = widths.index(max(widths))
        widths[i] -= 1
    v, h = "│", "─"

    def border(l: str, m: str, r: str) -> str:
        return p(l + m.join(h * (w + 2) for w in widths) + r, "dim")

    out = [border("┌", "┬", "┐")]
    for ri, r in enumerate(cells):
        parts = [wrap(c, widths[i]) for i, c in enumerate(r)]
        for li in range(max(len(x) for x in parts)):
            seg = []
            for i, x in enumerate(parts):
                s = x[li] if li < len(x) else ""
                s = p(ANSI.sub("", s), "bold") if ri == 0 else s
                gap = widths[i] - width(s)
                a = align[i] if ri else "l"
                left = gap if a == "r" else gap // 2 if a == "c" else 0
                seg.append(" " + " " * left + s + " " * (gap - left) + " ")
            out.append(p(v, "dim") + p(v, "dim").join(seg) + p(v, "dim"))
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
    """Feed Markdown as it streams; whole lines come out formatted through `write`."""

    def __init__(self, write, color: bool = True, cols: int | None = None):
        self.write = write
        self.p = Painter(color)
        self.cols = cols or term_width()
        self.buf = ""
        self.fence = ""                    # inside ``` … ``` (the marker)
        self.tbl: list = []                # held table lines
        self.started = False

    def feed(self, text: str) -> None:
        self.buf += text
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            self._line(line)

    def flush(self) -> None:
        """End of the answer (or a tool line comes): print the half line and any held table."""
        if self.buf:
            line, self.buf = self.buf, ""
            self._line(line)
        self._end_table()
        self.fence = ""

    # ── one line ──
    def _out(self, s: str) -> None:
        self.write(s + "\n")
        self.started = True

    def _line(self, line: str) -> None:
        p = self.p
        m = FENCE.match(line)
        if self.fence:
            if m and m.group(2) == self.fence:
                self.fence = ""
                self._out(p("  └" + "─" * 3, "dim"))
                return
            self._out(p("  │ ", "dim") + p(line, "green"))
            return
        if m:
            self._end_table()
            self.fence = m.group(2)
            self._out(p("  ┌─ " + (m.group(3) or "code"), "dim"))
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
        align = ["c" if c.strip().startswith(":") and c.strip().endswith(":") else "r" if c.strip().endswith(":") else "l" for c in split_row(held[1])]
        for s in table(rows, self.p, self.cols, align):
            self._out(s)

    def _plain(self, line: str) -> None:
        p = self.p
        if not line.strip():
            self._out("")
            return
        if RULE.match(line):
            self._out(p("─" * min(self.cols, 60), "dim"))
            return
        m = HEAD.match(line)
        if m:
            lvl, txt = len(m.group(1)), inline(m.group(2), p)
            text = ANSI.sub("", txt) if not p.color else txt
            self._out(p(text, "bold", "under") if lvl == 1 else p(text, "bold", "cyan") if lvl == 2 else p(text, "bold"))
            return
        m = QUOTE.match(line)
        if m:
            for x in wrap(inline(m.group(1), p), self.cols - 4):
                self._out(p("│ ", "dim") + p(x, "dim"))
            return
        m = BULLET.match(line)
        if m:
            pad = " " * (len(m.group(1).expandtabs(2)) // 2 * 2)
            box = m.group(3)
            mark = ("☑ " if box.strip()[1:2].lower() == "x" else "☐ ") if box else "• "
            self._lines(pad + "  ", p(mark, "cyan") if not box else mark, inline(m.group(4), p))
            return
        m = NUMBER.match(line)
        if m:
            pad = " " * (len(m.group(1).expandtabs(2)) // 2 * 2)
            self._lines(pad + "  ", p(m.group(2) + ".", "cyan") + " ", inline(m.group(3), p))
            return
        self._lines("", "", inline(line, p))

    def _lines(self, pad: str, mark: str, text: str) -> None:
        first = pad[:-2] + mark if mark else pad
        hang = " " * width(first)
        for i, x in enumerate(wrap(text, max(20, self.cols - width(first)))):
            self._out((first if i == 0 else hang) + x)


def render(text: str, color: bool = True, cols: int | None = None) -> str:
    """A whole Markdown text formatted for the terminal."""
    out: list = []
    s = Stream(out.append, color, cols)
    s.feed(text)
    s.flush()
    return "".join(out).rstrip("\n")


def for_terminal(text: str, stream=None) -> str:
    """Formatted when it goes to a person's terminal, the raw Markdown when piped (scripts get what the model wrote)."""
    import os
    import sys
    stream = stream or sys.stdout
    if not (hasattr(stream, "isatty") and stream.isatty()) or os.environ.get("AUREL_MARKDOWN", "1") == "0":
        return text
    return render(text, color=not os.environ.get("NO_COLOR"), cols=term_width())
