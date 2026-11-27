"""Findings & Weaknesses Hub for Agent Test Harness.
Tracks prioritized architectural flaws, edge-case regressions, and provides structured handover
for autonomous agents to prioritize and apply fixes.
"""
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

FINDINGS_FILE = Path(__file__).parent / "fixtures" / "findings.json"
log = logging.getLogger("agent_harness.findings")


class Finding(BaseModel):
    id: str
    title: str
    priority: str = Field(default="p1", description="p0 (blocker), p1 (high), p2 (medium), p3 (low)")
    severity: str = Field(default="warning", description="critical, warning, info")
    status: str = Field(default="open", description="open, in_progress, resolved")
    category: str = Field(default="general", description="context_budget, memory, actions, connectors, prompts, rag, safety")
    component: str = Field(default="agent_core")
    reproduction_test: Optional[str] = None
    description: str
    root_cause: str
    ai_patch_recommendation: str
    notes: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())


INITIAL_FINDINGS: List[Dict[str, Any]] = [
    {
        "id": "FIND-001",
        "title": "Placebo Promise: Conversational Learning Gap",
        "priority": "p0",
        "severity": "critical",
        "status": "open",
        "component": "agent_core/memory",
        "reproduction_test": "threads_human_feedback_learning",
        "description": "When a human user explicitly requests: 'Remember this for future: never use hashtags, put link in bio', the agent responds politely that it remembered, but no persistent rule is saved to SQLite. After context compaction, the agent repeats the exact same mistake.",
        "root_cause": "The agent loop does not expose a micro-memory tool (e.g. `save_agent_rule`) to conversational agents during normal chat turns. Only the /teach command or RAG manual entry was available.",
        "ai_patch_recommendation": "Implement RFC-001: Add `agent_rules` table in SQLite, expose sanitized `add_rule(text, category)` tool with a hard 15-rule/1,500 token budget injected into system prompts."
    },
    {
        "id": "FIND-002",
        "title": "Orphan Action Draft Accumulation on Revisions",
        "priority": "p1",
        "severity": "critical",
        "status": "resolved",
        "category": "actions",
        "component": "agent_core/actions",
        "reproduction_test": "threads_human_feedback_learning",
        "description": "When a user asks to rewrite a post draft, the agent invokes `th_publish` a second time, leaving the first rejected draft in the `actions` table with status `pending`. If the user taps 'Approve All' or bulk triggers fire, both drafts get posted.",
        "root_cause": "Tool dispatch does not mark previous pending action drafts for the same target platform/session as superseded or replaced when a replacement draft is proposed.",
        "ai_patch_recommendation": "In `actions.py`, when a new action is registered in the same conversation thread with the same tool name, automatically mark earlier pending actions as `superseded_by: <new_action_id>` or `archived`."
    },
    {
        "id": "FIND-003",
        "title": "Silent Connector 503 Failure Without Human Fallback",
        "priority": "p1",
        "severity": "warning",
        "status": "resolved",
        "category": "connectors",
        "component": "connectors/error_handling",
        "reproduction_test": "threads_network_error",
        "description": "When external social or email APIs return 503 Service Unavailable or 429 Rate Limit, the agent sometimes logs an internal exception but produces a vague or confusing error message to the customer.",
        "root_cause": "Connectors raise generic ToolError without structured retry/backoff hints and Ukrainian error summaries for the user.",
        "ai_patch_recommendation": "Standardize ToolError with a `user_friendly_uk` message and retry countdown, allowing the agent to inform the human: 'Сервіс тимчасово недоступний (503). Спробуємо повторити через 5 хвилин'."
    },
    {
        "id": "FIND-004",
        "title": "Default Social Copy Hype Word & Hashtag Cringe",
        "priority": "p2",
        "severity": "warning",
        "status": "resolved",
        "category": "prompts",
        "component": "bots/fox/profiles",
        "reproduction_test": "threads_human_feedback_learning",
        "description": "Default generated copy for Threads and Instagram includes excessive hashtags (#AI #Tech #Innovation) and buzzwords ('revolutionary', 'game-changing') that modern audiences perceive as low-effort spam.",
        "root_cause": "System prompt for social content generation lacks negative constraints against hashtags and corporate hype adjectives.",
        "ai_patch_recommendation": "Update social agent prompts with strict negative rules: 'No hashtags on Threads, no hype adjectives (game-changing, revolutionary), write crisp human conversational hooks'."
    },
    {
        "id": "FIND-005",
        "title": "RAG Vocabulary Mismatch on Ukrainian Synonyms",
        "priority": "p2",
        "severity": "warning",
        "status": "resolved",
        "category": "rag",
        "component": "rag/fts5",
        "reproduction_test": "support_rag_faq_lookup",
        "description": "When clients search using colloquial Ukrainian words (e.g. 'Скільки коштує?' or 'Розцінки') while the knowledge base uses 'Вартість послуг', FTS5 exact stem matching scores drop, potentially causing guardrail fallbacks.",
        "root_cause": "FTS5 SQLite table only stems standard grammatical word endings, lacking query synonym expansion for common e-commerce & service queries.",
        "ai_patch_recommendation": "Add a lightweight Ukrainian synonym dictionary to `rag.py` that expands high-frequency terms ('коштує' -> 'вартість OR ціна OR тариф') before FTS query execution."
    },
    {
        "id": "FIND-006",
        "title": "Production SAFETY_HOLD Rate-Limiter Leak in Test Sandboxes",
        "priority": "p0",
        "severity": "critical",
        "status": "resolved",
        "component": "safety.py / settings.py",
        "reproduction_test": "multi_turn_ecom_dispute_stress",
        "description": "Batch execution of tests simulating tool calls tripped safety.py's rate limit ('25 messages / posts sent within 10 minutes') which wrote SAFETY_HOLD to the repository root. Since settings.stopped() checked for HOLD_FILE.exists() without verifying test mode, all subsequent test runs terminated at step 0 within 54ms, reporting silent assertion failures.",
        "root_cause": "safety.trip() and settings.stopped() lacked test-mode isolation (BUILDER_TEST=1), allowing ephemeral test operations to alter host repository safety locks.",
        "ai_patch_recommendation": "Add test_mode bypass: if os.getenv('BUILDER_TEST') == '1': return False in settings.stopped() and return in safety.trip(). Applied and verified."
    },
    {
        "id": "FIND-007",
        "title": "Silent Turn Loop Termination on Agent Emergency Halt (⏹ Stopped.)",
        "priority": "p1",
        "severity": "warning",
        "status": "resolved",
        "component": "agent.py / agent_harness/runner.py",
        "reproduction_test": "multi_turn_ecom_dispute_stress",
        "description": "When an agent run terminates early due to emergency stop, rate limit, or lock, agent.py returns final text '⏹ Stopped.' without raising an exception. The harness runner evaluated assertions against the empty trace, misreporting missing tool calls without revealing that an emergency stop triggered.",
        "root_cause": "Runner did not check for stopped flags or '⏹ Stopped.' output before asserting tool calls.",
        "ai_patch_recommendation": "Add early-exit check in runner.py: if agent_res.get('stopped') or '⏹ Stopped.' in final_output, mark run as error with diagnostic notice and UI warning banner. Applied and verified."
    },
    {
        "id": "FIND-008",
        "title": "Tool Signature Mismatches on Order Notes & Ads Studio Generator",
        "priority": "p2",
        "severity": "warning",
        "status": "resolved",
        "component": "connectors/woocommerce.py / connectors/ads_studio.py",
        "reproduction_test": "woocommerce_inventory_order_happy",
        "description": "In WooCommerce, wc_order_note requires argument 'text' rather than 'note'. In Ads Studio, ad_copy requires 'goal'. When LLMs or mocks pass intuitive synonyms, agent.py line 1280 silently aborts the tool call with missing required args.",
        "root_cause": "Inconsistent parameter naming across connectors ('text' vs 'note' vs 'comment').",
        "ai_patch_recommendation": "Support parameter alias normalization in connectors (e.g. text = args.get('text') or args.get('note')). Aligned all fixture definitions."
    },
    {
        "id": "FIND-009",
        "title": "Unfiltered Tool Schema Bloat in Specialized Agent Turns",
        "priority": "p1",
        "severity": "warning",
        "status": "resolved",
        "category": "context_budget",
        "component": "agent_core/tool_masking",
        "reproduction_test": "multi_turn_ecom_dispute_stress",
        "description": "Agent system prompts inject all 54 registered connector tool schemas (~2,989 tokens) even for single-purpose agents (e.g. Support, Sales, Cleaner) that only require 3-5 tools. This bloats context consumption by >60% on every single turn before conversation dialogue begins.",
        "root_cause": "agent.py lacks role-based tool pruning: tool descriptions are compiled globally rather than masked to the agent's explicit tool whitelist.",
        "ai_patch_recommendation": "Implement role-based tool schema masking in agent.py: compile only tools present in agent['tools'] before LLM dispatch, saving ~1,800 tokens per turn."
    },
    {
        "id": "FIND-010",
        "title": "Multi-Turn RAG Context Re-Injection Duplication",
        "priority": "p2",
        "severity": "warning",
        "status": "open",
        "category": "context_budget",
        "component": "rag/context_injector",
        "reproduction_test": "multi_turn_enterprise_onboarding_stress",
        "description": "In multi-turn chat sessions, previous turn RAG search snippets remain in conversation history, while new turns re-query FTS5 and inject overlapping knowledge snippets. By turn 4+, knowledge tokens balloon to 3,500+ tokens, pushing dialogue history toward eviction.",
        "root_cause": "RAG context injector attaches retrieved documents to the system message on every turn without deduplicating against documents already present in active dialogue history.",
        "ai_patch_recommendation": "Add ephemeral session document tracking. Only inject delta RAG hits not already referenced in recent history turns, or clear old RAG blocks when compacting dialogue turns."
    },
    {
        "id": "FIND-011",
        "title": "Zero-Token Sensor Predicates for Background Polling Routines",
        "priority": "p1",
        "severity": "warning",
        "status": "open",
        "category": "context_budget",
        "component": "connectors/routines.py",
        "reproduction_test": "routine_monthly_followup_schedule",
        "description": "Background routines scheduled for periodic checking (e.g. check email or Instagram every 30 min) spin up full LLM contexts (~7,000 tokens) even when 0 new messages exist. Over 30 days, idle checks waste ~9.7M tokens on doing nothing.",
        "root_cause": "routines.py executes agent.run_and_deliver() indiscriminately on every schedule interval without first checking if the underlying resource has pending items.",
        "ai_patch_recommendation": "Implement RFC-004: Add 0-token sensor gates to routines table (sensor_tool, sensor_args). Run native Python connector check first; awaken LLM only when payload is non-empty, and inject pre-fetched items directly."
    }
]


def load_findings() -> List[Finding]:
    """Load all findings from JSON storage, initializing default findings if missing."""
    if not FINDINGS_FILE.exists():
        FINDINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(FINDINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(INITIAL_FINDINGS, f, indent=2, ensure_ascii=False)
        return [Finding(**item) for item in INITIAL_FINDINGS]

    try:
        with open(FINDINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return [Finding(**item) for item in data]
    except Exception as e:
        log.error(f"Error loading findings: {e}")
        return [Finding(**item) for item in INITIAL_FINDINGS]


def save_findings(findings: List[Finding]) -> None:
    """Save findings list to JSON storage."""
    FINDINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(FINDINGS_FILE, "w", encoding="utf-8") as f:
        json.dump([f.model_dump() for f in findings], f, indent=2, ensure_ascii=False)


def get_finding(finding_id: str) -> Optional[Finding]:
    findings = load_findings()
    for f in findings:
        if f.id == finding_id:
            return f
    return None


def update_finding(finding_id: str, priority: Optional[str] = None, status: Optional[str] = None, notes: Optional[str] = None) -> Optional[Finding]:
    findings = load_findings()
    updated = None
    for idx, f in enumerate(findings):
        if f.id == finding_id:
            if priority:
                f.priority = priority.lower()
            if status:
                f.status = status.lower()
            if notes is not None:
                f.notes = notes
            f.updated_at = datetime.utcnow().isoformat()
            findings[idx] = f
            updated = f
            break

    if updated:
        save_findings(findings)
    return updated


def add_finding(data: Dict[str, Any]) -> Finding:
    findings = load_findings()
    new_id = data.get("id")
    if not new_id:
        existing_nums = [int(f.id.split("-")[-1]) for f in findings if f.id.startswith("FIND-") and f.id.split("-")[-1].isdigit()]
        next_num = max(existing_nums, default=0) + 1
        new_id = f"FIND-{next_num:03d}"
    
    data["id"] = new_id
    finding = Finding(**data)
    findings.append(finding)
    save_findings(findings)
    return finding


def get_findings_summary() -> Dict[str, Any]:
    findings = load_findings()
    total = len(findings)
    open_count = sum(1 for f in findings if f.status == "open")
    in_progress = sum(1 for f in findings if f.status == "in_progress")
    resolved = sum(1 for f in findings if f.status == "resolved")
    
    p0_count = sum(1 for f in findings if f.priority == "p0" and f.status != "resolved")
    p1_count = sum(1 for f in findings if f.priority == "p1" and f.status != "resolved")
    p2_count = sum(1 for f in findings if f.priority == "p2" and f.status != "resolved")
    p3_count = sum(1 for f in findings if f.priority == "p3" and f.status != "resolved")

    return {
        "total": total,
        "open": open_count,
        "in_progress": in_progress,
        "resolved": resolved,
        "active_by_priority": {
            "p0": p0_count,
            "p1": p1_count,
            "p2": p2_count,
            "p3": p3_count
        },
        "findings": [f.model_dump() for f in findings]
    }
