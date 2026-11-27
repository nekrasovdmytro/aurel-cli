"""Dual-mode AI Provider for Test Harness:
1. Mocked AI: 0-cost, deterministic replay of fixture tool calls / replies.
2. DeepSeek Live AI: runs real model reasoning with live prompts while connectors stay 100% mocked.
"""
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

import httpx

import ai
from agent_harness.models import AIMode, StepLog

log = logging.getLogger("agent_harness.mock_ai")


# AI calls made by background helpers (not by the agent's own steps). In mocked mode they get «not available» instead of taking the next
# scripted answer — otherwise a CRM summary started in the background would shift every following step and make replays flaky.
BACKGROUND_KINDS = {"summary", "analyst", "voice_learn", "skill_review", "skill_brief", "learn_compact"}


class MockAIHarness:
    """Interception wrapper around ai.ask()."""

    def __init__(self, mode: AIMode = AIMode.MOCKED,
                 mock_responses: Optional[List[Dict[str, Any]]] = None,
                 deepseek_api_key: Optional[str] = None):
        self.mode = mode
        self.mock_responses = list(mock_responses or [])
        self.deepseek_api_key = deepseek_api_key or os.getenv("DEEPSEEK_API_KEY", "")
        self.steps_log: List[StepLog] = []
        self.call_contexts: List[Dict[str, Any]] = []
        self.current_turn: int = 1
        self._orig_ask = None
        self._step_idx = 0
        self._active = False

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()

    def start(self):
        if self._active:
            return
        self._orig_ask = ai.ask
        self._step_idx = 0
        self.steps_log.clear()
        self.call_contexts.clear()

        async def _harness_ask(kind: str, tier: str, prompt: str, system: str, images=None, want_json=True,
                               timeout=150.0, summary="", ref=None, user_id=None, agent=None, tool=None, use_user_route=False):
            t_start = time.time()
            if self.mode == AIMode.MOCKED and kind in BACKGROUND_KINDS:      # CRM enrichment, summaries, analyst: never eat a scripted answer
                return {"ok": False, "error": f"harness: background AI call ({kind}) skipped", "text": ""}
            if self.mode == AIMode.MOCKED and kind == "plan":                 # 🗺 plan mode: a plan made of the tools the script will call next
                return self._mock_plan()
            step_num = self._step_idx + 1
            self._step_idx += 1

            in_tokens = max(1, round((len(system) + len(prompt)) / 3.8))
            self.call_contexts.append({
                "step_num": step_num,
                "turn_num": self.current_turn,
                "agent": agent or "unknown",
                "kind": kind,
                "system": system,
                "prompt": prompt,
                "tokens_in": in_tokens
            })

            self.steps_log.append(StepLog(
                step_num=step_num,
                turn_num=self.current_turn,
                kind="ai_prompt",
                summary=f"Turn #{self.current_turn} • AI Step #{step_num} for agent '{agent or 'unknown'}' ({kind})",
                data={
                    "prompt_snippet": prompt[:800],
                    "system_snippet": system[:600],
                    "system_len": len(system),
                    "prompt_len": len(prompt),
                    "est_tokens_in": in_tokens
                },
                tokens_in=in_tokens
            ))

            if self.mode == AIMode.MOCKED:
                res = await self._ask_mocked(step_num, system, prompt)
            elif self.mode == AIMode.DEEPSEEK:
                res = await self._ask_deepseek(step_num, system, prompt, want_json)
            else:
                res = {"ok": False, "error": f"Unknown AI mode: {self.mode}"}

            dur = int((time.time() - t_start) * 1000)
            if self.steps_log and self.steps_log[-1].kind == "ai_response":
                self.steps_log[-1].duration_ms = dur

            return res

        ai.ask = _harness_ask
        self._active = True

    def _mock_plan(self) -> Dict[str, Any]:
        """The planner's answer in mocked runs: never eats a scripted step. It names the tools the next scripted answers call, so the
        engine's plan path (plan in the job, unused connections on demand) runs in every replay — and a scripted tool that the plan
        did NOT name must still work (on-demand tools stay callable)."""
        tools: List[str] = []
        for r in self.mock_responses[self._step_idx:self._step_idx + 8]:
            d = r.get("data") if isinstance(r, dict) and isinstance(r.get("data"), dict) else r
            names = [d.get("tool")] if isinstance(d, dict) else []
            if isinstance(d, dict) and isinstance(d.get("calls"), list):
                names += [c.get("tool") for c in d["calls"] if isinstance(c, dict)]
            for t in names:
                if t and t not in tools:
                    tools.append(str(t))
            if isinstance(d, dict) and d.get("reply") and not d.get("tool"):
                break
        steps = [f"call {t}" for t in tools] + ["reply with the result"]
        self.steps_log.append(StepLog(step_num=self._step_idx, turn_num=self.current_turn, kind="ai_prompt",
                                      summary=f"Turn #{self.current_turn} • 🗺 plan ({len(steps)} steps)", data={"plan": steps}, tokens_in=0))
        return {"ok": True, "data": {"steps": steps, "tools": tools, "done_when": "the task is answered"}, "text": json.dumps({"steps": steps})}

    def stop(self):
        if not self._active:
            return
        if self._orig_ask:
            ai.ask = self._orig_ask
        self._active = False

    async def _ask_mocked(self, step_num: int, system: str, prompt: str) -> Dict[str, Any]:
        """Return pre-recorded mock response."""
        idx = step_num - 1
        if idx < len(self.mock_responses):
            data = self.mock_responses[idx]
        else:
            # If agent asks for more steps than provided in fixture, conclude with final reply
            data = {"reply": "Mocked test run completed successfully."}

        text = json.dumps(data, ensure_ascii=False)
        out_tokens = max(1, round(len(text) / 3.8))
        in_tokens = max(1, round((len(system) + len(prompt)) / 3.8))

        tool_calls_summary = []
        if isinstance(data, dict):
            if "tool" in data:
                tool_calls_summary.append({"tool": data["tool"], "args": data.get("args", {})})
            if "calls" in data and isinstance(data["calls"], list):
                for c in data["calls"]:
                    tool_calls_summary.append({"tool": c.get("tool"), "args": c.get("args", {})})

        summary_parts = []
        if tool_calls_summary:
            summary_parts.append(f"Tools: {', '.join(tc['tool'] for tc in tool_calls_summary if tc.get('tool'))}")
        if data.get("reply"):
            summary_parts.append(f"Reply: {str(data['reply'])[:80]}...")
        if not summary_parts:
            summary_parts.append(f"Keys: {list(data.keys())}")

        self.steps_log.append(StepLog(
            step_num=step_num,
            turn_num=self.current_turn,
            kind="ai_response",
            summary=f"Turn #{self.current_turn} • " + " | ".join(summary_parts),
            data=data,
            tokens_in=in_tokens,
            tokens_out=out_tokens,
            tool_calls=tool_calls_summary or None
        ))
        return {
            "ok": True,
            "text": text,
            "data": data,
            "model": "harness-mock-v1",
            "provider": "harness",
            "tokens_in": in_tokens,
            "tokens_out": out_tokens,
            "cost_usd": 0.0
        }

    async def _ask_deepseek(self, step_num: int, system: str, prompt: str, want_json: bool) -> Dict[str, Any]:
        """Execute live DeepSeek chat completion while keeping connectors mocked."""
        key = self.deepseek_api_key.strip()
        if not key:
            return {"ok": False, "error": "DEEPSEEK_API_KEY is not provided for live AI mode"}

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt}
        ]

        payload = {
            "model": "deepseek-chat",
            "messages": messages,
            "temperature": 0.1
        }
        if want_json:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json"
        }

        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post("https://api.deepseek.com/chat/completions", json=payload, headers=headers)

            if resp.status_code != 200:
                err = f"DeepSeek HTTP {resp.status_code}: {resp.text[:300]}"
                log.error(err)
                return {"ok": False, "error": err}

            res_json = resp.json()
            choice = res_json.get("choices", [{}])[0]
            content = choice.get("message", {}).get("content", "")

            parsed_data = None
            if want_json:
                try:
                    parsed_data = json.loads(content)
                except Exception:
                    parsed_data = ai.extract_json(content)

            self.steps_log.append(StepLog(
                step_num=step_num,
                kind="ai_response",
                summary="DeepSeek live response received",
                data=parsed_data or content[:1000]
            ))

            return {
                "ok": True,
                "text": content,
                "data": parsed_data,
                "model": "deepseek-chat",
                "provider": "deepseek",
                "tokens_in": res_json.get("usage", {}).get("prompt_tokens", 0),
                "tokens_out": res_json.get("usage", {}).get("completion_tokens", 0)
            }
        except Exception as e:
            err = f"DeepSeek connection error: {e}"
            log.exception(err)
            return {"ok": False, "error": err}
