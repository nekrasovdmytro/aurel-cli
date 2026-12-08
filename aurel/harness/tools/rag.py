"""Direct RAG knowledge-base tools for the aurel AI harness.

Attached when a workspace Link is available AND either `focus == "workspace"` OR `rag_collection` is configured (`--rag COLL`,
`/rag use COLL`, or `config.json`). Read tools run without asking; `rag_add_text` is a write tool and asks for confirmation
in normal permission mode.
"""
from __future__ import annotations

import json
import re
import textwrap

from ... import cli
from ..models import registry as models
from .base import Tool, ToolResult

NAMES = ("rag_bases", "rag_search", "rag_document", "rag_answer", "rag_add_text")
READS = ("rag_bases", "rag_search", "rag_document", "rag_answer")
DEFAULT_COLL = "farm"


def slugify(text: str) -> str:
    """Turn a filename stem or title into a clean ASCII-friendly slug."""
    s = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return s or "doc"


def default_collection(pinned: str = "") -> str:
    """Resolve effective collection: pinned collection when set and not 'all', else 'farm'."""
    p = str(pinned or "").strip()
    return p if p and p != "all" else DEFAULT_COLL


def available(reg=None) -> bool:
    """True when a workspace Link (url + key, or attached Workspace) is available."""
    url, _ = models.workspace()
    if url:
        return True
    ws = getattr(reg, "workspace", None) if reg is not None else None
    return bool(ws and getattr(ws, "url", ""))


def _creds(reg=None) -> tuple[str, str]:
    url, key = models.workspace()
    if url:
        return url, key
    ws = getattr(reg, "workspace", None) if reg is not None else None
    if ws and getattr(ws, "url", ""):
        return ws.url, getattr(ws, "key", "")
    raise cli.ApiError(0, "no workspace is connected — /login URL connects one")


def _call(method: str, path: str, body=None, timeout: int = 60, reg=None):
    url, key = _creds(reg)
    return cli.call(method, path, body, timeout=timeout, url=url, key=key)


def unwrap_mcp_result(resp) -> tuple[bool, object]:
    """Extract (ok, payload) from a JSON-RPC 2.0 MCP tools/call response."""
    if not isinstance(resp, dict):
        return True, resp
    if resp.get("error"):
        err = resp["error"]
        msg = err.get("message") if isinstance(err, dict) else str(err)
        return False, str(msg or "MCP error")
    res = resp.get("result") if "result" in resp else resp
    if isinstance(res, dict):
        if res.get("isError"):
            content = res.get("content")
            if isinstance(content, list):
                txt = "\n".join(str(c.get("text") or "") for c in content if isinstance(c, dict) and c.get("text"))
                if txt:
                    return False, txt
            return False, json.dumps(res, ensure_ascii=False)
        if res.get("structuredContent") is not None:
            return True, res["structuredContent"]
        if isinstance(res.get("content"), list):
            parts = [str(c.get("text") or "") for c in res["content"] if isinstance(c, dict) and "text" in c]
            joined = "\n".join(parts).strip()
            if joined:
                try:
                    return True, json.loads(joined)
                except ValueError:
                    return True, joined
    return True, res


def format_bases(data: dict, pinned: str = "") -> list[str]:
    """Format GET /v1/rag response into human-readable lines."""
    colls = data.get("collections") if isinstance(data, dict) else None
    colls = colls if isinstance(colls, list) else []
    pin_note = f" (pinned: {pinned})" if pinned else ""
    lines = [f"Knowledge bases{pin_note}:"]
    if not colls:
        lines.append("  (no collections yet)")
        return lines
    for c in colls:
        if not isinstance(c, dict):
            lines.append(f"  - {c}")
            continue
        name = str(c.get("name") or "")
        mark = "*" if pinned and name == pinned else " "
        title = str(c.get("title") or name)
        docs = c.get("docs")
        chunks = c.get("chunks")
        counts = []
        if docs is not None:
            counts.append(f"{docs} doc(s)")
        if chunks is not None:
            counts.append(f"{chunks} chunk(s)")
        kind = str(c.get("kind") or "")
        if kind:
            counts.append(kind)
        meta = " · ".join(counts)
        about = str(c.get("about") or "").strip()
        head = f" {mark} {name:<14} {title}"
        if meta:
            head += f"  [{meta}]"
        lines.append(head)
        if about:
            lines.append(f"      {about}")
    return lines


def format_search(res: dict, query: str, collection: str) -> list[str]:
    """Format POST /v1/rag/search response into clean lines."""
    results = res.get("results") if isinstance(res, dict) else []
    results = results if isinstance(results, list) else []
    coll = (res.get("collection") if isinstance(res, dict) else "") or collection
    verdict = (res.get("verdict") if isinstance(res, dict) else "") or ("good" if results else "none")
    ms = res.get("ms") if isinstance(res, dict) else None
    lat = f" · {ms} ms" if ms is not None else ""
    lines = [f"RAG [{coll}] · verdict: {verdict} · {len(results)} hit(s){lat}"]
    if not results:
        lines.append(f"No RAG matches for «{query}».")
        return lines
    for idx, h in enumerate(results, 1):
        if not isinstance(h, dict):
            lines.append(f"  #{idx}  {h}")
            continue
        rank = h.get("rank") or idx
        match = h.get("match")
        pct = f"{round(float(match) * 100):>3}%" if isinstance(match, (int, float)) else "    "
        title = str(h.get("title") or h.get("ref") or "match")
        ref = str(h.get("ref") or "")
        ref_str = f" ({ref})" if ref and ref != title else ""
        lines.append(f"  #{rank}  {pct}  {title}{ref_str}")
        text = " ".join(str(h.get("text") or "").split())
        if text:
            if len(text) > 400:
                text = text[:397] + "..."
            lines.append(textwrap.fill(text, width=96, initial_indent="      ", subsequent_indent="      "))
    return lines


def format_answer(res: dict) -> list[str]:
    """Format POST /v1/rag/answer response into clean lines."""
    if not isinstance(res, dict):
        return [str(res)]
    lines: list[str] = []
    if res.get("refused"):
        lines.append("Refused: " + str(res.get("answer") or res.get("reason") or "cannot answer from this knowledge base"))
    else:
        ans = str(res.get("answer") or "").strip()
        if ans:
            lines.extend(ans.splitlines())
    used = res.get("used") or []
    if isinstance(used, list) and used:
        lines.append("Sources:")
        for u in used:
            if not isinstance(u, dict):
                lines.append(f"  - {u}")
                continue
            n = u.get("n", "")
            title = str(u.get("title") or u.get("ref") or "")
            ref = str(u.get("ref") or "")
            ref_str = f" ({ref})" if ref and ref != title else ""
            match = u.get("match")
            pct = f" · {round(float(match) * 100)}%" if isinstance(match, (int, float)) else ""
            lines.append(f"  [{n}] {title}{ref_str}{pct}")
    if res.get("model"):
        lines.append(f"  model: {res['model']}")
    return lines


def format_document(data, ref: str = "") -> list[str]:
    """Format rag_document MCP payload into clean lines."""
    if isinstance(data, str):
        return data.splitlines() or ["(empty document)"]
    if not isinstance(data, dict):
        return [json.dumps(data, ensure_ascii=False, indent=1)]
    title = str(data.get("title") or data.get("ref") or ref or "Document")
    coll = str(data.get("collection") or "")
    doc_ref = str(data.get("ref") or ref or "")
    meta = [x for x in (coll, doc_ref if doc_ref != title else "") if x]
    lines = [title + (f" ({' · '.join(meta)})" if meta else "")]
    chunks = data.get("chunks")
    if isinstance(chunks, list):
        for i, ch in enumerate(chunks, 1):
            if isinstance(ch, dict):
                idx = ch.get("idx") or ch.get("chunk") or i
                txt = str(ch.get("text") or "").strip()
                lines.append(f"[{idx}] {txt}")
            else:
                lines.append(f"[{i}] {ch}")
    elif data.get("text"):
        lines.extend(str(data["text"]).splitlines())
    else:
        lines.append(json.dumps(data, ensure_ascii=False, indent=1))
    return lines


def _err(e: Exception, what: str) -> ToolResult:
    return ToolResult(False, f"error: {e}", f"✗ {what} failed")


# ── Tool factories ──

def bases_tool(get_coll=lambda: "", reg=None) -> Tool:
    def run(args, ctx):
        try:
            data = _call("GET", "/v1/rag", timeout=30, reg=reg) or {}
        except cli.ApiError as e:
            if e.status not in (404, 405):
                return _err(e, "rag_bases")
            try:
                r = _call("POST", "/v1/tools/knowledge_status", {"args": {}}, timeout=30, reg=reg) or {}
            except (cli.ApiError, OSError) as e2:
                return _err(e2, "rag_bases")
            if r.get("status") != "done":
                return ToolResult(False, str(r.get("reason") or r.get("error") or "knowledge_status unavailable"), "✗ rag_bases refused")
            data = r.get("result") or {}
        except OSError as e:
            return _err(e, "rag_bases")
        lines = format_bases(data, pinned=get_coll())
        colls = data.get("collections") if isinstance(data, dict) else []
        return ToolResult(True, "\n".join(lines), f"rag_bases: {len(colls or [])} collection(s)")

    return Tool(
        "rag_bases",
        "List available workspace RAG knowledge bases (name, title, document/chunk counts, description).",
        {"type": "object", "properties": {}},
        "read",
        run,
    )


def search_tool(get_coll=lambda: "", reg=None) -> Tool:
    def run(args, ctx):
        query = str(args.get("query") or "").strip()
        if not query:
            return ToolResult(False, "query must not be empty", "✗ empty query")
        coll = str(args.get("collection") or "").strip() or default_collection(get_coll())
        try:
            k = max(1, min(20, int(args.get("k") or 6)))
        except (TypeError, ValueError):
            k = 6
        try:
            res = _call("POST", "/v1/rag/search", {"query": query, "collection": coll, "k": k}, timeout=60, reg=reg) or {}
            lines = format_search(res, query, coll)
            hits = res.get("results") or []
            verdict = res.get("verdict") or ("good" if hits else "none")
            return ToolResult(True, "\n".join(lines), f"rag_search [{coll}]: {len(hits)} hit(s) ({verdict})")
        except cli.ApiError as e:
            if e.status != 404:
                return _err(e, "rag_search")
            try:
                r = _call("POST", "/v1/tools/knowledge_search", {"args": {"query": query, "collection": coll, "k": k}}, timeout=60, reg=reg) or {}
            except (cli.ApiError, OSError) as e2:
                return _err(e2, "rag_search")
            if r.get("status") != "done":
                return ToolResult(False, str(r.get("reason") or r.get("error") or "knowledge_search failed"), "✗ rag_search failed")
            hits = r.get("result") or []
            if not hits:
                return ToolResult(True, f"No RAG matches for «{query}».", f"rag_search [{coll}]: 0 hit(s)")
            lines = [f"RAG [{coll}] · {len(hits)} hit(s)"]
            for i, h in enumerate(hits, 1):
                if isinstance(h, dict):
                    sc = f"[{float(h['score']):.2f}] " if isinstance(h.get("score"), (int, float)) else ""
                    lines.append(f"  {i}. {sc}{h.get('title') or h.get('source') or 'match'}")
                    txt = " ".join(str(h.get("text") or h.get("snippet") or "").split())
                    if txt:
                        lines.append("     " + txt[:300])
                else:
                    lines.append(f"  {i}. {h}")
            return ToolResult(True, "\n".join(lines), f"rag_search [{coll}]: {len(hits)} hit(s)")
        except OSError as e:
            return _err(e, "rag_search")

    return Tool(
        "rag_search",
        "Search a workspace RAG knowledge base for relevant passages with match scores and document refs.",
        {
            "type": "object",
            "required": ["query"],
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "collection": {"type": "string", "description": "Collection name (optional; defaults to pinned collection or 'farm')"},
                "k": {"type": "integer", "description": "Maximum results (1-20, default 6)"},
            },
        },
        "read",
        run,
    )


def document_tool(get_coll=lambda: "", reg=None) -> Tool:
    def run(args, ctx):
        ref = str(args.get("ref") or "").strip()
        if not ref:
            return ToolResult(False, "ref must not be empty", "✗ empty ref")
        coll = str(args.get("collection") or "").strip() or default_collection(get_coll())
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "rag_document", "arguments": {"collection": coll, "ref": ref}}}
        try:
            resp = _call("POST", "/v1/rag/mcp", body, timeout=60, reg=reg) or {}
        except (cli.ApiError, OSError) as e:
            return _err(e, "rag_document")
        ok, payload = unwrap_mcp_result(resp)
        if not ok:
            return ToolResult(False, str(payload), f"✗ rag_document [{coll}]: {ref}")
        lines = format_document(payload, ref=ref)
        return ToolResult(True, "\n".join(lines), f"rag_document [{coll}]: {ref}")

    return Tool(
        "rag_document",
        "Fetch all chunks of a document from a workspace RAG knowledge base by its ref.",
        {
            "type": "object",
            "required": ["ref"],
            "properties": {
                "ref": {"type": "string", "description": "Document ref (slug or filename)"},
                "collection": {"type": "string", "description": "Collection name (optional; defaults to pinned collection or 'farm')"},
            },
        },
        "read",
        run,
    )


def answer_tool(get_coll=lambda: "", reg=None) -> Tool:
    def run(args, ctx):
        query = str(args.get("query") or "").strip()
        if not query:
            return ToolResult(False, "query must not be empty", "✗ empty query")
        coll = str(args.get("collection") or "").strip() or default_collection(get_coll())
        try:
            res = _call("POST", "/v1/rag/answer", {"query": query, "collection": coll}, timeout=120, reg=reg) or {}
        except (cli.ApiError, OSError) as e:
            return _err(e, "rag_answer")
        lines = format_answer(res)
        state = "refused" if isinstance(res, dict) and res.get("refused") else "answered"
        return ToolResult(True, "\n".join(lines) or "(no answer)", f"rag_answer [{coll}]: {state}")

    return Tool(
        "rag_answer",
        "Get a cited answer from a workspace RAG knowledge base's answer model.",
        {
            "type": "object",
            "required": ["query"],
            "properties": {
                "query": {"type": "string", "description": "Question to answer"},
                "collection": {"type": "string", "description": "Collection name (optional; defaults to pinned collection or 'farm')"},
            },
        },
        "read",
        run,
    )


def add_text_tool(get_coll=lambda: "", reg=None) -> Tool:
    def preview(args, ctx=None) -> str:
        coll = str(args.get("collection") or "").strip() or default_collection(get_coll())
        title = str(args.get("title") or "").strip() or "(untitled)"
        chars = len(str(args.get("text") or ""))
        return f"Add to RAG [{coll}]: {title} ({chars} chars)"

    def target(args, ctx=None) -> str:
        coll = str(args.get("collection") or "").strip() or default_collection(get_coll())
        ref = str(args.get("ref") or "").strip() or slugify(str(args.get("title") or "doc"))
        return f"rag://{coll}/{ref}"

    def run(args, ctx):
        title = str(args.get("title") or "").strip()
        text = str(args.get("text") or "")
        if not title or not text.strip():
            return ToolResult(False, "title and non-empty text are required", "✗ invalid arguments")
        coll = str(args.get("collection") or "").strip() or default_collection(get_coll())
        ref = str(args.get("ref") or "").strip() or slugify(title)
        try:
            r = _call("POST", "/v1/rag/docs", {"collection": coll, "title": title, "text": text, "ref": ref}, timeout=120, reg=reg) or {}
        except (cli.ApiError, OSError) as e:
            return _err(e, "rag_add_text")
        doc_id = r.get("doc", "?")
        chunks = r.get("chunks", "?")
        out_coll = r.get("collection") or coll
        return ToolResult(True, f"Added doc #{doc_id} «{title}» to {out_coll} ({chunks} chunk(s), ref: {ref})",
                          f"rag_add_text [{out_coll}]: {title}")

    return Tool(
        "rag_add_text",
        "Add a text document to a workspace RAG knowledge base (asks confirmation in normal mode).",
        {
            "type": "object",
            "required": ["title", "text"],
            "properties": {
                "title": {"type": "string", "description": "Document title"},
                "text": {"type": "string", "description": "Document UTF-8 text content"},
                "collection": {"type": "string", "description": "Target collection (optional; defaults to pinned collection or 'farm')"},
                "ref": {"type": "string", "description": "Optional document slug/ref"},
            },
        },
        "write",
        run,
        preview=preview,
        target=target,
    )


def attach(reg) -> None:
    """Attach the 5 direct RAG tools to `reg`."""
    get_coll = lambda: str(getattr(reg, "rag_collection", "") or "").strip()
    for factory in (bases_tool, search_tool, document_tool, answer_tool, add_text_tool):
        reg.add(factory(get_coll, reg=reg))


def detach(reg) -> None:
    """Remove all direct RAG tools from `reg`."""
    for n in NAMES:
        reg.tools.pop(n, None)
    reg.wire = {w: n for w, n in reg.wire.items() if n in reg.tools}
