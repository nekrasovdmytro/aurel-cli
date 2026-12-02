"""The line editor without a terminal: editing keys, history, Ctrl+R, multi-line, wide characters, paste, the completion menu, the
key decoder, the select menu (Picker) and the completer (commands, arguments, @files)."""
from __future__ import annotations

from aurel.harness import complete, lineedit as le, menu
from aurel.harness.lineedit import Editor, Item


def typed(e: Editor, text: str) -> None:
    for c in text:
        e.feed("text", c)


def commands(text, pos):
    """A tiny completer: /help (no args), /model (args), /mode."""
    if text.startswith("/") and " " not in text[:pos]:
        items = [Item("/help", "this list", submit=True), Item("/model ", "pick the model"), Item("/mode ", "the mode", submit=True)]
        return 0, complete.rank(text[1:pos], items, key=lambda i: i.value.strip("/ "))
    if text.startswith("/model ") and "\n" not in text:
        word = text[7:pos]
        return 7, [Item(m, submit=True) for m in complete.rank(word, ["custom:fake", "custom:other"])]
    return None


# ── editing ──
def test_insert_move_delete():
    e = Editor()
    typed(e, "hello world")
    e.feed("left")
    e.feed("left")
    e.feed("text", "X")
    assert e.text == "hello worXld" and e.pos == 10
    e.feed("home")
    assert e.pos == 0
    e.feed("delete")
    assert e.text == "ello worXld"
    e.feed("end")
    e.feed("backspace")
    assert e.text == "ello worXl"
    e.feed("ctrl-a")
    e.feed("ctrl-f")
    assert e.pos == 1
    e.feed("ctrl-e")
    e.feed("ctrl-b")
    assert e.pos == len(e.text) - 1


def test_word_moves_and_kills():
    e = Editor()
    typed(e, "git commit --amend now")
    e.feed("alt-b")
    assert e.text[e.pos:] == "now"
    e.feed("alt-b")
    assert e.text[e.pos:] == "amend now"
    e.feed("alt-f")
    assert e.text[:e.pos] == "git commit --amend"
    e.feed("ctrl-k")
    assert e.text == "git commit --amend" and e.kill == " now"
    e.feed("ctrl-w")
    assert e.text == "git commit "                       # Ctrl+W: back to the previous space
    e.feed("ctrl-y")
    assert e.text == "git commit --amend"
    e.feed("ctrl-u")
    assert e.text == "" and e.kill == "git commit --amend"
    typed(e, "a b")
    e.feed("word-left")
    assert e.pos == 2


def test_enter_submits_and_history():
    e = Editor(history=["first", "second"])
    typed(e, "draft")
    e.feed("up")
    assert e.text == "second"
    e.feed("up")
    e.feed("up")
    assert e.text == "first"
    e.feed("down")
    e.feed("down")
    assert e.text == "draft"                              # back to what was typed
    assert e.feed("enter") == "submit" and e.result == "draft" and e.text == ""
    assert e.history[-1] == "draft"
    e.feed("ctrl-p")
    assert e.text == "draft"


def test_reverse_search():
    e = Editor(history=["git status", "pytest -q", "git push", "ls"])
    e.feed("ctrl-r")
    typed(e, "git")
    assert e.text == "git push"
    e.feed("ctrl-r")
    assert e.text == "git status"
    assert "reverse search: git" in e.render(80).lines[-1]
    e.feed("enter")                                       # takes the match, doesn't send it
    assert e.search is None and e.text == "git status"
    e.feed("ctrl-r")
    typed(e, "zzz")
    assert "no match" in e.render(80).lines[-1]
    e.feed("esc")
    assert e.text == "git status"


def test_multiline_alt_enter_backslash_and_vertical_moves():
    e = Editor(history=["old"])
    typed(e, "one")
    e.feed("alt-enter")
    typed(e, "two\\")
    e.feed("enter")                                       # a trailing backslash: a new line, not sent
    typed(e, "three")
    assert e.text == "one\ntwo\nthree"
    e.feed("up")                                          # not on the first line: moves the cursor, not history
    assert e.text == "one\ntwo\nthree" and e.text[:e.pos].endswith("two")
    e.feed("ctrl-a")
    e.feed("ctrl-k")
    assert e.text == "one\n\nthree"
    e.feed("newline")
    assert e.text == "one\n\n\nthree"
    f = e.render(80)
    assert f.lines[:4] == ["› one", "  ", "  ", "  three"] and f.row == 2
    assert e.feed("enter") == "submit" and e.result == "one\n\n\nthree"


def test_ctrl_c_ctrl_d_and_clear():
    e = Editor()
    assert e.feed("ctrl-d") == "eof"
    typed(e, "abc")
    e.feed("home")
    assert e.feed("ctrl-d") is None and e.text == "bc"       # not empty: deletes like Delete
    assert e.feed("ctrl-c") == "interrupt" and e.text == "" and e.cancelled == "bc"
    assert e.feed("ctrl-l") == "clear"
    assert e.feed("shift-tab") == "mode"
    typed(e, "x")
    e.feed("esc")
    e.feed("esc")
    assert e.text == ""                                   # Esc Esc clears


def test_paste_keeps_one_message():
    e = Editor()
    e.feed("paste", "line 1\r\nline 2\rline 3\tx")
    assert e.text == "line 1\nline 2\nline 3    x" and e.menu is None
    assert e.feed("enter") == "submit" and e.result.count("\n") == 2


def test_wide_characters_and_wrapping():
    assert le.char_width("中") == 2 and le.char_width("a") == 1 and le.char_width("́") == 0
    assert le.text_width("中文ab") == 6 and le.clip("中文中文", 5) == "中文…"
    e = Editor()
    typed(e, "中" * 10)
    f = e.render(12)                                       # 11 usable columns: "› " + 4 wide = 10, the 5th goes down
    assert all(le.text_width(r) <= 11 for r in f.lines)
    assert f.lines[0] == "› 中中中中" and f.row == len(f.lines) - 1
    e.feed("home")
    assert (e.render(12).row, e.render(12).col) == (0, 2)
    for _ in range(5):
        e.feed("right")
    f = e.render(12)
    assert (f.row, f.col) == (1, 4)                        # after 5 wide chars: second row, past "  中"


def test_question_mark_shows_shortcuts_only_on_empty_line():
    e = Editor()
    e.feed("text", "?")
    assert e.help and e.text == "" and any("Shift+Tab" in r for r in e.render(100).lines)
    e.feed("text", "a")
    assert not e.help and e.text == "a"
    e.feed("text", "?")
    assert e.text == "a?"


def test_status_line_under_the_input():
    e = Editor(status=lambda: "custom:fake · no workspace · plan mode")
    assert e.render(80).lines == ["› ", "  custom:fake · no workspace · plan mode"]
    assert e.render(80, final=True).lines == ["› "]


# ── the completion menu ──
def test_menu_opens_filters_and_runs():
    e = Editor(complete=commands)
    e.feed("text", "/")
    assert [i.value for i in e.menu.items] == ["/help", "/model ", "/mode "] and e.menu.selected == 0
    typed(e, "mo")
    assert [i.value for i in e.menu.items] == ["/model ", "/mode "]
    rows = e.render(80).lines
    assert rows[1].startswith("› /model") and "pick the model" in rows[1] and rows[2].startswith("  /mode")
    e.feed("down")
    assert e.menu.current().value == "/mode "
    e.feed("up")
    e.feed("tab")                                          # /model takes arguments: completes, the menu goes on
    assert e.text == "/model " and e.menu and e.menu.selected == -1
    assert e.feed("enter") == "submit" and e.result == "/model "    # nothing picked: sent as typed


def test_menu_argument_accept_runs():
    e = Editor(complete=commands)
    typed(e, "/model oth")
    assert [i.value for i in e.menu.items][0] == "custom:other"
    assert e.feed("enter") == "submit" and e.result == "/model custom:other"


def test_menu_fuzzy_escape_and_enter_without_args():
    e = Editor(complete=commands)
    typed(e, "/hp")                                        # fuzzy: h…p
    assert e.menu.current().value == "/help"
    e.feed("esc")
    assert e.menu is None
    e.feed("left")
    assert e.menu is None                                   # stays closed for this text
    e.feed("end")
    e.feed("backspace")
    e.feed("text", "e")
    assert e.menu is not None
    e.feed("backspace")
    e.feed("backspace")
    e.feed("text", "h")
    assert e.feed("enter") == "submit" and e.result == "/help"


def test_menu_scrolls_with_indicator():
    many = [Item(f"/c{n:02}", "x") for n in range(20)]
    e = Editor(complete=lambda t, p: (0, many) if t.startswith("/") else None, menu_rows=8)
    e.feed("text", "/")
    rows = e.render(80).lines
    assert len(rows) == 1 + 8 + 1 and "↓ 12 more" in rows[-1]
    for _ in range(10):
        e.feed("down")
    rows = e.render(80).lines
    assert "↑ 3 more" in rows[-1] and "↓ 9 more" in rows[-1] and rows[8].startswith("› /c10")
    e.feed("up")
    e.feed("up")
    assert e.menu.current().value == "/c08"


def test_history_line_does_not_pop_the_menu():
    e = Editor(history=["/model custom:fake"], complete=commands)
    e.feed("up")
    assert e.text == "/model custom:fake" and e.menu is None


def test_menu_colour_is_reverse_video_only_with_color():
    e = Editor(complete=commands, color=True)
    e.feed("text", "/")
    assert "\x1b[7m" in e.render(80).lines[1]
    e = Editor(complete=commands, color=False)
    e.feed("text", "/")
    assert "\x1b[" not in "".join(e.render(80).lines)


# ── bytes → keys ──
def test_decoder_keys_utf8_paste_and_split_sequences():
    d = le.Decoder()
    keys = d.feed(b"ab\x1b[A\x1b[B\x1b[C\x1b[D\x1b[H\x1b[F\x1b[3~\x1b[Z\x1bOA\x01\x05\x0b\x15\x17\x12\x0c\r\n\t\x7f\x03\x04")
    assert keys == [("text", "ab"), ("up", ""), ("down", ""), ("right", ""), ("left", ""), ("home", ""), ("end", ""), ("delete", ""),
                    ("shift-tab", ""), ("up", ""), ("ctrl-a", ""), ("ctrl-e", ""), ("ctrl-k", ""), ("ctrl-u", ""), ("ctrl-w", ""),
                    ("ctrl-r", ""), ("ctrl-l", ""), ("enter", ""), ("newline", ""), ("tab", ""), ("backspace", ""), ("ctrl-c", ""),
                    ("ctrl-d", "")]
    assert d.feed(b"\x1bb\x1bf\x1b\r\x1b\x7f\x1b[1;5D") == [("alt-b", ""), ("alt-f", ""), ("alt-enter", ""), ("alt-backspace", ""),
                                                          ("word-left", "")]
    assert d.feed("é中".encode()[:3]) == [("text", "é")] and d.feed("中".encode()[1:]) == [("text", "中")]
    assert d.feed(b"\x1b[") == [] and d.feed(b"1;5C") == [("word-right", "")]       # a sequence split over two reads
    assert d.feed(b"\x1b[200~one\r\ntwo \x1b[A") == [] and d.feed(b" three\x1b[201~x") == [("paste", "one\r\ntwo \x1b[A three"),
                                                                                          ("text", "x")]
    assert d.feed(b"\x1b") == [] and d.pending() and d.flush() == [("esc", "")]
    assert d.feed(b"\x1b\x1b") == [("esc", "")] and d.flush() == [("esc", "")]
    assert d.feed(b"\x1b[5~") == []                                                  # Page Up: ignored


# ── the select menu ──
def test_picker_arrows_numbers_letters_filter():
    p = menu.Picker("Allow it?", ["Yes", "Yes, always", "No", "No, and tell the AI why"], keys={"y": 0, "a": 1, "n": 2, "e": 3})
    assert p.feed("down") is None and p.feed("down") is None and p.feed("enter") == ("pick", 2)
    assert p.feed("text", "4") == ("pick", 3) and p.feed("text", "y") == ("pick", 0) and p.feed("text", "a") == ("pick", 1)
    assert p.feed("esc") == ("cancel", None) and p.feed("ctrl-c") == ("interrupt", None)
    rows = p.render(80).lines
    assert rows[0] == "Allow it?" and rows[1].startswith("    1. Yes") and "Enter picks" in rows[-1]
    p = menu.Picker("", ["a", "b", "c", "d"])
    p.feed("up")
    assert p.render(80).lines[3].startswith("  › 4. d")                 # wraps around to the last one
    f = menu.Picker("Model", [(f"m{n}", "note") for n in range(30)] + [("anthropic:opus", "best")], filter=True)
    for c in "opus":
        f.feed("text", c)
    assert f.shown == [30] and f.feed("enter") == ("pick", 30)
    f.feed("backspace")
    f.feed("backspace")
    f.feed("backspace")
    f.feed("backspace")
    assert len(f.shown) == 31 and "↓" in f.render(80).lines[-2]
    for c in "zzz":
        f.feed("text", c)
    assert f.feed("enter") is None and "nothing matches" in "".join(f.render(80).lines)


def test_select_typed_fallback():
    said = []
    answers = iter(["2", "n", "yo", "", "9"])
    opts = [("Project memory", "AUREL.md"), "Your memory", "No"]
    pick = lambda: menu.select("Where?", opts, {"n": 2}, tty=False, read=lambda p: next(answers), say=said.append)  # noqa: E731
    assert [pick() for _ in range(5)] == [1, 2, 1, None, None]
    assert said[:2] == ["Where?", "   1. Project memory  AUREL.md"]


# ── the completer ──
class FakeApp:
    def __init__(self, root):
        from types import SimpleNamespace
        self.root, self.cwd, self.picks = root, str(root), []
        self.agent = SimpleNamespace(provider=SimpleNamespace(info=SimpleNamespace(id="custom:fake")))


def test_completer_commands_and_arguments(home):
    c = complete.Completer(FakeApp(home / "project"))
    start, items = c("/mo", 3)
    values = [i.value for i in items]
    assert start == 0 and values[:2] == ["/model ", "/mode "] and "pick or switch the model" in items[0].note
    assert items[0].label.startswith("/model [NAME|N|list]")
    assert c("/mode", 5)[1][0].value == "/mode "                      # exact first, not /model
    assert c("/q", 2)[1][0].value == "/q" and c("/plan", 5)[1][0].note == "same as /mode plan"
    e = Editor(complete=c)
    typed(e, "/mode")
    assert e.feed("enter") == "submit" and e.result == "/mode "
    help_item = c("/help", 5)[1][0]
    assert help_item.value == "/help" and help_item.submit                 # no arguments: Enter runs it
    ask = next(i for i in c("/as", 3)[1] if i.value == "/ask ")
    assert not ask.submit                                                  # AGENT TEXT are needed
    c.models = [("custom:other", "")]
    c._loading.add("models")                                               # no network in this test
    start, items = c("/model oth", 10)
    assert start == 7 and items[0].value == "custom:other" and items[0].submit
    assert [i.value for i in c("/sandbox ", 9)[1]][:3] == ["auto", "strict", "off"]
    assert c("/sandbox net ", 13)[1][0].value == "off"
    assert c("/sandbox n", 10)[1][0].value == "net "                     # another argument follows
    assert [i.value for i in c("/config set ", 12)[1]][0] == "max_steps "
    assert [i.value for i in c("/config set effort h", 20)[1]] == ["high", "xhigh"]
    assert [i.value for i in c("/mode ", 6)[1]] == ["normal", "accept-edits", "plan"]
    assert [i.value for i in c("/permissions u", 14)[1]] == ["untrust", "trust"]     # prefix first, then fuzzy
    assert c("/governance set boss gmail le", 29)[1][0].value == "level="
    assert c("/clear ", 7) is None and c("hello /mo", 9) is None


def test_completer_files(home):
    root = home / "project"
    for p in ("src/app.py", "src/util/strings.py", "README.md", "node_modules/x/index.js", ".git/HEAD", "__pycache__/a.pyc"):
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        (root / p).write_text("x")
    paths = complete.list_files(root)
    assert "src/" in paths and "src/util/strings.py" in paths and not any(p.startswith(("node_modules", ".git/", "__pycache__")) for p in paths)
    c = complete.Completer(FakeApp(root))
    start, items = c("look at @str", 12)
    assert start == 8 and items[0].value == "@src/util/strings.py"
    start, items = c("@src/", 5)
    assert [i.value for i in items][:2] == ["@src/util/", "@src/app.py"] or "@src/app.py" in [i.value for i in items]
    assert "@src/" not in [i.value for i in items]
    top = [i.value for i in c("@", 1)[1]]
    assert "@README.md" in top and "@src/" in top and "@src/app.py" not in top
    assert c("mail me at ann@exa", 18) is None                            # an email is not a mention
    e = Editor(complete=c)
    typed(e, "fix @app")
    e.feed("tab")
    assert e.text == "fix @src/app.py" and e.menu is None
    assert len(complete.list_files(root, limit=2)) == 2


def test_screen_redraws_in_place_and_after_a_resize():
    import io
    out = io.StringIO()
    s = le.Screen(out)
    s.draw(le.Frame(["› hello", "  status"], 0, 7))
    assert out.getvalue() == "\r\x1b[J› hello\r\n  status\x1b[1A\r\x1b[7C" and s.at == 0
    s.draw(le.Frame(["› one", "  two", "  status"], 1, 5))
    assert out.getvalue().endswith("\r\x1b[J› one\r\n  two\r\n  status\x1b[1A\r\x1b[5C") and s.at == 1
    s.resized(3)                                   # "› one" (5 columns) now takes 2 rows, the cursor at column 5 is on row 2
    assert s.at == 2 + 1
    out.truncate(0)
    out.seek(0)
    s.finish(le.Frame(["› one"], 0, 5))
    assert out.getvalue().startswith("\x1b[3A\r\x1b[J› one") and out.getvalue().endswith("\r\n") and s.at == 0
