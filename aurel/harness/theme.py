"""Central color theme for aurel's terminal output: one place for all semantic roles, color tiers and hyperlink support.

Tiers:
  none       plain text, zero ANSI sequences (NO_COLOR, TERM=dumb, non-TTY, --no-color, /color off)
  16         classic 16-color SGR fallback (xterm, vt100, unknown TERM)
  256        256-color palette (default on modern terminals)
  truecolor  24-bit RGB, used ONLY when COLORTERM=truecolor

No emoji anywhere — only plain Unicode symbols already used by aurel. Standard library only.
"""
from __future__ import annotations

import os
import re
import sys

RESET = "\033[0m"
OSC8_END = "\033]8;;\033\\"
CSI_RE = re.compile(r"\033\[[0-9;?]*[A-Za-z]")
OSC_RE = re.compile(r"\033\][^\x07\033]*(?:\x07|\033\\)")
ANSI_RE = re.compile(r"\033(?:\[[0-9;?]*[A-Za-z]|\][^\x07\033]*(?:\x07|\033\\))")

TIERS = ("none", "16", "256", "truecolor")
_OVERRIDE: bool | None = None

_TERM_256 = ("xterm-kitty", "alacritty", "wezterm", "xterm-ghostty", "tmux", "screen")
_PROG_256 = ("iTerm.app", "Apple_Terminal", "vscode", "WezTerm", "Hyper", "Ghostty", "WarpTerminal", "Tabby", "rio")
_PROG_OSC8 = ("iTerm.app", "WezTerm", "vscode", "Hyper", "Ghostty", "WarpTerminal", "Tabby", "rio")

_BASE = {"bold": "1", "italic": "3", "under": "4", "reverse": "7", "strike": "9"}

PALETTE_16 = {
    **_BASE,
    "user": "1;34",
    "assistant": "37",
    "tool_call": "36",
    "tool_ok": "32",
    "tool_error": "31",
    "warning": "33",
    "dim": "2",
    "meta": "2",
    "heading": "1;36",
    "h1": "1;4;36",
    "h2": "1;36",
    "h3": "1;34",
    "code": "36",
    "code_label": "2;36",
    "link": "4;34",
    "link_url": "2",
    "success": "1;32",
    "fail": "1;31",
    "quote": "2;3",
    "border": "2",
    "bullet": "36",
    "table_head": "1",
    # Legacy named colors (used by paint() and callers)
    "red": "31",
    "green": "32",
    "yellow": "33",
    "blue": "34",
    "magenta": "35",
    "cyan": "36",
    # Syntax highlighting
    "syn_kw": "35",
    "syn_str": "32",
    "syn_num": "33",
    "syn_comment": "2",
    "syn_bool": "36",
    "syn_key": "34",
    "syn_op": "37",
    # Diff
    "diff_add": "32",
    "diff_del": "31",
    "diff_hunk": "36",
    "diff_hdr": "1",
    # JSON
    "json_key": "34",
    "json_str": "32",
    "json_num": "33",
    "json_bool": "35",
    "json_null": "2",
}

PALETTE_256 = {
    **_BASE,
    "user": "1;38;5;75",
    "assistant": "38;5;252",
    "tool_call": "38;5;45",
    "tool_ok": "38;5;78",
    "tool_error": "38;5;203",
    "warning": "38;5;214",
    "dim": "38;5;244",
    "meta": "38;5;244",
    "heading": "1;38;5;81",
    "h1": "1;4;38;5;81",
    "h2": "1;38;5;111",
    "h3": "1;38;5;147",
    "code": "38;5;117",
    "code_label": "38;5;110",
    "link": "4;38;5;75",
    "link_url": "38;5;244",
    "success": "1;38;5;78",
    "fail": "1;38;5;203",
    "quote": "3;38;5;247",
    "border": "38;5;240",
    "bullet": "38;5;75",
    "table_head": "1;38;5;255",
    # Legacy named colors
    "red": "38;5;203",
    "green": "38;5;78",
    "yellow": "38;5;214",
    "blue": "38;5;75",
    "magenta": "38;5;176",
    "cyan": "38;5;81",
    # Syntax highlighting
    "syn_kw": "38;5;176",
    "syn_str": "38;5;114",
    "syn_num": "38;5;215",
    "syn_comment": "38;5;243",
    "syn_bool": "38;5;81",
    "syn_key": "38;5;117",
    "syn_op": "38;5;250",
    # Diff
    "diff_add": "38;5;78",
    "diff_del": "38;5;203",
    "diff_hunk": "38;5;81",
    "diff_hdr": "1;38;5;255",
    # JSON
    "json_key": "38;5;117",
    "json_str": "38;5;114",
    "json_num": "38;5;215",
    "json_bool": "38;5;176",
    "json_null": "38;5;244",
}

PALETTE_TRUECOLOR = {
    **_BASE,
    "user": "1;38;2;96;165;250",
    "assistant": "38;2;229;231;235",
    "tool_call": "38;2;56;189;248",
    "tool_ok": "38;2;74;222;128",
    "tool_error": "38;2;248;113;113",
    "warning": "38;2;251;191;36",
    "dim": "38;2;148;163;184",
    "meta": "38;2;148;163;184",
    "heading": "1;38;2;56;189;248",
    "h1": "1;4;38;2;56;189;248",
    "h2": "1;38;2;125;211;252",
    "h3": "1;38;2;165;180;252",
    "code": "38;2;103;232;249",
    "code_label": "38;2;148;163;184",
    "link": "4;38;2;96;165;250",
    "link_url": "38;2;148;163;184",
    "success": "1;38;2;74;222;128",
    "fail": "1;38;2;248;113;113",
    "quote": "3;38;2;156;163;175",
    "border": "38;2;100;116;139",
    "bullet": "38;2;56;189;248",
    "table_head": "1;38;2;248;250;252",
    # Legacy named colors
    "red": "38;2;248;113;113",
    "green": "38;2;74;222;128",
    "yellow": "38;2;251;191;36",
    "blue": "38;2;96;165;250",
    "magenta": "38;2;192;132;252",
    "cyan": "38;2;56;189;248",
    # Syntax highlighting
    "syn_kw": "38;2;192;132;252",
    "syn_str": "38;2;134;239;172",
    "syn_num": "38;2;251;146;60",
    "syn_comment": "38;2;120;132;150",
    "syn_bool": "38;2;56;189;248",
    "syn_key": "38;2;125;211;252",
    "syn_op": "38;2;203;213;225",
    # Diff
    "diff_add": "38;2;74;222;128",
    "diff_del": "38;2;248;113;113",
    "diff_hunk": "38;2;56;189;248",
    "diff_hdr": "1;38;2;248;250;252",
    # JSON
    "json_key": "38;2;125;211;252",
    "json_str": "38;2;134;239;172",
    "json_num": "38;2;251;146;60",
    "json_bool": "38;2;192;132;252",
    "json_null": "38;2;148;163;184",
}

PALETTES = {"none": {}, "16": PALETTE_16, "256": PALETTE_256, "truecolor": PALETTE_TRUECOLOR}
ROLES = tuple(PALETTE_16.keys())


def strip_ansi(text: str) -> str:
    """Remove all ANSI CSI and OSC escape sequences (including OSC-8 hyperlinks)."""
    return ANSI_RE.sub("", text) if "\033" in text else text


def set_override(value: bool | None) -> None:
    """Global color override set by --no-color (False) or /color on|off (True/False); None restores auto-detection."""
    global _OVERRIDE
    _OVERRIDE = None if value is None else bool(value)


def get_override() -> bool | None:
    return _OVERRIDE


def use_color(stream=None, override: bool | None = None) -> bool:
    """True when ANSI color should be emitted for `stream`.

    Precedence: explicit override -> global override (--no-color / /color) -> NO_COLOR -> FORCE_COLOR -> TERM=dumb -> isatty.
    """
    if override is not None:
        return bool(override)
    if _OVERRIDE is not None:
        return _OVERRIDE
    if os.environ.get("NO_COLOR"):
        return False
    fc = os.environ.get("FORCE_COLOR", "").strip()
    if fc:
        return fc.lower() not in ("0", "false", "off", "no")
    if os.environ.get("TERM", "").strip().lower() == "dumb":
        return False
    s = sys.stdout if stream is None else stream
    try:
        return bool(hasattr(s, "isatty") and s.isatty())
    except (AttributeError, ValueError):
        return False


def detect_tier(stream=None, override: bool | None = None) -> str:
    """Detect the color tier: none | 16 | 256 | truecolor (truecolor ONLY when COLORTERM=truecolor)."""
    if not use_color(stream, override):
        return "none"
    return _env_tier()


def _env_tier() -> str:
    """Color tier when color is enabled: truecolor (only COLORTERM=truecolor), 256, or 16 fallback."""
    if os.environ.get("COLORTERM", "").strip().lower() == "truecolor":
        return "truecolor"
    term = os.environ.get("TERM", "").strip().lower()
    prog = os.environ.get("TERM_PROGRAM", "").strip()
    if "256color" in term or term in _TERM_256 or os.environ.get("WT_SESSION") or prog in _PROG_256:
        return "256"
    return "16"


def supports_hyperlinks(stream=None, override: bool | None = None) -> bool:
    """True when the terminal supports OSC-8 hyperlinks (never when color is off or non-TTY)."""
    if not use_color(stream, override):
        return False
    env = os.environ.get("AUREL_HYPERLINKS", "").strip().lower()
    if env in ("0", "false", "off", "no"):
        return False
    if env in ("1", "true", "on", "yes"):
        return True
    prog = os.environ.get("TERM_PROGRAM", "").strip()
    if prog == "Apple_Terminal":
        return False
    if prog in _PROG_OSC8:
        return True
    if any(os.environ.get(k) for k in ("WT_SESSION", "KITTY_WINDOW_ID", "ALACRITTY_WINDOW_ID", "KONSOLE_VERSION")):
        return True
    vte = os.environ.get("VTE_VERSION", "").strip()
    return vte.isdigit() and int(vte) >= 5000


class Theme:
    """One theme instance bound to a tier ('none'|'16'|'256'|'truecolor') and hyperlink capability."""

    def __init__(self, tier: str = "256", hyperlinks: bool = False):
        self.tier = tier if tier in PALETTES else "none"
        self.palette = PALETTES[self.tier]
        self.hyperlinks = bool(hyperlinks) and self.on

    @property
    def on(self) -> bool:
        return self.tier != "none"

    def code(self, *roles: str) -> str:
        """Combined ANSI SGR sequence for one or more roles ('' when off or unknown)."""
        if not self.on:
            return ""
        parts = [self.palette[r] for r in roles if r in self.palette]
        return f"\033[{';'.join(parts)}m" if parts else ""

    def __call__(self, text: str, *roles: str) -> str:
        """Apply one or more theme roles to `text`."""
        if not self.on or not text or not roles:
            return text
        seq = self.code(*roles)
        return f"{seq}{text}{RESET}" if seq else text

    style = __call__

    def badge(self, ok: bool, text: str = "") -> str:
        """Success (✓) or failure (✗) badge, optionally followed by text."""
        mark = "✓" if ok else "✗"
        role = "success" if ok else "fail"
        s = self(mark, role)
        return f"{s} {text}" if text else s

    def link(self, label: str, url: str) -> str:
        """Styled link: clickable OSC-8 hyperlink when supported, plus dim URL when label differs."""
        if not self.on:
            return label if url == label else f"{label} ({url})"
        styled = self(label, "link")
        if self.hyperlinks and url:
            styled = f"\033]8;;{url}\033\\{styled}{OSC8_END}"
        if url == label or not url:
            return styled
        return styled + self(f" ({url})", "link_url")


PLAIN = Theme("none", hyperlinks=False)


def for_stream(stream=None, override: bool | None = None) -> Theme:
    """Build a Theme matched to `stream` and the environment."""
    tier = detect_tier(stream, override)
    if tier == "none":
        return PLAIN
    return Theme(tier, hyperlinks=supports_hyperlinks(stream, override))


def resolve(color_or_theme, hyperlinks: bool | None = None) -> Theme:
    """Turn a Theme or bool into a Theme (bool True picks the env tier, defaulting to 256/16; False → PLAIN)."""
    if isinstance(color_or_theme, Theme):
        return color_or_theme
    if not color_or_theme:
        return PLAIN
    tier = _env_tier()
    hl = supports_hyperlinks(override=True) if hyperlinks is None else bool(hyperlinks)
    return Theme(tier, hyperlinks=hl)
