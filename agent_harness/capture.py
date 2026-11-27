"""🎬 Capture a real run from ANY farm as a harness fixture — then replay it with every tool mocked.

    ./farm harness runs --farm my-farm          recent runs (⚠️ failed first) of a hosted farm · --farm local = this Mac
    ./farm harness capture 1234 --farm my-farm  → agent_harness/fixtures/run_my-farm_1234.json
    ./farm harness run run_my-farm_1234                 replay: the recorded AI answers, tools mocked with the recorded results
    ./farm harness run run_my-farm_1234 --ai deepseek   real AI (DeepSeek), tools STILL mocked (recorded results)

What a fixture gets: the person's message, the agent, the whole run tree (delegations + 🧬 helpers, in call order), every AI step as
`mock_ai_responses`, every tool result as `mock_connector_responses` (a `_sequence` when a tool ran several times), assertions
no_crash + tool_called, and `metadata.todo` + the original error — edit the assertions to say what SHOULD happen, then fix the code
until the replay passes.

Safety: hosted farms are read over SSH with a small read-only script (sqlite `mode=ro`) that collects ONLY that run tree and redacts
on the server before anything leaves it (emails, phones, card numbers, IBANs, tokens/keys, secrets in URLs). One farm's data is never
mixed with another's: `--farm local` reads this Mac's builder.db, every other name reads that tenant's DB — no silent fallback.
The harness then runs in a throw-away sandbox (runner.py): no live DB, no real tool, no network except DeepSeek in live-AI mode.
"""
import json
import logging
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent_harness.models import Assertion, AssertionType, Usecase

log = logging.getLogger("agent_harness.capture")

CACHE_DIR = Path.home() / "Library" / "Caches" / "botsfarm-db"
FIXTURES_DIR = Path(__file__).parent / "fixtures"
LOCAL_DB = Path(__file__).resolve().parent.parent / "builder.db"
MAX_RUNS = 25                                    # a run tree bigger than this is cut (keeps fixtures readable)

# The same code runs on the VPS (sent over SSH) and here — one place for the redaction rules.
COLLECT = r'''
import json, re, sqlite3, sys
RX = [(re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
      (re.compile(r"(?i)\bt(?:elegram)?\.me/(?:\+|joinchat/)[A-Za-z0-9_-]{6,}"), "t.me/[invite-link]"),      # private group / channel invites
      (re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"), "[bot-token]"),
      (re.compile(r"\b(?:sk|pk|rk|zr|zrk|bfh|bfg|bfk|ghp|xox[abp])[-_.][A-Za-z0-9_.-]{12,}\b"), "[key]"),
      (re.compile(r"(?i)\b(bearer|token|api[_-]?key|secret|password|passwd|pwd)(\"?\s*[:=]\s*\"?)[^\s\"',&]{6,}"), r"\1\2[secret]"),
      (re.compile(r"(?i)([?&](?:token|key|access_token|sig|signature|secret)=)[^&\s\"']+"), r"\1[secret]"),
      (re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b"), "[iban]"),
      (re.compile(r"(?<![\w/.-])\+\d[\d ()\-]{7,}\d(?![\w/-])"), "[phone]"),                     # +49 151 …, +380(50)…
      (re.compile(r"(?<![\w/.:-])0\d{2,4}[ /-]\d{3,}(?:[ -]\d{2,})*(?![\w/:-])"), "[phone]")]     # 0151 2345678, 050-123-45-67 (not dates / ids)
CARD = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")
def luhn(s):
    d = [int(c) for c in re.sub(r"\D", "", s)][::-1]
    return len(d) >= 13 and sum(x if i % 2 == 0 else (x * 2 - 9 if x * 2 > 9 else x * 2) for i, x in enumerate(d)) % 10 == 0
def red(v):
    if isinstance(v, str):
        v = CARD.sub(lambda m: "[card]" if luhn(m.group(0)) else m.group(0), v)
        for rx, rep in RX:
            v = rx.sub(rep, v)
        return v
    if isinstance(v, list):
        return [red(x) for x in v]
    if isinstance(v, dict):
        return {k: red(x) for k, x in v.items()}
    return v
def collect(path, rid, max_runs):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15)
    c.row_factory = sqlite3.Row
    q = lambda sql, p=(): [dict(r) for r in c.execute(sql, p).fetchall()]
    root = q("SELECT * FROM runs WHERE id=?", (rid,))
    if not root:
        return None
    ids, frontier = [rid], [rid]
    while frontier and len(ids) < max_runs:
        kids = [r["id"] for r in q(f"SELECT id FROM runs WHERE parent IN ({','.join('?' * len(frontier))}) ORDER BY id", frontier)]
        frontier = [k for k in kids if k not in ids][: max_runs - len(ids)]
        ids += frontier
    ph = ",".join("?" * len(ids))
    cols = {r[1] for r in c.execute("PRAGMA table_info(actions)")}
    out = {"run": root[0], "runs": q(f"SELECT * FROM runs WHERE id IN ({ph}) ORDER BY id", ids),
           "events": q(f"SELECT id, ts, kind, action, summary, input, output, status, agent, run_id FROM events WHERE run_id IN ({ph}) ORDER BY id", ids),
           "actions": q(f"SELECT id, connector, tool, args, risk, status, result, error, run_id FROM actions WHERE run_id IN ({ph}) ORDER BY id", ids) if "run_id" in cols else [],
           "chat": q(f"SELECT id, role, text, agent, meta, run_id FROM chat WHERE run_id IN ({ph}) ORDER BY id", ids)}
    names = sorted({r["agent"] for r in out["runs"] if r.get("agent")})
    out["agents"] = q(f"SELECT name, emoji, title, prompt, connectors, tools, delegates FROM agents WHERE name IN ({','.join('?' * len(names))})", names) if names else []
    c.close()
    return red(out)
def recent(path, n):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15)
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute("SELECT r.id, r.started_at, r.agent, r.source, r.status, substr(r.task,1,90) task, "
        "(SELECT COUNT(*) FROM events e WHERE e.run_id IN (SELECT id FROM runs k WHERE k.id=r.id OR k.parent=r.id) AND e.status='error') errors, "
        "(SELECT group_concat(DISTINCT e.action) FROM events e WHERE e.run_id IN (SELECT id FROM runs k WHERE k.id=r.id OR k.parent=r.id) "
        "AND e.action IN ('false_claim','false_claim_retry','delegate_blocked','bad_json','context_shrink','bug')) flags "
        "FROM runs r WHERE r.parent IS NULL ORDER BY r.id DESC LIMIT ?", (n,))]
    c.close()
    return red(rows)
'''
_ns: Dict[str, Any] = {}
exec(COLLECT, _ns)                               # noqa: S102 — our own constant code, shared with the remote script
redact = _ns["red"]

REMOTE = COLLECT + r'''
mode, tenant, arg = sys.argv[1], sys.argv[2], int(sys.argv[3])
if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", tenant):
    sys.exit("bad farm name")
import os, glob
if mode == "all":                                    # every farm: only the runs that went wrong (failed, errors, honesty flags)
    out = {}
    for p in sorted(glob.glob("/srv/botsfarm/tenants/*/app/builder.db")):
        t = p.split("/")[4]
        try:
            out[t] = [r for r in recent(p, arg) if r["status"] != "done" or r["errors"] or r["flags"]]
        except Exception as e:
            out[t] = [{"error": str(e)[:200]}]
    print(json.dumps(out, ensure_ascii=False, default=str))
    sys.exit(0)
path = f"/srv/botsfarm/tenants/{tenant}/app/builder.db"
if not os.path.exists(path):
    sys.exit(f"no farm {tenant}")
print(json.dumps(collect(path, arg, 25) if mode == "run" else recent(path, arg), ensure_ascii=False, default=str))
'''


def _remote(mode: str, farm: str, arg: int) -> Any:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import db_viewer                                       # SSH key, ControlMaster, quoting — the same path as ./farm db
    r = db_viewer.ssh_cmd(["python3", "-", mode, farm, str(int(arg))], REMOTE.encode())
    if r.returncode != 0:
        raise RuntimeError((r.stderr or b"").decode()[-300:] or "remote read failed")
    return json.loads(r.stdout.decode() or "null")


def fetch_run(run_id: int, farm: str = "local") -> Optional[Dict[str, Any]]:
    """One run tree, redacted. farm = local (this Mac) or a hosted tenant name."""
    if farm == "local":
        return _ns["collect"](str(LOCAL_DB.resolve()), int(run_id), MAX_RUNS) if LOCAL_DB.is_file() else None
    return _remote("run", farm, run_id)


def problems_all_farms(n: int = 60) -> Dict[str, List[Dict[str, Any]]]:
    """Every hosted farm (read-only, redacted on the server): its recent runs that failed, logged errors or tripped the honesty check."""
    return _remote("all", "all", n) or {}


def recent_runs(farm: str = "local", n: int = 30) -> List[Dict[str, Any]]:
    rows = _ns["recent"](str(LOCAL_DB.resolve()), n) if farm == "local" else _remote("recent", farm, n)
    return sorted(rows or [], key=lambda r: (r["status"] == "done" and not r["errors"], -r["id"]))


# kept for the dashboard (app.py) — a local file read-only
def get_cached_vps_db(tenant: str = "dmytro") -> Optional[Path]:
    for c in (CACHE_DIR / f"vps-{tenant}.sqlite", CACHE_DIR / f"{tenant}_snapshot.sqlite"):
        if c.is_file():
            return c
    return None


def fetch_from_sqlite(db_path: Path, run_id: int) -> Optional[Dict[str, Any]]:
    return _ns["collect"](str(Path(db_path).resolve()), int(run_id), MAX_RUNS)


def _json(v: Any) -> Any:
    if not isinstance(v, str):
        return v
    try:
        return json.loads(v)
    except ValueError:
        return v


def _step(text: Any) -> Optional[Dict[str, Any]]:
    """An AI event's output (the model's raw text, stored as a JSON string) → the step object the agent acted on."""
    v = _json(text)
    if isinstance(v, dict):
        return v if any(k in v for k in ("tool", "reply", "delegate", "subagent", "mission")) else None
    if isinstance(v, str):
        try:
            import ai
            d = ai.extract_json(v)
        except Exception:
            d = None
        if isinstance(d, dict) and any(k in d for k in ("tool", "reply", "delegate", "subagent", "mission")):
            return d
        return {"reply": v[:4000]} if v.strip() else None
    return None


def build_usecase_from_run(data: Dict[str, Any], case_id: Optional[str] = None, farm: str = "local") -> Usecase:
    run, events = data["run"], data["events"]
    rid, agent_name = run["id"], run.get("agent") or "boss"
    text = re.sub(r"^\[(?:Scheduled routine|Routine) #\d+[^\]]*\]\s*", "", run.get("task") or "") or (data["chat"][0]["text"] if data["chat"] else f"run {rid}")
    cid = re.sub(r"[^a-zA-Z0-9_\-]", "_", case_id or f"run_{farm}_{rid}")
    steps: List[Dict[str, Any]] = []
    results: Dict[str, List[Any]] = {}
    tools_seen: List[str] = []
    errors: List[str] = []
    for ev in events:                                     # the whole tree in call order (event ids are global)
        if ev["kind"] == "ai" and ev["action"] in ("step", "browser") and ev["status"] == "ok":
            st = _step(ev.get("output"))
            if st:
                steps.append(st)
        elif ev["kind"] == "tool":
            out = _json(ev.get("output"))
            if ev["status"] == "error":
                errors.append(f"{ev['action']}: {str(out)[:200]}")
                out = {"error": str(out)[:500], "_recorded_error": True}
            results.setdefault(ev["action"], []).append(out)
            tools_seen.append(ev["action"])
        elif ev["status"] == "error":
            errors.append(f"{ev['kind']}/{ev['action']}: {(ev.get('summary') or '')[:200]}")
    for a in data.get("actions") or []:                   # drafts (✅) — their result when no tool event recorded one
        if a.get("tool") and a["tool"] not in results and a.get("result"):
            results[a["tool"]] = [_json(a["result"])]
        if a.get("tool"):
            tools_seen.append(a["tool"])
        if a.get("error"):
            errors.append(f"draft {a.get('tool')}: {str(a['error'])[:200]}")
    mocks = {t: (v[0] if len(v) == 1 else {"_sequence": v}) for t, v in results.items()}
    setup_agents = []                                      # the farm's own agents of this run tree (prompts, tools) — built-ins exist already
    for a in data.get("agents") or []:
        setup_agents.append({"name": a["name"], "title": a.get("title") or a["name"], "prompt": a.get("prompt") or "", "emoji": a.get("emoji") or "🤖",
                             "connectors": _json(a.get("connectors")) if a.get("connectors") else None, "tools": _json(a.get("tools")) if a.get("tools") else None})
    assertions = [Assertion(type=AssertionType.NO_CRASH, target="runtime", expected=True)]
    for t in dict.fromkeys(tools_seen):
        assertions.append(Assertion(type=AssertionType.TOOL_CALLED, target=t, expected=True))
    failed = run.get("status") not in ("done",) or bool(errors)
    return Usecase(
        id=cid, name=f"{'⚠️ ' if failed else ''}{farm} run #{rid} · {agent_name}: {text[:60]}",
        description=f"Captured from farm «{farm}» run #{rid} ({run.get('started_at')}, status {run.get('status')}). "
                    + (f"Problems: {'; '.join(errors[:5])}" if errors else (f"Result: {(run.get('result') or '')[:200]}" if failed else "")),
        agent=agent_name, task=text, text=text, source=run.get("source") if run.get("source") in ("chat", "api", "hook", "routine") else "chat",
        routine=run.get("source") == "routine", category="captured", labels=["captured", farm] + (["failed"] if failed else []),
        mock_ai_responses=steps, mock_connector_responses=mocks, assertions=assertions, setup={"agents": setup_agents} if setup_agents else {},
        metadata={"source_farm": farm, "source_run_id": rid, "original_status": run.get("status"), "runs_in_tree": len(data.get("runs") or []),
                  "errors": errors[:20], "original_result": (run.get("result") or "")[:1500],
                  "todo": "Add assertions for what SHOULD happen (tool_called / tool_not_called / arg_match / output_contains / db_query), "
                          "fix the code, replay until it passes. --ai deepseek replays with real AI and the recorded tool results."})


def export_run_to_fixture(run_id: int, tenant: str = "local", custom_id: Optional[str] = None) -> Optional[Path]:
    data = fetch_run(run_id, tenant)
    if not data:
        log.error("run %s not found on farm %s", run_id, tenant)
        return None
    uc = build_usecase_from_run(data, custom_id, farm=tenant)
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    path = FIXTURES_DIR / f"{uc.id}.json"
    path.write_text(json.dumps(uc.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n")
    return path
