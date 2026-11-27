"""FastAPI Web Application for Agent Test Harness Dashboard.
Provides REST API and interactive browser interface to run test usecases, inspect execution traces,
filter by categories and labels, manage tags, and import runs from production DB.
"""
import asyncio
import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

from agent_harness.models import AIMode, ConnectorMockMode, RunConfig, RunResult, Usecase
from agent_harness.runner import run_usecase
from agent_harness.capture import export_run_to_fixture, get_cached_vps_db, fetch_from_sqlite
from agent_harness.farms import get_all_farms, get_farm
from agent_harness.rag_benchmark import (
    inspect_rag_query,
    run_rag_benchmark_suite
)
from agent_harness.connectors_inspector import (
    get_all_connectors_summary,
    get_single_connector_detail
)
from agent_harness.findings import (
    get_findings_summary,
    get_finding,
    update_finding,
    add_finding
)
from agent_harness.reports_registry import get_all_reports
from agent_harness.categories import (
    auto_tag_all_usecases,
    filter_usecases,
    get_categories_summary,
    get_labels_summary,
    load_all_usecases,
    load_usecase,
    smart_classify_usecase,
    update_usecase_tags
)

app = FastAPI(title="AI Agents Farm Test Harness", version="1.1.0")

# Local dev tool without login: only pages served from this Mac (localhost / 127.0.0.1 / [::1], any port) may call it.
# CORS alone doesn't stop a cross-site <form> POST or DNS rebinding, so a foreign Origin or Host header is refused outright.
LOCAL_ORIGIN = r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1", "testserver"} | {
    h.strip().lower() for h in os.getenv("HARNESS_ALLOWED_HOSTS", "").split(",") if h.strip()}

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=LOCAL_ORIGIN,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)


def _host_name(host: str) -> str:
    host = (host or "").strip().lower()
    if host.startswith("["):
        return host.split("]")[0] + "]"
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


@app.middleware("http")
async def _local_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and not re.match(LOCAL_ORIGIN, origin):
        return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
    if _host_name(request.headers.get("host", "")) not in LOCAL_HOSTS:
        return JSONResponse({"detail": "unknown Host refused (set HARNESS_ALLOWED_HOSTS to allow it)"}, status_code=403)
    return await call_next(request)

STATIC_DIR = Path(__file__).parent / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# In-memory store for recent test results
RECENT_RESULTS: Dict[str, RunResult] = {}


class RunRequest(BaseModel):
    ai_mode: AIMode = AIMode.MOCKED
    connector_mode: ConnectorMockMode = ConnectorMockMode.AUTO
    deepseek_api_key: Optional[str] = None
    auto_confirm: bool = True
    category: Optional[str] = None
    label: Optional[str] = None


class TagUpdateRequest(BaseModel):
    category: Optional[str] = None
    add_labels: Optional[List[str]] = None
    remove_labels: Optional[List[str]] = None


class CaptureRequest(BaseModel):
    run_id: int
    tenant: str = "dmytro"
    custom_id: Optional[str] = None


class RagInspectRequest(BaseModel):
    query: str
    caller_uid: int = 111


class FindingUpdateRequest(BaseModel):
    priority: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None


class FindingCreateRequest(BaseModel):
    title: str
    priority: str = "p1"
    severity: str = "warning"
    component: str = "agent_core"
    reproduction_test: Optional[str] = None
    description: str
    root_cause: str
    ai_patch_recommendation: str
    notes: Optional[str] = None


class FailureAnalysisRequest(BaseModel):
    usecase_id: str
    failed_step_num: Optional[int] = None
    failed_assertion: Optional[str] = None
    error_message: Optional[str] = None


@app.get("/api/connectors")
async def list_connectors():
    """Return all 54 connectors, their tools, and associated happy/error test cases."""
    return get_all_connectors_summary()


@app.get("/api/connectors/{connector_name}")
async def get_connector_info(connector_name: str):
    """Return single connector detail and its test cases."""
    c = get_single_connector_detail(connector_name)
    if not c:
        raise HTTPException(status_code=404, detail="Connector not found")
    return c


@app.post("/api/connectors/{connector_name}/run")
async def run_connector_tests(connector_name: str, req: RunRequest):
    """Run all usecases belonging to a specific connector."""
    c = get_single_connector_detail(connector_name)
    if not c:
        raise HTTPException(status_code=404, detail="Connector not found")

    cfg = RunConfig(
        ai_mode=req.ai_mode,
        connector_mode=req.connector_mode,
        deepseek_api_key=req.deepseek_api_key or os.getenv("DEEPSEEK_API_KEY", ""),
        auto_confirm_actions=req.auto_confirm
    )

    results = []
    for uid in c.get("test_ids", []):
        uc = load_usecase(uid)
        if not uc:
            continue
        res = await run_usecase(uc, cfg)
        RECENT_RESULTS[uc.id] = res
        results.append(res.model_dump())

    return {
        "connector": connector_name,
        "total": len(results),
        "passed": sum(1 for r in results if r["status"] == "passed"),
        "failed": sum(1 for r in results if r["status"] != "passed"),
        "results": results
    }


@app.get("/api/findings")
async def get_all_findings():
    """Return all prioritized architectural findings, weaknesses, and stats."""
    return get_findings_summary()


@app.post("/api/findings/{finding_id}/update")
async def update_single_finding(finding_id: str, req: FindingUpdateRequest):
    """Update priority, status, or notes for a finding."""
    updated = update_finding(finding_id, priority=req.priority, status=req.status, notes=req.notes)
    if not updated:
        raise HTTPException(status_code=404, detail="Finding not found")
    return {"ok": True, "finding": updated.model_dump()}


@app.post("/api/findings")
async def create_new_finding(req: FindingCreateRequest):
    """Create a new tracked finding or architectural gap."""
    created = add_finding(req.model_dump())
    return {"ok": True, "finding": created.model_dump()}


@app.post("/api/analyze_failure")
async def analyze_failure(req: FailureAnalysisRequest):
    """Analyze a failed test run, inspect the failed assertion/step, and generate root cause diagnosis and patch."""
    uc = load_usecase(req.usecase_id)
    last_res = RECENT_RESULTS.get(req.usecase_id)

    diag = {
        "usecase_id": req.usecase_id,
        "agent": uc.agent if uc else "unknown",
        "category": uc.category if uc else "general",
        "severity": "critical",
        "root_cause": "",
        "suggested_fix": "",
        "code_patch": ""
    }

    if req.error_message and ("503" in req.error_message or "unavailable" in req.error_message.lower()):
        diag["root_cause"] = "External connector returned 503 Service Unavailable or network timeout."
        diag["suggested_fix"] = "Wrap tool execution with exponential backoff retry and notify human via chat with retry countdown."
        diag["code_patch"] = "try:\n    res = await call_tool()\nexcept ToolError as e:\n    await chat.send(f'⚠️ Помилка з'єднання: {e}. Повторимо через 2 хв.')"
    elif req.failed_assertion and "output_contains" in req.failed_assertion:
        diag["root_cause"] = f"Agent output missing expected phrase/data specified in assertion: '{req.failed_assertion}'."
        diag["suggested_fix"] = "Review agent system prompt and knowledge grounding to ensure required figures/dates are explicitly articulated."
        diag["code_patch"] = f"# Prompt directive:\n'Завжди вказуйте точні цифри та умови у відповіді користувачу.'"
    elif req.failed_assertion and "tool_called" in req.failed_assertion:
        diag["root_cause"] = f"Agent skipped expected tool invocation: '{req.failed_assertion}'."
        diag["suggested_fix"] = "Check tool parameter definitions and agent autonomy rules. The model may have hallucinated answering without consulting tools."
        diag["code_patch"] = f"# Agent rule:\n'Before answering inquiries regarding facts, orders or external state, MUST call tool {req.failed_assertion}.'"
    else:
        diag["root_cause"] = "Contract mismatch between expected agent behavior and actual execution trace."
        diag["suggested_fix"] = "Run with DEEPSEEK live AI mode or verify test fixture assertions match connector protocol."

    return diag


@app.post("/api/rag/inspect")
async def api_inspect_rag(req: RagInspectRequest):
    """Inspect query stemming, FTS5 SQL translation, raw hits, and overlap ratios."""
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")
    return await inspect_rag_query(req.query.strip(), uid=req.caller_uid)


@app.post("/api/rag/benchmark")
async def api_run_rag_benchmark():
    """Run comprehensive 15-case RAG benchmark battery in isolated sandbox."""
    report = await run_rag_benchmark_suite()
    return report.model_dump()


@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = STATIC_DIR / "index.html"
    if html_path.is_file():
        return FileResponse(html_path)
    return "<h1>Agent Test Harness UI</h1><p>Static files missing.</p>"


@app.get("/api/farms")
async def list_farms():
    """Return all registered farm setups with agents, business profile, and test status."""
    farms = get_all_farms()
    res = []
    for f in farms:
        cases = []
        for uid in f.usecase_ids:
            uc = load_usecase(uid)
            if uc:
                cases.append({
                    "id": uc.id,
                    "name": uc.name,
                    "agent": uc.agent,
                    "category": uc.category,
                    "last_result": RECENT_RESULTS.get(uc.id).model_dump() if RECENT_RESULTS.get(uc.id) else None
                })
        res.append({
            "id": f.id,
            "name": f.name,
            "icon": f.icon,
            "business_type": f.business_type,
            "description": f.description,
            "business_profile": f.business_profile,
            "knowledge_docs_count": len(f.knowledge_docs),
            "agents_count": len(f.agents),
            "agents": [a.model_dump() for a in f.agents],
            "usecases": cases
        })
    return res


@app.get("/api/farms/{farm_id}")
async def get_single_farm(farm_id: str):
    """Return detailed farm setup including knowledge docs, agents, and usecase previews."""
    f = get_farm(farm_id)
    if not f:
        raise HTTPException(status_code=404, detail="Farm setup not found")
    
    usecases_data = []
    for uid in f.usecase_ids:
        uc = load_usecase(uid)
        if uc:
            usecases_data.append({
                "id": uc.id,
                "name": uc.name,
                "agent": uc.agent,
                "task": uc.task,
                "category": uc.category,
                "labels": uc.labels,
                "last_result": RECENT_RESULTS.get(uc.id).model_dump() if RECENT_RESULTS.get(uc.id) else None
            })
            
    return {
        "farm": f.model_dump(),
        "usecases": usecases_data
    }


@app.post("/api/farms")
async def create_or_update_farm(farm_data: Dict[str, Any]):
    """Create or update a custom farm setup persistently."""
    try:
        from agent_harness.farms import FarmSetup, save_custom_farm
        farm = FarmSetup.model_validate(farm_data)
        save_custom_farm(farm)
        return {"ok": True, "farm": farm.model_dump()}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid farm setup data: {e}")


@app.post("/api/farms/{farm_id}/run")
async def run_farm_tests(farm_id: str, req: RunRequest):
    """Run all usecases belonging to a specific farm setup."""
    f = get_farm(farm_id)
    if not f:
        raise HTTPException(status_code=404, detail="Farm setup not found")
    
    cfg = RunConfig(
        ai_mode=req.ai_mode,
        connector_mode=req.connector_mode,
        deepseek_api_key=req.deepseek_api_key or os.getenv("DEEPSEEK_API_KEY", ""),
        auto_confirm_actions=req.auto_confirm
    )
    
    results = []
    for uid in f.usecase_ids:
        uc = load_usecase(uid)
        if not uc:
            continue
        res = await run_usecase(uc, cfg)
        RECENT_RESULTS[uc.id] = res
        results.append(res.model_dump())
        
    return {
        "farm_id": f.id,
        "farm_name": f.name,
        "total": len(results),
        "passed": sum(1 for r in results if r["status"] == "passed"),
        "failed": sum(1 for r in results if r["status"] != "passed"),
        "results": results
    }


@app.get("/api/categories")
async def get_categories():
    """Return list of categories with test counts and metadata."""
    return get_categories_summary()


@app.get("/api/labels")
async def get_labels():
    """Return all labels and test counts."""
    return get_labels_summary()


@app.get("/api/usecases")
async def get_usecases(
    category: Optional[str] = Query(None),
    label: Optional[str] = Query(None),
    q: Optional[str] = Query(None)
):
    """Return list of usecases with optional filtering by category, label, or search text."""
    cases = filter_usecases(category=category, label=label, query=q)
    return [
        {
            "id": c.id,
            "name": c.name,
            "description": c.description,
            "agent": c.agent,
            "category": c.category,
            "labels": c.labels,
            "task": c.task,
            "assertions_count": len(c.assertions),
            "metadata": c.metadata,
            "last_result": RECENT_RESULTS.get(c.id).model_dump() if RECENT_RESULTS.get(c.id) else None
        }
        for c in cases
    ]


@app.get("/api/usecases/{case_id}")
async def get_single_usecase(case_id: str):
    c = load_usecase(case_id)
    if not c:
        raise HTTPException(status_code=404, detail="Usecase not found")
    return {
        "usecase": c.model_dump(),
        "last_result": RECENT_RESULTS.get(c.id).model_dump() if RECENT_RESULTS.get(c.id) else None
    }


@app.post("/api/usecases/{case_id}/tags")
async def update_tags(case_id: str, req: TagUpdateRequest):
    """Update category and labels for a usecase."""
    updated = update_usecase_tags(case_id, category=req.category, add_labels=req.add_labels, remove_labels=req.remove_labels)
    if not updated:
        raise HTTPException(status_code=404, detail="Usecase not found")
    return {"ok": True, "usecase": updated.model_dump()}


@app.post("/api/usecases/{case_id}/auto_tag")
async def auto_tag(case_id: str):
    """Run AI classification rules on a usecase to automatically determine category and labels."""
    c = load_usecase(case_id)
    if not c:
        raise HTTPException(status_code=404, detail="Usecase not found")
    cat, tags = smart_classify_usecase(c)
    updated = update_usecase_tags(c.id, category=cat, add_labels=tags)
    return {"ok": True, "category": cat, "labels": tags, "usecase": updated.model_dump() if updated else None}


@app.post("/api/auto_tag_all")
async def auto_tag_all():
    """Run AI classification across all usecases."""
    return auto_tag_all_usecases()


@app.post("/api/run/{case_id}")
async def run_single(case_id: str, req: RunRequest):
    c = load_usecase(case_id)
    if not c:
        raise HTTPException(status_code=404, detail="Usecase not found")

    cfg = RunConfig(
        ai_mode=req.ai_mode,
        connector_mode=req.connector_mode,
        deepseek_api_key=req.deepseek_api_key or os.getenv("DEEPSEEK_API_KEY", ""),
        auto_confirm_actions=req.auto_confirm
    )

    res = await run_usecase(c, cfg)
    RECENT_RESULTS[c.id] = res
    return res.model_dump()


@app.post("/api/run_all")
async def run_all(req: RunRequest):
    """Run all usecases matching optional category and label filters."""
    cases = filter_usecases(category=req.category, label=req.label)
    cfg = RunConfig(
        ai_mode=req.ai_mode,
        connector_mode=req.connector_mode,
        deepseek_api_key=req.deepseek_api_key or os.getenv("DEEPSEEK_API_KEY", ""),
        auto_confirm_actions=req.auto_confirm,
        category=req.category,
        label=req.label
    )

    results = []
    for c in cases:
        res = await run_usecase(c, cfg)
        RECENT_RESULTS[c.id] = res
        results.append(res.model_dump())

    return {
        "total": len(results),
        "passed": sum(1 for r in results if r["status"] == "passed"),
        "failed": sum(1 for r in results if r["status"] != "passed"),
        "filter": {"category": req.category, "label": req.label},
        "results": results
    }


@app.post("/api/capture")
async def capture_run(req: CaptureRequest):
    fixture_path = export_run_to_fixture(req.run_id, req.tenant, req.custom_id)
    if not fixture_path:
        raise HTTPException(status_code=400, detail=f"Failed to extract run #{req.run_id} from database")
    c = load_usecase(fixture_path.stem)
    if c:
        cat, tags = smart_classify_usecase(c)
        update_usecase_tags(c.id, category=cat, add_labels=tags)
        c = load_usecase(c.id)
    return {"ok": True, "fixture_id": fixture_path.stem, "usecase": c.model_dump() if c else None}


@app.get("/api/db/recent_runs")
async def get_recent_db_runs(tenant: str = "dmytro", limit: int = 15):
    """List recent runs from local or cached VPS SQLite DB to pick which one to capture."""
    db_path = get_cached_vps_db(tenant)
    if not db_path or not db_path.is_file():
        return {"runs": [], "error": f"No DB found for tenant {tenant}"}

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, started_at, agent, status, substr(task, 1, 100) as task FROM runs ORDER BY id DESC LIMIT ?", (limit,))
        return {"runs": [dict(r) for r in cur.fetchall()], "db": str(db_path.name)}
    finally:
        conn.close()


@app.get("/api/reports")
async def list_reports(q: Optional[str] = None):
    """List all generated architecture, research and executive reports with optional search."""
    reports = get_all_reports()
    if q:
        ql = q.lower()
        reports = [
            r for r in reports
            if ql in r["title"].lower() or ql in r["summary"].lower() or any(ql in t.lower() for t in r.get("tags", []))
        ]
    return {"total": len(reports), "reports": reports}


def serve(host: str = "127.0.0.1", port: int = 8008):
    """Start uvicorn server for harness dashboard."""
    print(f"\n🌐 Starting Agent Test Harness Web Dashboard on http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    serve()
