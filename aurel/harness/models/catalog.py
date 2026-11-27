"""What can be used right now: for every provider, whether it is reachable (key, server, workspace capability) and its models.

Used by `aurel models` and `/model list`. Every provider is asked at the same time with a short timeout, so the whole list takes
about as long as the slowest answer (a few seconds at most). Nothing here costs money: only model lists are read.
"""
from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ... import cli
from . import anthropic, http, keys, registry
from .base import ModelError

OPENAI_CHAT = re.compile(r"^(gpt-|o\d|chatgpt)")        # OpenAI's list also holds embeddings, audio, images …


@dataclass
class Entry:
    """One provider: ok = usable now; note = how / why not; models = [(name as people type it, short note)]."""
    kind: str
    ok: bool
    note: str
    models: list = field(default_factory=list)


def _price(pin, pout) -> str:
    if pin is None or pout is None:
        return ""
    return f"${pin:g} / ${pout:g} per 1M"


def workspace() -> Entry:
    url, key = registry.workspace()
    if not url:
        return Entry("workspace", False, "no workspace connected — aurel login <workspace URL>")
    try:
        data = cli.call("GET", "/v1/llm/models", timeout=8, url=url, key=key) or {}
    except cli.ApiError as e:
        why = ("the key may not use the workspace's AI — run aurel login again and pick «Use agents and tools»"
               if e.status in (401, 403) else f"{e.status}: {e.detail}")
        return Entry("workspace", False, f"{url}: {why}")
    except OSError as e:
        return Entry("workspace", False, f"{url}: {e}")
    out = []
    for m in data.get("data") or []:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        p = m.get("price") or {}
        note = f"→ {m['is']}" if m.get("is") else " · ".join(x for x in (m.get("label") or "", _price(p.get("in"), p.get("out"))) if x)
        out.append(("workspace:" + m["id"], note))
    b = data.get("budget") or {}
    left = f" · today ${b.get('left', 0):.2f} left of ${b.get('day', 0):.2f}" if b.get("day") is not None else ""
    return Entry("workspace", True, url + left, out)


def cloud(kind: str) -> Entry:
    key = keys.get(kind)
    if not key:
        return Entry(kind, False, f"no key — aurel keys set {kind} (or export {keys.ENV[kind]})")
    where = f"key from {keys.source(kind)}"
    try:
        if kind == "anthropic":
            found = [(f"anthropic:{m}", f"{ctx // 1000}k context" if ctx else "") for m, ctx in anthropic.models(key)]
        else:
            data = http.get_json(registry.base_url(kind) + "/models", {"Authorization": "Bearer " + key}, timeout=8)
            found = [(f"{kind}:{m['id']}", _router_note(m)) for m in data.get("data") or [] if isinstance(m, dict) and m.get("id")
                     and (kind != "openai" or OPENAI_CHAT.match(m["id"]))]
    except ModelError as e:
        return Entry(kind, False, f"{where}, but: {e}")
    return Entry(kind, True, where, sorted(found))


def _router_note(m: dict) -> str:
    """Context and price of one OpenRouter model (its list gives prices per token as strings)."""
    bits = []
    if m.get("context_length"):
        bits.append(f"{int(m['context_length']) // 1000}k context")
    p = m.get("pricing") or {}
    try:
        bits.append(_price(float(p["prompt"]) * 1e6, float(p["completion"]) * 1e6))
    except (KeyError, TypeError, ValueError):
        pass
    return " · ".join(b for b in bits if b)


def local(kind: str) -> Entry:
    if kind == "custom" and not os.environ.get("AUREL_AI_URL"):
        return Entry("custom", False, "set AUREL_AI_URL (and AUREL_AI_KEY) to any OpenAI-compatible server")
    where = os.environ.get("AUREL_AI_URL", "") if kind == "custom" else registry.base_url(kind)
    try:
        found = registry.local_models(kind, timeout=1.5)
    except ModelError:
        how = {"ollama": "install it from ollama.com, then `ollama pull qwen3:8b`",
               "lmstudio": "open LM Studio → Developer → Start server"}.get(kind, "is the server running?")
        return Entry(kind, False, f"not running at {where} — {how}")
    if not found:
        return Entry(kind, False, f"{where} runs but has no model yet" + (" — ollama pull qwen3:8b" if kind == "ollama" else ""))
    return Entry(kind, True, where, [(f"{kind}:{m}", "") for m in found])


def scan(kinds=registry.PROVIDERS) -> list:
    """An Entry per provider, asked in parallel, in the order of `kinds`."""
    def one(kind):
        if kind == "workspace":
            return workspace()
        return cloud(kind) if kind in keys.ENV else local(kind)
    with ThreadPoolExecutor(max_workers=len(kinds)) as pool:
        return list(pool.map(one, kinds))
