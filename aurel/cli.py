#!/usr/bin/env python3
"""aurel — control your Aurel workspace (AI Agents Farm) from the terminal, from Claude Code or from any agent harness.

One file, Python 3.8+, no packages. Keys never go into shell history or the browser: `aurel login` pairs with the workspace
(or asks for a pasted key, hidden) and keeps them in the macOS Keychain (elsewhere: ~/.aurel/config.json, mode 600).

  aurel login [URL] [--name NAME]     connect a workspace: shows a code, you approve it in the panel (the browser opens),
                                      the key comes back to this terminal only · --key: paste a key instead (no browser there)
  aurel logout [NAME]                 forget a workspace (and its key) on this computer
  aurel use NAME · aurel workspaces   switch between connected workspaces
  aurel status                        the workspace, the key, agents, connections
  aurel setup export [FILE]           the whole setup as JSON (business, models, agents, access, hand-offs, routines) + options
  aurel setup plan FILE               what would change + problems — nothing is written
  aurel setup apply FILE [--yes]      plan → ask → apply (a backup is kept) · aurel setup undo ID · aurel setup backups
  aurel agents · aurel models         lists
  aurel task "TEXT" [--agent A] [--wait 60]     give an agent a job
  aurel chat [AGENT]                  talk to an agent (empty line = quit)
  aurel approvals                     drafts waiting for approval (approve them in the chat app or Telegram)
  aurel governance [--agent A] [--all]  who decides what: the workspace's controls + what every tool does (runs · approval · blocked)
  aurel governance connections [--agent A] · aurel governance set AGENT CONNECTOR level=… · aurel iam
                                      (with the full aurel package) per-connection policies, change one, agent identities
  aurel workflows · aurel run ID ['{"input":…}'] [--test]
  aurel rag [bases | "QUERY" | ask "Q" | add FILE | guide | mcp] [-c COLL] [-k N] [--json]
  aurel api GET|POST|PUT PATH ['JSON']  any Workspace API call (/v1/…)
  aurel mcp                           how to add this workspace as an MCP server to Claude Code / Claude Desktop
  aurel do "GOAL" [--yes]             a small local agent: uses your AI key (OPENROUTER_API_KEY / OPENAI_API_KEY / Ollama),
                                      can call the workspace API, read files and — after you say yes — write files and run commands
                                      (--yes skips the question only for setup apply and file writes inside this folder;
                                      shell commands and writes anywhere else always ask)
Env: AUREL_URL + AUREL_KEY override the saved workspace (CI, containers).
"""
from __future__ import annotations

import getpass
import json
import os
import platform
import shlex
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

VERSION = "0.5.0"
HOME = Path(os.environ.get("AUREL_HOME") or Path.home() / ".aurel")
CFG = HOME / "config.json"
MAC = platform.system() == "Darwin"


# ───────────────────────────── config + keys ─────────────────────────────

def cfg() -> dict:
    try:
        return json.loads(CFG.read_text())
    except Exception:
        return {"current": "", "workspaces": {}}


def save_cfg(c: dict) -> None:
    HOME.mkdir(mode=0o700, exist_ok=True)
    CFG.write_text(json.dumps(c, indent=1))
    os.chmod(CFG, 0o600)


def key_set(name: str, key: str) -> None:
    if MAC:
        subprocess.run(["security", "add-generic-password", "-U", "-s", f"aurel-{name}", "-a", "aurel", "-w", key], check=True, capture_output=True)
        return
    c = cfg()
    c["workspaces"].setdefault(name, {})["key"] = key
    save_cfg(c)


def key_del(name: str) -> None:
    if MAC:
        subprocess.run(["security", "delete-generic-password", "-s", f"aurel-{name}", "-a", "aurel"], capture_output=True)
    c = cfg()
    (c["workspaces"].get(name) or {}).pop("key", None)
    save_cfg(c)


def key_get(name: str) -> str:
    if MAC:
        r = subprocess.run(["security", "find-generic-password", "-s", f"aurel-{name}", "-w"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    return (cfg()["workspaces"].get(name) or {}).get("key", "")


def current() -> tuple:
    if os.environ.get("AUREL_URL") and os.environ.get("AUREL_KEY"):
        return os.environ["AUREL_URL"].rstrip("/"), os.environ["AUREL_KEY"], "env"
    c = cfg()
    n = c.get("current") or ""
    w = c["workspaces"].get(n)
    if not w:
        die("No workspace yet. Run: aurel login https://<your-workspace>.ai-agents-farm.de")
    k = key_get(n)
    if not k:
        die(f"No key for «{n}». Run: aurel login {w['url']} --name {n}")
    return w["url"], k, n


def _pretty(text: str) -> str:
    """An agent's Markdown answer formatted for a terminal (the installed package); the single-file copy prints it as it is."""
    try:
        from .harness import markdown
    except ImportError:
        return text
    return markdown.for_terminal(text)


def die(msg: str, code: int = 1) -> None:
    print(msg, file=sys.stderr)
    sys.exit(code)


# ───────────────────────────── HTTP ─────────────────────────────

class ApiError(Exception):
    def __init__(self, status: int, detail):
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


def ssl_context():
    """TLS context for private VPN / corporate CA setups via AUREL_CA_BUNDLE (or SSL_CERT_FILE); None = system default."""
    ca = os.environ.get("AUREL_CA_BUNDLE") or os.environ.get("SSL_CERT_FILE") or ""
    if not ca:
        return None
    if not Path(ca).is_file():
        raise ApiError(0, f"AUREL_CA_BUNDLE file not found: {ca}")
    return ssl.create_default_context(cafile=ca)


def call(method: str, path: str, body=None, timeout: int = 120, url: str = "", key: str = ""):
    if not url:
        url, key, _ = current()
    data = json.dumps(body).encode() if body is not None else None
    ctx = ssl_context() if url.startswith("https://") else None
    for attempt in range(4):                       # 429 / 502-504 → wait and try again; anything else is reported as is
        hdr = {"Content-Type": "application/json", "User-Agent": f"aurel-cli/{VERSION}"}
        if key:
            hdr["Authorization"] = "Bearer " + key
        req = urllib.request.Request(url + path, method=method, data=data, headers=hdr)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                raw = r.read()
                ct = r.headers.get("content-type", "")
                return json.loads(raw or b"{}") if "json" in ct else raw.decode(errors="replace")
        except urllib.error.HTTPError as e:
            txt = e.read().decode(errors="replace")
            try:
                detail = json.loads(txt).get("detail", txt)
            except Exception:
                detail = txt[:800]
            if e.code in (429, 502, 503, 504) and attempt < 3 and method == "GET" or e.code == 429 and attempt < 3:
                time.sleep(2 ** attempt * 2)
                continue
            raise ApiError(e.code, detail)
        except urllib.error.URLError as e:
            if attempt < 2:
                time.sleep(2)
                continue
            raise ApiError(0, f"can't reach {url}: {e.reason}")
    raise ApiError(0, "gave up")


def show(x) -> None:
    print(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, indent=1))


# ───────────────────────────── commands ─────────────────────────────

ACCESS = {"tasks": "Use agents and tools", "manage": "Also change setup", "read": "Read only", "chat": "Customer chat only"}


def _device() -> str:
    n = platform.node() or "a computer"
    return (n[:-6] if n.endswith(".local") else n)[:60]


def _browser_ok() -> bool:
    if os.environ.get("AUREL_NO_BROWSER") or os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False
    return MAC or os.name == "nt" or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _save_login(url: str, name: str, key: str, me: dict) -> None:
    key_set(name, key)
    c = cfg()
    c["workspaces"].setdefault(name, {})["url"] = url
    c["current"] = name
    save_cfg(c)
    k = me["key"] if isinstance(me.get("key"), dict) else me
    sc = k.get("scope") or me.get("scope") or "?"
    caps = " + " + ", ".join(k.get("caps") or []) if k.get("caps") else ""
    print(f"✓ Connected «{name}» ({url}) · access: {ACCESS.get(sc, sc)} ({sc}{caps})")


def _login_key(url: str, name: str) -> None:
    """Paste a key made in the panel — for computers without a browser, or workspaces without pairing."""
    print(f"Make a key: open {url}/#/cli → «No browser on that computer? Make a key to paste» →")
    print("pick «Use agents and tools» (or «Also change setup» to let aurel change agents and workflows) → Make the key.")
    key = getpass.getpass("Paste the key (hidden): ").strip()
    try:
        me = call("GET", "/v1", url=url, key=key)
    except ApiError as e:
        die(f"✗ The workspace didn't accept this key — {e}")
    _save_login(url, name, key, me)


def _login_pair(url: str, name: str, a: list) -> bool:
    """Device pairing like `gh auth login`: a code here, approve in the panel, the key comes back to this terminal only.
    False → the workspace is too old for pairing (paste a key instead)."""
    try:
        p = call("POST", "/v1/cli/pair", {"device": opt(a, "--device") or _device()}, url=url, key="")
    except ApiError as e:
        if e.status in (404, 405):
            return False
        die(f"✗ Couldn't start the sign-in — {e}")
    print(f"Your code: {p['code']}")
    print(f"Approve it in your workspace: {p['verify_url']}")
    if "--no-browser" not in a and _browser_ok():
        import webbrowser
        try:
            webbrowser.open(p["verify_url"])
            print("(the browser is open — check the code matches and approve)")
        except Exception:
            pass
    print(f"No browser here? Open {p['enter_url']} on any device and type the code. Waiting… (Ctrl+C to stop)")
    end = time.time() + int(p.get("expires_in") or 600)
    wait = max(1, int(p.get("interval") or 3))
    while time.time() < end:
        time.sleep(wait)
        try:
            r = call("POST", "/v1/cli/pair/poll", {"poll_token": p["poll_token"]}, url=url, key="")
        except ApiError as e:
            if e.status == 0:                         # the network blinked — keep waiting
                continue
            die(f"✗ Sign-in stopped — {e}")
        st = r.get("status")
        if st == "ok":
            _save_login(r.get("url") or url, name, r["key"], r)
            return True
        if st == "denied":
            die("✗ Refused in the panel. Nothing was saved.")
        if st in ("expired", "used"):
            die("✗ This code ended. Run aurel login again.")
    die("✗ The code ended (10 minutes). Run aurel login again.")
    return True


def c_login(a: list) -> None:
    url = next((x for x in a if x.startswith("http")), "") or input("Workspace address (https://…): ").strip()
    url = url.rstrip("/")
    if not url.startswith(("https://", "http://")):
        die("The address starts with https:// — for example https://acme.ai-agents-farm.de")
    name = opt(a, "--name") or url.split("//")[-1].split(".")[0]
    if "--key" in a or not _login_pair(url, name, a):
        _login_key(url, name)


def c_logout(a: list) -> None:
    """Forget a workspace on this computer (its key here). The key itself stays valid until it is switched off in the panel."""
    c = cfg()
    n = a[0] if a else c.get("current") or ""
    w = c["workspaces"].get(n)
    if not w:
        die(f"Nothing to log out of. Known: {', '.join(c['workspaces']) or 'none'}")
    key_del(n)
    c = cfg()
    c["workspaces"].pop(n, None)
    if c.get("current") == n:
        c["current"] = next(iter(c["workspaces"]), "")
    save_cfg(c)
    print(f"✓ Logged out of «{n}» on this computer. To switch its key off for good: {w.get('url')}/#/api"
          + (f" · now using «{c['current']}»" if c["current"] else ""))


def c_status(a: list) -> None:
    url, _, n = current()
    me = call("GET", "/v1")
    s = call("GET", "/v1/setup")
    conns = s["options"]["connections"]
    print(f"Workspace «{n}» · {url}")
    print(f"Key: {json.dumps(me.get('key') or {k: me.get(k) for k in ('scope', 'name') if k in me}, ensure_ascii=False)}")
    print(f"Agents: {', '.join(x['name'] + ('' if x['on'] else ' (off)') for x in s['agents'])}")
    print(f"Connected: {', '.join(c['name'] for c in conns if c['connected'] and not c['builtin']) or 'nothing yet'}")
    print(f"Agents' model: {s['models'].get('agents_default') or 'automatic'}")


def c_setup(a: list) -> None:
    sub = a[0] if a else "export"
    if sub == "export":
        s = call("GET", "/v1/setup")
        out = json.dumps(s, ensure_ascii=False, indent=1)
        if len(a) > 1:
            Path(a[1]).write_text(out)
            print(f"✓ Saved to {a[1]} — edit it, then: aurel setup plan {a[1]}")
        else:
            print(out)
    elif sub in ("plan", "apply"):
        if len(a) < 2:
            die(f"aurel setup {sub} FILE")
        try:
            spec = json.loads(Path(a[1]).read_text())
        except (OSError, ValueError) as e:
            die(f"✗ can't read {a[1]}: {e}")
        spec.pop("options", None)
        p = call("POST", "/v1/setup/plan", {"setup": spec})
        for w in p["warnings"]:
            print("⚠", w)
        for e in p["errors"]:
            print("✗", e)
        for c in p["changes"]:
            print("•", c["kind"], c["target"], c["action"], " ".join(f"{k}={v}" for k, v in c.items() if k not in ("kind", "target", "action")))
        print(p["summary"])
        if sub == "plan" or not p["ok"] or not p["changes"]:
            sys.exit(0 if p["ok"] else 2)
        if "--yes" not in a and input("Apply these changes? [y/N] ").strip().lower() not in ("y", "yes"):
            die("Nothing changed.", 0)
        r = call("POST", "/v1/setup/apply", {"setup": spec, "confirm": True})
        for x in r.get("results", []):
            print("✓" if x["ok"] else "✗", x["kind"], x["target"], x.get("error", ""))
        print(r["summary"])
    elif sub == "backups":
        show(call("GET", "/v1/setup/backups"))
    elif sub == "undo":
        show(call("POST", "/v1/setup/undo", {"backup": a[1] if len(a) > 1 else ""}))
    else:
        die("aurel setup export|plan|apply|backups|undo")


def _val(v: str):
    """key=value on the command line: JSON when it parses (true, ["a","b"], {"mode":"none"}), else the text; a,b,c → a list."""
    try:
        return json.loads(v)
    except ValueError:
        return [x.strip() for x in v.split(",") if x.strip()] if "," in v else v


def c_agents(a: list) -> None:
    """aurel agents                                   list
       aurel agents show NAME                         one agent's full setup (JSON)
       aurel agents new NAME title="…" instructions="…" [connectors=notes,email] [icon=receipt]
       aurel agents set NAME key=value …              title, instructions, connectors, tools, label, icon, modes, usual_task, groups, rag, calls
       aurel agents calls NAME all|groups|none|isolated|NAME1,NAME2 [--closed | --open]
       aurel agents boss on|off [DEFAULT_AGENT]       the team lead on or off (off: chats that name no agent go to DEFAULT_AGENT)"""
    sub = a[0] if a else ""
    if sub == "show" and len(a) > 1:
        return show(call("GET", f"/v1/agents/{a[1]}/setup"))
    if sub in ("new", "set") and len(a) > 1:
        body = {}
        for kv in a[2:]:
            if "=" not in kv:
                die(f"«{kv}»: use key=value")
            k, v = kv.split("=", 1)
            body[k] = _val(v) if k in ("connectors", "tools", "modes", "groups", "rag", "calls", "strict", "owner_only") else v
        r = call("POST", "/v1/agents", {"name": a[1], **body}) if sub == "new" else call("PATCH", f"/v1/agents/{a[1]}", body)
        print(f"{r['name']} ({r.get('code') or ''}): {', '.join(r.get('changed') or []) or 'nothing changed'}")
        return
    if sub == "calls" and len(a) > 2:
        m = a[2]
        body = {"mode": m} if m in ("all", "groups", "none", "isolated") else {"mode": "list", "names": [x for x in m.split(",") if x]}
        if "--closed" in a or "--open" in a:
            body["closed"] = "--closed" in a
        r = call("PATCH", f"/v1/agents/{a[1]}", {"calls": body})
        c = r["calls"]
        print(f"{r['name']}: calls {', '.join(c['may_call']) or 'nobody'} · called by {', '.join(c['called_by']) or 'nobody'}{' · isolated' if c['isolated'] else ''}")
        return
    if sub == "boss" and len(a) > 1:
        r = call("POST", "/v1/team/boss", {"boss": a[1] == "on", **({"default_agent": a[2]} if len(a) > 2 else {})})
        print(f"boss {'on' if r['boss'] else 'off'} · answers: {r['answers']}")
        return
    if sub:
        die(c_agents.__doc__)
    try:
        items = (call("GET", "/v1/agents") or {}).get("agents") or []
    except ApiError as e:
        if e.status not in (404, 405):
            raise
        items = (call("GET", "/v1/setup") or {}).get("agents") or []
    for x in items:
        if "kind" in x:
            print(f"{x['name']:<14} {x['kind']:<7} {'on ' if x.get('on', True) else 'off'} {x.get('model') or 'automatic':<40} {x.get('title') or ''}")
        else:
            busy = f"busy ({x.get('running_tasks')})" if x.get("busy") else "free"
            print(f"{'*' if x.get('default') else ' '}{x['name']:<14} {busy:<9} {x.get('runs_today') or 0:>3} today  {x.get('title') or ''}")


def c_models(a: list) -> None:
    s = call("GET", "/v1/setup")
    for m in s["options"]["models"]:
        print(f"{m['id']:<55} {m['group']:<18} {m['label']}")
    print(f"\nAgents use: {s['models'].get('agents_default') or 'automatic'}")


def c_task(a: list) -> None:
    skip = set()
    for flag in ("--agent", "--wait"):
        if flag in a:
            idx = a.index(flag)
            skip.add(idx)
            if idx + 1 < len(a):
                skip.add(idx + 1)
    text = " ".join(x for i, x in enumerate(a) if i not in skip and not x.startswith("--")).strip()
    if not text:
        die('aurel task "TEXT" [--agent A] [--wait 60]')
    wait_raw = opt(a, "--wait") or "60"
    try:
        wait = int(wait_raw)
    except ValueError:
        die(f"✗ --wait must be a number: {wait_raw}")
    r = call("POST", "/v1/tasks", {"text": text, "agent": opt(a, "--agent") or None, "wait": wait}, timeout=200)
    print(_pretty(str(r.get("result") or r.get("answer") or json.dumps(r, ensure_ascii=False, indent=1))))


def c_chat(a: list) -> None:
    agent = a[0] if a else None
    session = None
    print(f"Chat with {agent or 'the default agent'} — empty line to quit.")
    while True:
        try:
            t = input("you › ").strip()
        except EOFError:
            break
        if not t:
            break
        r = call("POST", "/v1/chat", {"text": t, "agent": agent, "session": session, "wait": 90}, timeout=200)
        session = r.get("session") or session
        print(f"{r.get('agent') or agent or 'agent'} › " + _pretty(str(r.get('reply') or r.get('answer') or r.get('result') or json.dumps(r, ensure_ascii=False))))


def c_mcp(a: list) -> None:
    url, _, n = current()
    print(f"""Claude Code (one line, the key stays in your shell only while it runs):
  claude mcp add --transport http aurel-{n} {url}/v1/mcp --header "Authorization: Bearer $(aurel key)"
  claude mcp add --transport http aurel-rag {url}/v1/rag/mcp --header "Authorization: Bearer $(aurel key)"

Claude Desktop / any MCP client (Settings → Connectors / mcp.json):
  {{"mcpServers": {{"aurel-{n}": {{"type": "http", "url": "{url}/v1/mcp", "headers": {{"Authorization": "Bearer <your key>"}}}}}}}}

Tools then include setup_get · setup_plan · setup_apply · setup_undo · list_agents · give_task · chat_with_agent · run_workflow · rag_bases · rag_search.""")


def c_rag(a: list) -> None:
    coll = opt(a, "-c") or opt(a, "--collection") or "farm"
    k_str = opt(a, "-k") or "5"
    as_json = "--json" in a
    clean = []
    i = 0
    while i < len(a):
        if a[i] in ("-c", "--collection", "-k", "--title", "--ref", "--out") and i + 1 < len(a):
            i += 2
        elif a[i] == "--json":
            i += 1
        else:
            clean.append(a[i])
            i += 1
    cmd = clean[0] if clean else "bases"
    if cmd == "bases":
        d = call("GET", "/v1/rag")
        if as_json:
            return show(d)
        for c in d.get("collections") or []:
            print(f"{c['name']:<18} {c.get('docs', 0):>4} docs  {c.get('chunks', 0):>5} chunks  {c.get('title') or ''}  {c.get('about') or ''}".rstrip())
        return
    if cmd == "guide":
        url, _, _ = current()
        req = urllib.request.Request(f"{url}/v1/rag.md")
        with urllib.request.urlopen(req, context=_ssl_ctx(), timeout=20) as resp:
            txt = resp.read().decode("utf-8", "replace")
        out_f = opt(a, "--out")
        if out_f:
            Path(out_f).write_text(txt, encoding="utf-8")
            print(f"Saved {out_f} ({len(txt)} chars)")
        else:
            print(txt, end="" if txt.endswith("\n") else "\n")
        return
    if cmd == "mcp":
        for line in sys.stdin:
            s = line.strip()
            if not s:
                continue
            try:
                msg = json.loads(s)
            except Exception:
                sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n")
                sys.stdout.flush()
                continue
            if isinstance(msg, dict) and msg.get("method") == "tools/call" and coll:
                args = (msg.get("params") or {}).get("arguments")
                if isinstance(args, dict) and not args.get("collection"):
                    args["collection"] = coll
            if isinstance(msg, dict) and str(msg.get("method") or "").startswith("notifications/"):
                continue
            r = call("POST", "/v1/rag/mcp", msg, timeout=60)
            if r:
                sys.stdout.write(json.dumps(r, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        return
    if cmd == "ask":
        q = " ".join(clean[1:]).strip() or die('aurel rag ask "QUESTION" [-c COLL]')
        d = call("POST", "/v1/rag/answer", {"query": q, "collection": coll}, timeout=90)
        if as_json:
            return show(d)
        print("No passage matched strongly enough." if d.get("refused") else (d.get("answer") or d.get("error") or ""))
        for u in d.get("used") or []:
            print(f"  [{u.get('n')}] {u.get('title') or u.get('ref')} ({round((u.get('match') or 0) * 100)}%)")
        return
    if cmd == "add":
        src = clean[1] if len(clean) > 1 else die("aurel rag add FILE|- [-c COLL] [--title T] [--ref R]")
        text = sys.stdin.read() if src == "-" else Path(src).read_text(encoding="utf-8")
        title = opt(a, "--title") or ("" if src == "-" else Path(src).stem)
        ref = opt(a, "--ref") or ""
        d = call("POST", "/v1/rag/docs", {"collection": coll, "title": title, "text": text, "ref": ref}, timeout=60)
        return show(d) if as_json else print(f"Indexed into {coll}: {d.get('chunks', 0)} chunks (doc #{d.get('doc')})")
    q = " ".join(clean[1:] if cmd == "search" else clean).strip() or die('aurel rag "QUERY" [-c COLL]')
    d = call("POST", "/v1/rag/search", {"query": q, "collection": coll, "k": int(k_str)}, timeout=60)
    if as_json:
        return show(d)
    print(f"{d.get('collection')} · {d.get('verdict')} · {len(d.get('results') or [])} results · {d.get('ms', 0)} ms")
    for h in d.get("results") or []:
        print(f"  #{h.get('rank')}  {round((h.get('match') or 0) * 100):>3}%  {h.get('title') or h.get('ref')}")
        print("       " + " ".join(str(h.get("text") or "").split())[:180])


def c_key(a: list) -> None:
    print(current()[1])


def c_workspaces(a: list) -> None:
    c = cfg()
    for n, w in c["workspaces"].items():
        print(("* " if n == c.get("current") else "  ") + f"{n:<16} {w.get('url')}")


def c_use(a: list) -> None:
    c = cfg()
    if not a or a[0] not in c["workspaces"]:
        die(f"Known: {', '.join(c['workspaces']) or 'none'}")
    c["current"] = a[0]
    save_cfg(c)
    print(f"✓ Using «{a[0]}»")


def c_api(a: list) -> None:
    if len(a) < 2:
        die("aurel api GET|POST|PUT /v1/... ['JSON']")
    body = None
    if len(a) > 2:
        try:
            body = json.loads(a[2])
        except ValueError as e:
            die(f"✗ invalid JSON body: {e}")
    show(call(a[0].upper(), a[1], body))


def c_workflows(a: list) -> None:
    for w in call("GET", "/v1/workflows").get("workflows", []):
        print(f"#{w['id']:<5} {w.get('status', ''):<4} {w['title']}")


def c_run(a: list) -> None:
    if not a:
        die("aurel run ID ['{\"input\":…}'] [--test]")
    body = {}
    if len(a) > 1 and a[1].startswith("{"):
        try:
            body = json.loads(a[1])
        except ValueError as e:
            die(f"✗ invalid JSON body: {e}")
    body.setdefault("wait", True)
    if "--test" in a:
        body["test"] = True
    show(call("POST", f"/v1/workflows/{a[0]}/run", body, timeout=90))


def c_approvals(a: list) -> None:
    show(call("GET", "/v1/approvals"))


def c_governance(a: list) -> None:
    """GET /v1/governance — the controls (EU AI Act, NIST AI RMF, ISO/IEC 42001, OWASP LLM Top 10) and the tool verdicts."""
    ag = opt(a, "--agent")
    d = call("GET", "/v1/governance" + (f"?agent={ag}" if ag else ""))
    print(f"Governance — score {d.get('score')}/100" + ("   [ON SAFETY HOLD]" if d.get("held") else ""))
    for c in d.get("controls") or []:
        print(f"  {dict(ok='✓', warn='!', bad='✗').get(c.get('status'), '·')} {c.get('title')}" + (f" — {c.get('detail')}" if c.get("status") != "ok" else ""))
    mark = {"runs": "·", "auto": "*", "approval": "!", "blocked": "✗"}
    for v in ("blocked", "approval", "auto") + (("runs",) if "--all" in a else ()):
        rows = [t for t in d.get("tools") or [] if t.get("verdict") == v]
        if rows:
            print(f"\n{mark[v]} {v} ({len(rows)}):")
            for t in rows:
                own = " ◆ own rule" if t.get("agent_rule") not in (None, "", "inherit") else ""
                print(f"   {t.get('connector')}.{t.get('tool'):<28} {t.get('why', '')}{own}")
    print("\n" + str(d.get("key") or ""))


# ───────────────────────────── aurel do: a small local agent ─────────────────────────────

def _ai_endpoint() -> tuple:
    if os.environ.get("AUREL_AI_URL"):
        return os.environ["AUREL_AI_URL"].rstrip("/"), os.environ.get("AUREL_AI_KEY", ""), os.environ.get("AUREL_MODEL", "")
    if os.environ.get("OPENROUTER_API_KEY"):
        return "https://openrouter.ai/api/v1", os.environ["OPENROUTER_API_KEY"], os.environ.get("AUREL_MODEL", "anthropic/claude-sonnet-4.5")
    if os.environ.get("OPENAI_API_KEY"):
        return "https://api.openai.com/v1", os.environ["OPENAI_API_KEY"], os.environ.get("AUREL_MODEL", "gpt-4.1-mini")
    return "http://127.0.0.1:11434/v1", "", os.environ.get("AUREL_MODEL", "qwen3:8b")     # Ollama on this computer


TOOLS = [
    {"name": "workspace_api", "description": "Call the Aurel Workspace API. GET /v1/setup first to learn the workspace. Setup changes: POST /v1/setup/plan, then /v1/setup/apply with confirm=true.",
     "parameters": {"type": "object", "required": ["method", "path"], "properties": {"method": {"type": "string", "enum": ["GET", "POST", "PUT"]}, "path": {"type": "string"}, "body": {"type": "object"}}}},
    {"name": "read_file", "description": "Read a text file on this computer.", "parameters": {"type": "object", "required": ["path"], "properties": {"path": {"type": "string"}}}},
    {"name": "list_dir", "description": "List a folder.", "parameters": {"type": "object", "required": ["path"], "properties": {"path": {"type": "string"}}}},
    {"name": "write_file", "description": "Write a text file (the person confirms).", "parameters": {"type": "object", "required": ["path", "content"], "properties": {"path": {"type": "string"}, "content": {"type": "string"}}}},
    {"name": "shell", "description": "Run a shell command (the person confirms every command).", "parameters": {"type": "object", "required": ["command"], "properties": {"command": {"type": "string"}}}},
]


def _ok(what: str, yes: bool) -> bool:
    if yes:
        return True
    try:
        return input(f"\n  ⚠ {what}\n  Allow? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:                # no terminal (CI, a pipe): nobody can say yes
        return False


def _inside_cwd(path: str) -> bool:
    """A write --yes may auto-confirm: under the current folder (symlinks and .. resolved), never inside .git (hooks run code)."""
    try:
        cwd = Path.cwd().resolve()
        p = Path(path).expanduser()
        p = (p if p.is_absolute() else cwd / p).resolve()
        rel = p.relative_to(cwd)
    except (ValueError, OSError, RuntimeError):
        return False
    return bool(rel.parts) and ".git" not in rel.parts


def _tool(name: str, args: dict, yes: bool) -> str:
    try:
        if name == "workspace_api":
            m, path = str(args.get("method", "GET")).upper(), str(args.get("path", ""))
            # Governance: reads run; tool calls run (the workspace itself turns anything risky into an approval draft for the owner) and so does a
            # setup PLAN (nothing is written); every other change to the workspace asks the person first (--yes: setup apply only, as before)
            if m != "GET" and not path.startswith(("/v1/tools/", "/v1/setup/plan", "/v1/workflows/check")) and \
                    not _ok(f"{m} {path} — change the workspace", yes and path.startswith("/v1/setup/apply")):
                return "the person said no"
            return json.dumps(call(m, str(args["path"]), args.get("body")), ensure_ascii=False)[:20000]
        if name == "read_file":
            return Path(args["path"]).expanduser().read_text(errors="replace")[:20000]
        if name == "list_dir":
            return "\n".join(sorted(p.name + ("/" if p.is_dir() else "") for p in Path(args["path"]).expanduser().iterdir())[:400])
        if name == "write_file":
            if not _ok(f"write {args['path']} ({len(args['content'])} chars)", yes and _inside_cwd(str(args["path"]))):
                return "the person said no"
            Path(args["path"]).expanduser().write_text(args["content"])
            return "written"
        if name == "shell":
            if not _ok(f"run: {args['command']}", False):      # --yes never auto-runs a command: untrusted text can steer the AI
                return "the person said no"
            r = subprocess.run(args["command"], shell=True, capture_output=True, text=True, timeout=300)
            return (r.stdout + r.stderr)[-12000:] + f"\n(exit {r.returncode})"
    except ApiError as e:
        return f"API error {e}"
    except Exception as e:
        return f"error: {e}"
    return "unknown tool"


def c_do(a: list) -> None:
    yes = "--yes" in a
    goal = " ".join(x for x in a if x != "--yes")
    if not goal:
        die('aurel do "what to do"')
    base, key, model = _ai_endpoint()
    msgs = [{"role": "system", "content": "You are aurel, a careful assistant that sets up and runs the person's Aurel AI-agents workspace and helps on their computer. "
             "Read before you change. For workspace setup: GET /v1/setup, write the smallest setup, POST /v1/setup/plan, explain the changes, then apply. "
             "Never ask for or print API keys or passwords. Finish with a short summary."},
            {"role": "user", "content": goal}]
    tools = [{"type": "function", "function": t} for t in TOOLS]
    for _ in range(30):
        req = urllib.request.Request(base + "/chat/completions", data=json.dumps({"model": model, "messages": msgs, "tools": tools}).encode(),
                                     headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + key} if key else {})})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                m = json.loads(r.read())["choices"][0]["message"]
        except Exception as e:
            die(f"AI call failed ({base}, model {model}): {e}. Set OPENROUTER_API_KEY, OPENAI_API_KEY or AUREL_AI_URL/AUREL_MODEL.")
        msgs.append({k: v for k, v in m.items() if k in ("role", "content", "tool_calls")})
        calls = m.get("tool_calls") or []
        if m.get("content"):
            print(m["content"])
        if not calls:
            return
        for tc in calls:
            fn = tc["function"]
            args = json.loads(fn.get("arguments") or "{}")
            print(f"  → {fn['name']} {json.dumps(args, ensure_ascii=False)[:160]}")
            msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": _tool(fn["name"], args, yes)})
    print("(stopped after 30 steps)")


def opt(a: list, name: str) -> str:
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else ""


CMDS = {"login": c_login, "logout": c_logout, "status": c_status, "setup": c_setup, "agents": c_agents, "models": c_models, "task": c_task, "chat": c_chat,
        "mcp": c_mcp, "rag": c_rag, "key": c_key, "workspaces": c_workspaces, "use": c_use, "api": c_api, "workflows": c_workflows, "run": c_run,
        "approvals": c_approvals, "governance": c_governance, "do": c_do}


def main(argv=None) -> None:
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    if a[0] in ("-v", "--version", "version"):
        print(f"aurel {VERSION}")
        return
    fn = CMDS.get(a[0])
    if not fn:
        die(f"Unknown command «{a[0]}». aurel help")
    try:
        fn(a[1:])
    except ApiError as e:
        die(f"✗ {e}")
    except KeyboardInterrupt:
        die("", 130)


if __name__ == "__main__":
    main()
