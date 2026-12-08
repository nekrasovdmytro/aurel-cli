"""Terminal output only: theme-driven colours (off on non-TTY / NO_COLOR / TERM=dumb / --no-color), the answer stream,
tool lines, JSON/diff previews, the meter, and the ask dialog.

`Renderer.handle(event)` draws one loop event. Nothing here decides anything.
"""
from __future__ import annotations

import json
import os
import sys

from . import events as ev
from . import highlight, markdown, theme as th
from .secrets import mask

CODES = th.PALETTE_16


def use_color(stream, override: bool | None = None) -> bool:
    """Colours on a terminal (respecting NO_COLOR, FORCE_COLOR, TERM=dumb, --no-color and /color)."""
    return th.use_color(stream, override)


def paint(text: str, style: str, on) -> str:
    """The text in a colour/style when colours are on (`on` may be a bool or a theme.Theme)."""
    return th.resolve(on).style(text, style)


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


def colour_diff(text: str, on, max_lines: int = 60) -> str:
    """A unified diff with + lines green, - lines red and @@ lines cyan (cut after max_lines)."""
    return highlight.highlight_diff(text, th.resolve(on), max_lines)


def format_json(value, on, max_lines: int = 0) -> str:
    """Pretty-print and colorize a JSON string or Python object."""
    return highlight.format_json(value, th.resolve(on), max_lines)


def _looks_json(text: str) -> bool:
    s = text.strip()
    if len(s) < 2 or s[0] not in "{[":
        return False
    try:
        json.loads(s)
        return True
    except ValueError:
        return False


def show_preview(preview: str, on) -> str:
    """The preview as the person sees it: coloured diff for file changes, pretty JSON for JSON bodies, else masked text."""
    t = th.resolve(on)
    masked = mask(preview)
    if highlight.is_diff(masked):
        return highlight.highlight_diff(masked, t)
    if _looks_json(masked):
        return highlight.format_json(masked, t, max_lines=40)
    if "\n" in masked:
        head, body = masked.split("\n", 1)
        if _looks_json(body):
            return t(head, "bold") + "\n" + highlight.format_json(body, t, max_lines=40)
    return masked


def args_line(args: dict, width: int = 100) -> str:
    """Tool arguments on one short line."""
    text = mask(json.dumps(args, ensure_ascii=False))
    return text if len(text) <= width else text[: width - 1] + "…"


class Renderer:
    """Draws loop events on the terminal. `session` (optional) feeds the meter's session total."""

    def __init__(self, out=None, session=None, show_thinking: bool = True, markdown: bool | None = None,
                 color: bool | th.Theme | None = None):
        self.out = out or sys.stdout
        if isinstance(color, th.Theme):
            self.theme = color
        else:
            self.theme = th.for_stream(self.out, override=color)
        self.session = session
        self.show_thinking = show_thinking
        self._is_tty = bool(hasattr(self.out, "isatty") and self.out.isatty())
        # Markdown answers drawn for people (headings, lists, tables); piped output stays the model's raw Markdown
        self.markdown = (self._is_tty and os.environ.get("AUREL_MARKDOWN", "1") != "0") if markdown is None else markdown
        self.md = None
        self._reset()

    @property
    def color(self) -> bool:
        return self.theme.on

    @color.setter
    def color(self, value: bool) -> None:
        self.set_color(bool(value))

    def set_color(self, on: bool | None) -> None:
        """Enable/disable color on this renderer (None restores environment/TTY detection)."""
        self.theme = th.for_stream(self.out, override=on)

    def _reset(self) -> None:
        self.turn_in = self.turn_out = 0
        self.turn_cost = None
        self.mode = ""                # "", "text", "think" — what the cursor is in the middle of

    def p(self, text: str, style: str = "") -> str:
        return self.theme(text, style) if style else text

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
                    self.md = markdown.Stream(self.write, self.theme, markdown.term_width(),
                                              restyle=self.theme.on and self._is_tty)
                self.md.feed(e.text)
            else:
                self.write(e.text)
        elif isinstance(e, ev.Thinking) and self.show_thinking:
            self.end_text()
            if self.mode != "think":
                if self.mode:
                    self.write("\n")
                self.write(self.p("✻ ", "meta"))
            self.mode = "think"
            self.write(self.p(e.text.replace("\n", " "), "meta"))
        elif isinstance(e, ev.ToolStart):
            self.line(self.p("⏺ ", "tool_call") + self.p(e.name, "bold") + " " + self.p(args_line(e.args), "dim"))
            if e.preview:
                masked = mask(e.preview)
                if highlight.is_diff(masked):
                    self.write(indent(highlight.highlight_diff(masked, self.theme, 30)) + "\n")
                elif _looks_json(masked):
                    self.write(indent(highlight.format_json(masked, self.theme, 20)) + "\n")
        elif isinstance(e, ev.ToolEnd):
            if _looks_json(e.summary):
                pretty = highlight.format_json(mask(e.summary), self.theme, 20)
                first, *rest = pretty.splitlines()
                self.line("  ⎿ " + first)
                if rest:
                    self.write(indent("\n".join(rest), "    ") + "\n")
            else:
                self.line("  ⎿ " + self.p(e.summary, "tool_ok" if e.ok else "tool_error"))
        elif isinstance(e, ev.Usage):
            self.turn_in += e.input
            self.turn_out += e.output
            if e.cost is not None:
                self.turn_cost = (self.turn_cost or 0) + e.cost
        elif isinstance(e, ev.Notice):
            role = {"warn": "warning", "error": "tool_error"}.get(e.level, "dim")
            self.line(self.p("· " + e.text, role))
        elif isinstance(e, ev.Done):
            self._done(e)

    def _done(self, e: ev.Done) -> None:
        self.end_text()
        if e.stopped:
            self.line(self.p("(stopped)", "warning"))
        if e.error:
            self.line(self.theme.badge(False, self.p(e.error, "tool_error")) if self.color else "✗ " + e.error)
        if self.mode:
            self.write("\n")
            self.mode = ""
        if self.turn_in or self.turn_out:
            self.write(self.p(meter(self.turn_in, self.turn_out, self.turn_cost, self.session), "meta") + "\n")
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
        t = th.for_stream(o)
        if preview and "\n" in preview:
            o.write(f"\n  {t('⚠', 'warning')} {t(tool.name, 'bold')}: {args_line({'path': args['path']}) if 'path' in args else ''}\n"
                    f"{indent(show_preview(preview, t))}\n")
        else:
            o.write(f"\n  {t('⚠', 'warning')} {t(tool.name, 'bold')}: {mask(preview or args_line(args, 300))}\n")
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
