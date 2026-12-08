"""Tests for direct RAG DB connection: CLI `aurel rag ...`, stdio MCP bridge, `--rag` flag, and harness AI tools."""
from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import threading

import pytest

from aurel import __main__ as entry
from aurel.harness import commands, config, focus, loop, permissions as P, prompt, repl, session as sessions, start, wscmds
from aurel.harness.models import registry
from aurel.harness.tools import rag as rag_tools
from aurel.harness.tools.base import ToolContext
from aurel.harness.tools.registry import Registry
from fakes.workspace import KEY as WS_KEY


class FakePipe(io.StringIO):
    def isatty(self):
        return False


class FakeDirectRAGWorkspace:
    """Local HTTP fake implementing /v1/rag, /v1/rag/search, /v1/rag/answer, /v1/rag/docs, /v1/rag/mcp, /v1/rag.md."""

    def __init__(self, *, legacy_only: bool = False):
        self.legacy_only = legacy_only
        self.calls: list = []
        self.docs_added: list = []
        ws = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send_json(self, code: int, obj):
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def send_text(self, code: int, text: str, ctype: str = "text/markdown; charset=utf-8"):
                raw = text.encode("utf-8")
                self.send_response(code)
                self.send_header("content-type", ctype)
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                ws.calls.append(("GET", self.path, None))
                if self.headers.get("authorization") != f"Bearer {WS_KEY}":
                    return self.send_json(401, {"detail": "unauthorized"})
                if self.path == "/v1/tools":
                    return self.send_json(200, {"agent": "boss", "tools": [], "connections": []})
                if self.path == "/v1/rag":
                    if ws.legacy_only:
                        return self.send_json(404, {"detail": "not found"})
                    return self.send_json(200, {
                        "collections": [
                            {"name": "farm", "title": "Workspace Docs", "about": "Built-in farm guide", "kind": "farm", "docs": 5, "chunks": 42},
                            {"name": "faq", "title": "Customer FAQ", "about": "Refund and shipping policies", "kind": "custom", "docs": 12, "chunks": 250},
                        ]
                    })
                if self.path == "/v1/rag.md":
                    return self.send_text(200, "# Aurel RAG Guide\n\nUse `aurel rag mcp` to connect.\n")
                self.send_json(404, {"detail": "not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                ws.calls.append(("POST", self.path, body))
                if self.headers.get("authorization") != f"Bearer {WS_KEY}":
                    return self.send_json(401, {"detail": "unauthorized"})
                if self.path == "/v1/tools/knowledge_status":
                    return self.send_json(200, {"status": "done", "result": {
                        "docs": 17, "folders": ["farm"], "source_mode": "hybrid",
                        "collections": [{"name": "farm", "title": "Farm"}],
                    }})
                if self.path == "/v1/tools/knowledge_search":
                    return self.send_json(200, {"status": "done", "result": [
                        {"title": "legacy-policy.md", "source": body.get("args", {}).get("source") or "base", "score": 0.91,
                         "text": "Legacy knowledge search snippet."}
                    ]})
                if self.path == "/v1/rag/search":
                    if ws.legacy_only:
                        return self.send_json(404, {"detail": "not found"})
                    q = body.get("query", "")
                    coll = body.get("collection", "farm")
                    if q == "none":
                        return self.send_json(200, {"query": q, "collection": coll, "verdict": "none", "ms": 4, "results": []})
                    return self.send_json(200, {
                        "query": q, "collection": coll, "verdict": "good", "ms": 18,
                        "results": [
                            {"rank": 1, "title": "Refund Policy", "text": "Full refunds within 30 days of purchase.", "match": 0.82, "ref": "refund-policy", "doc": 3},
                            {"rank": 2, "title": "Shipping FAQ", "text": "Express orders ship same business day.", "match": 0.74, "ref": "shipping-faq", "doc": 4},
                        ],
                    })
                if self.path == "/v1/rag/answer":
                    q = body.get("query", "")
                    if "secret" in q:
                        return self.send_json(200, {"ok": True, "refused": True, "answer": "Not covered in this base.", "used": [], "model": "qwen3"})
                    return self.send_json(200, {
                        "ok": True, "refused": False,
                        "answer": "Refunds are issued within 30 days [1].",
                        "used": [{"n": 1, "title": "Refund Policy", "ref": "refund-policy", "match": 0.82}],
                        "model": "workspace:auto",
                    })
                if self.path == "/v1/rag/docs":
                    ws.docs_added.append(body)
                    return self.send_json(200, {
                        "ok": True, "doc": 99, "chunks": 3, "collection": body.get("collection") or "farm",
                        "title": body.get("title"), "ref": body.get("ref"),
                    })
                if self.path == "/v1/rag/mcp":
                    method = body.get("method")
                    if "id" not in body or body.get("id") is None:
                        self.send_response(202)
                        self.send_header("content-length", "0")
                        self.end_headers()
                        return
                    rid = body.get("id")
                    if method == "initialize":
                        return self.send_json(200, {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2025-03-26", "serverInfo": {"name": "aurel-rag"}}})
                    if method == "tools/list":
                        return self.send_json(200, {"jsonrpc": "2.0", "id": rid, "result": {"tools": [{"name": "rag_bases"}, {"name": "rag_search"}, {"name": "rag_document"}]}})
                    if method == "tools/call":
                        params = body.get("params") or {}
                        name = params.get("name")
                        args = params.get("arguments") or {}
                        if name == "rag_document":
                            if args.get("ref") == "missing":
                                return self.send_json(200, {"jsonrpc": "2.0", "id": rid, "result": {"isError": True, "content": [{"type": "text", "text": "document not found"}]}})
                            payload = {
                                "title": "Refund Policy", "ref": args.get("ref"), "collection": args.get("collection"),
                                "chunks": [{"idx": 1, "text": "Chunk one text."}, {"idx": 2, "text": "Chunk two text."}],
                            }
                            return self.send_json(200, {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": json.dumps(payload)}]}})
                        return self.send_json(200, {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": json.dumps({"called": name, "args": args})}]}})
                    return self.send_json(200, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method not found"}})
                self.send_json(404, {"detail": "not found"})

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def run_entry(*argv, stdin: str = "") -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with redirect_stdout(out), redirect_stderr(err), pytest.MonkeyPatch.context() as mp:
        mp.setattr("sys.stdin", FakePipe(stdin))
        try:
            entry.main(list(argv))
        except SystemExit as e:
            code = int(e.code) if isinstance(e.code, int) else (0 if e.code is None else 1)
    return code, out.getvalue(), err.getvalue()


def test_c_rag_bases_use_search_ask_add_doc_guide_and_fallbacks(home, monkeypatch, tmp_path):
    ws = FakeDirectRAGWorkspace()
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", WS_KEY)
    try:
        ln = wscmds.Link(ws.url, WS_KEY)

        # 1. `rag` (no args) & `rag bases` + `--json`
        lines: list[str] = []
        wscmds.c_rag(ln, [], lines.append)
        out = "\n".join(lines)
        assert "Knowledge bases:" in out and "farm" in out and "faq" in out and "Usage: rag" in out

        lines.clear()
        wscmds.c_rag(ln, ["bases", "--json"], lines.append)
        assert len(json.loads("\n".join(lines))["collections"]) == 2

        # 2. `rag status` keeps existing /v1/tools/knowledge_status path
        lines.clear()
        wscmds.c_rag(ln, ["status"], lines.append)
        assert "17 document(s)" in "\n".join(lines)

        # 3. `rag use <coll>` pins collection, `rag` shows pinned, `rag off` clears
        lines.clear()
        wscmds.c_rag(ln, ["use", "faq"], lines.append)
        assert config.load()["rag_collection"] == "faq"
        assert "Connected RAG collection: faq" in lines[0]

        lines.clear()
        wscmds.c_rag(ln, ["bases"], lines.append)
        assert "(pinned: faq)" in lines[0] and "* faq" in "\n".join(lines)

        # 4. `rag "<query>"` uses /v1/rag/search with pinned collection, or -c override, or "all" -> "farm"
        lines.clear()
        wscmds.c_rag(ln, ["refund", "window"], lines.append)
        out = "\n".join(lines)
        assert "RAG [faq]" in out and "verdict: good" in out and "18 ms" in out and "82%" in out and "Refund Policy (refund-policy)" in out

        lines.clear()
        wscmds.c_rag(ln, ["search", "none", "-c", "farm", "-k", "3"], lines.append)
        assert "No RAG matches" in "\n".join(lines)

        wscmds.c_rag(ln, ["use", "all"], lambda _: None)
        assert config.load()["rag_collection"] == "all"
        wscmds.c_rag(ln, ["shipping"], lambda _: None)
        last_search = [c for c in ws.calls if c[1] == "/v1/rag/search"][-1][2]
        assert last_search["collection"] == "farm"

        wscmds.c_rag(ln, ["off"], lambda _: None)
        assert config.load()["rag_collection"] == ""

        # 5. `--source` uses legacy /v1/tools/knowledge_search
        lines.clear()
        wscmds.c_rag(ln, ["refund", "--source", "wiki"], lines.append)
        assert "legacy-policy.md" in "\n".join(lines)

        # 6. `rag ask` (answered, refused, --json)
        lines.clear()
        wscmds.c_rag(ln, ["ask", "what is the refund window?", "-c", "faq"], lines.append)
        out = "\n".join(lines)
        assert "Refunds are issued within 30 days" in out and "[1] Refund Policy (refund-policy) · 82%" in out and "workspace:auto" in out

        lines.clear()
        wscmds.c_rag(ln, ["ask", "tell me a secret"], lines.append)
        assert "Refused:" in "\n".join(lines)

        lines.clear()
        wscmds.c_rag(ln, ["ask", "refund", "--json"], lines.append)
        assert json.loads("\n".join(lines))["ok"] is True

        # 7. `rag add` from file, --text, and stdin `-`
        doc_file = tmp_path / "Return Rules.md"
        doc_file.write_text("Customers can return items within 30 days.", encoding="utf-8")
        lines.clear()
        wscmds.c_rag(ln, ["add", str(doc_file), "-c", "faq"], lines.append)
        assert "Added doc #99" in "\n".join(lines) and "return-rules" in "\n".join(lines)
        assert ws.docs_added[-1] == {
            "collection": "faq", "title": "Return Rules",
            "text": "Customers can return items within 30 days.", "ref": "return-rules",
        }

        lines.clear()
        wscmds.c_rag(ln, ["add", "--text", "VIP get 45 days.", "--title", "VIP Policy", "--ref", "vip-45", "-c", "faq", "--json"], lines.append)
        assert json.loads("\n".join(lines))["doc"] == 99

        monkeypatch.setattr("sys.stdin", FakePipe("Stdin knowledge entry."))
        lines.clear()
        wscmds.c_rag(ln, ["add", "-", "--title", "Pipe Entry"], lines.append)
        assert "Added doc #99" in "\n".join(lines) and ws.docs_added[-1]["ref"] == "pipe-entry"

        # 8. `rag doc` (success, missing, --json)
        lines.clear()
        wscmds.c_rag(ln, ["doc", "refund-policy", "-c", "faq"], lines.append)
        out = "\n".join(lines)
        assert "Refund Policy" in out and "[1] Chunk one text." in out and "[2] Chunk two text." in out

        lines.clear()
        wscmds.c_rag(ln, ["doc", "missing"], lines.append)
        assert "document not found" in "\n".join(lines)

        lines.clear()
        wscmds.c_rag(ln, ["doc", "refund-policy", "--json"], lines.append)
        assert json.loads("\n".join(lines))["title"] == "Refund Policy"

        # 9. `rag guide` (print & --out)
        lines.clear()
        wscmds.c_rag(ln, ["guide"], lines.append)
        assert "# Aurel RAG Guide" in "\n".join(lines)

        guide_file = tmp_path / "RAG.md"
        lines.clear()
        wscmds.c_rag(ln, ["guide", "--out", str(guide_file)], lines.append)
        assert guide_file.read_text(encoding="utf-8").startswith("# Aurel RAG Guide")
        assert "Saved RAG guide" in "\n".join(lines)
    finally:
        ws.close()

    # 10. 404 fallback on /v1/rag and /v1/rag/search -> legacy knowledge_status / knowledge_search
    ws_old = FakeDirectRAGWorkspace(legacy_only=True)
    try:
        ln_old = wscmds.Link(ws_old.url, WS_KEY)
        lines = []
        wscmds.c_rag(ln_old, ["bases"], lines.append)
        assert "farm" in "\n".join(lines)
        lines.clear()
        wscmds.c_rag(ln_old, ["refund"], lines.append)
        assert "legacy-policy.md" in "\n".join(lines)
    finally:
        ws_old.close()


def test_run_rag_mcp_stdio_bridge_and_cli_entry(home, monkeypatch):
    ws = FakeDirectRAGWorkspace()
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", WS_KEY)
    try:
        ln = wscmds.Link(ws.url, WS_KEY)
        stdin_data = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "rag_search", "arguments": {"query": "refunds"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "rag_search", "arguments": {"query": "refunds", "collection": "custom"}}}),
            "{bad json",
        ]) + "\n"
        out = io.StringIO()
        rc = wscmds.run_rag_mcp(ln, io.StringIO(stdin_data), out, default_collection="faq")
        assert rc == 0

        lines = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        # Notification produced NO output line -> 5 responses for 6 input lines
        assert len(lines) == 5
        assert lines[0]["id"] == 1 and lines[0]["result"]["serverInfo"]["name"] == "aurel-rag"
        assert lines[1]["id"] == 2 and any(t["name"] == "rag_search" for t in lines[1]["result"]["tools"])
        # Default collection 'faq' injected when missing
        call1 = json.loads(lines[2]["result"]["content"][0]["text"])
        assert call1["args"] == {"query": "refunds", "collection": "faq"}
        # Explicit collection preserved
        call2 = json.loads(lines[3]["result"]["content"][0]["text"])
        assert call2["args"] == {"query": "refunds", "collection": "custom"}
        # Parse error returned cleanly as JSON-RPC error
        assert lines[4]["error"]["code"] == -32700

        # End-to-end CLI entrypoint `aurel rag mcp -c faq` emits ONLY pure JSON-RPC on stdout
        code, cli_out, cli_err = run_entry(
            "rag", "mcp", "-c", "faq",
            stdin=json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "rag_document", "arguments": {"ref": "r1"}}}) + "\n",
        )
        assert code == 0 and cli_err == ""
        parsed = json.loads(cli_out.strip())
        doc = json.loads(parsed["result"]["content"][0]["text"])
        assert parsed["id"] == 9 and doc["collection"] == "faq" and doc["ref"] == "r1"
    finally:
        ws.close()


def test_rag_start_flag_tools_permissions_and_prompt(home, model, monkeypatch):
    # --rag flag validation & parsing
    assert start.wants_harness(["--rag", "faq"])
    assert start.parse(["--rag", "faq", "-p", "check"])["rag"] == "faq"
    with pytest.raises(ValueError, match="--rag"):
        start.parse(["--rag"])

    ws = FakeDirectRAGWorkspace()
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", WS_KEY)
    try:
        # 1. General mode WITHOUT rag_collection -> RAG tools NOT attached
        model.add({"text": "no rag"})
        assert run_entry("--general", "-p", "hello")[0] == 0
        tools_no_rag = {t["function"]["name"] for t in model.requests[-1]["body"]["tools"]}
        assert "rag_search" not in tools_no_rag
        assert "Connected RAG knowledge base" not in model.requests[-1]["body"]["messages"][0]["content"]

        # 2. General mode WITH `--rag faq` -> all 5 RAG tools attached + system prompt mentions it
        model.add({"text": "checked faq"})
        assert run_entry("--rag", "faq", "-p", "check refund policy")[0] == 0
        tools_with_rag = {t["function"]["name"] for t in model.requests[-1]["body"]["tools"]}
        assert set(rag_tools.NAMES) <= tools_with_rag
        sys_msg = model.requests[-1]["body"]["messages"][0]["content"]
        assert "Connected RAG knowledge base" in sys_msg and "faq" in sys_msg

        # 3. Workspace mode with workspace connected attaches RAG tools too
        reg = Registry()
        focus.apply(reg, focus.WORKSPACE)
        assert set(rag_tools.NAMES) <= set(reg.tools)
        focus.apply(reg, focus.GENERAL)
        assert not (set(rag_tools.NAMES) & set(reg.tools))

        # 4. Direct execution of all 5 tools + permission gating on rag_add_text
        reg.rag_collection = "faq"
        focus.apply(reg, focus.GENERAL)
        ctx = ToolContext(Path.cwd())
        assert "Customer FAQ" in reg.get("rag_bases").run({}, ctx).text
        assert "Refund Policy" in reg.get("rag_search").run({"query": "refund"}, ctx).text
        assert "Chunk one text." in reg.get("rag_document").run({"ref": "refund-policy"}, ctx).text
        assert "Refunds are issued within 30 days" in reg.get("rag_answer").run({"query": "refund?"}, ctx).text

        add_t = reg.get("rag_add_text")
        assert add_t.kind == "write"
        prev = add_t.preview({"collection": "faq", "title": "New Rule", "text": "hello world"}, ctx)
        assert "faq" in prev and "New Rule" in prev and "11 chars" in prev

        perms = P.Permissions(False, Path.cwd())
        for rname in rag_tools.READS:
            assert perms.check(reg.get(rname), {"query": "x", "ref": "r"}, ctx)[0] == P.ALLOW
        assert perms.check(add_t, {"title": "New Rule", "text": "hello"}, ctx)[0] == P.ASK

        perms.mode = P.PLAN
        assert perms.check(reg.get("rag_search"), {"query": "x"}, ctx)[0] == P.ALLOW
        assert perms.check(add_t, {"title": "New Rule", "text": "hello"}, ctx)[0] == P.DENY

        # Agent loop asks confirmation for rag_add_text and posts when approved
        asked_previews: list = []

        def fake_ask(tool, args, preview, always=""):
            asked_previews.append((tool.name, preview))
            return True, ""

        model.add(
            {"tool_calls": [{"name": "rag_add_text", "arguments": {"title": "SLA", "text": "15m response"}}]},
            {"text": "saved to RAG"},
        )
        sess = sessions.new(str(Path.cwd()), "custom:fake")
        agent = loop.Agent(registry.provider("custom:fake", {}), reg, P.Permissions(False, Path.cwd()), sess, ask=fake_ask, root=Path.cwd())
        list(agent.run("save SLA doc"))
        assert asked_previews and asked_previews[0][0] == "rag_add_text"
        assert "faq" in asked_previews[0][1] and "SLA" in asked_previews[0][1] and "12 chars" in asked_previews[0][1]
        assert ws.docs_added[-1] == {"collection": "faq", "title": "SLA", "text": "15m response", "ref": "sla"}

        # 5. REPL `/rag use` dynamically attaches RAG tools and `/rag off` detaches them
        buf = io.StringIO()
        app = repl.App(registry.provider("custom:fake", {}), {"sandbox": "off"}, read=lambda _="": "", out=buf, tty=False)
        assert "rag_search" not in app.agent.registry.tools
        commands.run(app, "/rag use faq")
        assert "rag_search" in app.agent.registry.tools and app.agent.registry.rag_collection == "faq"
        commands.run(app, "/rag off")
        assert "rag_search" not in app.agent.registry.tools and app.agent.registry.rag_collection == ""
    finally:
        ws.close()


def test_no_emoji_in_rag_modules_and_tests():
    root = Path(__file__).resolve().parent.parent
    files = [
        root / "aurel" / "harness" / "tools" / "rag.py",
        root / "aurel" / "harness" / "config.py",
        root / "aurel" / "harness" / "focus.py",
        root / "aurel" / "harness" / "start.py",
        root / "aurel" / "harness" / "complete.py",
        root / "aurel" / "__main__.py",
        root / "tests" / "test_rag_cli.py",
    ]
    for path in files:
        text = path.read_text(encoding="utf-8")
        for ch in text:
            cp = ord(ch)
            assert not (0x1F000 <= cp <= 0x1FAFF), f"emoji U+{cp:X} found in {path.name}"
            assert cp not in (0x2705, 0x274C, 0x26A0, 0x1F525, 0x1F680), f"emoji U+{cp:X} found in {path.name}"
    # Also check RAG sections of wscmds.py and prompt.py have zero emoji
    ws_text = (root / "aurel" / "harness" / "wscmds.py").read_text(encoding="utf-8")
    rag_part = ws_text.split("RAG_USAGE_HINT", 1)[1].split("def c_logs", 1)[0]
    prompt_text = (root / "aurel" / "harness" / "prompt.py").read_text(encoding="utf-8")
    prompt_part = prompt_text.split("Connected RAG knowledge base", 1)[1]
    for label, part in (("wscmds.py RAG", rag_part), ("prompt.py RAG", prompt_part)):
        for ch in part:
            cp = ord(ch)
            assert not (0x1F000 <= cp <= 0x1FAFF), f"emoji U+{cp:X} found in {label}"
            assert cp not in (0x2705, 0x274C, 0x26A0, 0x1F525, 0x1F680), f"emoji U+{cp:X} found in {label}"
