"""The REPL's line editor: standard library only, used when stdin and stdout are real terminals (else repl.py keeps input()).

Three parts, so the editing logic is testable without a terminal:
  Editor    pure state: the text, the cursor, history, Ctrl+R search, the completion menu. `feed(key, text)` → an action,
            `render(width)` → Frame(lines, row, col).
  Decoder   bytes from the terminal → keys ("left", "ctrl-a", "shift-tab", ("text", "é"), ("paste", "…")): UTF-8, escape
            sequences, Alt+key, bracketed paste.
  read_line the thin driver: raw mode, redraw in place (cursor up over the rows drawn last time, then clear), the terminal is
            restored on any exit (Ctrl+C, an error, a signal). SIGWINCH redraws.

Keys: arrows, Home/End, Ctrl+A/E/B/F, Alt+B/F (words), Backspace, Delete, Ctrl+K/U/W/Y, Ctrl+L, Up/Down = history, Ctrl+R search,
Enter sends, Alt+Enter / Ctrl+J / a trailing backslash = new line, Tab completes, Esc closes the menu, Esc Esc clears the line,
Shift+Tab = the mode callback, `?` on an empty line = the shortcuts, Ctrl+C → KeyboardInterrupt, Ctrl+D on an empty line → EOFError.
"""
from __future__ import annotations

import codecs
import os
import re
import select
import shutil
import signal
import sys
import unicodedata
from dataclasses import dataclass

try:
    import termios
except ImportError:                     # Windows
    termios = None

ESC = "\x1b"
PASTE_START, PASTE_END = "\x1b[200~", "\x1b[201~"
PROMPT, MORE = "› ", "  "
MENU_ROWS = 8
SHORTCUTS = (
    ("/", "commands (type to filter, Tab completes, Enter runs)"),
    ("@", "attach a file of the project"),
    ("!", "run a shell command yourself (the output goes into the conversation)"),
    ("#", "save a note to AUREL.md memory"),
    ("Shift+Tab", "mode: ask before edits → accept edits → plan mode"),
    ("Alt+Enter, Ctrl+J or \\", "new line"),
    ("Up / Down", "history · Ctrl+R searches it"),
    ("Ctrl+A / Ctrl+E", "start / end of line · Alt+B / Alt+F a word"),
    ("Ctrl+K / Ctrl+U / Ctrl+W", "cut to end / to start / a word · Ctrl+Y pastes it"),
    ("Esc · Esc Esc", "close the menu · clear the input"),
    ("Ctrl+L", "clear the screen"),
    ("Ctrl+C", "stop an answer · twice at the prompt quits · Ctrl+D quits"),
)


# ───────────────────────────── text width ─────────────────────────────

def char_width(c: str) -> int:
    """Columns one character takes: 2 for wide (CJK, full-width), 0 for combining marks and controls, else 1."""
    if c < " " or c == "\x7f" or unicodedata.combining(c) or unicodedata.category(c) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(c) in ("W", "F") else 1


def text_width(s: str) -> int:
    return sum(char_width(c) for c in s)


def clip(s: str, width: int) -> str:
    """The text cut to `width` columns (with … when cut)."""
    if text_width(s) <= width:
        return s
    out, w = "", 0
    for c in s:
        cw = char_width(c)
        if w + cw > width - 1:
            break
        out, w = out + c, w + cw
    return out + "…"


def paint(text: str, style: str, on: bool) -> str:
    codes = {"dim": "2", "bold": "1", "reverse": "7", "cyan": "36", "yellow": "33"}
    return f"\033[{codes[style]}m{text}\033[0m" if on and style in codes else text


# ───────────────────────────── the pure editor ─────────────────────────────

@dataclass
class Item:
    """One completion: `value` replaces the word being completed; `submit` = Enter on it runs the line at once."""
    value: str
    note: str = ""
    label: str = ""
    submit: bool = False

    def shown(self) -> str:
        return self.label or self.value


@dataclass
class Frame:
    """What to draw: the rows (no row as wide as the terminal) and where the cursor goes."""
    lines: list
    row: int = 0
    col: int = 0


class Menu:
    """A scrolling list of items with one selected (selected = -1: none yet, Enter then sends the line as it is)."""

    def __init__(self, items: list, start: int, rows: int = MENU_ROWS, selected: int = 0):
        self.items, self.start, self.rows = items, start, rows
        self.selected = selected if items else -1
        self.word = ""                 # the word being completed when the menu was made
        self.offset = 0

    def move(self, d: int) -> None:
        n = len(self.items)
        self.selected = (0 if d > 0 else n - 1) if self.selected < 0 else (self.selected + d) % n
        if self.selected < self.offset:
            self.offset = self.selected
        elif self.selected >= self.offset + self.rows:
            self.offset = self.selected - self.rows + 1

    def current(self):
        return self.items[self.selected] if 0 <= self.selected < len(self.items) else None

    def lines(self, width: int, color: bool) -> list:
        """The visible rows (selected one reversed / marked) and a scroll line when there are more."""
        shown = self.items[self.offset:self.offset + self.rows]
        wide = min(max((text_width(i.shown()) for i in shown), default=0), max(12, width // 2))
        out = []
        for n, item in enumerate(shown, self.offset):
            name = clip(item.shown(), wide)
            name += " " * (wide - text_width(name))
            mark = "› " if n == self.selected else "  "
            row = clip(f"{mark}{name}  {item.note}".rstrip(), width - 1)
            if n == self.selected and color:
                out.append(paint(row, "reverse", True))
            elif color and item.note:
                head = f"{mark}{name}  "
                out.append(head + paint(row[len(head):], "dim", True) if row.startswith(head) else row)
            else:
                out.append(row)
        if len(self.items) > self.rows:
            above, below = self.offset, len(self.items) - self.offset - len(shown)
            bits = ([f"↑ {above} more"] if above else []) + ([f"↓ {below} more"] if below else [])
            out.append(paint(clip("  " + " · ".join(bits), width - 1), "dim", color))
        return out


class Editor:
    """The line being typed. `complete(text, pos)` → (start, [Item]) or None; `status()` → the dim footer line."""

    def __init__(self, history=None, complete=None, status=None, color: bool = False, menu_rows: int = MENU_ROWS):
        self.history = list(history or [])
        self.complete, self.status, self.color, self.menu_rows = complete, status, color, menu_rows
        self.result = ""
        self.cancelled = ""
        self.kill = ""
        self.reset()

    def reset(self) -> None:
        self.text, self.pos = "", 0
        self.hist_at = None            # index into history while browsing it
        self.draft = ""                # what was typed before browsing
        self.menu = None
        self.closed = None             # the text Esc closed the menu for (it stays closed until the text changes)
        self.search = None             # Ctrl+R: {"q", "at", "orig"}
        self.help = False
        self.last = ""

    # ── helpers ──
    def _set(self, text: str, pos=None) -> None:
        self.text = text
        self.pos = len(text) if pos is None else max(0, min(pos, len(text)))

    def _insert(self, s: str) -> None:
        self._set(self.text[:self.pos] + s + self.text[self.pos:], self.pos + len(s))

    def _line_start(self) -> int:
        return self.text.rfind("\n", 0, self.pos) + 1

    def _line_end(self) -> int:
        i = self.text.find("\n", self.pos)
        return len(self.text) if i < 0 else i

    def _word_left(self, pos: int, word=None) -> int:
        word = word or (lambda c: c.isalnum() or c == "_")
        while pos > 0 and not word(self.text[pos - 1]):
            pos -= 1
        while pos > 0 and word(self.text[pos - 1]):
            pos -= 1
        return pos

    def _word_right(self, pos: int) -> int:
        word = lambda c: c.isalnum() or c == "_"          # noqa: E731
        n = len(self.text)
        while pos < n and not word(self.text[pos]):
            pos += 1
        while pos < n and word(self.text[pos]):
            pos += 1
        return pos

    def _vertical(self, d: int) -> bool:
        """Move the cursor one logical line up/down keeping the column; False on the first/last line."""
        start = self._line_start()
        col = self.pos - start
        if d < 0:
            if start == 0:
                return False
            prev = self.text.rfind("\n", 0, start - 1) + 1
            self.pos = min(prev + col, start - 1)
        else:
            end = self._line_end()
            if end == len(self.text):
                return False
            nxt_end = self.text.find("\n", end + 1)
            nxt_end = len(self.text) if nxt_end < 0 else nxt_end
            self.pos = min(end + 1 + col, nxt_end)
        return True

    # ── history ──
    def _history(self, d: int) -> None:
        if d < 0:
            if self.hist_at is None:
                if not self.history:
                    return
                self.draft, self.hist_at = self.text, len(self.history)
            if self.hist_at > 0:
                self.hist_at -= 1
                self._set(self.history[self.hist_at])
        else:
            if self.hist_at is None:
                return
            self.hist_at += 1
            if self.hist_at >= len(self.history):
                self.hist_at = None
                self._set(self.draft)
            else:
                self._set(self.history[self.hist_at])
        self.menu, self.closed = None, self.text           # a line from history doesn't pop the menu up

    def remember(self, text: str) -> None:
        if text.strip() and (not self.history or self.history[-1] != text):
            self.history.append(text)

    # ── reverse search ──
    def _find(self, before: int) -> None:
        q = self.search["q"].lower()
        self.search["miss"] = True
        for i in range(min(before, len(self.history)) - 1, -1, -1):
            if q in self.history[i].lower():
                self.search["at"], self.search["miss"] = i, False
                self._set(self.history[i])
                return

    def _search_key(self, key: str, text: str):
        s = self.search
        if key == "text":
            s["q"] += text
            self._find(len(self.history) if s["at"] is None else s["at"] + 1)
        elif key == "backspace":
            s["q"] = s["q"][:-1]
            s["at"] = None
            self._find(len(self.history))
        elif key == "ctrl-r":
            self._find(len(self.history) if s["at"] is None else s["at"])
        elif key in ("esc", "ctrl-g", "ctrl-c"):
            self._set(*s["orig"])
            self.search = None
        else:
            self.search = None                              # any other key takes the match and does its own thing
            self.menu, self.closed = None, self.text
            return self.feed(key, text) if key not in ("enter",) else None
        return None

    # ── completion ──
    def refresh(self, force: bool = False) -> None:
        """Open, update or close the menu for the word at the cursor."""
        if not self.complete or (not force and self.closed == self.text):
            self.menu = None
            return
        found = self.complete(self.text, self.pos)
        if not found or not found[1]:
            self.menu = None
            return
        start, items = found
        word = self.text[start:self.pos]
        commands = self.text.startswith("/") and " " not in self.text[:self.pos]
        old = self.menu.current() if self.menu and self.menu.word == word else None    # same word: keep the choice
        first = 0 if word.lstrip("/@") or commands else -1
        self.menu = Menu(items, start, self.menu_rows, first)
        self.menu.word = word
        if old is not None:
            for n, it in enumerate(items):
                if it.value == old.value:
                    self.menu.selected = n
                    self.menu.move(0)
                    break

    def accept(self):
        """Put the selected item in place of the word. Returns the item (None when nothing is selected)."""
        item = self.menu.current() if self.menu else None
        if item is None:
            return None
        self._set(self.text[:self.menu.start] + item.value + self.text[self.pos:], self.menu.start + len(item.value))
        self.menu = None
        if item.value.endswith(("/", " ")):
            self.refresh(force=True)                         # a folder or a command with arguments: go on completing
        else:
            self.closed = self.text
        return item

    # ── keys ──
    def feed(self, key: str, text: str = ""):
        """One key. Returns None, or an action: submit | eof | interrupt | clear | mode."""
        last, self.last = self.last, key
        if self.help and not (key == "text" and text == "?"):
            self.help = False
            if key == "esc":
                return None
        if key == "text" and text == "?" and not self.text:
            self.help = not self.help
            return None
        if self.search is not None:
            return self._search_key(key, text)
        if self.menu and key in ("up", "down", "ctrl-p", "ctrl-n", "tab", "enter", "esc"):
            if key in ("up", "ctrl-p"):
                self.menu.move(-1)
            elif key in ("down", "ctrl-n"):
                self.menu.move(1)
            elif key == "esc":
                self.menu, self.closed = None, self.text     # a second Esc then clears the line
            elif key == "tab":
                if self.menu.selected < 0:
                    self.menu.move(1)
                self.accept()
            else:
                item = self.accept()
                if item is None or item.submit:
                    return self._submit()
            return None
        before = self.text
        act = self._edit(key, text, last)
        if act:
            return act
        if self.text != before:
            if key not in ("up", "down", "ctrl-p", "ctrl-n"):
                self.hist_at = None
            if self.closed != self.text:
                self.closed = None
            self.refresh()
        elif key in ("left", "right", "home", "end", "ctrl-a", "ctrl-e", "ctrl-b", "ctrl-f", "alt-b", "alt-f",
                     "word-left", "word-right") and self.menu:
            self.refresh()
        return None

    def _edit(self, key: str, text: str, last: str):
        t, p = self.text, self.pos
        if key == "text":
            self._insert(text.replace("\t", "    "))
        elif key == "paste":
            self._insert(text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    "))
        elif key in ("newline", "alt-enter"):
            self._insert("\n")
        elif key == "enter":
            if p == len(t) and t.endswith("\\"):
                self._set(t[:-1] + "\n")
                return None
            return self._submit()
        elif key in ("left", "ctrl-b"):
            self.pos = max(0, p - 1)
        elif key in ("right", "ctrl-f"):
            self.pos = min(len(t), p + 1)
        elif key in ("home", "ctrl-a"):
            self.pos = self._line_start()
        elif key in ("end", "ctrl-e"):
            self.pos = self._line_end()
        elif key in ("alt-b", "word-left"):
            self.pos = self._word_left(p)
        elif key in ("alt-f", "word-right"):
            self.pos = self._word_right(p)
        elif key == "backspace":
            if p:
                self._set(t[:p - 1] + t[p:], p - 1)
        elif key == "delete":
            self._set(t[:p] + t[p + 1:], p)
        elif key == "ctrl-d":
            if not t:
                self.cancelled = ""
                return "eof"
            self._set(t[:p] + t[p + 1:], p)
        elif key == "ctrl-k":
            end = self._line_end()
            end = end + 1 if end == p and end < len(t) else end
            self.kill = t[p:end]
            self._set(t[:p] + t[end:], p)
        elif key == "ctrl-u":
            start = self._line_start()
            self.kill = t[start:p]
            self._set(t[:start] + t[p:], start)
        elif key in ("ctrl-w", "alt-backspace"):
            start = self._word_left(p, (lambda c: not c.isspace()) if key == "ctrl-w" else None)
            self.kill = t[start:p]
            self._set(t[:start] + t[p:], start)
        elif key == "ctrl-y":
            self._insert(self.kill)
        elif key in ("up", "ctrl-p"):
            if not self._vertical(-1):
                self._history(-1)
        elif key in ("down", "ctrl-n"):
            if not self._vertical(1):
                self._history(1)
        elif key == "tab":
            self.refresh(force=True)
            if self.menu and len(self.menu.items) == 1:
                self.menu.selected = 0
                self.accept()
            elif self.menu and self.menu.selected < 0:
                self.menu.move(1)
        elif key == "esc":
            if last == "esc" and t:
                self._set("")
                self.last = ""
        elif key == "ctrl-r":
            self.search = {"q": "", "at": None, "orig": (t, p)}
        elif key == "ctrl-c":
            self.reset()
            self.cancelled = t
            return "interrupt"
        elif key == "ctrl-l":
            return "clear"
        elif key == "shift-tab":
            return "mode"
        return None

    def _submit(self) -> str:
        self.result = self.text
        self.remember(self.text)
        self.reset()
        return "submit"

    # ── drawing ──
    def render(self, width: int, final: bool = False) -> Frame:
        """The rows to draw: the input (wrapped), then the search line, the shortcuts, the menu or the status line."""
        avail = max(10, width - 1)
        rows, cur = [], [""]
        cur_w = [0]
        at = None

        def newline(indent: str = MORE) -> None:
            rows.append(cur[0])
            cur[0], cur_w[0] = indent, text_width(indent)

        i = 0
        for n, line in enumerate(self.text.split("\n")):
            if n:
                newline()
            else:
                cur[0], cur_w[0] = PROMPT, text_width(PROMPT)
            for c in line:
                if i == self.pos and at is None:
                    at = (len(rows), cur_w[0])
                w = char_width(c)
                if cur_w[0] + w > avail:
                    newline()
                    if i == self.pos:
                        at = (len(rows), cur_w[0])           # the cursor goes with the character to the next row
                cur[0] += c
                cur_w[0] += w
                i += 1
            if i == self.pos and at is None:                    # the end of this line (avail < width: the column exists)
                at = (len(rows), cur_w[0])
            i += 1                                              # the "\n"
        if at is None:
            at = (len(rows), cur_w[0])
        rows.append(cur[0])
        if final:
            return Frame(rows, len(rows) - 1, text_width(rows[-1]))
        rows += self.extra(width)
        return Frame(rows, at[0], at[1])

    def extra(self, width: int) -> list:
        """The rows under the input."""
        on = self.color
        if self.search is not None:
            hit = "  (no match)" if self.search.get("miss") and self.search["q"] else ""
            return [paint(clip(f"  reverse search: {self.search['q']}{hit}   Ctrl+R older · Enter takes it · Esc cancels",
                               width - 1), "dim", on)]
        if self.help:
            wide = max(text_width(k) for k, _ in SHORTCUTS)
            return [clip(f"  {k}{' ' * (wide - text_width(k))}  ", width - 1) + paint(clip(v, max(1, width - wide - 5)), "dim", on)
                    for k, v in SHORTCUTS]
        if self.menu:
            return self.menu.lines(width, on)
        line = self.status() if self.status else ""
        return [paint(clip("  " + line, width - 1), "dim", on)] if line else []


# ───────────────────────────── bytes → keys ─────────────────────────────

CONTROL = {"\x01": "ctrl-a", "\x02": "ctrl-b", "\x03": "ctrl-c", "\x04": "ctrl-d", "\x05": "ctrl-e", "\x06": "ctrl-f",
           "\x07": "ctrl-g", "\x08": "backspace", "\x7f": "backspace", "\t": "tab", "\n": "newline", "\x0b": "ctrl-k",
           "\x0c": "ctrl-l", "\r": "enter", "\x0e": "ctrl-n", "\x10": "ctrl-p", "\x12": "ctrl-r", "\x15": "ctrl-u",
           "\x17": "ctrl-w", "\x19": "ctrl-y"}
CSI = {"A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end", "Z": "shift-tab", "1~": "home", "7~": "home",
       "4~": "end", "8~": "end", "3~": "delete", "1;5C": "word-right", "1;5D": "word-left", "5C": "word-right", "5D": "word-left",
       "1;3C": "alt-f", "1;3D": "alt-b", "1;9C": "alt-f", "1;9D": "alt-b", "13;2u": "newline", "27;2;13~": "newline",
       "1;2Z": "shift-tab"}
SS3 = {"A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end"}
CSI_RX = re.compile(r"\x1b\[([0-9;?]*)([\x20-\x2f]*)([\x40-\x7e])")


class Decoder:
    """Turns terminal bytes into keys: (name, text). Holds an unfinished sequence until more bytes come (or flush() after a pause)."""

    def __init__(self):
        self.buf = ""
        self.paste = None
        self.utf = codecs.getincrementaldecoder("utf-8")("replace")

    def feed(self, data: bytes) -> list:
        self.buf += self.utf.decode(data)
        return self._parse()

    def pending(self) -> bool:
        return bool(self.buf) and self.paste is None

    def flush(self) -> list:
        """After a pause: a lone Esc is the Esc key."""
        out = []
        if self.buf.startswith(ESC):
            self.buf = self.buf[1:]
            out.append(("esc", ""))
        return out + self._parse()

    def _parse(self) -> list:
        out = []
        while self.buf:
            if self.paste is not None:
                self.paste += self.buf
                self.buf = ""
                i = self.paste.find(PASTE_END)
                if i < 0:
                    break
                out.append(("paste", self.paste[:i]))
                self.buf, self.paste = self.paste[i + len(PASTE_END):], None
                continue
            c = self.buf[0]
            if c == ESC:
                got = self._escape()
                if got is None:
                    break
                if got:
                    out.append(got)
                continue
            if c in CONTROL:
                out.append((CONTROL[c], ""))
                self.buf = self.buf[1:]
                continue
            if c < " ":
                self.buf = self.buf[1:]
                continue
            m = re.match(r"[^\x00-\x1f\x7f]+", self.buf)
            out.append(("text", m.group(0)))
            self.buf = self.buf[m.end():]
        return out

    def _escape(self):
        """One escape sequence from the front of buf: a key, () for one to ignore, None when it is not complete yet."""
        b = self.buf
        if len(b) == 1:
            return None
        n = b[1]
        if n == "[":
            m = CSI_RX.match(b)
            if not m:
                if len(b) > 32:
                    self.buf = b[1:]
                    return ()
                return None
            self.buf = b[m.end():]
            seq = m.group(1) + m.group(3)
            if m.group(0) == PASTE_START:
                self.paste = ""
                return ()
            return (CSI[seq], "") if seq in CSI else ()
        if n == "O":
            if len(b) < 3:
                return None
            self.buf = b[3:]
            return (SS3[b[2]], "") if b[2] in SS3 else ()
        if n == ESC:
            self.buf = b[1:]
            return ("esc", "")
        self.buf = b[2:]
        if n in "\r\n":
            return ("alt-enter", "")
        if n in "\x7f\x08":
            return ("alt-backspace", "")
        return ("alt-" + n.lower(), "") if n.isprintable() else ()


# ───────────────────────────── the terminal ─────────────────────────────

def usable(stdin=None, stdout=None) -> bool:
    """True when the line editor can drive this terminal (else the plain input() path is used)."""
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    if termios is None or os.name == "nt" or os.environ.get("AUREL_PLAIN"):
        return False
    if os.environ.get("TERM", "dumb") in ("dumb", ""):
        return False
    try:
        return stdin.isatty() and stdout.isatty()
    except (AttributeError, ValueError):
        return False


class Terminal:
    """Raw-ish input mode for the time of one `with`: no echo, no line buffering, Ctrl+C as a key; output processing stays on.
    Bracketed paste on. Everything is put back in __exit__, whatever happened."""

    def __init__(self, stdin=None, out=None):
        self.fd = (stdin or sys.stdin).fileno()
        self.out = out or sys.stdout
        self.resized = False
        self.old = None
        self.old_winch = None

    def __enter__(self):
        self.old = termios.tcgetattr(self.fd)
        new = termios.tcgetattr(self.fd)
        new[0] &= ~(termios.IXON | termios.ICRNL | termios.INLCR | termios.IGNCR)
        new[3] &= ~(termios.ICANON | termios.ECHO | termios.ISIG | termios.IEXTEN)
        new[6][termios.VMIN], new[6][termios.VTIME] = 1, 0
        termios.tcsetattr(self.fd, termios.TCSANOW, new)
        try:
            self.old_winch = signal.signal(signal.SIGWINCH, self._winch)
        except (ValueError, AttributeError):          # not the main thread / no SIGWINCH
            self.old_winch = None
        self.out.write("\x1b[?2004h")
        self.out.flush()
        return self

    def __exit__(self, *exc) -> None:
        try:
            self.out.write("\x1b[?2004l")
            self.out.flush()
        finally:
            termios.tcsetattr(self.fd, termios.TCSANOW, self.old)        # NOW: never wait for the other side to read
            if self.old_winch is not None:
                signal.signal(signal.SIGWINCH, self.old_winch)

    def _winch(self, *a) -> None:
        self.resized = True

    def width(self) -> int:
        return shutil.get_terminal_size((80, 24)).columns

    def keys(self):
        """Keys as they come; ("resize", "") after the window changed size."""
        dec = Decoder()
        while True:
            if self.resized:
                self.resized = False
                yield ("resize", "")
            try:
                ready = select.select([self.fd], [], [], 0.05 if dec.pending() else 0.25)[0]
            except InterruptedError:
                continue
            if not ready:
                for k in dec.flush() if dec.pending() else []:
                    yield k
                continue
            data = os.read(self.fd, 4096)
            if not data:
                raise EOFError
            for k in dec.feed(data):
                yield k


ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class Screen:
    """Redraws a Frame in place: up over the rows drawn last time, clear to the end of the screen, draw, put the cursor."""

    def __init__(self, out):
        self.out = out
        self.at = 0                    # the cursor's row inside what was drawn last
        self.last = None               # that Frame

    def draw(self, f: Frame) -> None:
        s = (f"\x1b[{self.at}A" if self.at else "") + "\r\x1b[J" + "\r\n".join(f.lines)
        up = len(f.lines) - 1 - f.row
        s += (f"\x1b[{up}A" if up else "") + "\r" + (f"\x1b[{f.col}C" if f.col else "")
        self.at, self.last = f.row, f
        self.out.write(s)
        self.out.flush()

    def resized(self, width: int) -> None:
        """The terminal re-wrapped what was drawn to the new width: count the rows above the cursor again."""
        f, width = self.last, max(1, width)
        if f is None:
            return
        rows = sum(max(1, -(-text_width(ANSI.sub("", ln)) // width)) for ln in f.lines[:f.row])
        self.at = rows + f.col // width

    def finish(self, f: Frame) -> None:
        """Draw the final frame and leave the cursor on a fresh line below it."""
        self.draw(f)
        self.out.write("\r\n")
        self.out.flush()
        self.at = 0


def read_line(editor: Editor, on_mode=None, stdin=None, out=None) -> str:
    """Edit one message on the terminal. Returns the text; raises KeyboardInterrupt (Ctrl+C) or EOFError (Ctrl+D)."""
    out = out or sys.stdout
    with Terminal(stdin, out) as term:
        screen = Screen(out)
        width = term.width()
        screen.draw(editor.render(width))
        for key, text in term.keys():
            if key == "resize":
                width = term.width()
                screen.resized(width)
            else:
                act = editor.feed(key, text)
                if act == "submit":
                    screen.finish(_final(editor.result, width))
                    return editor.result
                if act in ("interrupt", "eof"):
                    screen.finish(_final(editor.cancelled, width))
                    raise KeyboardInterrupt if act == "interrupt" else EOFError
                if act == "clear":
                    out.write("\x1b[H\x1b[2J")
                    screen.at = 0
                if act == "mode" and on_mode:
                    on_mode()
            screen.draw(editor.render(width))
    return ""


def _final(text: str, width: int) -> Frame:
    """The input as it stays in the scrollback: the text without menu or status line."""
    shown = Editor()
    shown._set(text)
    return shown.render(width, final=True)
