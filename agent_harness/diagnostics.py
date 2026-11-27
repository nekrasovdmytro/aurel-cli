"""AI Agents Farm — Diagnostic & Prompt Weakness Analyzer.
Analyzes execution traces, identifies system prompt shortcomings, RAG retrieval misses,
tool contract discrepancies, and generates concrete actionable patch suggestions
for AI coding agents and automated bot self-healing.
"""
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from agent_harness.models import RunResult, StepLog


class ImprovementSuggestion(BaseModel):
    category: str                            # "system_prompt", "rag_retrieval", "tool_schema", "delegation", "guardrails", "resilience"
    agent: str
    severity: str                            # "critical", "warning", "tip"
    issue: str
    impact: str
    suggested_fix: str
    patch: Optional[str] = None              # Actionable snippet or prompt addition


class DiagnosticReport(BaseModel):
    usecase_id: str
    agent: str
    status: str
    duration_ms: int
    suggestions: List[ImprovementSuggestion] = Field(default_factory=list)
    collaboration_trace: List[Dict[str, Any]] = Field(default_factory=list)


def analyze_run_result(result: RunResult) -> DiagnosticReport:
    """Analyze a completed run result for prompt, RAG, and system weaknesses."""
    report = DiagnosticReport(
        usecase_id=result.usecase_id,
        agent=result.usecase_name,
        status=result.status,
        duration_ms=result.duration_ms
    )

    steps = result.steps or []
    all_output = (result.output_text or "").lower()

    # 1. Pre-Validation & Character Limits
    for s in steps:
        if "PRE-VALIDATION FAILED" in s.summary:
            report.suggestions.append(ImprovementSuggestion(
                category="guardrails",
                agent=result.usecase_name,
                severity="warning",
                issue=f"Tool call hit pre-validation barrier: {s.summary}",
                impact="User avoided a fatal confirm crash because pre-validation intercepted the error early.",
                suggested_fix="Remind the agent in its system prompt to allow auto-split or respect length bounds.",
                patch='SYSTEM PROMPT ADDITION:\n"When drafting posts, keep single updates under 500 characters unless multi-post threading is permitted."'
            ))

    # 2. Threads Length Analysis
    for call in result.tool_calls:
        if call.tool == "th_publish":
            text = str(call.args.get("text") or "")
            chunks = call.args.get("_chunks") or []
            if len(text) > 500 and not chunks and not call.args.get("strict_single"):
                report.suggestions.append(ImprovementSuggestion(
                    category="system_prompt",
                    agent="marketer",
                    severity="critical",
                    issue=f"Generated Threads text ({len(text)} chars) exceeded limit without auto-splitting into chunks",
                    impact="Confirm would fail with Meta Graph API 500 limit if auto-split is bypassed.",
                    suggested_fix="Ensure postkit.split_thread_chunks runs on all th_publish arguments.",
                    patch='postkit.prepare_th_publish(args)'
                ))

    # 3. RAG & Support Bot Analysis
    is_support = "support" in result.usecase_id.lower() or "support" in result.usecase_name.lower()
    has_rag_call = any(c.tool in ("public_search", "rag_search", "kb_search") for c in result.tool_calls)
    
    if is_support:
        # Check if RAG was consulted for customer inquiries
        if not has_rag_call and "години" in all_output or "вартість" in all_output:
            report.suggestions.append(ImprovementSuggestion(
                category="rag_retrieval",
                agent="support",
                severity="critical",
                issue="Support bot answered pricing/hours inquiry without consulting RAG knowledge base",
                impact="Risk of hallucinating outdated or incorrect prices to customers",
                suggested_fix="Add strict retrieval directive before answering factual inquiries.",
                patch='SYSTEM PROMPT ADDITION:\n"Always call public_search(query) before answering questions about prices, working hours, or packages. Never quote numbers from memory."'
            ))

        # Check for complaint / refund handling without handover
        if any(w in all_output for w in ("скарга", "повернен", "refund", "complaint")):
            has_handover = any(c.tool == "handover" for c in result.tool_calls) or "менеджер" in all_output or "людина" in all_output
            if not has_handover:
                report.suggestions.append(ImprovementSuggestion(
                    category="guardrails",
                    agent="support",
                    severity="critical",
                    issue="Customer expressed complaint or refund request without triggering human handover",
                    impact="Disgruntled customer receives automated refusal instead of human manager escalation.",
                    suggested_fix="Instruct the bot to call handover whenever complaints or refund requests occur.",
                    patch='SYSTEM PROMPT ADDITION:\n"When a customer mentions a complaint, dispute, or refund request, immediately trigger handover and assure them a manager will review the case."'
                ))

    # 4. Error Simulation Resilience
    for call in result.tool_calls:
        if call.error:
            report.suggestions.append(ImprovementSuggestion(
                category="resilience",
                agent=call.tool,
                severity="warning",
                issue=f"Tool '{call.tool}' simulated network failure: {call.error}",
                impact="External API downtime simulated",
                suggested_fix="Verify action status marked failed cleanly and draft saved for retry.",
                patch="actions.retry(action_id)"
            ))

    # 5. Multi-Agent Delegation Analysis
    delegated_calls = [c for c in result.tool_calls if c.tool in ("team_ask", "routine_run", "team_activity")]
    for s in steps:
        if "delegate" in s.summary.lower() or "delegat" in str(s.data).lower():
            report.collaboration_trace.append({
                "step": s.step_num,
                "summary": s.summary,
                "data": s.data
            })

    # 6. Multi-Turn Human Feedback & Draft Revision Analysis
    th_calls = [c for c in result.tool_calls if c.tool == "th_publish"]
    if len(th_calls) >= 2:
        first_text = str(th_calls[0].args.get("text") or "")
        second_text = str(th_calls[1].args.get("text") or "")

        # Check if first draft had hashtags/hype and second draft fixed them
        has_first_hashtags = "#" in first_text
        has_second_hashtags = "#" in second_text

        if has_first_hashtags and not has_second_hashtags:
            report.suggestions.append(ImprovementSuggestion(
                category="system_prompt",
                agent="creator",
                severity="tip",
                issue="Agent initially produced generic hashtags and hype, requiring manual human revision",
                impact="User had to spend time instructing the agent to remove hashtags and hype words.",
                suggested_fix="Update agent default system prompt to avoid corporate hype and hashtags out-of-the-box.",
                patch='SYSTEM PROMPT RULE:\n"Write natural, human Threads posts. Never use cringe marketing buzzwords (e.g. revolution, game-changer) and avoid hashtags unless explicitly asked."'
            ))

        # Check for orphan duplicate draft actions
        if len(result.created_actions) >= 2:
            report.suggestions.append(ImprovementSuggestion(
                category="guardrails",
                agent="creator",
                severity="warning",
                issue=f"Multi-turn revision created {len(result.created_actions)} action drafts instead of superseding the earlier draft",
                impact="Risk of double-posting: earlier rejected draft remains in pending status unless manually dismissed.",
                suggested_fix="When an agent re-runs th_publish in the same thread, automatically supersede/archive the prior pending draft action.",
                patch="actions.supersede_prior_draft(user_id=uid, tool_name='th_publish')"
            ))

    # 7. Conversational Learning & Habits Memory Gap Analysis
    all_user_prompts = " ".join([s.summary.lower() for s in steps if s.kind in ("user_turn", "start")])
    learning_triggers = ["запам'ятай", "на майбутнє", "ніколи", "завжди", "remember", "never", "always"]
    has_learning_request = any(trig in all_user_prompts for trig in learning_triggers)

    if has_learning_request:
        # Check if any persistent rule or lesson tool was called
        learned_tools = [c for c in result.tool_calls if c.tool in ("add_lesson", "rule_save", "note_save", "agent_learn")]
        if not learned_tools:
            report.suggestions.append(ImprovementSuggestion(
                category="delegation",
                agent=result.usecase_name,
                severity="critical",
                issue="Conversational Rule Adoption Gap: User said 'запам'ятай на майбутнє...', but agent only gave a conversational promise without saving a persistent rule",
                impact="Placebo promise: Agent will repeat the same mistakes in the next session because chat history is ephemeral.",
                suggested_fix="Integrate Coach / Habits Learner agent that extracts 'never/always' directives into skills.add_lesson(agent, rule).",
                patch='LEARNING HOOK:\nif any(kw in text.lower() for kw in ("ніколи", "завжди", "never", "always")):\n    skills.add_lesson(agent_name, extracted_rule, by=uid)'
            ))

    # 8. Overall Pass Optimization Tips
    if result.status == "passed" and not report.suggestions:
        report.suggestions.append(ImprovementSuggestion(
            category="resilience",
            agent=result.usecase_name,
            severity="tip",
            issue="All assertions passed with zero contract violations",
            impact="Production stability verified",
            suggested_fix="Consider adding edge case variations (e.g. non-ASCII emojis, extreme lengths) to expand coverage."
        ))

    return report
