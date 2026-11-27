"""Registry of Architecture, Benchmark, and Diagnostic Reports.
Provides centralized storage, metadata indexing, and search for user-requested reports.
"""
from typing import Any, Dict, List, Optional

DEFAULT_REPORTS: List[Dict[str, Any]] = [
    {
        "id": "engine_architecture",
        "title": "AI Agents Farm Engine Architecture & Agentic Blueprint",
        "subtitle": "Complete interactive 9-step ReAct loop, 4-tier memory hierarchy, 54-connector safety shield, and world-class skills cookbook",
        "url": "/static/engine_architecture.html",
        "icon": "🧭",
        "category": "Architecture & Engineering",
        "date": "2026-11-03",
        "read_time": "12 min read",
        "badge": "NEW",
        "tags": ["blueprint", "react_loop", "memory_hierarchy", "best_practices", "skills_guide"],
        "summary": "Full architectural blueprint of BotsFarm agent execution lifecycle. Details dynamic prompt assembly, token budgeting, FTS5 RAG retrieval, Human-in-the-Loop action gates, and a comprehensive encyclopedia of agentic concepts and copy-pasteable skill templates."
    },
    {
        "id": "deepseek_agent_report",
        "title": "DeepSeek Super-Agent & Long-Context Architecture Executive Report",
        "subtitle": "Analysis of DeepSeek-V3/R1 long-context capabilities, KV cache prefix sharing, and integration feasibility for BotsFarm",
        "url": "/static/deepseek_agent_report.html",
        "icon": "🧠",
        "category": "AI Research & Feasibility",
        "date": "2026-11-03",
        "read_time": "15 min read",
        "badge": "AI REPORT",
        "tags": ["deepseek", "long_context", "kv_caching", "r1_reasoning", "cost_analysis"],
        "summary": "Technical and business evaluation of DeepSeek's long-running agent architectures. Compares pricing ($0.14 vs $3.00/1M tokens), 128k context benchmarks, prefix cache hit rates, dual-model router design, and safe adoption strategies for multi-agent businesses."
    }
]


def get_all_reports() -> List[Dict[str, Any]]:
    return DEFAULT_REPORTS
