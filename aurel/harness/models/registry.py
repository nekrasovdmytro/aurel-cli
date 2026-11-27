"""Which model to use: "provider:model" → a Provider, and the default when nothing was chosen.

Providers: workspace (the workspace's AI credit, /v1/llm), anthropic (native Messages API), openrouter, openai, ollama, lmstudio
and custom (AUREL_AI_URL + AUREL_AI_KEY). All but anthropic speak OpenAI Chat Completions.

Order when nothing is chosen (DESIGN-0.2 §9.2): --model / /model → this project's default → your default (~/.aurel/config.json)
→ AUREL_AI_URL → the workspace credit (key with the `llm` capability) → your own keys (Anthropic → OpenRouter → OpenAI; env or
`aurel keys set`) → Ollama / LM Studio when one answers on this computer → otherwise NO_MODEL.
"""
from __future__ import annotations

import os
from pathlib import Path

from ... import cli
from .. import config
from . import http, keys, prices
from .anthropic import Anthropic
from .base import DEFAULT_CONTEXT, ModelError, ModelInfo
from .openai_compat import OpenAICompat

PROVIDERS = ("workspace", "anthropic", "openrouter", "openai", "ollama", "lmstudio", "custom")
CLOUD = {"openrouter": "https://openrouter.ai/api/v1", "openai": "https://api.openai.com/v1"}
LOCAL = {"ollama": "http://127.0.0.1:11434/v1", "lmstudio": "http://127.0.0.1:1234/v1"}
BASE_ENV = {"openrouter": "OPENROUTER_BASE_URL", "openai": "OPENAI_BASE_URL", "ollama": "OLLAMA_HOST", "lmstudio": "LMSTUDIO_BASE_URL"}
DEFAULT_MODEL = {"anthropic": "claude-opus-5-5", "openrouter": "anthropic/claude-sonnet-4.5", "openai": "gpt-4.1-mini",
                 "ollama": "qwen3:8b"}
NO_MODEL = ("No AI model found. Pick one of:\n"
            "  • the workspace's AI credit: aurel login <workspace URL> with a key that has «🧠 AI from the workspace» ticked\n"
            "  • your own key: aurel keys set anthropic (or openrouter / openai) — or export ANTHROPIC_API_KEY=… in your shell profile\n"
            "  • a local model: install Ollama (ollama.com), then `ollama pull qwen3:8b` — or start LM Studio's server\n"
            "`aurel models` shows what is reachable right now.")


def workspace() -> tuple:
    """(url, key) of the connected workspace, or ('', '') when there is none. Same sources as cli.current(), but quiet."""
    if os.environ.get("AUREL_URL") and os.environ.get("AUREL_KEY"):
        return os.environ["AUREL_URL"].rstrip("/"), os.environ["AUREL_KEY"]
    c = cli.cfg()
    name = c.get("current") or ""
    ws = (c.get("workspaces") or {}).get(name)
    key = cli.key_get(name) if ws else ""
    return (ws["url"], key) if ws and key else ("", "")


def workspace_has_llm(url: str, key: str) -> bool:
    """True when the workspace key may use the workspace's AI credit (GET /v1 → key.caps has "llm")."""
    try:
        info = cli.call("GET", "/v1", timeout=8, url=url, key=key)
    except (cli.ApiError, OSError):
        return False
    return "llm" in (((info or {}).get("key") or {}).get("caps") or [])


def base_url(kind: str) -> str:
    """Where a provider lives; OPENAI_BASE_URL / OPENROUTER_BASE_URL / OLLAMA_HOST / LMSTUDIO_BASE_URL move it."""
    env = os.environ.get(BASE_ENV.get(kind, ""), "").strip().rstrip("/")
    if not env:
        return CLOUD.get(kind) or LOCAL.get(kind, "")
    if kind == "ollama":                                   # OLLAMA_HOST is host:port (Ollama's own convention)
        env = env if "://" in env else "http://" + env
        return env if env.endswith("/v1") else env + "/v1"
    return env


def local_models(kind: str, timeout: float = 1.0) -> list:
    """Model ids a local server (Ollama, LM Studio, custom) offers; raises ModelError when it doesn't answer."""
    base = os.environ.get("AUREL_AI_URL", "").rstrip("/") if kind == "custom" else base_url(kind)
    key = os.environ.get("AUREL_AI_KEY", "") if kind == "custom" else ""
    data = http.get_json(base + "/models", {"Authorization": "Bearer " + key} if key else {}, timeout=timeout)
    return [m["id"] for m in data.get("data") or [] if isinstance(m, dict) and m.get("id")]


def _pick_local(kind: str) -> str:
    """kind:model for a local server that answers, '' when it doesn't (or has no model installed)."""
    try:
        have = local_models(kind)
    except ModelError:
        return ""
    want = os.environ.get("AUREL_MODEL") or DEFAULT_MODEL.get(kind, "")
    if want in have or (want and not have):
        return f"{kind}:{want}"
    return f"{kind}:{have[0]}" if have else ""


def choose(cfg: dict, root: Path | None = None) -> tuple:
    """(model name, why) when the person didn't pick one this run; ('', '') when nothing can be used."""
    if root is not None and config.project_model(root):
        return config.project_model(root), "this project's default (aurel models default … --project)"
    if cfg.get("model"):
        return cfg["model"], "your default (aurel models default …)"
    if os.environ.get("AUREL_AI_URL"):
        return "custom:" + os.environ.get("AUREL_MODEL", "default"), "AUREL_AI_URL"
    url, key = workspace()
    if url and workspace_has_llm(url, key):
        return "workspace:auto", "the workspace's AI credit"
    for kind in ("anthropic", "openrouter", "openai"):
        if keys.get(kind):
            return f"{kind}:" + os.environ.get("AUREL_MODEL", DEFAULT_MODEL[kind]), f"your {kind} key ({keys.source(kind)})"
    for kind in ("ollama", "lmstudio"):
        name = _pick_local(kind)
        if name:
            return name, f"{kind} runs on this computer"
    return "", ""


def default_name(cfg: dict, root: Path | None = None) -> str:
    """The model to use when the person didn't pick one ('' = none can be used)."""
    return choose(cfg, root)[0]


def info_for(name: str, cfg: dict) -> ModelInfo:
    """Context window and prices for a model name (config "context" overrides)."""
    ctx, pin, pout = prices.lookup(name)
    return ModelInfo(name, cfg.get("context") or ctx or DEFAULT_CONTEXT, pin, pout)


def provider(name: str, cfg: dict | None = None):
    """A ready Provider for "provider:model". Raises ModelError with a plain explanation when it can't be used."""
    cfg = cfg or {}
    if ":" not in name or not name.split(":", 1)[1]:
        raise ModelError(f"«{name}»: write models as provider:model, e.g. anthropic:claude-opus-5-5 or ollama:qwen3:8b "
                         "(`aurel models` lists them)")
    kind = name.split(":", 1)[0]
    info = info_for(name, cfg)
    if kind == "workspace":
        url, key = workspace()
        if not url:
            raise ModelError("No workspace connected. Run: aurel login <workspace URL>")
        return OpenAICompat(info, url + "/v1/llm", key)
    if kind == "custom":
        if not os.environ.get("AUREL_AI_URL"):
            raise ModelError("custom: models need AUREL_AI_URL (and AUREL_AI_KEY when the server wants a key)")
        return OpenAICompat(info, os.environ["AUREL_AI_URL"], os.environ.get("AUREL_AI_KEY", ""))
    if kind in keys.ENV:
        key = keys.get(kind)
        if not key:
            raise ModelError(f"{kind}: no key yet — aurel keys set {kind} (or export {keys.ENV[kind]}=… in your shell profile)")
        if kind == "anthropic":
            return Anthropic(info, key, effort=str(cfg.get("effort") or ""))
        return OpenAICompat(info, base_url(kind), key)
    if kind in LOCAL:
        return OpenAICompat(info, base_url(kind))
    raise ModelError(f"unknown provider «{kind}» — use one of: {', '.join(PROVIDERS)}")
