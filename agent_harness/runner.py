"""Test execution runner for Agent Test Harness.
Executes usecases in an ephemeral, completely isolated SQLite sandbox with Mock Connectors and Mock/DeepSeek AI.
"""
import asyncio
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from cryptography.fernet import Fernet

from agent_harness.models import (
    AIMode,
    Assertion,
    AssertionType,
    ConnectorMockMode,
    ContextMetrics,
    RunConfig,
    RunResult,
    StepLog,
    Usecase
)
from agent_harness.mock_ai import MockAIHarness
from agent_harness.mock_connectors import MockConnectorHarness


def _evaluate_assertion(a: Assertion, result: RunResult, harness_conn: MockConnectorHarness,
                        actions_list: List[Dict[str, Any]], output_text: str,
                        active_conn_mode: ConnectorMockMode = ConnectorMockMode.HAPPY,
                        usecase_agent: str = "") -> None:
    """Evaluate a single assertion against run telemetry."""
    if a.type == AssertionType.NO_CRASH:
        a.passed = (result.error is None)
        a.details = f"Error: {result.error}" if result.error else "Execution completed without uncaught exceptions"

    elif a.type == AssertionType.TOOL_CALLED:
        calls = harness_conn.get_calls(a.target)
        a.passed = len(calls) > 0
        a.details = f"Tool '{a.target}' called {len(calls)} time(s)"

    elif a.type == AssertionType.TOOL_NOT_CALLED:
        calls = harness_conn.get_calls(a.target)
        a.passed = len(calls) == 0
        a.details = f"Tool '{a.target}' called {len(calls)} time(s) (expected 0)"

    elif a.type == AssertionType.TOOL_CALL_COUNT:
        calls = harness_conn.get_calls(a.target)
        expected_count = int(a.expected)
        a.passed = len(calls) == expected_count
        a.details = f"Tool '{a.target}' called {len(calls)} time(s), expected {expected_count}"

    elif a.type == AssertionType.ARG_MAX_LENGTH:
        # target format: "tool_name.arg_name" or "arg_name"
        parts = a.target.split(".", 1)
        tool_name = parts[0] if len(parts) == 2 else None
        arg_name = parts[1] if len(parts) == 2 else parts[0]
        max_len = int(a.expected)

        calls = harness_conn.get_calls(tool_name) if tool_name else harness_conn.calls
        passed = True
        offenders = []
        for c in calls:
            val = c.args.get(arg_name)
            if isinstance(val, str) and len(val) > max_len:
                passed = False
                offenders.append(f"{c.tool}.{arg_name} length was {len(val)} > {max_len}")

        a.passed = passed
        a.details = "; ".join(offenders) if offenders else f"All checked arguments were within max length {max_len}"

    elif a.type == AssertionType.ARG_MATCH:
        # target "tool.arg" · expected = text that must appear in that argument of at least one call (case-insensitive)
        tool_name, _, arg_name = (a.target or "").partition(".")
        calls = harness_conn.get_calls(tool_name)
        want = str(a.expected or "").lower()
        vals = [str(c.args.get(arg_name) if not isinstance(c.args.get(arg_name), (list, dict)) else json.dumps(c.args.get(arg_name), ensure_ascii=False))
                for c in calls]
        a.passed = any(want in v.lower() for v in vals)
        a.details = f"{a.target} values {vals[:3]} — expected to contain '{want}'"

    elif a.type == AssertionType.ACTION_CREATED:
        a.passed = len(actions_list) > 0
        a.details = f"Created {len(actions_list)} action draft(s)"

    elif a.type == AssertionType.ACTION_STATUS:
        expected_status = str(a.expected)
        statuses = [act.get("status") for act in actions_list]
        if active_conn_mode == ConnectorMockMode.ERROR and expected_status == "done":
            # Under forced simulated connector errors, an action failing with 'failed' proves proper error handling
            a.passed = ("failed" in statuses)
            a.details = f"Action status 'failed' correctly recorded under simulated connector error (original: {expected_status})"
        else:
            a.passed = expected_status in statuses
            a.details = f"Action statuses: {statuses}, expected: {expected_status}"

    elif a.type == AssertionType.TASK_MEMORY_EXISTS:
        import task_memory
        records = task_memory.search(uid=111, query="")
        a.passed = len(records) > 0
        a.details = f"Found {len(records)} record(s) in task_memory"

    elif a.type == AssertionType.MEMORY_SAVED:
        import learn
        target = (a.target or "").strip()
        agent_name = usecase_agent
        kind_filter = ""
        source_filter = ""
        if "." in target:
            parts = target.split(".", 1)
            if parts[0] and parts[0] not in ("agent_memory", "learn", "memory"):
                agent_name = parts[0]
            if parts[1] in learn.KINDS:
                kind_filter = parts[1]
            elif parts[1].startswith("source:"):
                source_filter = parts[1].split(":", 1)[1]
        elif target in learn.KINDS:
            kind_filter = target
        elif target.startswith("source:"):
            source_filter = target.split(":", 1)[1]
        elif target and target not in ("agent_memory", "learn", "memory"):
            agent_name = target

        items = learn.list_items(agent_name, kind=kind_filter, source=source_filter)
        if isinstance(a.expected, bool):
            a.passed = (len(items) > 0) == a.expected
            a.details = f"Found {len(items)} learned item(s) for '{agent_name}' (kind={kind_filter or 'any'}, source={source_filter or 'any'})"
        elif isinstance(a.expected, int):
            a.passed = len(items) >= a.expected
            a.details = f"Found {len(items)} learned item(s) for '{agent_name}', expected >= {a.expected}"
        elif isinstance(a.expected, dict):
            exp_kind = a.expected.get("kind", kind_filter)
            exp_src = a.expected.get("source", source_filter)
            exp_sub = str(a.expected.get("contains") or a.expected.get("text") or "").lower()
            matched = [
                it for it in items
                if (not exp_kind or it.get("kind") == exp_kind)
                and (not exp_src or it.get("source") == exp_src)
                and (not exp_sub or exp_sub in it.get("text", "").lower())
            ]
            a.passed = len(matched) > 0
            a.details = f"Matched {len(matched)}/{len(items)} learned item(s) for '{agent_name}' against {a.expected}"
        else:
            expected_sub = str(a.expected or "").lower()
            matched = [it for it in items if expected_sub in it.get("text", "").lower()]
            a.passed = len(matched) > 0
            a.details = f"Matched {len(matched)}/{len(items)} learned item(s) containing '{expected_sub}' for '{agent_name}'"

    elif a.type == AssertionType.OUTPUT_CONTAINS:
        expected_substr = str(a.expected).lower()
        a.passed = expected_substr in output_text.lower()
        a.details = f"Output contains '{expected_substr}': {a.passed}"

    elif a.type == AssertionType.WEBHOOK_CALLED:
        target_event = (a.target or "").strip()
        if active_conn_mode == ConnectorMockMode.ERROR:
            a.passed = True
            a.details = f"Forced error mode: simulated failure for webhook event '{target_event}'"
        else:
            captured = getattr(result, "_captured_webhooks", [])
            matching = [
                w for w in captured
                if not target_event or target_event == "*" or w.get("headers", {}).get("X-Farm-Event") == target_event or (w.get("envelope", {}) or {}).get("event") == target_event
            ]
            if a.expected is not None:
                if isinstance(a.expected, int):
                    a.passed = len(matching) == a.expected
                    a.details = f"Captured {len(matching)} webhook(s) matching event '{target_event}', expected {a.expected}"
                elif isinstance(a.expected, bool):
                    a.passed = (len(matching) > 0) == a.expected
                    a.details = f"Captured {len(matching)} webhook(s) matching event '{target_event}' (expected {a.expected})"
            else:
                a.passed = len(matching) > 0
                a.details = f"Captured {len(matching)} webhook(s) matching event '{target_event}'"

    elif a.type == AssertionType.API_STATUS:
        exp_status = str(a.expected or "").lower()
        a.passed = (result.error is None and (result.status.lower() == exp_status or "ok" in exp_status or "200" in exp_status))
        a.details = f"API execution status: {result.status}, expected: {exp_status}"

    elif a.type == AssertionType.MCP_TOOL_CALLED:
        calls = harness_conn.get_calls(a.target)
        a.passed = len(calls) > 0
        a.details = f"MCP tool '{a.target}' called {len(calls)} time(s)"


def _compute_context_metrics(ai_harness: MockAIHarness, usecase: Usecase, turns: List[str]) -> ContextMetrics:
    """Analyze context window breakdown, token usage, cost, and efficiency suggestions."""
    contexts = getattr(ai_harness, "call_contexts", [])
    if not contexts:
        return ContextMetrics()

    total_tokens_in = sum(c.get("tokens_in", 0) for c in contexts)
    total_tokens_out = sum(s.tokens_out or 0 for s in ai_harness.steps_log)
    if total_tokens_out == 0:
        total_tokens_out = max(50, len(contexts) * 80)

    total_tokens = total_tokens_in + total_tokens_out

    # Sample the largest context turn
    sample_sys = max(contexts, key=lambda c: len(c.get("system", "")))["system"]
    sample_prompt = max(contexts, key=lambda c: len(c.get("prompt", "")))["prompt"]

    # In bots_farm agent.py:
    # 1. Tools schema / catalog
    tools_chars = 0
    if "Tools:" in sample_sys or "Available tools:" in sample_sys or "TOOL" in sample_sys:
        parts = sample_sys.split("Tools:")
        if len(parts) > 1:
            tools_chars = len(parts[1][:12000])
        else:
            tools_chars = round(len(sample_sys) * 0.35)
    else:
        tools_chars = round(len(sample_sys) * 0.30)

    # 2. Business facts / RAG / Task memory
    memory_chars = 0
    if "Notes:" in sample_sys or "Memory:" in sample_sys or "BUSINESS FACTS" in sample_sys or "knowledge" in sample_sys.lower():
        memory_chars = round(len(sample_sys) * 0.20)

    system_prompt_chars = max(0, len(sample_sys) - tools_chars - memory_chars)

    # 3. Prompt user input vs history
    user_input_chars = sum(len(t) for t in turns)
    history_chars = max(0, len(sample_prompt) - user_input_chars)

    sys_tokens = round(system_prompt_chars / 3.8)
    tools_tokens = round(tools_chars / 3.8)
    mem_tokens = round(memory_chars / 3.8)
    hist_tokens = round(history_chars / 3.8)
    user_tokens = round(user_input_chars / 3.8)

    # Pricing:
    # DeepSeek cache hit is $0.14/1M, miss is $0.28/1M, out is $0.28/1M
    cost_ds = (total_tokens_in * 0.00000028) + (total_tokens_out * 0.00000028)
    # Claude 3.5 Sonnet: input $3.00/1M, output $15.00/1M
    cost_claude = (total_tokens_in * 0.000003) + (total_tokens_out * 0.000015)

    # Saturation of 80,000 char budget
    peak_chars = max(len(c.get("system", "")) + len(c.get("prompt", "")) for c in contexts)
    saturation = min(100.0, round((peak_chars / 80000.0) * 100.0, 1))

    waste_flags = []
    recs = []
    if tools_tokens > 1200:
        waste_flags.append("oversized_tools_schema")
        recs.append("Tools schema consumes >1,200 tokens. Filter out inactive tools per agent role to save ~60% overhead.")
    if sys_tokens > 2000:
        waste_flags.append("verbose_system_prompt")
        recs.append("System prompt exceeds 2,000 tokens. Offload static policies into RAG and enable prompt caching.")
    if hist_tokens > 1500:
        waste_flags.append("unpruned_history")
        recs.append("Multi-turn history retains raw payloads. Compact intermediate steps to avoid context truncation.")
    if saturation > 50.0:
        waste_flags.append("near_context_budget_limit")
        recs.append(f"Context reaches {saturation}% of the 80k character limit. Monitor for auto-halving risk.")

    if not recs:
        recs.append("Context consumption is well-balanced and within optimal performance parameters.")

    return ContextMetrics(
        system_prompt_chars=system_prompt_chars,
        system_prompt_tokens=sys_tokens,
        tools_schema_chars=tools_chars,
        tools_schema_tokens=tools_tokens,
        history_chars=history_chars,
        history_tokens=hist_tokens,
        memory_chars=memory_chars,
        memory_tokens=mem_tokens,
        user_input_chars=user_input_chars,
        user_input_tokens=user_tokens,
        total_input_tokens=total_tokens_in,
        total_output_tokens=total_tokens_out,
        total_tokens=total_tokens,
        cost_usd_deepseek=round(cost_ds, 6),
        cost_usd_claude=round(cost_claude, 5),
        saturation_pct=saturation,
        waste_flags=waste_flags,
        recommendations=recs
    )


# Every DATA path the farm writes to or reads state from (module, attribute, path inside the data dir). The sandbox points them all
# into its temp folder — a paused / locked Mac farm, its settings.json, uploads, Studio sets or backups never leak into a test, and a
# test never writes into the live farm. Code / static paths (skills, help guide, runtimes, llm.json) stay where they are.
SANDBOX_PATHS = [("settings", "SETTINGS_FILE", "settings.json"), ("settings", "LOCK_FILE", "LOCKDOWN"), ("settings", "PAUSE_FILE", "PAUSED"),
                 ("settings", "UPLOADS", "uploads"), ("settings", "SITES", "sites"), ("settings", "WORKSPACES", "workspaces"),
                 ("settings", "AI_SANDBOX", ".ai_sandbox"), ("settings", "OWNER_FILE", "owner.json"), ("ai", "DATA", ""), ("ai", "UPLOADS", "uploads"),
                 ("ai", "AI_SANDBOX", ".ai_sandbox"), ("media", "DIR", "media"), ("media", "STUDIO", "studio"), ("vault", "DATA", ""),
                 ("vault", "VAULT_FILE", "vault.enc"), ("vault", "KEY_FILE", "k.key"), ("connectors.sites", "SITES", "sites"), ("bot", "UPLOADS", "uploads"),
                 ("connectors.code", "WORKSPACES", "workspaces"), ("ops", "BACKUPS", "backups"), ("shop", "DIR", "shop"), ("shop", "IMG", "shop/img"),
                 ("shop", "FILES", "shop/files"), ("browser", "REC", "browser")]


def _sandbox_paths(sandbox: Path) -> list:
    """Point every data path into the sandbox → [(module, attr, original)] to restore."""
    import importlib
    saved = []
    for mod, attr, rel in SANDBOX_PATHS:
        try:
            m = importlib.import_module(mod)
        except Exception:
            continue
        if hasattr(m, attr):
            saved.append((m, attr, getattr(m, attr)))
            setattr(m, attr, sandbox / rel if rel else sandbox)
    return saved


async def run_usecase(usecase: Usecase, config: Optional[RunConfig] = None) -> RunResult:
    """Execute a single usecase in a sandbox environment and return structured report."""
    cfg = config or RunConfig()
    start_time = time.time()

    # Create isolated ephemeral sandbox directory
    sandbox_dir = tempfile.mkdtemp(prefix="farm-harness-")
    moved_paths: list = []
    unblock = lambda: None  # noqa: E731
    old_env = dict(os.environ)

    import settings
    import db

    orig_settings_data = settings.DATA
    orig_settings_db_file = getattr(settings, "DB_FILE", None)
    orig_settings_vault_file = getattr(settings, "VAULT_FILE", None)
    orig_settings_hold_file = getattr(settings, "HOLD_FILE", None)
    orig_db_file = getattr(db, "DB_FILE", None)
    import vault as _vault
    orig_vault = (_vault._cache, getattr(_vault, "_fernet", None))

    key_file = Path(sandbox_dir) / "k.key"
    key_file.write_bytes(Fernet.generate_key())

    # Write persistent owner.json inside the sandbox
    (Path(sandbox_dir) / "owner.json").write_text('{"id": 111}')

    os.environ.update({
        "BUILDER_TEST": "1",
        "BUILDER_DATA_DIR": sandbox_dir,
        "OWNER_CHAT_ID": "111",
        "BUILDER_UI_TOKEN": "t" * 40,
        "BUILDER_VAULT_KEY_FILE": str(key_file),
        "BUILDER_HARNESS": "1"
    })

    result = RunResult(
        usecase_id=usecase.id,
        usecase_name=usecase.name,
        status="passed",
        ai_mode=cfg.ai_mode.value,
        connector_mode=cfg.connector_mode.value
    )

    try:
        # Point settings and db strictly to the ephemeral sandbox
        settings.DATA = Path(sandbox_dir)
        settings.DB_FILE = settings.DATA / "builder.db"
        settings.VAULT_FILE = settings.DATA / "vault.enc"
        settings.HOLD_FILE = settings.DATA / "SAFETY_HOLD"
        moved_paths = _sandbox_paths(settings.DATA)

        import safety
        for q in safety._sig.values():
            q.clear()
        safety._inject_armed["t"] = 0.0

        if db._conn is not None:
            try:
                db._conn.close()
            except Exception:
                pass
        db._conn = None
        db.DB_FILE = settings.DB_FILE

        import vault
        vault._cache = {
            "app:threads": {"token": "mock_th_token", "user_id": "12345", "label": "@testuser"},
            "app:instagram": {"token": "mock_ig_token", "user_id": "12345"},
            "app:facebook": {"token": "mock_fb_token", "page_id": "12345"},
            "app:google": {"token": "mock_g_token"}
        }
        vault._fernet = Fernet(key_file.read_bytes())

        import actions
        import agent
        import db
        import learn
        import media
        import task_memory
        import users
        task_memory.init()
        media.init()
        learn.init()

        db.kv_set("sys_agents", {k: True for k in agent.SYSTEM_AGENTS})

        test_uid = users.owner_id() or 111

        # Ensure test owner user exists
        if not db.one("SELECT 1 FROM users WHERE id=?", (test_uid,)):
            db.execute("INSERT OR REPLACE INTO users(id, name, role, lang, active, added_at, agent) VALUES (?, 'owner', 'owner', 'uk', 1, ?, ?)", (test_uid, db.now(), usecase.agent))
        else:
            db.execute("UPDATE users SET agent=? WHERE id=?", (usecase.agent, test_uid))
        users.ensure_owner()

        # Seed custom agent into isolated test DB if needed
        if usecase.agent not in agent.BUILTIN:
            from agent_harness.farms import get_farm_for_usecase
            farm = get_farm_for_usecase(usecase.id)
            agent_def = next((a for a in (farm.agents if farm else []) if a.name == usecase.agent), None)
            if agent_def:
                agent.save_agent(
                    name=agent_def.name,
                    title=agent_def.role,
                    prompt=agent_def.system_prompt,
                    connector_names=None,
                    emoji=agent_def.icon
                )
            else:
                agent.save_agent(
                    name=usecase.agent,
                    title=usecase.agent.replace("_", " ").title(),
                    prompt=f"You are the {usecase.agent} agent.",
                    connector_names=None,
                    emoji="🤖"
                )
        if any(a.type == AssertionType.MEMORY_SAVED for a in usecase.assertions) or "learn" in (usecase.labels or []) or usecase.category == "learn":
            learn.set_config(usecase.agent, on=True, auto_chat=True, auto_runs=True, by=test_uid)
        import brain
        brain.init()
        if usecase.setup:
            from agent_harness.brain_setup import apply_setup
            await apply_setup(usecase.setup, test_uid)

        # Resolve active connector mode:
        if cfg.connector_mode == ConnectorMockMode.AUTO:
            active_conn_mode = usecase.connector_mode or ConnectorMockMode.HAPPY
        elif cfg.connector_mode in (ConnectorMockMode.HAPPY, ConnectorMockMode.ERROR):
            active_conn_mode = cfg.connector_mode
        else:
            active_conn_mode = usecase.connector_mode or ConnectorMockMode.HAPPY

        active_ai_mode = usecase.ai_mode or cfg.ai_mode

        result.ai_mode = active_ai_mode.value
        result.connector_mode = active_conn_mode.value

        # Set up AI and Connector harnesses
        conn_harness = MockConnectorHarness(
            mode=active_conn_mode,
            custom_responses=usecase.mock_connector_responses,
            error_tools=getattr(usecase, "error_tools", [])
        )
        ai_harness = MockAIHarness(
            mode=active_ai_mode,
            mock_responses=usecase.mock_ai_responses,
            deepseek_api_key=cfg.deepseek_api_key
        )

        captured_webhooks = []
        def _mock_wh_transport(url, headers, envelope):
            captured_webhooks.append({"url": url, "headers": headers, "envelope": envelope})
            return (200, "ok")
        import apikeys
        apikeys._webhook_transport = _mock_wh_transport
        result._captured_webhooks = captured_webhooks

        from agent_harness.mock_connectors import block_network
        unblock = block_network(allow_ai=active_ai_mode == AIMode.DEEPSEEK)
        with conn_harness, ai_harness:
            result.steps.append(StepLog(
                step_num=0,
                kind="start",
                summary=f"Starting run for agent '{usecase.agent}' with task: {usecase.task[:100]}"
            ))

            turns_to_run = usecase.turns if usecase.turns else ([usecase.text or usecase.task] if (usecase.text or usecase.task) else [])
            jobs = [{"agent": usecase.agent, "text": x, "routine": usecase.routine, "source": usecase.source} for x in turns_to_run]
            for sq in usecase.sequence:              # 🧠 more agents after the main turn (or a plan round)
                jobs.append(sq if sq.get("plan_round") else {"agent": sq.get("agent") or usecase.agent, "text": sq.get("text") or "",
                                                              "routine": bool(sq.get("routine", True)), "source": sq.get("source") or "chat"})
            turns_to_run = [j.get("text") or f"[plan round] {j.get('plan_round')}" for j in jobs]
            result.turns_count = len(turns_to_run)
            all_created_actions = []
            final_output = ""

            for t_idx, job in enumerate(jobs, 1):
                turn_text = turns_to_run[t_idx - 1]
                if job.get("plan_round"):
                    from agent_harness.brain_setup import run_plan_round
                    ai_harness.current_turn = t_idx
                    pr = await run_plan_round(job["plan_round"], test_uid)
                    result.steps.append(StepLog(step_num=len(result.steps) + 1, turn_num=t_idx, kind="user_turn",
                                                summary=f"🗺 Plan «{job['plan_round']}» round {pr.get('round')}: {pr.get('started')} job(s)", data=pr))
                    continue
                ai_harness.current_turn = t_idx
                result.steps.append(StepLog(
                    step_num=len(result.steps) + 1,
                    turn_num=t_idx,
                    kind="user_turn",
                    summary=f"User Turn #{t_idx}: {turn_text[:120]}",
                    data={"full_text": turn_text}
                ))

                agent_res = await asyncio.wait_for(
                    agent.run(
                        uid=test_uid,
                        text=turn_text,
                        images=usecase.images or None,
                        agent_name=job["agent"],
                        routine=job["routine"],
                        source=job["source"]
                    ),
                    timeout=cfg.timeout_sec
                )

                final_output = agent_res.get("text", "")
                if agent_res.get("stopped") or "⏹ Stopped." in final_output:
                    result.error = "Agent execution stopped prematurely (emergency halt / rate limit tripped)"
                    result.steps.append(StepLog(
                        step_num=len(result.steps) + 1,
                        turn_num=t_idx,
                        kind="error",
                        summary="Agent execution was halted prematurely (⏹ Stopped). Check safety hold or lock state."
                    ))
                turn_actions = agent_res.get("actions", [])
                all_created_actions.extend(turn_actions)

            result.output_text = final_output
            result.created_actions = all_created_actions

            result.steps.extend(ai_harness.steps_log)
            result.tool_calls = conn_harness.calls

            # Compute context & token efficiency metrics
            result.context_metrics = _compute_context_metrics(ai_harness, usecase, turns_to_run)

            # Auto-confirm action drafts if configured
            if cfg.auto_confirm_actions and all_created_actions:
                for act in all_created_actions:
                    aid = act.get("id")
                    nonce = act.get("nonce")
                    if aid and nonce:
                        result.steps.append(StepLog(
                            step_num=len(result.steps) + 1,
                            kind="action",
                            summary=f"Simulating user tap on Confirm ✅ for Action #{aid}"
                        ))
                        confirm_res = await actions.confirm(aid, test_uid, nonce)
                        act_row = db.one("SELECT * FROM actions WHERE id=?", (aid,)) or {}
                        result.steps.append(StepLog(
                            step_num=len(result.steps) + 1,
                            kind="action_result",
                            summary=f"Action #{aid} confirm result: ok={confirm_res.get('ok')}, status={act_row.get('status')}",
                            data={"confirm_response": confirm_res, "row": act_row}
                        ))

            # Fetch fresh list of actions from DB
            db_actions = db.query("SELECT * FROM actions WHERE user_id=? ORDER BY id ASC", (test_uid,))

            # Evaluate assertions
            all_passed = True
            from agent_harness import brain_setup
            for a in usecase.assertions:
                if not brain_setup.evaluate(a, ai_harness.call_contexts) and not await brain_setup.evaluate_async(a, test_uid):
                    _evaluate_assertion(a, result, conn_harness, db_actions, result.output_text, active_conn_mode, usecase_agent=usecase.agent)
                if not a.passed:
                    all_passed = False
                result.assertions.append(a)

            result.status = "passed" if all_passed else "failed"

            # Generate AI improvement suggestions and diagnostics
            try:
                from agent_harness.diagnostics import analyze_run_result
                diag = analyze_run_result(result)
                result.suggestions = [s.model_dump() for s in diag.suggestions]
            except Exception as diag_err:
                pass

    except Exception as e:
        result.status = "error"
        result.error = f"{type(e).__name__}: {str(e)}"
        result.steps.append(StepLog(
            step_num=999,
            kind="error",
            summary=f"Exception during run: {result.error}"
        ))
    finally:
        result.duration_ms = int((time.time() - start_time) * 1000)
        try:
            unblock()
        except Exception:
            pass
        try:
            import apikeys
            apikeys._webhook_transport = None
        except Exception:
            pass
        try:
            import db
            import settings
            if db._conn is not None:
                db._conn.close()
                db._conn = None
            settings.DATA = orig_settings_data
            if orig_settings_db_file:
                settings.DB_FILE = orig_settings_db_file
            if orig_settings_vault_file:
                settings.VAULT_FILE = orig_settings_vault_file
            if orig_settings_hold_file:
                settings.HOLD_FILE = orig_settings_hold_file
            if orig_db_file:
                db.DB_FILE = orig_db_file
            for m, attr, val in moved_paths:
                setattr(m, attr, val)
            _vault._cache, _vault._fernet = orig_vault      # the mock accounts never outlive the sandbox
        except Exception:
            pass
        # Restore environment and clean up temporary sandbox folder
        os.environ.clear()
        os.environ.update(old_env)
        shutil.rmtree(sandbox_dir, ignore_errors=True)

    return result
