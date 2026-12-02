"""The workspace's per-connection policies and agent identities: /governance connections, /governance set, /iam and the
`aurel governance connections` / `aurel iam` forms — against a fake workspace, including an older one that answers 404."""
from __future__ import annotations

import pytest

from aurel import __main__ as entry
from aurel.harness import wscmds
from fakes.api import KEY, FakeApi
from test_wscmds import routes, run_repl

CONNECTIONS = {"agent": "boss", "categories": [
    {"key": "mail", "label": "Email", "icon": "mail", "connections": [
        {"name": "gmail", "label": "Gmail", "connected": True, "state": "on", "tools": 12,
         "policy": {"level": "read", "checks": ["no_dm"], "max_day": 20, "hours": "08:00-20:00", "allow_to": []}},
        {"name": "outlook", "label": "Outlook", "connected": False, "state": "off", "tools": 0, "policy": {"level": "inherit"}}]},
    {"key": "pay", "label": "Payments", "icon": "card", "connections": [
        {"name": "stripe", "label": "Stripe", "connected": True, "state": "lazy", "tools": 30,
         "policy": {"level": "block", "checks": [], "max_day": 0, "hours": "", "allow_to": []}}]},
    {"key": "empty", "label": "Nothing here", "connections": []}]}
IAM = {"enabled": True, "mode": "shadow", "issuer": "https://id.example.com", "agents": [
    {"name": "boss", "client_id": "agent-boss", "synced": True, "roles": ["mail.read", "crm.write"], "drift": []},
    {"name": "sales", "client_id": "agent-sales", "synced": False, "roles": [], "drift": ["role crm.admin added outside aurel"]}]}


@pytest.fixture()
def gov(model, monkeypatch):
    posted = []

    def post(body, q):
        posted.append(body)
        return {"name": body["connector"], "label": "Gmail", "connected": True, "state": "on", "tools": 12,
                "policy": {"level": "read", "checks": [], "max_day": 0, "hours": "", "allow_to": [], **body["policy"]}}
    r = routes()
    r[("GET", "/v1/governance/connections")] = lambda b, q: {**CONNECTIONS, "agent": (q.get("agent") or ["boss"])[0]}
    r[("POST", "/v1/governance/connections")] = post
    r[("GET", "/v1/iam")] = IAM
    srv = FakeApi(r)
    srv.posted = posted
    monkeypatch.setenv("AUREL_URL", srv.url)
    monkeypatch.setenv("AUREL_KEY", KEY)
    yield srv
    srv.close()


def test_connections_grouped_by_category(gov):
    _, text = run_repl("/governance connections sales", "/gov connections --agent boss")
    assert "Connections of «sales»" in text and "Connections of «boss»" in text
    assert "  Email\n" in text and "  Payments\n" in text and "Nothing here" not in text
    assert "✓ gmail" in text and "read · max 20/day · 08:00-20:00 · checks no_dm" in text
    assert "· outlook" in text and "inherit" in text and "block" in text and "30 tools" in text
    assert "Levels: inherit = the workspace's rules" in text
    gets = [c[1] for c in gov.calls if c[1].startswith("/v1/governance/connections")]
    assert gets == ["/v1/governance/connections?agent=sales", "/v1/governance/connections?agent=boss"]


def test_set_policy(gov):
    _, text = run_repl("/governance set boss gmail level=ask max_day=5 hours=09:00-17:00 checks=no_dm,hide_personal allow_to=ann",
                       "/governance set boss gmail level=yolo", "/governance set boss gmail hours=25:00-26:00",
                       "/governance set boss gmail", "/governance set boss gmail size=3", "/governance set boss gmail hours=-")
    assert gov.posted[0] == {"agent": "boss", "connector": "gmail", "policy": {
        "level": "ask", "max_day": 5, "hours": "09:00-17:00", "checks": ["no_dm", "hide_personal"], "allow_to": ["ann"]}}
    assert "✓ «boss» · gmail: ask · max 5/day · 09:00-17:00 · checks no_dm,hide_personal · to ann" in text
    assert "✗ level is one of inherit, read, ask, auto, block" in text and "hours look like 08:00-20:00" in text
    assert "Usage: governance set AGENT CONNECTOR" in text and "unknown setting «size»" in text
    assert gov.posted[1]["policy"] == {"hours": ""} and len(gov.posted) == 2          # bad ones never reached the workspace


def test_set_needs_manage_key(gov):
    gov.routes[("POST", "/v1/governance/connections")] = (403, {"detail": "needs manage"})
    _, text = run_repl("/governance set boss gmail level=read")
    assert "needs «Also change setup» (manage)" in text


def test_iam(gov):
    _, text = run_repl("/iam")
    assert "IAM on · mode shadow · issuer https://id.example.com" in text and "checked and logged, nothing is blocked" in text
    assert "boss" in text and "✓ synced" in text and "mail.read, crm.write" in text and "client agent-boss" in text
    assert "✗ not synced" in text and "no roles" in text and "! drift: role crm.admin added outside aurel" in text
    assert "1 agent(s) drifted" in text


def test_old_workspace_answers_404_in_plain_words(gov):
    for k in (("GET", "/v1/governance/connections"), ("POST", "/v1/governance/connections"), ("GET", "/v1/iam")):
        del gov.routes[k]
    _, text = run_repl("/governance connections", "/governance set boss gmail level=read", "/iam")
    assert text.count("This workspace is too old for per-connection policies") == 2
    assert "This workspace is too old for agent identities (IAM)" in text and f"{gov.url}/#/governance" in text


def test_cli_forms(gov, capsys):
    entry.main(["governance", "connections", "--agent", "sales"])
    entry.main(["iam"])
    entry.main(["governance", "set", "sales", "stripe", "level=block"])
    out = capsys.readouterr().out
    assert "Connections of «sales»" in out and "IAM on · mode shadow" in out and "✓ «sales» · stripe: block" in out
    assert "iam" in wscmds.USAGE and "governance connections" in wscmds.USAGE


def test_completion_offers_agents_for_governance(gov):
    from aurel.harness import complete
    a, _ = run_repl()
    c = complete.Completer(a)
    c.agents = [("boss", "Boss"), ("sales", "Sales")]
    c._loading.add("agents")
    assert [i.value for i in c("/governance connections s", 25)[1]] == ["sales", "boss"]      # prefix, then containing
    assert [i.value for i in c("/ask b", 6)[1]] == ["boss "]
    assert [i.value for i in c("/governance ", 12)[1]][:2] == ["connections ", "set "]
    c2 = complete.Completer(a)                       # loads them in the background from GET /v1/agents
    c2.agent_names()
    for _ in range(50):
        if c2.agents:
            break
        import time
        time.sleep(0.05)
    assert [n for n, _ in c2.agents] == ["boss", "sales"]
