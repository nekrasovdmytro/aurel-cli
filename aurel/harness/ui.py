"""Terminal output only: colours (off when not a terminal or NO_COLOR is set), the answer stream, tool lines, the meter, the ask dialog.

`Renderer.handle(event)` draws one loop event. Nothing here decides anything.
"""
from __future__ import annotations

import json
import os
import sys

from . import events as ev
from . import markdown
from .secrets import mask

CODES = {"dim": "2", "bold": "1", "red": "31", "green": "32", "yellow": "33", "blue": "34", "cyan": "36"}


def use_color(stream) -> bool:
    """Colours only on a real terminal and when NO_COLOR is not set."""
    return hasattr(stream, "isatty") and stream.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"


def paint(text: str, style: str, on: bool) -> str:
    """The text in a colour/style when colours are on."""
    return f"\033[{CODES[style]}m{text}\033[0m" if on and style in CODES else text


def short(n: int) -> str:
    """12345 → 12.3k."""
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def money(x: float) -> str:
    return f"${x:.4f}" if x < 0.01 else f"${x:.3f}" if x < 1 else f"${x:.2f}"


def meter(turn_in: int, turn_out: int, turn_cost, session) -> str:
    """↑ 12.3k ↓ 0.8k · $0.021 (session $0.34) — cost parts only when known."""
    line = f"↑ {short(turn_in)} ↓ {short(turn_out)}"
    if turn_cost is not None:
        line += f" · {money(turn_cost)}"
    if session is not None and (session.cost or not session.cost_unknown):
        line += f" (session {money(session.cost)}{'+?' if session.cost_unknown else ''})"
    return line


def colour_diff(text: str, on: bool, max_lines: int = 60) -> str:
    """A unified diff with + lines green, - lines red and @@ lines cyan (cut after max_lines)."""
    lines = text.splitlines()
    out = []
    for ln in lines[:max_lines]:
        style = ("bold" if ln.startswith(("+++", "---")) else "green" if ln.startswith("+") else "red" if ln.startswith("-")
                 else "cyan" if ln.startswith("@@") else "")
        out.append(paint(ln, style, on) if style else ln)
    if len(lines) > max_lines:
        out.append(paint(f"… {len(lines) - max_lines} more lines", "dim", on))
    return "\n".join(out)


def show_preview(preview: str, on: bool) -> str:
    """The preview as the person sees it: a coloured diff for file changes, else the text."""
    return colour_diff(mask(preview), on) if preview.startswith("--- ") else mask(preview)


def args_line(args: dict, width: int = 100) -> str:
    """Tool arguments on one short line."""
    text = mask(json.dumps(args, ensure_ascii=False))
    return text if len(text) <= width else text[: width - 1] + "…"


class Renderer:
    """Draws loop events on the terminal. `session` (optional) feeds the meter's session total."""

    def __init__(self, out=None, session=None, show_thinking: bool = True, markdown: bool | None = None):
        self.out = out or sys.stdout
        self.color = use_color(self.out)
        self.session = session
        self.show_thinking = show_thinking
        # Markdown answers drawn for people (headings, lists, tables); piped output stays the model's raw Markdown
        self.markdown = (hasattr(self.out, "isatty") and self.out.isatty() and os.environ.get("AUREL_MARKDOWN", "1") != "0") \
            if markdown is None else markdown
        self.md = None
        self._reset()

    def _reset(self) -> None:
        self.turn_in = self.turn_out = 0
        self.turn_cost = None
        self.mode = ""                # "", "text", "think" — what the cursor is in the middle of

    def p(self, text: str, style: str = "") -> str:
        return paint(text, style, self.color)

    def write(self, text: str) -> None:
        self.out.write(text)
        self.out.flush()

    def end_text(self) -> None:
        """The answer text stops here (a tool line, thinking or the end comes): print what the Markdown stream still holds."""
        if self.md is not None:
            self.md.flush()
            self.md = None
            if self.mode == "text":
                self.mode = ""

    def line(self, text: str) -> None:
        """Start a fresh line (ending whatever was streaming) and print the text."""
        self.end_text()
        if self.mode:
            self.write("\n")
            self.mode = ""
        self.write(text + "\n")

    def handle(self, e) -> None:
        if isinstance(e, ev.TextDelta):
            if self.mode == "think":
                self.write("\n")
            self.mode = "text"
            if self.markdown:
                if self.md is None:
                    self.md = markdown.Stream(self.write, self.color, markdown.term_width())
                self.md.feed(e.text)
            else:
                self.write(e.text)
        elif isinstance(e, ev.Thinking) and self.show_thinking:
            self.end_text()
            if self.mode != "think":
                if self.mode:
                    self.write("\n")
                self.write(self.p("✻ ", "dim"))
            self.mode = "think"
            self.write(self.p(e.text.replace("\n", " "), "dim"))
        elif isinstance(e, ev.ToolStart):
            self.line(self.p("⏺ ", "cyan") + self.p(e.name, "bold") + " " + self.p(args_line(e.args), "dim"))
            if e.preview.startswith("--- "):
                self.write(indent(colour_diff(mask(e.preview), self.color, 30)) + "\n")
        elif isinstance(e, ev.ToolEnd):
            self.line("  ⎿ " + self.p(e.summary, "green" if e.ok else "red"))
        elif isinstance(e, ev.Usage):
            self.turn_in += e.input
            self.turn_out += e.output
            if e.cost is not None:
                self.turn_cost = (self.turn_cost or 0) + e.cost
        elif isinstance(e, ev.Notice):
            self.line(self.p("· " + e.text, {"warn": "yellow", "error": "red"}.get(e.level, "dim")))
        elif isinstance(e, ev.Done):
            self._done(e)

    def _done(self, e: ev.Done) -> None:
        self.end_text()
        if e.stopped:
            self.line(self.p("(stopped)", "yellow"))
        if e.error:
            self.line(self.p("✗ " + e.error, "red"))
        if self.mode:
            self.write("\n")
            self.mode = ""
        if self.turn_in or self.turn_out:
            self.write(self.p(meter(self.turn_in, self.turn_out, self.turn_cost, self.session), "dim") + "\n")
        self._reset()


def indent(text: str, pad: str = "    ") -> str:
    return "\n".join(pad + ln for ln in text.splitlines())


def ask_choices(always: str = "") -> tuple:
    """The permission menu: (labels, answers, letter keys). Answers: True, "always", False, "why"."""
    labels = ["Yes"] + ([f"Yes, always for «{mask(always)}» in this project"] if always else []) + ["No", "No, and tell the AI why"]
    answers = [True] + (["always"] if always else []) + [False, "why"]
    keys = {"y": 0, "n": answers.index(False), "e": answers.index("why")}
    if always:
        keys["a"] = 1
    return labels, answers, keys


def ask_dialog(read=input, out=None, pick=None):
    """The permission question as a callable for Agent(ask=…): (tool, args, preview, always=rule) → (yes | "always", note).
    pick(title, labels, keys) → index | None is the arrow-key menu (on a terminal); without it the letters are typed."""
    def ask(tool, args, preview, always: str = ""):
        o = out or sys.stdout
        on = use_color(o)
        if preview and "\n" in preview:
            o.write(f"\n  ⚠ {tool.name}: {args_line({'path': args['path']}) if 'path' in args else ''}\n"
                    f"{indent(show_preview(preview, on))}\n")
        else:
            o.write(f"\n  ⚠ {tool.name}: {mask(preview or args_line(args, 300))}\n")
        if pick:
            return _menu(pick, read, o, always)
        choice = f"  [a] always «{mask(always)}» in this project" if always else ""
        o.write(f"    [y] yes{choice}  [n] no  [e] no, and tell the AI why\n")
        o.flush()
        try:
            answer = read("    > ").strip().lower()
        except EOFError:
            return False, ""
        if answer in ("y", "yes"):
            return True, ""
        if answer in ("a", "always") and always:
            return "always", ""
        if answer == "e":
            try:
                return False, read("    why: ").strip()
            except EOFError:
                return False, ""
        return False, ""
    return ask


def _menu(pick, read, o, always: str):
    labels, answers, keys = ask_choices(always)
    o.flush()
    try:
        n = pick("    Allow it?", labels, keys)
    except EOFError:
        n = None
    answer = answers[n] if n is not None else False
    o.write(f"    › {labels[n] if n is not None else 'No'}\n")
    o.flush()
    if answer == "why":
        try:
            return False, read("    why: ").strip()
        except EOFError:
            return False, ""
    return answer, ""
