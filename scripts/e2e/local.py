"""End-to-end test of aurel against a REAL (throwaway) Aurel workspace with a fake connection — docs/E2E.md explains it.

    python3 scripts/e2e/local.py [--farm ~/Projects/bots_farm] [--farm-python PY] [--aurel "aurel"] [--keep]

It starts a bots_farm workspace in an empty temp folder (scripts/e2e/farm_side.py: BUILDER_TEST=1, fake connection «e2eshop», two
API keys with 🧰 tools), a fake AI model (tests/fakes/model_server.py, scripted tool calls), then runs the real `aurel`:
  1. `aurel -p … --json` (key scope tasks): the workspace's connection tools are listed (lazy index → ws_tools), a read tool runs
     (card number masked by the workspace), a send tool and a money tool become ✅ drafts and NOTHING is sent;
  2. `aurel -p … --json` with a read-only key: the send tool is refused, still nothing sent;
  3. the interactive `aurel` in a pseudo-terminal: /tools lists the e2eshop tools, a send becomes a ✅ draft, /approvals shows it
     waiting; the owner approves it in the panel (POST /api/actions/{id}/confirm, as the panel's ✅ button does) and declines the
     refund draft → the fake shop got exactly one message and no refund → /approvals now says it is no longer waiting;
  4. the workspace commands (aurel ws, workflows, routines, connections, db, logs, credit, approvals) with both keys: no errors.
Exit code 0 when every check passed. Nothing touches real data, real keys or the internet; the temp folder is removed (--keep keeps it).
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import pty
import re
import select
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
from fakes.model_server import FakeModel  # noqa: E402

UI_TOKEN = "e2e" + "x" * 37                   # the throwaway panel's local login token (40 chars, only for this temp workspace)
CARD = "4111 1111 1111 1111"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class Checks:
    """Collects ✓ / ✗ lines; failed() is the exit code."""

    def __init__(self):
        self.bad = 0

    def ok(self, cond: bool, what: str, detail: str = "") -> bool:
        print(f"  {'✓' if cond else '✗'} {what}" + (f"  — {detail}" if detail and not cond else ""))
        self.bad += not cond
        return cond


# ── the throwaway workspace ──
def farm_python(farm: Path) -> str:
    """The Python with the farm's packages: $FARM_PYTHON, the farm's .venv, the PY= line of its ./farm script, else this one."""
    if os.environ.get("FARM_PYTHON"):
        return os.environ["FARM_PYTHON"]
    if (farm / ".venv" / "bin" / "python3").exists():
        return str(farm / ".venv" / "bin" / "python3")
    script = farm / "farm"
    m = re.search(r'^PY="?([^"\n]+)"?$', script.read_text(), re.M) if script.exists() else None
    return m.group(1) if m and Path(m.group(1)).exists() else sys.executable


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_farm(farm: Path, py: str, data: Path) -> tuple:
    """(process, base url, keys) once the workspace answers."""
    port = free_port()
    env = {"HOME": str(data), "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "BUILDER_TEST": "1", "BUILDER_MODE": "local",
           "BUILDER_DATA_DIR": str(data), "BUILDER_PORT": str(port), "OWNER_CHAT_ID": "111", "BUILDER_UI_TOKEN": UI_TOKEN,
           "BUILDER_VAULT_KEY_FILE": str(data / "vault.key")}            # a clean env: no keys of this computer reach the farm
    log = open(data / "farm.log", "w")
    proc = subprocess.Popen([py, str(REPO / "scripts" / "e2e" / "farm_side.py"), str(farm)], env=env, stdout=log, stderr=log)
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        if proc.poll() is not None:
            raise SystemExit(f"the workspace did not start — see {data / 'farm.log'} (--keep keeps it)")
        try:
            urllib.request.urlopen(base + "/v1", timeout=2)
        except urllib.error.HTTPError:
            break                                          # 401 without a key = it is up
        except OSError:
            time.sleep(0.5)
    else:
        raise SystemExit("the workspace did not answer in 60 s")
    return proc, base, json.loads((data / "keys.json").read_text())


def sent(data: Path) -> list:
    """What the fake shop really did (only approved drafts may appear here)."""
    p = data / "sent.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


class Owner:
    """The workspace owner in the panel (signed in with the local token), approving or declining drafts."""

    def __init__(self, base: str):
        self.base = base
        self.web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.web.open(f"{base}/login?ui={UI_TOKEN}", timeout=10)

    def pending(self) -> list:
        return json.loads(self.web.open(f"{self.base}/api/actions", timeout=10).read())["pending"]

    def act(self, a: dict, verb: str) -> dict:
        req = urllib.request.Request(f"{self.base}/api/actions/{a['id']}/{verb}", data=json.dumps({"nonce": a["nonce"]}).encode(),
                                     headers={"content-type": "application/json", "X-Builder": "1"})     # the panel's CSRF header
        return json.loads(self.web.open(req, timeout=60).read())


# ── running aurel ──
def aurel_env(home: Path, model: FakeModel, base: str, key: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSWORD", k) and not k.startswith("AUREL")}
    env.update(AUREL_HOME=str(home), AUREL_AI_URL=model.url, AUREL_MODEL="fake", AUREL_URL=base, AUREL_KEY=key,
               NO_COLOR="1", TERM="xterm", PYTHONPATH=str(REPO))
    return env


def oneshot(cmd: list, env: dict, cwd: Path, text: str) -> tuple:
    """(exit code, the JSON events) of `aurel -p TEXT --json`."""
    r = subprocess.run(cmd + ["-p", text, "--json"], env=env, cwd=cwd, capture_output=True, text=True, timeout=120)
    evs = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
    if r.returncode:
        print(r.stderr[-2000:])
    return r.returncode, evs


class Terminal:
    """The interactive aurel in a pseudo-terminal: type lines, read the screen."""

    def __init__(self, cmd: list, env: dict, cwd: Path):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(cwd)
            os.execvpe(cmd[0], cmd, env)
        self.screen = ""
        self.read(2.0)

    def read(self, secs: float) -> str:
        new, end = b"", time.time() + secs
        while time.time() < end:
            if select.select([self.fd], [], [], 0.05)[0]:
                try:
                    new += os.read(self.fd, 65536)
                except OSError:
                    break
        text = ANSI.sub("", new.decode(errors="replace")).replace("\r", "")
        self.screen += text
        return text

    def type(self, line: str, wait: float = 1.5) -> str:
        os.write(self.fd, (line + "\r").encode())
        return self.read(wait)

    def quit(self) -> int:
        os.write(self.fd, b"\x04")
        self.read(1.5)
        _, status = os.waitpid(self.pid, 0)
        return os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else status >> 8


def tool_texts(model: FakeModel, since: int) -> list:
    """The tool results the model was shown (role «tool» messages) in requests after `since`."""
    seen = []
    for r in model.requests[since:]:
        seen += [str(m.get("content")) for m in r["body"].get("messages", []) if m.get("role") == "tool"]
    return seen


def wire_tools(req: dict) -> set:
    return {t["function"]["name"] for t in req["body"].get("tools") or []}


# ── the scenarios ──
def scenario_oneshot(c: Checks, cmd, model, base, keys, data, home, proj) -> None:
    print("1 · aurel -p --json (key scope «tasks»)")
    model.add({"tool_calls": [{"name": "ws_tools", "arguments": {"connection": "e2eshop"}}]},
              {"tool_calls": [{"name": "ws__e2eshop__e2e_orders", "arguments": {"max": 2}}]},
              {"tool_calls": [{"name": "ws__e2eshop__e2e_message", "arguments": {"to": "c-7", "text": "Your order 100 has shipped"}}]},
              {"tool_calls": [{"name": "ws__e2eshop__e2e_refund", "arguments": {"order": 101}}]},
              {"text": "Orders read; the message and the refund wait for your ✅."})
    start = len(model.requests)
    code, evs = oneshot(cmd, aurel_env(home, model, base, keys["tasks"]), proj, "check the shop orders and message c-7")
    c.ok(code == 0, "aurel exited 0", f"exit {code}")
    first = model.requests[start]["body"] if len(model.requests) > start else {}
    system = " ".join(str(m.get("content")) for m in first.get("messages", []) if m.get("role") == "system")
    c.ok("e2eshop" in system and "ws_tools" in wire_tools(model.requests[start]), "connection index in the system prompt + ws_tools offered")
    later = model.requests[start + 2] if len(model.requests) > start + 2 else {"body": {}}
    c.ok({"ws__e2eshop__e2e_orders", "ws__e2eshop__e2e_message"} <= wire_tools(later), "e2eshop tools loaded and offered to the model")
    ends = [e for e in evs if e["type"] == "tool_end"]
    c.ok([e["ok"] for e in ends] == [True] * 4, "all four tool calls answered", str(ends))
    shown = tool_texts(model, start)
    orders = next((t for t in shown if '"orders"' in t), "")
    c.ok('"id": 100' in orders and CARD not in orders and "1111" in orders, "read tool ran; the card number came back masked", orders[:200])
    drafts = [e for e in ends if "✅ draft #" in e["summary"]]
    c.ok(len(drafts) == 2, "send + money tools became ✅ drafts", str([e["summary"] for e in ends]))
    c.ok(any("NOTHING has been sent" in t for t in shown), "the model was told nothing was sent")
    c.ok(sent(data) == [], "the fake shop received nothing", str(sent(data)))
    result = evs[-1] if evs else {}
    c.ok(result.get("type") == "result" and "✅" in result.get("text", ""), "final result line")


def scenario_readonly(c: Checks, cmd, model, base, keys, data, home, proj) -> None:
    print("2 · aurel -p --json (key scope «read»)")
    model.add({"tool_calls": [{"name": "ws__e2eshop__e2e_orders", "arguments": {}}]},
              {"tool_calls": [{"name": "ws__e2eshop__e2e_message", "arguments": {"to": "c-7", "text": "hi"}}]},
              {"text": "I can only look."})
    start = len(model.requests)
    code, evs = oneshot(cmd, aurel_env(home, model, base, keys["read"]), proj, "message c-7")
    ends = [e for e in evs if e["type"] == "tool_end"]
    c.ok(code == 0 and [e["ok"] for e in ends] == [True, False], "read runs (tool called by name, loaded on the fly), send refused",
         str(ends))
    c.ok(any("read-only" in t for t in tool_texts(model, start)), "the refusal reason reached the model")
    c.ok(sent(data) == [], "still nothing sent")


def scenario_repl(c: Checks, cmd, model, base, keys, data, home, proj) -> None:
    print("3 · interactive aurel + the owner's ✅ in the panel")
    owner = Owner(base)
    for a in owner.pending():                              # drafts of scenario 1: decline them, the REPL makes its own
        owner.act(a, "cancel")
    model.add({"tool_calls": [{"name": "ws_tools", "arguments": {"connection": "e2eshop"}}]},
              {"tool_calls": [{"name": "ws__e2eshop__e2e_message", "arguments": {"to": "c-9", "text": "Thanks for your order!"}}]},
              {"tool_calls": [{"name": "ws__e2eshop__e2e_refund", "arguments": {"order": 102}}]},
              {"text": "Both wait for your ✅ in the workspace."})
    t = Terminal(cmd, aurel_env(home, model, base, keys["tasks"]), proj)
    c.ok("workspace:" in t.screen and "tools in" in t.screen, "banner shows the workspace tools", t.screen[-400:])
    out = t.type("thank c-9 and refund order 102", 4.0)
    c.ok(out.count("✅ draft #") >= 2, "send + refund became ✅ drafts in the REPL", out[-600:])
    out = t.type("/tools")
    c.ok("ws.e2eshop.e2e_message" in out and "ws.e2eshop.e2e_orders" in out, "/tools lists the connection's tools", out[-600:])
    out = t.type("/approvals", 2.0)
    c.ok(out.count("made in this conversation, waits for ✅") == 2, "/approvals: both drafts wait", out[-600:])
    pend = owner.pending()
    msg = next((a for a in pend if a["tool"] == "e2e_message"), None)
    ref = next((a for a in pend if a["tool"] == "e2e_refund"), None)
    c.ok(bool(msg and ref), "the owner sees both drafts in the panel", str([a["tool"] for a in pend]))
    if msg and ref:
        c.ok(owner.act(msg, "confirm").get("ok") is True, "owner approved the message (panel ✅)")
        c.ok(owner.act(ref, "cancel").get("ok") is True, "owner declined the refund")
    c.ok(sent(data) == [{"to": "c-9", "text": "Thanks for your order!"}], "the shop got exactly the approved message, no refund",
         str(sent(data)))
    out = t.type("/approvals", 2.0)
    c.ok(out.count("no longer waiting") == 2 and "No drafts" not in out, "/approvals: both no longer waiting", out[-600:])
    code = t.quit()
    c.ok(code == 0, "Ctrl+D quits with exit 0", f"exit {code}")


def scenario_ws_commands(c: Checks, cmd, model, base, keys, data, home, proj) -> None:
    print("4 · the workspace commands (aurel ws, workflows, routines, connections, db, logs, credit, approvals) on the real API")
    for scope in ("tasks", "read"):
        env = aurel_env(home, model, base, keys[scope])
        for name, want in (("ws", "Workspace «"), ("workflows", "show ID"), ("routines", "routines"), ("connections", "e2eshop"),
                           ("db", "Rows: db TABLE"), ("logs", "problem(s)"), ("credit", ""), ("approvals", "")):
            r = subprocess.run(cmd + [name], env=env, cwd=proj, capture_output=True, text=True, timeout=60)
            out = r.stdout + r.stderr
            if os.environ.get("AUREL_E2E_SHOW"):
                print("    " + out.rstrip().replace("\n", "\n    "))
            c.ok(r.returncode == 0 and "Traceback" not in out and "✗" not in out and want in out,
                 f"aurel {name} ({scope} key)", out[-500:])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--farm", default=os.environ.get("BOTS_FARM") or str(REPO.parent / "bots_farm"))
    ap.add_argument("--farm-python", default="", help="default: $FARM_PYTHON, <farm>/.venv, the PY= of <farm>/farm, this Python")
    ap.add_argument("--aurel", default=f"{shlex.quote(sys.executable)} -m aurel", help="the aurel command to test (e.g. «aurel» = installed)")
    ap.add_argument("--keep", action="store_true", help="keep the temp folder (workspace data + log)")
    a = ap.parse_args()
    farm = Path(a.farm).expanduser()
    if not (farm / "apitools.py").exists():
        print(f"bots_farm not found at {farm} (--farm PATH or BOTS_FARM=…)")
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="aurel-e2e-"))
    data, home, proj = tmp / "farm", tmp / "home", tmp / "project"
    for p in (data, home, proj):
        p.mkdir()
    cmd = shlex.split(a.aurel)
    c, model, proc = Checks(), FakeModel(), None
    try:
        proc, base, keys = start_farm(farm, a.farm_python or farm_python(farm), data)
        print(f"workspace {base} · fake model {model.url} · aurel = {a.aurel}")
        for scenario in (scenario_oneshot, scenario_readonly, scenario_repl, scenario_ws_commands):
            scenario(c, cmd, model, base, keys, data, home, proj)
    finally:
        model.close()
        if proc:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if a.keep or c.bad:
            print(f"kept: {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)
    print("E2E: all checks passed" if not c.bad else f"E2E: {c.bad} check(s) FAILED")
    return 1 if c.bad else 0


if __name__ == "__main__":
    sys.exit(main())
