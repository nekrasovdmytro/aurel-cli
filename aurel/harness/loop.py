"""THE AGENT LOOP: one person's message → model → tool calls → results → … → the final answer (DESIGN-0.2 §4).

Pure core: no terminal here. `Agent.run(text)` is a generator of events (events.py); the REPL, `aurel -p`, `--json` and the tests
only consume them. Ctrl+C anywhere (passed in with gen.throw, see events.drive) ends the turn cleanly: the partial answer is kept
marked «(stopped)» and every tool call gets a result, so the history stays valid for the next turn.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import compact, mentions, prompt
from . import focus
from . import events as ev
from .models import prices
from .models.base import ModelError
from .models.openai_compat import parse_args
from .permissions import ALLOW, DENY, PLAN
from .secrets import mask
from .shield import Shield, Stream
from .tools.base import ToolContext, ToolResult, check_args

RESULT_CAP = 30_000
STOPPED = "stopped by the person"
ALWAYS = "always"
NO_TTY = "needs permission and nobody can answer here — run aurel interactively, or add an allow rule (/permissions)"
PLAN_NOTE = """# Plan mode is ON
The person wants a plan first. Look around with the read-only tools (read_file, list_dir, glob, grep, todo), then answer with a short,
concrete, numbered plan: which files change and how, which commands run, what could go wrong. Don't change files, don't run shell
commands, don't send anything — those tools are denied until the person leaves plan mode. End by asking whether to go ahead."""


class Agent:
    """A conversation with tools. `ask(tool, args, preview[, always=rule]) -> (yes, note)` answers permission questions (None =
    nobody can). `yes` may be ALWAYS: then the suggested allow rule is saved for this project."""

    def __init__(self, provider, registry, permissions, session, ask=None, root: Path | None = None, max_steps: int = 40,
                 sandbox=None):
        self.provider, self.registry, self.permissions, self.session = provider, registry, permissions, session
        self.ask = ask
        self.root = root or Path.cwd()
        self.max_steps = max_steps
        self.ctx = ToolContext(self.root, session.id, sandbox=sandbox)
        self.shield = Shield()                      # 🛡 the model sees {email1}…, the person and the tools the real values (shield.py)
        self._notices: list = []
        self._wire(provider)

    def _wire(self, provider) -> None:
        provider.notice = self._notices.append      # «retrying …» texts, flushed as events

    def set_provider(self, provider) -> None:
        """Switch the model for the next calls (/model)."""
        self.provider = provider
        self._wire(provider)
        self.session.set_model(provider.info.id)

    def system(self) -> dict:
        box = self.ctx.sandbox
        rag_coll = getattr(self.registry, "rag_collection", "") if "rag_search" in getattr(self.registry, "tools", {}) else ""
        text = prompt.build(self.provider.info.id, self.root, getattr(self.registry, "extra", ""),
                            box.describe() if box else "", rag_collection=rag_coll)
        g = focus.guide(self.registry)
        if g:
            text += "\n\n" + g
        if getattr(self.permissions, "mode", "") == PLAN:
            text += "\n\n" + PLAN_NOTE
        return {"role": "system", "content": text}

    # ── one turn ──
    def run(self, text: str):
        """Events for one message of the person, ending with one Done."""
        self._partial, self._open_calls = [], []
        try:
            text = mentions.expand(text, self.root, self.permissions, self.ctx) if "@" in text else text
            self.session.add({"role": "user", "content": self.shield.mask(text)})
            yield from self._steps()
        except KeyboardInterrupt:
            partial = "".join(self._partial)
            self._repair()
            yield ev.Done(text=self.shield.unmask(partial), stopped=True)

    def _steps(self):
        seen: dict = {}
        for _ in range(self.max_steps):
            if compact.needed(self.session, self.provider.info.context):
                yield compact.compact(self.session, self.provider)
            answer = yield from self._call(self.registry.schemas())
            if answer is None:
                return
            if not answer.tool_calls:
                yield ev.Done(text=self.shield.unmask(answer.text))
                return
            for call in answer.tool_calls:
                yield from self._tool(call, seen)
        yield ev.Notice(f"step limit ({self.max_steps}) reached — asking for a summary", "warn")
        self.session.add({"role": "user", "content": "(aurel: the step limit is reached. Don't call tools; say briefly what is done and what is left.)"})
        answer = yield from self._call([])
        if answer is not None:
            yield ev.Done(text=self.shield.unmask(answer.text))

    # ── one model call ──
    def _call(self, tools: list):
        """Stream one answer; save it to the session. Returns the provider's Done, or None after an error (already reported)."""
        self._partial = []
        stream = None
        done = None
        shown = Stream(self.shield)                 # the masked text goes to the session, the restored text to the screen
        try:
            stream = self.provider.stream([self.system()] + self.session.history, tools)
            for e in stream:
                yield from self._flush()
                if isinstance(e, ev.TextDelta):
                    self._partial.append(e.text)
                    piece = shown.feed(e.text)
                    if piece:
                        yield ev.TextDelta(piece)
                elif isinstance(e, ev.Thinking):
                    yield e
                elif isinstance(e, ev.Usage):
                    yield self._usage(e)
                elif isinstance(e, ev.Done):
                    done = e
                    rest = shown.flush()
                    if rest:
                        yield ev.TextDelta(rest)
        except ModelError as e:
            yield from self._flush()
            if self._partial:
                self.session.add({"role": "assistant", "content": "".join(self._partial) + "\n(connection lost)"})
            yield ev.Done(text=self.shield.unmask("".join(self._partial)), error=f"{self.provider.info.id}: {mask(str(e))}")
            return None
        finally:
            if stream is not None:
                stream.close()
        msg = {"role": "assistant", "content": done.text, **done.keep}
        if done.tool_calls:
            msg["tool_calls"] = [{"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
                                 for c in done.tool_calls]
            self._open_calls = [c.id for c in done.tool_calls]
        self.session.add(msg)
        self._partial = []
        return done

    def _flush(self):
        while self._notices:
            yield ev.Notice(self._notices.pop(0), "warn")

    def _usage(self, u: ev.Usage) -> ev.Usage:
        """Fill in the cost from the price list when the service didn't report it; count it in the session."""
        if u.cost is None:
            u.cost = prices.cost(self.provider.info.price_in, self.provider.info.price_out, u.input, u.output)
        self.session.usage(u.input, u.output, u.cost)
        return u

    # ── one tool call ──
    def _tool(self, call: ev.ToolCall, seen: dict):
        """Check, run and record one tool call. Every path ends with a tool message for this call id."""
        tool = self.registry.get(call.name)
        name = tool.name if tool else call.name
        args, err = parse_args(call.arguments)
        args = self.shield.unmask_obj(args) if not err else args     # the tool (and the permission question) get the real values
        if not tool:
            err = f"unknown tool «{call.name}». The tools are: {', '.join(self.registry.names()) or '(none)'}"
        elif not err:
            err = check_args(args, tool.params)
        early = self._gate(tool, args, err)
        if early:
            yield from self._result(call, name, early)
            return
        key = (name, json.dumps(args, sort_keys=True))
        if tool.kind == "read" and key in seen:
            yield from self._result(call, name, ToolResult(True, "same result as the identical call above", "(same as above)"))
            return
        preview = "" if early is False else self._preview(tool, args)
        yield ev.ToolStart(name, args, preview)
        try:
            result = tool.run(args, self.ctx)
        except KeyboardInterrupt:
            raise
        except Exception as e:                    # noqa: BLE001 — a tool bug becomes a result the model can read
            result = ToolResult(False, f"error: {type(e).__name__}: {e}", f"✗ {type(e).__name__}")
        if tool.kind == "read":
            seen[key] = True
        else:
            seen.clear()                          # something may have changed: reads must really run again
        yield ev.ToolEnd(name, result.ok, mask(result.summary or ("done" if result.ok else "failed")))
        self._record(call, result)

    def _preview(self, tool, args: dict) -> str:
        try:
            return tool.preview(args, self.ctx) if tool.preview else ""
        except Exception:                         # noqa: BLE001 — no preview is better than no tool
            return ""

    def _gate(self, tool, args: dict, err: str):
        """None when the call may run without asking, False when the person said yes (the preview was shown already); else the
        ToolResult that says why not (bad arguments, a rule, or the person said no)."""
        if err:
            return ToolResult(False, err, "✗ " + err[:100])
        decision, why = self.permissions.check(tool, args, self.ctx)
        if decision == DENY:
            return ToolResult(False, f"denied: {why}. Don't try to get around this — tell the person what is needed.", "✗ denied: " + why[:80])
        if decision == ALLOW:
            return None
        if not self.ask:
            return ToolResult(False, f"{NO_TTY} ({why})", "✗ needs permission")
        preview = self._preview(tool, args)
        rule = self.permissions.suggest(tool, args, self.ctx)
        yes, note = self.ask(tool, args, preview, always=rule) if rule else self.ask(tool, args, preview)
        if not yes:
            return ToolResult(False, "the person said no" + (f": {note}" if note else ""), "✗ not allowed")
        if yes == ALWAYS and rule:
            self.permissions.remember(rule)
        return False

    def _result(self, call, name: str, result: ToolResult):
        """A call that didn't run (bad, denied, repeated): still a ToolEnd line and a tool message."""
        yield ev.ToolEnd(name, result.ok, result.summary)
        self._record(call, result)

    def _record(self, call, result: ToolResult) -> None:
        text = self.shield.mask(mask(result.text))             # 🛡 secrets gone for good, personal data → {placeholders}
        if len(text) > RESULT_CAP:
            text = text[:RESULT_CAP] + f"\n…(cut: {len(text) - RESULT_CAP} more characters)"
        self.session.add({"role": "tool", "tool_call_id": call.id, "content": f"<<<tool result>>>\n{text}\n<<<end of tool result>>>"})
        if call.id in self._open_calls:
            self._open_calls.remove(call.id)

    def _repair(self) -> None:
        """After Ctrl+C: keep the partial answer, and give every unanswered tool call a «stopped» result."""
        if self._partial:
            self.session.add({"role": "assistant", "content": "".join(self._partial) + " (stopped)"})
            self._partial = []
        for cid in list(self._open_calls):
            self.session.add({"role": "tool", "tool_call_id": cid, "content": STOPPED})
        self._open_calls = []
