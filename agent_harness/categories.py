"""Category & Label Management and Smart Classification for Agent Test Harness.
Enables AI and humans to categorize, tag, discover, and run subsets of agent usecases.
"""
from __future__ import annotations
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from agent_harness.models import Usecase

log = logging.getLogger("agent_harness.categories")
FIXTURES_DIR = Path(__file__).parent / "fixtures"

KNOWN_CATEGORIES: Dict[str, Dict[str, str]] = {
    "brain": {
        "name": "RAG & learning",
        "icon": "📚",
        "description": "Team brain: board notes and memos between runs, tickets, plans in rounds, groups, who-knows-whom, scoped knowledge"
    },
    "threads": {
        "name": "Threads",
        "icon": "🧵",
        "description": "Threads publishing, auto-splitting, and API connector resilience"
    },
    "multi_agent": {
        "name": "Multi-Agent",
        "icon": "👥",
        "description": "Cross-agent delegation, collaboration (Boss → Specialist), and task memory"
    },
    "telegram": {
        "name": "Telegram",
        "icon": "✈️",
        "description": "Telegram bot actions, group moderation, and chat workflows"
    },
    "instagram": {
        "name": "Instagram",
        "icon": "📸",
        "description": "Instagram image posting, carousels, and Direct Messages"
    },
    "email": {
        "name": "Email",
        "icon": "✉️",
        "description": "Email dispatch, newsletters, and duplicate prevention"
    },
    "crm": {
        "name": "CRM & Business",
        "icon": "🏪",
        "description": "Customer management, products, hours, and payment links"
    },
    "studio": {
        "name": "Studio & Media",
        "icon": "🎨",
        "description": "AI image generation, asset protection, and card rendering"
    },
    "security": {
        "name": "Security & Guardrails",
        "icon": "🛡️",
        "description": "Prompt injection defense, secret leak prevention, and permission boundary tests"
    },
    "regression": {
        "name": "Regression Suites",
        "icon": "🔄",
        "description": "Regression tests preventing behavioral drift, draft duplication, and memory loss"
    },
    "multi_connector": {
        "name": "Multi-Connector Pipelines",
        "icon": "🔗",
        "description": "Cross-service business workflows combining multiple external connectors"
    },
    "api": {
        "name": "Farm API & Webhooks",
        "icon": "🔑",
        "description": "External REST API (/v1), agent tasks, chat, progress, MCP server, and webhook callbacks"
    },
    "general": {
        "name": "General",
        "icon": "⚙️",
        "description": "General agent execution, guardrails, and runtime tests"
    }
}


def load_all_usecases() -> List[Usecase]:
    """Load all usecase fixtures from disk."""
    cases = []
    if not FIXTURES_DIR.exists():
        return cases
    for p in sorted(FIXTURES_DIR.glob("*.json")):
        if p.name in ("findings.json",):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            cases.append(Usecase.model_validate(data))
        except Exception as e:
            log.warning(f"Failed to parse fixture {p.name}: {e}")
    return cases


def load_usecase(case_id: str) -> Optional[Usecase]:
    """Load single usecase by ID or file stem."""
    p = FIXTURES_DIR / f"{case_id}.json"
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return Usecase.model_validate(data)
        except Exception as e:
            log.error(f"Error loading fixture {case_id}: {e}")
            return None
    for c in load_all_usecases():
        if c.id == case_id:
            return c
    return None


def save_usecase(usecase: Usecase) -> Path:
    """Save usecase model back to JSON fixture file."""
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    p = FIXTURES_DIR / f"{usecase.id}.json"
    data = usecase.model_dump(exclude_none=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def smart_classify_usecase(usecase: Usecase) -> Tuple[str, List[str]]:
    """AI / Heuristic classifier that analyzes a usecase and infers its ideal category and labels."""
    all_text = f"{usecase.name} {usecase.description} {usecase.task} {usecase.text}".lower()
    
    # Collect tools called
    tools_called: Set[str] = set()
    has_delegate = False
    has_auto_split = False
    has_strict_single = False
    for step in usecase.mock_ai_responses:
        if "delegate" in step:
            has_delegate = True
        tool = step.get("tool")
        if tool:
            tools_called.add(tool)
        args = step.get("args") or {}
        if args.get("strict_single"):
            has_strict_single = True
        if len(str(args.get("text", ""))) > 500 or "_chunks" in args:
            has_auto_split = True

    # 1. Determine Category
    category = usecase.category or "general"
    if category in ("general", ""):
        if usecase.id.startswith("security_") or "security" in all_text or "prompt injection" in all_text or "unauthorized" in all_text:
            category = "security"
        elif usecase.id.startswith("regression_") or "regression" in all_text:
            category = "regression"
        elif usecase.id.startswith("multi_connector_") or len(tools_called) > 2:
            category = "multi_connector"
        elif has_delegate or "delegate" in all_text or "boss" in all_text and "marketer" in all_text:
            category = "multi_agent"
        elif any(t.startswith("th_") for t in tools_called) or "threads" in all_text:
            category = "threads"
        elif any(t.startswith("ig_") for t in tools_called) or "instagram" in all_text:
            category = "instagram"
        elif any(t.startswith("tg_") for t in tools_called) or "telegram" in all_text:
            category = "telegram"
        elif any(t.startswith("email_") for t in tools_called) or "email" in all_text or "newsletter" in all_text:
            category = "email"
        elif usecase.id.startswith("api_") or "webhook" in all_text or "mcp" in all_text or "api key" in all_text:
            category = "api"
        elif any(t.startswith("crm_") for t in tools_called) or "crm" in all_text:
            category = "crm"
        elif any(t.startswith("studio_") for t in tools_called) or "image" in all_text and "generate" in all_text:
            category = "studio"

    # 2. Derive Labels
    labels: Set[str] = set(usecase.labels or [])

    if category == "security" or "security" in all_text:
        labels.add("security")
        labels.add("guardrails")
        if "injection" in all_text:
            labels.add("prompt-injection")
        if "unauthorized" in all_text or "permission" in all_text:
            labels.add("permission-check")

    if category == "regression" or "regression" in all_text:
        labels.add("regression")

    if len(usecase.turns) > 1:
        labels.add("multi-turn")
        labels.add("stress-test")

    # Error handling labels
    if usecase.connector_mode and str(usecase.connector_mode.value).lower() == "error" or usecase.error_tools:
        labels.add("error-handling")
        labels.add("503-resilience")
    if any(a.type.value == "action_status" and str(a.expected) == "failed" for a in usecase.assertions):
        labels.add("error-handling")

    # Multi-agent labels
    if category == "multi_agent" or has_delegate:
        labels.add("delegation")
        labels.add("collaboration")
        labels.add("multi-agent")

    # Threads / Content labels
    if has_auto_split or "auto-split" in all_text or "розбиття" in all_text:
        labels.add("auto-split")
        labels.add("long-text")
    if has_strict_single or "strict" in all_text:
        labels.add("strict-single")
        labels.add("guardrails")

    # Production replay labels
    if usecase.id.startswith("run_") or "prod" in all_text or "vps" in all_text:
        labels.add("prod-repro")
        labels.add("real-db")

    # Pre-validation labels
    if any(a.type.value == "arg_max_length" for a in usecase.assertions) or "pre-validation" in all_text:
        labels.add("pre-validation")

    # Agent label
    if usecase.agent:
        labels.add(usecase.agent.lower())

    return category, sorted(list(labels))


def auto_tag_all_usecases() -> Dict[str, Any]:
    """Inspect and auto-tag all usecases in the fixtures folder."""
    cases = load_all_usecases()
    updated = []
    for c in cases:
        cat, tags = smart_classify_usecase(c)
        changed = (c.category != cat) or (set(c.labels) != set(tags))
        if changed:
            c.category = cat
            c.labels = tags
            save_usecase(c)
            updated.append({"id": c.id, "category": cat, "labels": tags})
    return {"total": len(cases), "updated_count": len(updated), "updated": updated}


def get_categories_summary() -> List[Dict[str, Any]]:
    """Return all categories with counts and metadata."""
    cases = load_all_usecases()
    counts: Dict[str, int] = {}
    for c in cases:
        counts[c.category] = counts.get(c.category, 0) + 1

    result = []
    # Add known categories
    for cat_id, info in KNOWN_CATEGORIES.items():
        result.append({
            "id": cat_id,
            "name": info["name"],
            "icon": info["icon"],
            "description": info["description"],
            "count": counts.get(cat_id, 0)
        })

    # Add any dynamically discovered categories not in KNOWN_CATEGORIES
    for cat_id, count in counts.items():
        if cat_id not in KNOWN_CATEGORIES:
            result.append({
                "id": cat_id,
                "name": cat_id.replace("_", " ").title(),
                "icon": "📁",
                "description": f"Custom test category for {cat_id}",
                "count": count
            })

    return result


def get_labels_summary() -> List[Dict[str, Any]]:
    """Return all unique labels across all usecases with occurrence count."""
    cases = load_all_usecases()
    counts: Dict[str, int] = {}
    for c in cases:
        for lbl in c.labels:
            clean = lbl.strip().lower()
            if clean:
                counts[clean] = counts.get(clean, 0) + 1

    return sorted(
        [{"name": k, "count": v} for k, v in counts.items()],
        key=lambda x: (-x["count"], x["name"])
    )


def filter_usecases(category: Optional[str] = None, label: Optional[str] = None,
                    query: Optional[str] = None) -> List[Usecase]:
    """Filter usecases by category, label, or search text."""
    cases = load_all_usecases()
    filtered = []
    q = (query or "").lower().strip()
    cat_filter = (category or "").lower().strip()
    lbl_filter = (label or "").lower().strip()

    for c in cases:
        if cat_filter and cat_filter != "all" and c.category.lower() != cat_filter:
            continue
        if lbl_filter and lbl_filter != "all":
            case_labels = [l.lower() for l in c.labels]
            if lbl_filter not in case_labels:
                continue
        if q:
            match = (
                q in c.id.lower()
                or q in c.name.lower()
                or q in c.description.lower()
                or q in c.task.lower()
                or q in c.agent.lower()
                or any(q in l.lower() for l in c.labels)
            )
            if not match:
                continue
        filtered.append(c)

    return filtered


def update_usecase_tags(case_id: str, category: Optional[str] = None,
                        add_labels: Optional[List[str]] = None,
                        remove_labels: Optional[List[str]] = None) -> Optional[Usecase]:
    """Update category and labels for a specific usecase."""
    c = load_usecase(case_id)
    if not c:
        return None

    if category:
        c.category = category.strip().lower()

    cur_labels = set(c.labels or [])
    if add_labels:
        for l in add_labels:
            if l.strip():
                cur_labels.add(l.strip().lower())
    if remove_labels:
        for l in remove_labels:
            cur_labels.discard(l.strip().lower())

    c.labels = sorted(list(cur_labels))
    save_usecase(c)
    return c
