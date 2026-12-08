"""File tools: read (offset/limit, binary), write/edit (read first, mtime check, exact match, diff), list_dir, glob, grep."""
from __future__ import annotations

import os

import pytest

from aurel.harness.tools import files
from aurel.harness.tools.base import ToolContext
from aurel.harness.ui import colour_diff


@pytest.fixture()
def ctx(home):
    root = (home / "project").resolve()
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("def hello():\n    return 'hi'\n\nprint(hello())\n")
    return ToolContext(root)


def test_read_file_numbers_offset_limit(ctx):
    r = files.read_file({"path": "src/app.py"}, ctx)
    assert r.ok and "     1\tdef hello():" in r.text and "lines 1–4 of 4" in r.summary
    r = files.read_file({"path": "src/app.py", "offset": 2, "limit": 1}, ctx)
    assert r.text.startswith("     2\t    return 'hi'") and "offset=3" in r.text
    assert not files.read_file({"path": "src"}, ctx).ok
    assert not files.read_file({"path": "nope.txt"}, ctx).ok
    (ctx.root / "blob.bin").write_bytes(b"\x00\x01\x02")
    assert "binary" in files.read_file({"path": "blob.bin"}, ctx).text


def test_edit_needs_a_read_first_and_an_unchanged_file(ctx):
    args = {"path": "src/app.py", "old_string": "'hi'", "new_string": "'hello'"}
    r = files.edit_file(args, ctx)
    assert not r.ok and "read_file it first" in r.text
    files.read_file({"path": "src/app.py"}, ctx)
    p = ctx.root / "src" / "app.py"
    st = p.stat()
    p.write_text(p.read_text() + "# the person typed this\n")
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
    r = files.edit_file(args, ctx)
    assert not r.ok and "changed on disk" in r.text
    files.read_file({"path": "src/app.py"}, ctx)
    r = files.edit_file(args, ctx)
    assert r.ok and "(+1 −1)" in r.summary and "# the person typed this" in p.read_text() and "'hello'" in p.read_text()
    r = files.edit_file({"path": "src/app.py", "old_string": "hello", "new_string": "hey", "replace_all": True}, ctx)
    assert r.ok, r.text                                       # our own edit updated the remembered version
    assert p.read_text().count("hey") == 3


def test_edit_exact_match_rules(ctx):
    files.read_file({"path": "src/app.py"}, ctx)
    bad = files.edit_file({"path": "src/app.py", "old_string": "hello", "new_string": "x"}, ctx)
    assert not bad.ok and "2 times" in bad.text
    bad = files.edit_file({"path": "src/app.py", "old_string": "     1\tdef", "new_string": "x"}, ctx)
    assert not bad.ok and "without line numbers" in bad.text
    assert "same" in files.edit_file({"path": "src/app.py", "old_string": "x", "new_string": "x"}, ctx).text
    assert "write_file creates" in files.edit_file({"path": "new.py", "old_string": "a", "new_string": "b"}, ctx).text


def test_edit_keeps_windows_line_endings(ctx):
    p = ctx.root / "win.txt"
    p.write_bytes(b"one\r\ntwo\r\n")
    files.read_file({"path": "win.txt"}, ctx)
    assert files.edit_file({"path": "win.txt", "old_string": "two", "new_string": "2"}, ctx).ok
    assert p.read_bytes() == b"one\r\n2\r\n"


def test_previews_are_diffs_and_colour(ctx):
    d = files.edit_preview({"path": "src/app.py", "old_string": "'hi'", "new_string": "'yo'"}, ctx)
    assert d.startswith("--- a/src/app.py") and "-    return 'hi'" in d and "+    return 'yo'" in d
    from aurel.harness import theme
    coloured = colour_diff(d, True)
    assert "\033[" in coloured and "-    return 'hi'" in theme.strip_ansi(coloured) and "+    return 'yo'" in theme.strip_ansi(coloured)
    coloured_16 = colour_diff(d, theme.Theme("16"))
    assert "\033[31m-    return 'hi'" in coloured_16 and "\033[32m+    return 'yo'" in coloured_16
    assert colour_diff(d, False) == d
    assert "old_string is not in" in files.edit_preview({"path": "src/app.py", "old_string": "zzz", "new_string": "y"}, ctx)
    w = files.write_preview({"path": "new/file.txt", "content": "a\nb\n"}, ctx)
    assert "+a" in w and "+b" in w


def test_write_file_creates_and_overwrites_only_after_read(ctx):
    r = files.write_file({"path": "docs/new.md", "content": "# hi\n"}, ctx)
    assert r.ok and r.summary.startswith("created docs/new.md") and (ctx.root / "docs/new.md").read_text() == "# hi\n"
    assert files.write_file({"path": "docs/new.md", "content": "again"}, ctx).ok        # we wrote it, so we know it
    assert not files.write_file({"path": "src/app.py", "content": "gone"}, ctx).ok      # never read → refused
    assert "hello" in (ctx.root / "src/app.py").read_text()


def test_list_dir_glob_grep_skip_noise(ctx):
    root = ctx.root
    (root / ".gitignore").write_text("*.log\nbuild_out/\n")
    (root / "debug.log").write_text("hello in a log\n")
    (root / "build_out").mkdir()
    (root / "build_out" / "x.py").write_text("hello()\n")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "m.py").write_text("hello\n")
    (root / ".env").write_text("SECRET=hello\n")
    (root / "src" / "deep").mkdir()
    (root / "src" / "deep" / "b.py").write_text("x = 1\n")
    ls = files.list_dir({}, ctx)
    assert "src/" in ls.text and "debug.log" in ls.text                        # list_dir shows what is there
    g = files.glob_files({"pattern": "**/*.py"}, ctx)
    assert set(g.text.splitlines()) == {"src/app.py", "src/deep/b.py"}
    assert files.glob_files({"pattern": "*.py", "path": "src"}, ctx).text == "src/app.py"
    hits = files.grep({"pattern": "hello"}, ctx)
    assert "src/app.py:1: def hello():" in hits.text and "log" not in hits.text and ".env" not in hits.text
    assert "node_modules" not in hits.text and "build_out" not in hits.text
    assert files.grep({"pattern": "HELLO", "ignore_case": True, "glob": "*.py"}, ctx).summary.startswith("2 match")
    assert files.grep({"pattern": "zzz"}, ctx).text == "no matches"
    assert not files.grep({"pattern": "("}, ctx).ok
    assert files.grep({"pattern": "x =", "path": "src/deep/b.py"}, ctx).text == "src/deep/b.py:1: x = 1"


def test_glob_rx():
    rx = files.glob_rx("src/**/*.py")
    assert rx.match("src/a.py") and rx.match("src/x/y/a.py") and not rx.match("lib/a.py") and not rx.match("src/a.pyc")
    assert files.glob_rx("*.md").match("README.md") and not files.glob_rx("*.md").match("docs/a.md")


def test_ask_dialog_offers_always_and_shows_the_diff(ctx):
    import io
    from aurel.harness.ui import ask_dialog
    out = io.StringIO()
    answers = iter(["a"])
    ask = ask_dialog(lambda p="": next(answers), out)
    tool = files.edit_file_tool()
    args = {"path": "src/app.py", "old_string": "'hi'", "new_string": "'yo'"}
    assert ask(tool, args, files.edit_preview(args, ctx), always="edit_file(src/app.py)") == ("always", "")
    shown = out.getvalue()
    assert "+    return 'yo'" in shown and "[a] always «edit_file(src/app.py)» in this project" in shown
    answers = iter(["a"])
    assert ask(tool, args, "x")[0] is False                     # no rule offered → «a» is not a yes
