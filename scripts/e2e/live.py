"""Read-only smoke test of aurel against a LIVE Aurel workspace — it only LISTS tools, it never calls one.

    python3 scripts/e2e/live.py [--url https://dmytro.ai-agents-farm.de] [--aurel "aurel"]

Without a key (always):  /v1/openapi.json documents /v1/tools + /v1/tools/{name}, and GET /v1/tools without a key → 401.
With a key (AUREL_URL + AUREL_KEY in the environment, or the workspace saved by `aurel login`):
  • GET /v1 → the key has the 🧰 tools capability;
  • GET /v1/tools → connections and tools look right (names, connection, params, draft flag);
  • the real `aurel -p --json` starts with that workspace and a fake model that only answers text — so aurel loads the catalog
    and nothing can call a tool. The key is passed in the environment, never on the command line, and never printed.
Every request here is a GET (the fake model's POSTs stay on 127.0.0.1). Exit code 0 when every check passed.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO), str(REPO / "tests")]
from aurel import cli  # noqa: E402
from fakes.model_server import FakeModel  # noqa: E402
from local import Checks  # noqa: E402

LIVE = "https://dmytro.ai-agents-farm.de"


def get(url: str, key: str = "") -> tuple:
    """(HTTP status, JSON or None) of a GET — the only kind of request this script makes to the workspace."""
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"} if key else {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, None


def saved_workspace(url: str) -> tuple:
    """(url, key) from the environment or `aurel login`; key '' when there is none."""
    if os.environ.get("AUREL_URL") and os.environ.get("AUREL_KEY"):
        return os.environ["AUREL_URL"].rstrip("/"), os.environ["AUREL_KEY"]
    cfg = cli.cfg()
    name = cfg.get("current")
    ws = (cfg.get("workspaces") or {}).get(name or "")
    if ws and cli.key_get(name):
        return ws["url"].rstrip("/"), cli.key_get(name)
    return url, ""


def without_key(c: Checks, url: str) -> None:
    print(f"public · {url}")
    st, spec = get(f"{url}/v1/openapi.json")
    paths = (spec or {}).get("paths") or {}
    c.ok(st == 200 and "/v1/tools" in paths and "/v1/tools/{name}" in paths, "openapi documents /v1/tools", f"HTTP {st}")
    c.ok(get(f"{url}/v1/tools")[0] == 401, "GET /v1/tools without a key → 401")


def with_key(c: Checks, url: str, key: str, aurel: list) -> None:
    print("with the key (read-only: GET only)")
    st, me = get(f"{url}/v1", key)
    caps = ((me or {}).get("key") or {}).get("caps") or []
    if not c.ok(st == 200 and "tools" in caps, "the key works and has 🧰 tools", f"HTTP {st}, caps {caps}"):
        return
    st, cat = get(f"{url}/v1/tools", key)
    tools, conns = (cat or {}).get("tools") or [], (cat or {}).get("connections") or []
    c.ok(st == 200 and bool(conns), f"GET /v1/tools: {len(tools)} tools in {len(conns)} connection(s)", f"HTTP {st}")
    c.ok(all(t.get("name") and t.get("connection") and isinstance(t.get("params"), dict) and "draft" in t for t in tools),
         "every tool has name, connection, params, draft flag")
    risky = [t for t in tools if t.get("risk") not in ("read", None)]
    c.ok(all(t["draft"] for t in risky), f"all {len(risky)} risky tools are marked «✅ draft»")
    for n in conns:
        print(f"    {n.get('emoji', '')} {n['name']}: {n.get('tools')} tools")
    model = FakeModel([{"text": "ok"}])                            # text only: this run cannot call any tool
    try:
        with tempfile.TemporaryDirectory(prefix="aurel-live-") as tmp:
            env = {k: v for k, v in os.environ.items() if not k.startswith("AUREL") and "KEY" not in k}
            env.update(AUREL_HOME=tmp, AUREL_AI_URL=model.url, AUREL_MODEL="fake", AUREL_URL=url, AUREL_KEY=key,
                       NO_COLOR="1", PYTHONPATH=str(REPO))
            r = subprocess.run(aurel + ["-p", "say ok", "--json"], env=env, cwd=tmp, capture_output=True, text=True, timeout=120)
        offered = {t["function"]["name"] for q in model.requests for t in q["body"].get("tools") or []}
        c.ok(r.returncode == 0 and any(x.startswith("ws") for x in offered), "aurel loaded the workspace's tools",
             f"exit {r.returncode}: {r.stderr[-300:]}")
        c.ok('"tool_start"' not in r.stdout, "no tool was called")
    finally:
        model.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=LIVE)
    ap.add_argument("--aurel", default=f"{shlex.quote(sys.executable)} -m aurel")
    a = ap.parse_args()
    c = Checks()
    url, key = saved_workspace(a.url.rstrip("/"))
    without_key(c, url)
    if key:
        with_key(c, url, key, shlex.split(a.aurel))
    else:
        print("  · no key (AUREL_URL + AUREL_KEY, or `aurel login`) — the keyed checks were skipped")
    print("LIVE: all checks passed" if not c.bad else f"LIVE: {c.bad} check(s) FAILED")
    return 1 if c.bad else 0


if __name__ == "__main__":
    sys.exit(main())
