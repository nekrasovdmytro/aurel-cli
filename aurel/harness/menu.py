"""One reusable pick-one menu: `select(title, options, …)` → the chosen index (or None).

On a real terminal: arrow keys, Enter picks, Esc cancels, number keys 1-9 and letter shortcuts pick at once, and with
`filter=True` typing narrows the list (Backspace widens it again). Without a terminal: the numbered list and one typed answer
(a number, a shortcut letter or the start of an option), so pipes and tests keep working.
The core (`Picker`) is pure: feed(key, text) → ("pick", index) | ("cancel", None) | None; render(width) → lineedit.Frame.
"""
from __future__ import annotations

import sys

from . import lineedit as le
from .secrets import mask

ROWS = 10


def label(option) -> tuple:
    """(label, note) of an option given as a string or a pair."""
    return (str(option[0]), str(option[1] or "")) if isinstance(option, (tuple, list)) else (str(option), "")


class Picker:
    """The state of an open menu. `keys` = {letter: index} shortcuts."""

    def __init__(self, title: str, options: list, keys: dict | None = None, filter: bool = False, default: int = 0,
                 rows: int = ROWS, color: bool = False):
        self.title, self.options = title, [label(o) for o in options]
        self.keys, self.filter, self.rows, self.color = dict(keys or {}), filter, rows, color
        self.query = ""
        self.shown = list(range(len(self.options)))      # indexes of the options that match the filter
        self.selected = max(0, min(default, len(self.options) - 1))
        self.offset = 0
        self._scroll()

    def _apply(self) -> None:
        q = self.query.lower()
        prefix = [i for i, (lab, note) in enumerate(self.options) if lab.lower().startswith(q)]
        inside = [i for i, (lab, note) in enumerate(self.options) if i not in prefix and (q in lab.lower() or q in note.lower())]
        self.shown = prefix + inside
        self.selected, self.offset = (self.shown[0] if self.shown else -1), 0

    def _scroll(self) -> None:
        pos = self.shown.index(self.selected) if self.selected in self.shown else 0
        if pos < self.offset:
            self.offset = pos
        elif pos >= self.offset + self.rows:
            self.offset = pos - self.rows + 1

    def move(self, d: int) -> None:
        if not self.shown:
            return
        pos = self.shown.index(self.selected) if self.selected in self.shown else 0
        self.selected = self.shown[(pos + d) % len(self.shown)]
        self._scroll()

    def feed(self, key: str, text: str = ""):
        if key in ("up", "ctrl-p", "shift-tab"):
            self.move(-1)
        elif key in ("down", "ctrl-n", "tab"):
            self.move(1)
        elif key == "enter":
            return ("pick", self.selected) if self.selected >= 0 else None
        elif key in ("esc", "ctrl-d", "ctrl-g"):
            return ("cancel", None)
        elif key == "ctrl-c":
            return ("interrupt", None)
        elif key == "backspace" and self.filter and self.query:
            self.query = self.query[:-1]
            self._apply()
        elif key in ("text", "paste"):
            if not self.query and len(text) == 1:
                if text.isdigit() and 1 <= int(text) <= min(9, len(self.options)) and not (self.filter and len(self.options) > 9):
                    return ("pick", int(text) - 1)
                if text.lower() in self.keys and not self.filter:
                    return ("pick", self.keys[text.lower()])
            if self.filter:
                self.query += text
                self._apply()
        return None

    def render(self, width: int) -> le.Frame:
        on = self.color
        lines = [le.clip(self.title, width - 1)] if self.title else []
        if self.filter:
            lines.append(le.paint(le.clip(f"  filter: {self.query}" + ("" if self.query else " (type to narrow)"), width - 1), "dim", on))
        cursor_row = len(lines) - 1 if self.filter else 0
        visible = self.shown[self.offset:self.offset + self.rows]
        number = len(self.options) <= 9 or not self.filter
        for i in visible:
            lab, note = self.options[i]
            mark = "› " if i == self.selected else "  "
            num = f"{i + 1}. " if number else ""
            row = le.clip(f"  {mark}{num}{lab}" + (f"  {note}" if note else ""), width - 1)
            lines.append(le.paint(row, "reverse", on) if i == self.selected and on else row)
        if not self.shown:
            lines.append(le.paint("    (nothing matches)", "dim", on))
        more = len(self.shown) - self.offset - len(visible)
        if self.offset or more > 0:
            bits = ([f"↑ {self.offset} more"] if self.offset else []) + ([f"↓ {more} more"] if more > 0 else [])
            lines.append(le.paint("    " + " · ".join(bits), "dim", on))
        hint = "↑↓ move · Enter picks · Esc cancels" + (" · type to filter" if self.filter else "")
        lines.append(le.paint(le.clip("  " + hint, width - 1), "dim", on))
        col = le.text_width(le.clip(f"  filter: {self.query}", width - 1)) if self.filter else 0
        return le.Frame(lines, cursor_row, col)


def run_tty(picker: Picker, stdin=None, out=None):
    """Drive a Picker on the terminal. The menu is wiped when done; returns the index or None (KeyboardInterrupt on Ctrl+C)."""
    out = out or sys.stdout
    with le.Terminal(stdin, out) as term:
        screen = le.Screen(out)
        width = term.width()
        screen.draw(picker.render(width))
        for key, text in term.keys():
            if key == "resize":
                width = term.width()
                screen.resized(width)
            else:
                got = picker.feed(key, text)
                if got:
                    screen.draw(le.Frame([""], 0, 0))           # wipe the menu, leave the cursor where it began
                    if got[0] == "interrupt":
                        raise KeyboardInterrupt
                    return got[1]
            screen.draw(picker.render(width))
    return None


def typed(title: str, options: list, keys: dict | None = None, read=input, say=None, default=None):
    """The menu without a terminal: a numbered list, one typed answer. None when the answer matches nothing (or Ctrl+D)."""
    say = say or print
    opts = [label(o) for o in options]
    if title:
        say(title)
    for n, (lab, note) in enumerate(opts, 1):
        say(f"  {n:>2}. {lab}" + (f"  {note}" if note else ""))
    try:
        answer = read("  > ").strip()
    except EOFError:
        return None
    return parse(answer, opts, keys, default)


def parse(answer: str, opts: list, keys: dict | None = None, default=None):
    """A typed answer → an index: a number, a shortcut letter, or the unique start of an option."""
    if not answer:
        return default
    if answer.isdigit():
        n = int(answer)
        return n - 1 if 1 <= n <= len(opts) else None
    low = answer.lower()
    if keys and low in keys:
        return keys[low]
    hits = [i for i, (lab, _) in enumerate(opts) if lab.lower().startswith(low)]
    return hits[0] if len(hits) == 1 else None


def select(title: str, options: list, keys: dict | None = None, filter: bool = False, default: int = 0, tty=None,
           read=input, say=None, stdin=None, out=None):
    """Pick one option. tty None = decide by the terminal; False = the typed fallback (read/say)."""
    out = out or sys.stdout
    if tty is None:
        tty = le.usable(stdin, out)
    if not options:
        return None
    if not tty:
        return typed(title, options, keys, read, say, None)
    picker = Picker(mask(title), options, keys, filter, default, color=_color(out))
    return run_tty(picker, stdin, out)


def _color(out) -> bool:
    from .ui import use_color
    return use_color(out)
