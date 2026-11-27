#!/usr/bin/env python3
"""farmctl — control a workspace from the Mac through its Workspace API (/v1). Used by `./farm remote …` and by Claude Code.

The key lives in the macOS Keychain (service botsfarm-api-<farm>), never in a file or in the shell history:
    ./farm remote key <farm>                       paste the key (hidden) · created in the panel: Connections → Workspace API
Commands (URL https://<farm>.ai-agents-farm.de, or BF_URL):
    business                                      business profile + marketing brief (JSON)
    business-set <file.json>                      {"business": {…}, "marketing": {…}} — needs a «manage» key
    research [words]                              list reports
    research-read <id>                            one report
    research-save <file.md> --title T [--kind K] [--summary S] [--sources URL,URL] [--id N]
    research-start "question" [--kind K]          the 🔬 researcher works in the background
    task "text" [--agent marketer] [--wait 60]    give an agent a job
    approvals                                     drafts waiting for ✅ (approve them in Telegram / panel)
"""
import argparse
import getpass
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

DOMAIN = "ai-agents-farm.de"


def keychain(farm: str) -> str:
    r = subprocess.run(["security", "find-generic-password", "-s", f"botsfarm-api-{farm}", "-w"], capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():
        sys.exit(f"🔑 No key for workspace {farm!r}. Create one in the panel (Connections → Workspace API, access «Tasks + edit business profile»), "
                 f"then: ./farm remote key {farm}")
    return r.stdout.strip()


def call(farm: str, method: str, path: str, body=None):
    url = os.environ.get("BF_URL") or f"https://{farm}.{DOMAIN}"
    req = urllib.request.Request(url + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + keychain(farm), "Content-Type": "application/json",
                                          "User-Agent": "farmctl/1"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        sys.exit(f"⚠️ {e.code}: {e.read().decode(errors='replace')[:500]}")


def out(x) -> None:
    print(json.dumps(x, ensure_ascii=False, indent=1))


def main() -> None:
    p = argparse.ArgumentParser(prog="farm remote", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd")
    p.add_argument("args", nargs="*")
    p.add_argument("--farm", default=os.environ.get("BF_FARM", ""))
    p.add_argument("--title", default="")
    p.add_argument("--kind", default="")
    p.add_argument("--summary", default="")
    p.add_argument("--sources", default="")
    p.add_argument("--tags", default="")
    p.add_argument("--id", type=int, default=0)
    p.add_argument("--agent", default="boss")
    p.add_argument("--wait", type=int, default=0)
    a = p.parse_args()
    f, arg = a.farm, a.args
    if a.cmd == "key":
        farm = arg[0] if arg else f
        key = getpass.getpass(f"Workspace API key for {farm} (hidden): ").strip()
        if not key.startswith("bf_"):
            sys.exit("That is not a Workspace API key (starts with bf_).")
        subprocess.run(["security", "add-generic-password", "-U", "-s", f"botsfarm-api-{farm}", "-a", "farmctl", "-w", key], check=True)
        print(f"✅ Saved in the Keychain (botsfarm-api-{farm})")
        out(call(farm, "GET", "/v1"))
    elif a.cmd == "info":
        out(call(f, "GET", "/v1"))
    elif a.cmd == "business":
        out(call(f, "GET", "/v1/business"))
    elif a.cmd == "business-set":
        out(call(f, "PUT", "/v1/business", json.load(open(arg[0]))))
    elif a.cmd == "research":
        from urllib.parse import quote
        for r in call(f, "GET", f"/v1/research?q={quote(' '.join(arg))}&kind={a.kind}")["items"]:
            print(f"#{r['id']:<4} {r['status']:<8} {r['kind']:<12} {r['title']}  ({r['author']}, {str(r['updated_at'])[:10]})")
    elif a.cmd == "research-read":
        r = call(f, "GET", f"/v1/research/{int(arg[0])}")
        print(f"# {r['title']}  [{r['kind']} · {r['status']} · {r['author']}]\n\n{r.get('summary') or ''}\n\n{r.get('body') or ''}\n")
        for s in r.get("sources") or []:
            print("-", s)
    elif a.cmd == "research-save":
        body = open(arg[0]).read() if arg else sys.stdin.read()
        out(call(f, "POST", "/v1/research", {"title": a.title, "body": body, "summary": a.summary, "kind": a.kind, "id": a.id or None,
                                             "sources": [s for s in a.sources.split(",") if s.strip()], "tags": a.tags, "author": "claude"}))
    elif a.cmd == "research-start":
        out(call(f, "POST", "/v1/research/start", {"question": " ".join(arg), "kind": a.kind, "title": a.title}))
    elif a.cmd == "task":
        out(call(f, "POST", "/v1/tasks", {"text": " ".join(arg), "agent": a.agent, "wait": a.wait}))
    elif a.cmd == "approvals":
        out(call(f, "GET", "/v1/approvals"))
    else:
        p.print_help()


if __name__ == "__main__":
    main()
