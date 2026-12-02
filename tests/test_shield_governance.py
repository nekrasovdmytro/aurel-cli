"""🛡 The personal-data shield (shield.py) in the agent loop — the model sees {email1}, the tool and the person the real value — and
🧑‍⚖️ `aurel governance` / /governance against a fake workspace."""
from __future__ import annotations

from aurel.harness import events as ev
from aurel.harness.shield import Shield, Stream
from conftest import make_tool
from test_loop import agent, collect, of
from test_wscmds import api, routes, run_repl  # noqa: F401 (fixtures)

CUSTOMER = "Ann Smith, ann.smith@acme.io, +49 151 2345 6789, card 4111 1111 1111 1111, IBAN DE89 3704 0044 0532 0130 00"


def test_shield_masks_and_restores():
    s = Shield(on=True)
    m = s.mask(CUSTOMER + " — your login code is 482910, reset: https://x.io/reset-password/abcDEF1234567890")
    for leak in ("ann.smith@acme.io", "2345 6789", "4111", "DE89", "482910", "abcDEF1234567890"):
        assert leak not in m, leak
    assert "{email1}" in m and "{phone1}" in m and "{card1}" in m and "{iban1}" in m and "{otp1}" in m and "{auth_link1}" in m
    assert s.unmask(m) == CUSTOMER + " — your login code is 482910, reset: https://x.io/reset-password/abcDEF1234567890"
    assert s.mask("again ann.smith@acme.io") == "again {email1}"           # same value → same placeholder
    assert s.unmask("{email9} stays") == "{email9} stays"                    # unknown placeholders are left alone


def test_shield_leaves_code_and_numbers_alone():
    s = Shield(on=True)
    for keep in ("version = '10.2.3'", "port 8004, pid 123456789", "2026-12-02T14:30:00Z", "x = 1_000_000", "git@github.com:me/repo.git",
                 "noreply@example.com", "price 1.299,00 €", "def Path_Exists(): pass"):
        assert s.mask(keep) == keep, keep


def test_shield_off_and_stream_split():
    assert Shield(on=False).mask("a@b.io") == "a@b.io"
    s = Shield(on=True)
    s.mask("ann@acme.io")
    st = Stream(s)
    out = st.feed("Write to {em") + st.feed("ail1} now") + st.flush()
    assert out == "Write to ann@acme.io now"
    assert Stream(s).feed("a { brace that never closes but is long enough to not be a token at all") .startswith("a {")


def test_loop_model_sees_placeholders_tool_and_person_see_values(model, monkeypatch):
    monkeypatch.setenv("AUREL_SHIELD", "1")
    seen_args = []
    lookup = make_tool("ws.crm.find", fn=lambda a: CUSTOMER)
    send = make_tool("ws.mail.send", kind="workspace", fn=lambda a: seen_args.append(a) or "draft #5",
                     params={"type": "object", "properties": {"to": {"type": "string"}}})
    model.add({"tool_calls": [{"name": "ws__crm__find", "arguments": {"x": 1}}]},
              {"tool_calls": [{"name": "ws__mail__send", "arguments": {"to": "{email2}"}}]},
              {"text": "Drafted a mail to {email2} ({phone1})."})      # {email1} = the person's own address, masked in their message
    a = agent([lookup, send])
    out = collect(a, "find Ann and write to her, my mail is me@mine.io")
    sent = " ".join(str(r["body"]["messages"]) for r in model.requests)
    for leak in ("ann.smith@acme.io", "2345 6789", "4111 1111", "me@mine.io"):
        assert leak not in sent, leak                                        # nothing personal went to the model
    assert seen_args == [{"to": "ann.smith@acme.io"}]                        # the tool got the real address
    assert of(out, ev.ToolStart)[1].args == {"to": "ann.smith@acme.io"}       # and so did the person's screen
    assert of(out, ev.Done)[-1].text == "Drafted a mail to ann.smith@acme.io (+49 151 2345 6789)."
    assert "".join(e.text for e in of(out, ev.TextDelta)) == "Drafted a mail to ann.smith@acme.io (+49 151 2345 6789)."
    assert "ann.smith@acme.io" not in a.session.path.read_text()             # the saved session keeps placeholders only


GOV = {"score": 85, "held": False, "rules": {"gmail_send": "ask"}, "agent": "boss",
       "key": "Through this key: look-ups run now; everything else becomes an approval draft.",
       "controls": [{"key": "oversight", "status": "ok", "title": "Human approval before actions", "detail": "ok", "standards": ["EU AI Act Art. 14"]},
                    {"key": "agency", "status": "warn", "title": "Agent autonomy is limited", "detail": "1 agent acts alone: Sales", "standards": []}],
       "counts": {"runs": 3, "auto": 1, "approval": 2, "blocked": 1},
       "tools": [{"tool": "gmail_search", "connector": "gmail", "risk": "read", "verdict": "runs", "why": "only looks things up"},
                 {"tool": "gmail_send", "connector": "gmail", "risk": "send", "verdict": "approval", "why": "your rule: always ask"},
                 {"tool": "th_publish", "connector": "threads", "risk": "send", "verdict": "auto", "why": "autonomy «posts» — up to 10 a day"},
                 {"tool": "payment_refund", "connector": "sales", "risk": "send", "verdict": "blocked", "why": "the owner blocked this tool for this agent",
                  "agent_rule": "block"}]}


def test_governance_command(api):
    api.routes[("GET", "/v1/governance")] = lambda b, q: {**GOV, "agent": (q.get("agent") or ["boss"])[0]}
    _, text = run_repl("/governance", "/gov --agent sales --all")
    for want in ("Governance — score 85/100", "✓ Human approval before actions", "! Agent autonomy is limited — 1 agent acts alone: Sales",
                 "✗ blocked by the owner's rules", "sales.payment_refund", "! waits for human approval", "gmail.gmail_send",
                 "* runs by itself", "Agent «sales»", f"{api.url}/#/governance", "look-ups that just run are hidden",
                 "sales.payment_refund", "◆ own rule", "◆ 1 rule(s) set for this agent only"):
        assert want in text, want
    assert "gmail.gmail_search" in text.split("Agent «sales»", 1)[1]        # --all shows the look-ups too
    assert not [c for c in api.calls if c[0] == "POST"]                      # read only
