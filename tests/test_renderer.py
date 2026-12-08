"""Unit tests for the theme module, stdlib syntax highlighter, Markdown renderer, JSON/diff formatting,
streaming chunk boundaries, OSC-8 hyperlinks, NO_COLOR/FORCE_COLOR/TERM=dumb/non-TTY, --no-color and /color on|off.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from aurel import __main__ as entry
from aurel.harness import commands, events as ev, highlight, markdown as md, oneshot, repl, start, theme, ui
from aurel.harness.models import registry


class FakeTTY(io.StringIO):
    def isatty(self):
        return True


class FakePipe(io.StringIO):
    def isatty(self):
        return False


# ── Theme & color capability detection ──

def test_theme_tiers_16_256_truecolor_and_none():
    required_roles = (
        "user", "assistant", "tool_call", "tool_ok", "tool_error", "warning", "dim", "meta",
        "heading", "h1", "h2", "h3", "code", "link", "success", "fail",
    )
    plain = theme.Theme("none")
    t16 = theme.Theme("16")
    t256 = theme.Theme("256")
    t24 = theme.Theme("truecolor")

    assert not plain.on and t16.on and t256.on and t24.on
    for role in required_roles:
        assert plain("hello", role) == "hello"
        s16 = t16("hello", role)
        s256 = t256("hello", role)
        s24 = t24("hello", role)
        assert "\033[" in s16 and "38;5;" not in s16 and "38;2;" not in s16
        assert "\033[" in s256 and "38;2;" not in s256
        assert "\033[" in s24 and "38;2;" in s24
        assert theme.strip_ansi(s16) == theme.strip_ansi(s256) == theme.strip_ansi(s24) == "hello"

    assert theme.strip_ansi(t256.badge(True, "ok")) == "✓ ok"
    assert theme.strip_ansi(t256.badge(False, "bad")) == "✗ bad"
    assert plain.badge(True, "ok") == "✓ ok"
    assert plain.badge(False) == "✗"


def test_theme_env_detection_no_color_force_color_dumb_tty_colorterm(monkeypatch):
    theme.set_override(None)
    for k in ("NO_COLOR", "FORCE_COLOR", "TERM", "COLORTERM", "TERM_PROGRAM", "WT_SESSION"):
        monkeypatch.delenv(k, raising=False)

    tty, pipe = FakeTTY(), FakePipe()

    # Non-TTY -> plain
    assert not theme.use_color(pipe) and theme.detect_tier(pipe) == "none"

    # TTY with basic TERM -> 16-color fallback
    monkeypatch.setenv("TERM", "xterm")
    assert theme.use_color(tty) and theme.detect_tier(tty) == "16"

    # TTY with 256color TERM -> 256
    monkeypatch.setenv("TERM", "xterm-256color")
    assert theme.detect_tier(tty) == "256"

    # Truecolor ONLY when COLORTERM=truecolor
    monkeypatch.setenv("COLORTERM", "24bit")
    assert theme.detect_tier(tty) == "256"
    monkeypatch.setenv("COLORTERM", "truecolor")
    assert theme.detect_tier(tty) == "truecolor"

    # TERM=dumb disables color on TTY
    monkeypatch.delenv("COLORTERM", raising=False)
    monkeypatch.setenv("TERM", "dumb")
    assert not theme.use_color(tty) and theme.detect_tier(tty) == "none"

    # FORCE_COLOR enables color even on non-TTY; FORCE_COLOR=0 disables
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert theme.use_color(pipe) and theme.detect_tier(pipe) == "256"
    monkeypatch.setenv("FORCE_COLOR", "0")
    assert not theme.use_color(tty)

    # NO_COLOR wins over TTY and FORCE_COLOR
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.setenv("NO_COLOR", "1")
    assert not theme.use_color(tty) and not theme.use_color(pipe)

    # Explicit global override (--no-color / /color on|off)
    theme.set_override(True)
    assert theme.use_color(pipe)
    theme.set_override(False)
    assert not theme.use_color(tty)
    theme.set_override(None)


def test_theme_osc8_hyperlinks_detection_and_rendering(monkeypatch):
    theme.set_override(None)
    for k in ("NO_COLOR", "FORCE_COLOR", "TERM", "TERM_PROGRAM", "WT_SESSION", "KITTY_WINDOW_ID",
              "ALACRITTY_WINDOW_ID", "KONSOLE_VERSION", "VTE_VERSION", "AUREL_HYPERLINKS"):
        monkeypatch.delenv(k, raising=False)
    tty, pipe = FakeTTY(), FakePipe()
    monkeypatch.setenv("TERM", "xterm-256color")

    assert not theme.supports_hyperlinks(pipe)
    assert not theme.supports_hyperlinks(tty)

    monkeypatch.setenv("TERM_PROGRAM", "iTerm.app")
    assert theme.supports_hyperlinks(tty)

    monkeypatch.setenv("AUREL_HYPERLINKS", "0")
    assert not theme.supports_hyperlinks(tty)
    monkeypatch.delenv("AUREL_HYPERLINKS")

    monkeypatch.setenv("TERM_PROGRAM", "Apple_Terminal")
    assert not theme.supports_hyperlinks(tty)

    monkeypatch.delenv("TERM_PROGRAM")
    monkeypatch.setenv("VTE_VERSION", "6400")
    assert theme.supports_hyperlinks(tty)

    t_hl = theme.Theme("256", hyperlinks=True)
    rendered = t_hl.link("Aurel", "https://example.org")
    assert "\033]8;;https://example.org\033\\" in rendered and "\033]8;;\033\\" in rendered
    assert theme.strip_ansi(rendered) == "Aurel (https://example.org)"

    t_nohl = theme.Theme("256", hyperlinks=False)
    plain_hl = t_nohl.link("Aurel", "https://example.org")
    assert "\033]8;;" not in plain_hl and theme.strip_ansi(plain_hl) == "Aurel (https://example.org)"
    assert theme.strip_ansi(t_hl.link("https://example.org", "https://example.org")) == "https://example.org"


def test_strip_ansi_csi_and_osc8():
    s = "\033[1;38;5;81mTitle\033[0m \033]8;;https://a.test\033\\Link\033]8;;\033\\ \033]8;;https://b.test\x07Bel\033]8;;\x07"
    assert theme.strip_ansi(s) == "Title Link Bel"
    assert md.strip_ansi(s) == "Title Link Bel"
    assert md.width(s) == len("Title Link Bel")


# ── Width & ANSI-safe wrapping (CJK, Cyrillic, combining marks) ──

def test_width_and_wrapping_cjk_cyrillic_combining_and_ansi():
    assert md.width("abc") == 3
    assert md.width("Київ") == 4                 # Cyrillic = 1 col per char
    assert md.width("東京") == 4                 # CJK = 2 cols per char
    assert md.width("e\u0301") == 1              # combining acute = 0 col
    assert md.width("\033[38;5;75m東京\033[0m") == 4

    # Long CJK word hard-breaks strictly within column budget
    cjk_long = "日本語テスト文字列処理確認用"
    lines = md.wrap(cjk_long, 10)
    assert len(lines) >= 2 and all(md.width(ln) <= 10 for ln in lines)
    assert "".join(lines) == cjk_long

    # Styled long sentence preserves ANSI across wrapped lines and never breaks escape sequences
    t = theme.Theme("256")
    styled = t("alpha beta gamma delta epsilon", "bold", "heading")
    wrapped = md.wrap(styled, 14)
    assert len(wrapped) >= 3
    for ln in wrapped:
        assert md.width(ln) <= 14
        assert "\033[" in ln and ln.endswith(theme.RESET)
        # No broken ESC prefix left after stripping valid ANSI
        assert "\033" not in theme.strip_ansi(ln)
    assert " ".join(theme.strip_ansi(ln) for ln in wrapped) == "alpha beta gamma delta epsilon"

    # OSC-8 hyperlink wrapped across lines closes and reopens cleanly on every segment
    t_hl = theme.Theme("256", hyperlinks=True)
    link_text = t_hl.link("very long clickable documentation title", "https://example.org/docs")
    link_lines = md.wrap(link_text, 22)
    assert len(link_lines) >= 2
    for ln in link_lines:
        assert md.width(ln) <= 22
        assert "\033" not in theme.strip_ansi(ln)


# ── All Markdown elements ──

def test_markdown_all_elements():
    doc = "\n".join([
        "# Heading One",
        "## Heading Two",
        "### Heading Three",
        "#### Heading Four",
        "Paragraph with **bold**, __also bold__, *italic*, _also italic_, ~~strike~~, `inline *code*`, and [Docs](https://docs.test).",
        "",
        "- bullet one",
        "  - nested bullet",
        "    * deeply nested bullet",
        "- [x] completed task",
        "- [ ] pending task",
        "1. first numbered",
        "2) second numbered",
        "",
        "> A block quote with `code` and **bold** text",
        "---",
        "***",
        "| Name | Count | Align |",
        "|:---|---:|:---:|",
        "| Київ | 42 | mid |",
        "| 東京 | 7 | a\\|b |",
    ])
    t = theme.Theme("256", hyperlinks=True)
    out = md.render(doc, color=t, cols=64)
    plain = theme.strip_ansi(out)

    # Headings rendered without raw # marks
    for h in ("Heading One", "Heading Two", "Heading Three", "Heading Four"):
        assert h in plain
    assert "# Heading" not in plain
    assert "\033[1;4;" in out                      # H1 bold + underlined

    # Inline formatting stripped of raw markers; code protected from inner *
    assert "**" not in plain and "__" not in plain and "~~" not in plain
    assert "inline *code*" in plain
    assert "Docs (https://docs.test)" in plain
    assert "\033]8;;https://docs.test\033\\" in out

    # Lists & nesting
    assert "• bullet one" in plain and "  • nested bullet" in plain and "    • deeply nested bullet" in plain
    assert "☑ completed task" in plain and "☐ pending task" in plain
    assert "1. first numbered" in plain and "2. second numbered" in plain

    # Block quote keeps quote style after inner inline reset
    q_line = next(ln for ln in out.splitlines() if "A block quote" in theme.strip_ansi(ln))
    assert "│ " in theme.strip_ansi(q_line)
    assert q_line.count(t.code("quote")) >= 2

    # Horizontal rules
    assert "─" * 20 in plain

    # Table with box drawing, alignment, escaped pipe and equal visual widths
    table_lines = [ln for ln in plain.splitlines() if ln.startswith(("┌", "├", "└", "│")) and "A block quote" not in ln]
    assert len(table_lines) == 6
    assert len({md.width(ln) for ln in table_lines}) == 1
    assert "a|b" in plain
    assert all(md.width(ln) <= 64 for ln in plain.splitlines())


# ── Per-language syntax highlighting ──

LANG_SAMPLES = [
    ("python", 'def add(a, b):\n    # sum two numbers\n    return a + b + 42  # "ok"\ns = """multi\nline"""\nflag = True'),
    ("js", 'const x = 10; // count\n/* block\ncomment */\nfunction hi() { return `hello ${x}`; }'),
    ("ts", 'interface User { id: number; name: string; }\nexport const ok: boolean = true; // ts'),
    ("json", '{"name": "aurel", "count": 3, "active": true, "extra": null}'),
    ("bash", '#!/usr/bin/env bash\n# deploy\nexport PORT=8080\nif [ "$PORT" = "8080" ]; then echo $PORT; fi'),
    ("sql", "-- fetch users\nSELECT id, name FROM users WHERE active = true AND limit_n > 5;"),
    ("yaml", "# config\nname: aurel\nport: 8080\nenabled: true # inline\nitems: [1, 2]"),
    ("diff", "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n-old = 1\n+new = 2\n same = 3"),
]


@pytest.mark.parametrize("lang,code", LANG_SAMPLES)
def test_syntax_highlighting_per_language(lang, code):
    t = theme.Theme("256")
    out = highlight.highlight_code(code, lang, t)
    assert "\033[" in out
    assert theme.strip_ansi(out) == code
    assert highlight.highlight_code(code, lang, theme.PLAIN) == code

    # Also verify fenced code block in Markdown carries the language label and highlights the body
    fenced = f"```{lang}\n{code}\n```"
    rendered = md.render(fenced, color=t, cols=100)
    plain = theme.strip_ansi(rendered)
    assert f"┌─ {lang}" in plain and "└───" in plain and "\033[" in rendered


def test_syntax_highlighting_aliases_and_unknown_language():
    t = theme.Theme("16")
    for alias, canon in (("py", "python"), ("jsx", "js"), ("tsx", "ts"), ("sh", "bash"), ("yml", "yaml"), ("patch", "diff")):
        assert highlight.normalize_lang(alias) == canon
    unknown = highlight.highlight_code("plain text", "brainfuck", t)
    assert theme.strip_ansi(unknown) == "plain text" and "\033[" in unknown


# ── JSON tool results & unified diffs ──

def test_json_and_diff_rendering_and_renderer_events():
    t16 = theme.Theme("16")
    raw_json = '{"ok":true,"count":5,"name":"aurel","empty":null}'
    pretty = ui.format_json(raw_json, t16)
    assert "\n" in pretty and "\033[" in pretty
    assert json.loads(theme.strip_ansi(pretty)) == {"ok": True, "count": 5, "name": "aurel", "empty": None}
    assert "\033[" not in ui.format_json(raw_json, False)
    assert ui.format_json("not json at all", t16) == "not json at all"

    # Truncation with max_lines
    big_json = json.dumps({f"k{i}": i for i in range(30)})
    trunc = ui.format_json(big_json, t16, max_lines=5)
    assert "more lines" in theme.strip_ansi(trunc)

    # Unified diff coloring (+ green, - red, @@ cyan, headers bold)
    diff_text = "--- a/f.py\n+++ b/f.py\n@@ -1,2 +1,2 @@\n-a = 1\n+a = 2\n b = 3"
    diff_16 = ui.colour_diff(diff_text, t16)
    assert "\033[1m--- a/f.py\033[0m" in diff_16
    assert "\033[36m@@ -1,2 +1,2 @@\033[0m" in diff_16
    assert "\033[31m-a = 1\033[0m" in diff_16
    assert "\033[32m+a = 2\033[0m" in diff_16
    assert ui.colour_diff(diff_text, False) == diff_text

    # show_preview handles diff, pure JSON, and header + JSON body (with secret masking)
    secret = "sk-ant-" + "A" * 28
    prev = ui.show_preview(f'POST /v1/setup/plan\n{{"token": "{secret}", "ok": true}}', t16)
    assert secret not in prev and "‹secret›" in prev and "\033[" in prev

    # Renderer renders JSON ToolEnd and diff ToolStart cleanly
    buf = FakeTTY()
    r = ui.Renderer(buf, markdown=True, color=t16)
    r.handle(ev.ToolStart("edit_file", {"path": "f.py"}, diff_text))
    r.handle(ev.ToolEnd("workspace_get", True, '{"agents":["boss"],"count":1}'))
    r.handle(ev.Done(error="boom"))
    out = buf.getvalue()
    assert "\033[32m+a = 2\033[0m" in out
    assert '"agents"' in theme.strip_ansi(out) and "boss" in theme.strip_ansi(out)
    assert "✗ boom" in theme.strip_ansi(out)


# ── Streaming chunk boundaries ──

def test_streaming_chunk_boundaries_fence_table_and_ansi():
    # Split literally in the middle of a code fence, table separator, and ANSI sequence
    chunks = [
        "Intro\n``",
        "`py",
        "thon\ndef ",
        "fn(x):\n    return x ",
        "+ 1\n``",
        "`\n| Col1 | ",
        "Col2 |\n|---",
        "|---:|\n| a ",
        "| 12 |\n\033[",
        "32mgreen",
        "\033[0",
        "m end\n",
    ]
    whole = "".join(chunks)
    t = theme.Theme("256")
    expected = md.render(whole, color=t, cols=60)
    out: list = []
    s = md.Stream(out.append, color=t, cols=60)
    for c in chunks:
        s.feed(c)
    s.flush()
    assert "".join(out).rstrip("\n") == expected


def test_streaming_live_restyle_code_block_and_tall_block_guard():
    t = theme.Theme("256")
    writes: list = []
    s = md.Stream(writes.append, color=t, cols=80, restyle=True, max_restyle_rows=10)
    s.feed("```python\n")
    s.feed("def greet():\n")
    s.feed("    return 42\n")
    # Before closing fence: raw code lines already streamed immediately
    mid = "".join(writes)
    assert "def greet():" in mid and "return 42" in mid
    assert "\033[2A" not in mid
    # Closing fence triggers atomic cursor-up restyle with syntax highlighting
    s.feed("```\n")
    s.flush()
    final = "".join(writes)
    assert "\033[2A\r\033[J" in final
    assert t("def", "syn_kw") in final and t("42", "syn_num") in final and "└───" in theme.strip_ansi(final)

    # Tall block (> max_restyle_rows) does NOT cursor-up so scrollback is preserved
    tall_writes: list = []
    s2 = md.Stream(tall_writes.append, color=t, cols=80, restyle=True, max_restyle_rows=3)
    s2.feed("```python\n" + "\n".join(f"x = {i}" for i in range(6)) + "\n```\n")
    s2.flush()
    tall_out = "".join(tall_writes)
    assert "\033[6A" not in tall_out and "└───" in theme.strip_ansi(tall_out)


# ── --no-color flag & /color on|off slash command ──

def test_no_color_flag_and_slash_color_command(model, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.setenv("TERM", "xterm-256color")

    # --no-color flag parsing & execution
    assert start.wants_harness(["--no-color"])
    assert start.parse(["--no-color", "-p", "hi"])["no_color"] is True

    out_tty, err_tty = FakeTTY(), FakeTTY()
    model.add({"text": "# Hello\n**bold**"})
    code = start.main(["--no-color", "-p", "hi"])
    assert code == 0 and theme.get_override() is False

    # Oneshot on TTY with NO_COLOR=0 / --no-color override stays plain
    model.add({"text": "# Title\n**bold**"})
    oneshot.run(registry.provider("custom:fake", {}), {}, "hi", out=out_tty, err=err_tty)
    assert "\033[" not in out_tty.getvalue() and "Title" in out_tty.getvalue() and "**" not in out_tty.getvalue()

    # REPL /color on|off
    theme.set_override(None)
    buf = FakeTTY()
    app = repl.App(registry.provider("custom:fake", {}), {}, read=lambda _="": "", out=buf, tty=False)
    assert app.renderer.color is True

    commands.run(app, "/color off")
    assert app.renderer.color is False and theme.get_override() is False
    commands.run(app, "/color")
    assert "Color: off" in buf.getvalue()

    commands.run(app, "/color on")
    assert app.renderer.color is True and theme.get_override() is True
    commands.run(app, "/color")
    assert "Color: on" in buf.getvalue()

    commands.run(app, "/color bogus")
    assert "Usage: /color [on|off]" in buf.getvalue()


def test_for_terminal_and_unclosed_fence_restyle(monkeypatch):
    theme.set_override(None)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.delenv("AUREL_MARKDOWN", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")

    # Pipe returns raw Markdown
    assert md.for_terminal("**raw**", FakePipe()) == "**raw**"
    # TTY renders Markdown with ANSI
    tty_out = md.for_terminal("**bold**", FakeTTY())
    assert "**" not in tty_out and "\033[1m" in tty_out
    # TERM=dumb on TTY renders structure with zero ANSI
    monkeypatch.setenv("TERM", "dumb")
    dumb_out = md.for_terminal("**bold**", FakeTTY())
    assert dumb_out == "bold" and "\033[" not in dumb_out
    # AUREL_MARKDOWN=0 returns raw Markdown even on TTY
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("AUREL_MARKDOWN", "0")
    assert md.for_terminal("**raw**", FakeTTY()) == "**raw**"

    # Unclosed code fence flushes cleanly in both restyle=False and restyle=True
    t = theme.Theme("256")
    for restyle in (False, True):
        out: list = []
        s = md.Stream(out.append, color=t, cols=60, restyle=restyle)
        s.feed("```python\nx = 1\n")
        s.flush()
        joined = "".join(out)
        assert "x = 1" in theme.strip_ansi(joined) and "\033[" in joined


def test_no_emoji_in_renderer_modules():
    root = Path(__file__).resolve().parent.parent / "aurel" / "harness"
    for name in ("theme.py", "highlight.py", "markdown.py", "ui.py"):
        text = (root / name).read_text(encoding="utf-8")
        # No SMP emoji (U+1F000..U+1FAFF) or dingbat check/cross emoji (✅ ❌ ⚠ is U+26A0 plain symbol used in existing code)
        for ch in text:
            cp = ord(ch)
            assert not (0x1F000 <= cp <= 0x1FAFF), f"emoji U+{cp:X} found in {name}"
            assert cp not in (0x2705, 0x274C, 0x1F525, 0x1F680), f"emoji U+{cp:X} found in {name}"
