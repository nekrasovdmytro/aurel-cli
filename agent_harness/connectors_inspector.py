"""Connector catalog & inspection helper for Agent Test Harness.
Lists all 54 connectors, tools, risk levels, and maps them to test fixtures (happy path & error path).
"""
import logging
from typing import Any, Dict, List, Optional, Set
from pathlib import Path

import connectors
from agent_harness.categories import load_all_usecases
from agent_harness.models import Usecase

log = logging.getLogger("agent_harness.connectors")


TOOL_PREFIX_TO_CONNECTOR = {
    "th": "threads",
    "threads": "threads",
    "tg": "telegram",
    "telegram": "telegram",
    "ig": "instagram",
    "instagram": "instagram",
    "fb": "facebook",
    "facebook": "facebook",
    "google": "google",
    "gcal": "google",
    "calendar": "google",
    "gmail": "google",
    "sheets": "google",
    "docs": "google",
    "drive": "google",
    "tasks": "google",
    "email": "email",
    "mail": "email",
    "shopify": "shopify",
    "shop": "shopify",
    "wp": "wordpress",
    "wordpress": "wordpress",
    "meta": "meta_ads",
    "ads": "meta_ads",
    "web": "web",
    "search": "web",
    "knowledge": "knowledge",
    "rag": "knowledge",
    "public": "knowledge",
    "notes": "notes",
    "memo": "notes",
    "ad": "ads_studio",
    "lx": "lexoffice",
    "lex": "lexoffice",
    "np": "nova_poshta",
    "cal": "calcom",
    "calcom": "calcom",
    "br": "brevo",
    "brevo": "brevo",
    "wa": "whatsapp",
    "whatsapp": "whatsapp",
    "li": "linkedin",
    "linkedin": "linkedin",
    "wc": "woocommerce",
    "woo": "woocommerce",
    "crm": "sales",
    "team": "team",
    "cb": "coinbase",
    "t212": "trading212",
    "studio": "studio",
    "bsky": "bluesky",
    "x": "x",
}


def _detect_connectors_for_usecase(uc: Usecase) -> Set[str]:
    """Detect all connectors that are invoked or involved in this usecase."""
    matched = set()
    for lbl in uc.labels:
        if lbl.startswith("conn:"):
            matched.add(lbl.replace("conn:", ""))
        elif lbl.startswith("connector:"):
            matched.add(lbl.replace("connector:", ""))

    expected_tools = list(getattr(uc, "expected_tools", []))
    for a in getattr(uc, "assertions", []):
        if hasattr(a, "type") and getattr(a.type, "value", str(a.type)) in ("tool_called", "action_created"):
            expected_tools.append(a.target)
    for resp_tool in getattr(uc, "mock_connector_responses", {}).keys():
        expected_tools.append(resp_tool)

    for tool_name in expected_tools:
        prefix = tool_name.split("_")[0]
        if prefix in TOOL_PREFIX_TO_CONNECTOR:
            matched.add(TOOL_PREFIX_TO_CONNECTOR[prefix])

    return matched


def get_all_connectors_summary() -> List[Dict[str, Any]]:
    """Inspect all connectors in bots_farm, their tools, and associate test suites."""
    all_cases = load_all_usecases()
    conn_map: Dict[str, List[Usecase]] = {}
    case_conns_map: Dict[str, Set[str]] = {}

    for uc in all_cases:
        matched_conns = _detect_connectors_for_usecase(uc)
        case_conns_map[uc.id] = matched_conns
        for c in matched_conns:
            conn_map.setdefault(c, []).append(uc)

    loaded = connectors.load_all()
    results = []

    for name in sorted(loaded.keys()):
        conn = loaded[name]
        tools_list = []
        try:
            raw_tools = conn.tools(every=True)
            for t in raw_tools:
                tools_list.append({
                    "name": t.name,
                    "description": t.description,
                    "risk": t.risk if isinstance(t.risk, str) else "dynamic",
                    "params": t.params,
                    "required": t.required
                })
        except Exception as e:
            log.warning(f"Failed to inspect tools for connector {name}: {e}")

        matched_tests = conn_map.get(name, [])
        detailed_tests = []
        happy_count = 0
        error_count = 0
        multi_count = 0

        for tc in matched_tests:
            conns_in_tc = case_conns_map.get(tc.id, set())
            is_multi = (
                "multi_connector" in tc.labels
                or "multi-connector" in tc.labels
                or "multi-agent" in tc.labels
                or "collaboration" in tc.labels
                or len(conns_in_tc) > 1
            )
            is_error = (
                "error_path" in tc.labels
                or "error" in tc.labels
                or "resilience" in tc.labels
            )

            if is_multi:
                suite = "multi"
                multi_count += 1
            elif is_error:
                suite = "error"
                error_count += 1
            else:
                suite = "happy"
                happy_count += 1

            # Extract list of tools tested
            tc_tools = []
            for a in getattr(tc, "assertions", []):
                if hasattr(a, "type") and getattr(a.type, "value", str(a.type)) == "tool_called":
                    tc_tools.append(a.target)
            if not tc_tools:
                tc_tools = list(getattr(tc, "mock_connector_responses", {}).keys())

            detailed_tests.append({
                "id": tc.id,
                "name": tc.name,
                "description": tc.description,
                "agent": tc.agent,
                "category": tc.category,
                "suite": suite,
                "is_multi": is_multi,
                "labels": tc.labels,
                "tools": tc_tools,
                "collaborators": sorted([c for c in conns_in_tc if c != name]),
                "assertions_count": len(tc.assertions)
            })

        results.append({
            "name": name,
            "label": conn.label or name.capitalize(),
            "emoji": conn.emoji or "🔌",
            "description": conn.description or f"Integration tools for {name}",
            "owner_only": bool(conn.owner_only),
            "per_user": bool(conn.per_user),
            "builtin": bool(conn.builtin),
            "tools_count": len(tools_list),
            "tools": tools_list,
            "tests_count": len(matched_tests),
            "happy_tests": happy_count,
            "error_tests": error_count,
            "multi_tests": multi_count,
            "test_ids": [tc.id for tc in matched_tests],
            "tests": detailed_tests
        })

    return results


def get_single_connector_detail(connector_name: str) -> Optional[Dict[str, Any]]:
    """Get full details for a specific connector."""
    all_conns = get_all_connectors_summary()
    for c in all_conns:
        if c["name"] == connector_name:
            return c
    return None
