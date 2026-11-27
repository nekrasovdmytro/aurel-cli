"""🧠 Team-brain scenarios for the harness: seed a farm state (agents, groups, who knows whom, board items, scoped knowledge,
learned memory), run jobs of several agents in a row and plan rounds, and check the board / prompts / RAG / plans afterwards."""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Dict, List

from agent_harness.models import Assertion, AssertionType


async def apply_setup(setup: Dict[str, Any], uid: int) -> None:
    import agent
    import brain
    import learn
    brain.init()
    for a in setup.get("agents") or []:
        agent.save_agent(a["name"], a.get("title") or a["name"].title(), a.get("prompt") or f"You are the {a['name']} agent.", a.get("connectors"),
                         emoji=a.get("emoji") or "🤖", tools=a.get("tools"), by=uid)
        if a.get("learn"):
            learn.set_config(a["name"], on=True, by=uid)
    gid = {}
    for g in setup.get("groups") or []:
        gid[g["name"]] = brain.save_group(g, by=uid)["id"]
    for name, k in (setup.get("knows") or {}).items():
        if isinstance(k, str):
            brain.set_knows(name, k, by=uid)
        else:
            brain.set_knows(name, k.get("mode") or "list", k.get("list") or [], by=uid)
    for m in setup.get("memory") or []:
        learn.set_config(m["agent"], on=True, by=uid)
        learn.add(m["agent"], m["text"], kind=m.get("kind") or "fact", source=m.get("source") or "manual")
    for b in setup.get("board") or []:
        to = b.get("to") or "team"
        if to.startswith("group:") and to[6:] in gid:
            to = f"group:{gid[to[6:]]}"
        brain.post(b.get("kind") or "note", b.get("body") or b.get("text") or "", to=to, title=b.get("title") or "", from_agent=b.get("from") or "",
                   priority=b.get("priority") or "normal")
    for k in setup.get("knowledge") or []:
        scope, sid = k.get("scope") or "team", str(k.get("scope_id") or "")
        if scope == "group" and sid in gid:
            sid = str(gid[sid])
        await brain.add_knowledge(scope, sid, k.get("title") or "", k["text"])
    if setup.get("team_rules"):                  # 📜 the owner's rules for every agent
        tr = setup["team_rules"]
        brain.set_team_rules(tr.get("text") or "", tr.get("avoid") or [], tr.get("public", True), by=uid)
    for p in setup.get("plans") or []:
        brain.plan_create(p["title"], p.get("goal") or p["title"], p["steps"], by=uid, auto=bool(p.get("auto")))


async def run_plan_round(title: str, uid: int, timeout: float = 30.0) -> Dict[str, Any]:
    """Start the current round of the plan with this title and wait until its jobs finish."""
    import brain
    p = next((x for x in brain.plans(active=False) if x["title"] == title), None)
    if not p:
        raise ValueError(f"no plan «{title}»")
    r = await brain.run_round(p["id"], uid)
    waited = 0.0
    while waited < timeout:
        await asyncio.sleep(0.05)
        waited += 0.05
        if not brain.plan_view(p["id"])["running"]:
            break
    return r


def evaluate(a: Assertion, contexts: List[Dict[str, Any]]) -> bool:
    """Fills a.passed / a.details for the brain assertion types. → True when handled."""
    import brain
    if a.type == AssertionType.BOARD_ITEM:
        ex = a.expected if isinstance(a.expected, dict) else {"contains": str(a.expected or "")}
        items = brain.board(limit=500)
        hit = [v for v in items
               if (not ex.get("kind") or v["kind"] == ex["kind"]) and (not ex.get("to") or v["to"] == ex["to"] or (ex["to"] == "team" and v["scope"] == "team")
                                                                  or (str(ex["to"]).startswith("group") and v["scope"] == "group"))
               and (not ex.get("from") or v["from"] == ex["from"]) and (not ex.get("status") or v["status"] == ex["status"])
               and (not ex.get("priority") or v["priority"] == ex["priority"])
               and (not ex.get("contains") or str(ex["contains"]).lower() in (v["title"] + " " + v["body"] + " " + (v["result"] or "")).lower())]
        want = int(ex.get("count", 1))
        a.passed = len(hit) >= want if want else len(hit) == 0
        a.details = f"{len(hit)} board item(s) match {ex} (want {'≥' + str(want) if want else 'none'})"
        return True
    if a.type in (AssertionType.PROMPT_CONTAINS, AssertionType.PROMPT_NOT_CONTAINS):
        sub = str(a.expected or "").lower()
        mine = [c for c in contexts if not a.target or c.get("agent") == a.target]
        found = any(sub in (c.get("system") or "").lower() or sub in (c.get("prompt") or "").lower() for c in mine)
        a.passed = found if a.type == AssertionType.PROMPT_CONTAINS else not found
        a.details = f"'{sub[:60]}' {'found' if found else 'not found'} in {len(mine)} prompt(s) of '{a.target or 'any agent'}'"
        return True
    if a.type == AssertionType.DB_QUERY:
        import db
        sql = str(a.target or "").strip()
        if not re.fullmatch(r"(?is)select\s[^;]+", sql):
            a.passed, a.details = False, "db_query: only one SELECT is allowed"
            return True
        rows = db.query(sql)
        ex = a.expected
        if isinstance(ex, dict) and "count" in ex:
            a.passed = len(rows) == int(ex["count"])
        elif isinstance(ex, dict) and ("min" in ex or "max" in ex):          # the first value within a range (live AI: «at least one draft»)
            first = next(iter(rows[0].values())) if rows else 0
            a.passed = float(first or 0) >= float(ex.get("min", float("-inf"))) and float(first or 0) <= float(ex.get("max", float("inf")))
        elif isinstance(ex, dict) and "contains" in ex:
            a.passed = str(ex["contains"]).lower() in json.dumps(rows, ensure_ascii=False, default=str).lower()
        else:
            first = next(iter(rows[0].values())) if rows else None
            a.passed = str(first) == str(ex)
        a.details = f"{sql[:80]} → {json.dumps(rows[:3], ensure_ascii=False, default=str)[:160]} (want {ex})"
        return True
    if a.type == AssertionType.PLAN_STATUS:
        p = next((x for x in brain.plans(active=False) if x["title"] == a.target), None)
        ex = a.expected if isinstance(a.expected, dict) else {"status": a.expected}
        if not p:
            a.passed, a.details = False, f"no plan «{a.target}»"
            return True
        ok = (not ex.get("status") or p["status"] == ex["status"]) and (ex.get("done") is None or p["progress"]["done"] >= int(ex["done"]))
        a.passed = ok
        a.details = f"plan «{a.target}»: status {p['status']}, {p['progress']['done']}/{p['progress']['total']} done (want {ex})"
        return True
    return False


async def evaluate_async(a: Assertion, uid: int) -> bool:
    if a.type != AssertionType.RAG_HIT:
        return False
    import rag
    ex = a.expected if isinstance(a.expected, dict) else {"query": str(a.expected)}
    hits = await rag.search(ex.get("query") or "", uid, k=8, agent=a.target or None)
    blob = " ".join((h["title"] + " " + h["text"]).lower() for h in hits)
    ok = True
    if ex.get("contains"):
        ok = ok and str(ex["contains"]).lower() in blob
    if ex.get("absent"):
        ok = ok and str(ex["absent"]).lower() not in blob
    a.passed = ok
    a.details = f"{len(hits)} hit(s) for '{ex.get('query')}' as '{a.target or 'owner'}' (contains={ex.get('contains')}, absent={ex.get('absent')})"
    return True
