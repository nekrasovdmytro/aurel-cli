"""The shell sandbox: the generated macOS profile and bwrap options, modes and network, what permissions do with it, and — when this
computer has one — real commands inside it (writes outside the project, key folders, .git/hooks and the network are blocked)."""
from __future__ import annotations

import io
import json
import socket
import subprocess
import sys

import pytest

from aurel.harness import config, permissions as P, prompt, repl, sandbox, start
from aurel.harness.models import registry
from aurel.harness.sandbox import Sandbox
from aurel.harness.tools import shell
from aurel.harness.tools.base import ToolContext
from aurel.harness.tools.registry import Registry

REAL = sandbox.detect()
needs_mac = pytest.mark.skipif(REAL != "sandbox-exec", reason="sandbox-exec doesn't work here")
needs_bwrap = pytest.mark.skipif(REAL != "bwrap", reason="bubblewrap doesn't work here")
needs_any = pytest.mark.skipif(not REAL, reason="no working sandbox on this computer")


@pytest.fixture()
def root(home):
    r = (home / "project").resolve()
    (r / ".git" / "hooks").mkdir(parents=True)
    (r / ".git" / "config").write_text("[core]\n")
    return r


def box(root, mode="auto", net="off", kind="sandbox-exec"):
    """A sandbox with only the project writable (the test's temp folder must count as «outside»)."""
    return Sandbox(mode, root, net, kind=kind, writable=[])


def sh(b, command):
    return shell.run({"command": command}, ToolContext(b.root, sandbox=b))


# ── states ──
def test_modes_and_what_they_say(root):
    assert box(root).active and not box(root).blocked and not box(root).unguarded
    assert "no network" in box(root).describe() and box(root, net="on").tag() == "(sandbox · network on)"
    off = box(root, mode="off")
    assert not off.active and off.wrap(["/bin/sh", "-c", "x"]) == ["/bin/sh", "-c", "x"] and "sandbox off" in off.describe()
    none = box(root, kind="")
    assert none.unguarded and not none.blocked and none.tag() == "(no sandbox)" and "asks first" in none.describe()
    strict = box(root, mode="strict", kind="")
    assert strict.blocked and "strict" in strict.describe() and not strict.unguarded
    assert Sandbox("weird", root, "sideways", kind="").mode == "auto"
    assert Sandbox("weird", root, "sideways", kind="").net == "off"


def test_macos_profile(root, home):
    p = box(root).profile()
    assert p.startswith("(version 1)\n(allow default)\n(deny file-write*)")
    assert f'(subpath "{root}")' in p and '(literal "/dev/null")' in p
    assert f'(subpath "{root}/.git/hooks")' in p and f'(literal "{root}/.git/config")' in p
    assert p.index("(allow file-write*") < p.index(f'(subpath "{root}/.git/hooks")')       # later rules win: denials last
    assert f'(subpath "{sandbox.real(home / "home")}")' in p and "/.ssh" in p and "Library/Keychains" in p
    assert p.rstrip().endswith("(deny network*)")
    local = box(root, net="local").profile()
    assert '(remote ip "localhost:*")' in local and '"*:*"' not in local
    assert '(remote ip "*:*")' in box(root, net="on").profile()
    assert sandbox.q('a"b\\c') == '"a\\"b\\\\c"'
    wrapped = box(root).wrap(["/bin/sh", "-c", "ls"])
    assert wrapped[:2] == ["sandbox-exec", "-p"] and wrapped[-3:] == ["/bin/sh", "-c", "ls"]


def test_extra_writable_folders(root, home):
    b = Sandbox("auto", root, "off", extra=[str(home / "go"), "", 5], kind="sandbox-exec", writable=[])
    assert f'(subpath "{sandbox.real(home / "go")}")' in b.profile()
    assert "/tmp" in " ".join(Sandbox("auto", root, kind="sandbox-exec").writable)       # the defaults: temp + caches


def test_bwrap_options(root, home):
    (home / "cache").mkdir()
    b = Sandbox("auto", root, "off", kind="bwrap", writable=[str(home / "cache"), str(home / "missing")])
    a = b.bwrap_args()
    assert a[:5] == ["bwrap", "--ro-bind", "/", "/", "--dev"] and "--unshare-all" in a and "--share-net" not in a
    assert ["--bind", str(root), str(root)] == a[a.index(str(root)) - 1:a.index(str(root)) + 2]
    assert ["--ro-bind", f"{root}/.git/hooks", f"{root}/.git/hooks"] == a[a.index(f"{root}/.git/hooks") - 1:a.index(f"{root}/.git/hooks") + 2]
    assert ["--bind", sandbox.real(home / "cache"), sandbox.real(home / "cache")] == a[a.index("--bind"):a.index("--bind") + 3]
    assert sandbox.real(home / "missing") not in a
    assert a[-4:] == ["--die-with-parent", "--new-session", "--chdir", str(root)]
    aurel_home = sandbox.real(home / "home")
    (home / "home").mkdir(exist_ok=True)
    assert ["--tmpfs", aurel_home] == b.bwrap_args()[b.bwrap_args().index(aurel_home) - 1:b.bwrap_args().index(aurel_home) + 1]
    assert "--share-net" in Sandbox("auto", root, "on", kind="bwrap", writable=[]).bwrap_args()
    assert "--share-net" not in Sandbox("auto", root, "local", kind="bwrap", writable=[]).bwrap_args()  # own netns: loopback only
    w = b.wrap(["/bin/sh", "-c", "ls"])
    assert w[0] == "bwrap" and w[-4:] == ["--", "/bin/sh", "-c", "ls"]


def test_hint_only_for_sandbox_refusals(root):
    b = box(root)
    assert "sandbox" in b.hint("sh: /x: Operation not permitted") and "/sandbox net on" in b.hint("Could not resolve host")
    assert "/sandbox net on" not in box(root, net="on").hint("Operation not permitted")
    assert b.hint("AssertionError: 1 != 2") == "" and box(root, mode="off").hint("Operation not permitted") == ""


# ── permissions with a sandbox ──
def decide(perms, b, command):
    return perms.check(Registry().get("shell"), {"command": command}, ToolContext(perms.root, sandbox=b))


def test_strict_without_sandbox_denies_shell(root):
    p = P.Permissions(yes=True, root=root)
    d, why = decide(p, box(root, mode="strict", kind=""), "ls")
    assert d == "deny" and "strict" in why
    r = shell.run({"command": "touch made"}, ToolContext(root, sandbox=box(root, mode="strict", kind="")))
    assert not r.ok and "strict" in r.text and not (root / "made").exists()


def test_auto_without_sandbox_always_asks(root, home):
    (home / "home").mkdir(exist_ok=True)
    (home / "home" / "permissions.json").write_text(json.dumps({"allow": ["shell(ls*)"], "deny": ["shell(rm *)"]}))
    p = P.Permissions(yes=True, root=root)
    none = box(root, kind="")
    assert decide(p, none, "ls -la")[0] == "ask"                        # the allow rule doesn't count without a sandbox
    assert decide(p, none, "rm x")[0] == "deny"                         # deny rules still do
    assert p.suggest(Registry().get("shell"), {"command": "ls"}, ToolContext(root, sandbox=none)) == ""   # no «always»
    assert decide(p, box(root, mode="off"), "ls -la")[0] == "allow"     # --sandbox off: the normal rules
    assert decide(p, None, "ls -la")[0] == "allow"


def test_yes_runs_shell_only_inside_a_sandbox_without_network(root, home):
    (home / "home").mkdir(exist_ok=True)
    (home / "home" / "permissions.json").write_text(json.dumps({"ask": ["shell(git push*)"]}))
    yes, no = P.Permissions(yes=True, root=root), P.Permissions(root=root)
    assert decide(yes, box(root), "npm test && echo $(date) > out.txt")[0] == "allow"
    assert decide(yes, box(root), "git push origin main")[0] == "ask"            # an ask rule still asks
    assert decide(yes, box(root, net="on"), "npm test")[0] == "ask"              # network on: data could leave
    assert decide(yes, box(root, net="local"), "npm test")[0] == "ask"
    assert decide(no, box(root), "npm test")[0] == "ask"                         # without --yes: as always
    assert decide(yes, box(root, mode="off"), "npm test")[0] == "ask"
    assert P.Permissions(yes=True, root=root).suggest(Registry().get("shell"), {"command": "npm test"},
                                                      ToolContext(root, sandbox=box(root))) == "shell(npm test)"


def test_preview_shows_how_it_runs(root):
    assert shell.preview({"command": "ls"}, ToolContext(root, sandbox=box(root))) == "$ ls   (sandbox · no network)"
    assert shell.preview({"command": "ls"}, ToolContext(root)) == "$ ls"
    assert shell.preview({"command": "ls"}, ToolContext(root, sandbox=box(root, mode="off"))) == "$ ls"


# ── settings, flags, prompt, /sandbox ──
def test_config_and_flag(home):
    assert config.load()["sandbox"] == "auto" and config.load()["sandbox_net"] == "off"
    (home / "home").mkdir(exist_ok=True)
    (home / "home" / "config.json").write_text(json.dumps({"sandbox": "strict", "sandbox_net": True, "sandbox_write": ["~/go"]}))
    cfg = config.load()
    b = Sandbox.from_config(cfg, home / "project")
    assert (b.mode, b.net) == ("strict", "on") and b.writable[-1] == "~/go"
    assert start.parse(["--sandbox", "off", "-p", "x"])["sandbox"] == "off"
    assert start.wants_harness(["--sandbox", "strict"])
    with pytest.raises(ValueError):
        start.parse(["--sandbox", "maybe"])


def test_prompt_tells_the_model(home):
    text = prompt.build("custom:fake", home / "project", sandbox=box(home / "project").describe())
    assert "- Shell: sandbox on (sandbox-exec)" in text


def test_sandbox_command(model):
    out = io.StringIO()
    lines = iter(["/sandbox", "/sandbox net local", "/sandbox off", "/sandbox net sideways", "/exit"])
    app = repl.App(registry.provider("custom:fake", {}), {}, read=lambda p="": next(lines), out=out)
    app.loop()
    text = out.getvalue()
    assert app.agent.ctx.sandbox.mode == "off" and app.agent.ctx.sandbox.net == "local"
    assert "sandbox off" in text and "Usage: /sandbox" in text
    assert app.agent.system()["content"].count("- Shell: sandbox off") == 1


# ── real commands (skip when this computer has no sandbox) ──
@needs_any
def test_real_writes_stay_in_the_project(root, home):
    b = Sandbox("auto", root, "off", kind=REAL, writable=[])
    (home / "outside").mkdir()
    r = sh(b, f"echo in > inside.txt && echo out > {home / 'outside' / 'x.txt'}")
    assert (root / "inside.txt").read_text() == "in\n" and not (home / "outside" / "x.txt").exists()
    assert not r.ok and ("sandbox" in r.text or REAL == "bwrap")       # macOS: the hint for the model (bwrap: /tmp is hidden)
    sh(b, "echo evil > .git/hooks/pre-commit")
    assert not (root / ".git" / "hooks" / "pre-commit").exists()


@needs_any
def test_real_key_folder_unreadable(root, home):
    (home / "home").mkdir(exist_ok=True)
    (home / "home" / "config.json").write_text('{"secret": "s3cr3t-value"}')
    b = Sandbox("auto", root, "off", kind=REAL, writable=[])
    r = sh(b, f"cat {home / 'home' / 'config.json'}")
    assert "s3cr3t-value" not in r.text


@needs_any
def test_real_network_off_local_on(root):
    code = ("import socket;s=socket.socket();s.bind(('127.0.0.1',0));s.listen();"
            "socket.create_connection(s.getsockname(),timeout=2);print('LOOP'+'BACK-OK')")
    cmd = f"{sys.executable} -c \"{code}\""
    assert "LOOPBACK-OK" in sh(Sandbox("auto", root, "local", kind=REAL, writable=[]), cmd).text
    off = sh(Sandbox("auto", root, "off", kind=REAL, writable=[]), cmd).text
    assert ("LOOPBACK-OK" in off) == (REAL == "bwrap")      # bwrap: its own empty network; macOS: no sockets at all


@needs_mac
def test_real_macos_outside_server_unreachable(root):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    port = srv.getsockname()[1]
    try:
        cmd = f"{sys.executable} -c \"import socket;socket.create_connection(('127.0.0.1',{port}),timeout=2);print('REA'+'CHED')\""
        assert "REACHED" not in sh(box(root), cmd).text
        assert "REACHED" in sh(box(root, net="local"), cmd).text
    finally:
        srv.close()


@needs_bwrap
def test_real_bwrap_root_is_read_only(root):
    r = sh(Sandbox("auto", root, "on", kind="bwrap", writable=[]), "touch /usr/aurel-test 2>&1; echo done")
    assert "done" in r.text and subprocess.run(["test", "-e", "/usr/aurel-test"]).returncode != 0
