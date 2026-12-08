"""Shared fixtures: a private AUREL_HOME, a temp project folder, no real keys, and the fake model server."""
from __future__ import annotations

import pytest

from aurel import cli
from aurel.harness import theme
from aurel.harness.models import http
from aurel.harness.tools.base import Tool, ToolResult
from fakes.model_server import FakeModel

ENV = ("AUREL_URL", "AUREL_KEY", "AUREL_AI_URL", "AUREL_AI_KEY", "AUREL_MODEL", "OPENROUTER_API_KEY", "OPENAI_API_KEY",
       "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "OPENROUTER_BASE_URL", "OLLAMA_HOST", "LMSTUDIO_BASE_URL",
       "FORCE_COLOR", "COLORTERM", "AUREL_HYPERLINKS")


@pytest.fixture()
def home(monkeypatch, tmp_path):
    """AUREL_HOME and the current folder in tmp; no keys from the real environment; no retry waits."""
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AUREL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NO_COLOR", "1")
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setattr(http, "sleep", lambda s: None)
    monkeypatch.setattr(cli, "HOME", tmp_path / "home")                      # never the real config …
    monkeypatch.setattr(cli, "CFG", tmp_path / "home" / "config.json")
    monkeypatch.setattr(cli, "MAC", False)                                   # … or the real Keychain
    theme.set_override(None)
    yield tmp_path
    theme.set_override(None)


@pytest.fixture()
def model(home, monkeypatch):
    """The fake model server, wired as AUREL_AI_URL (model name custom:fake)."""
    srv = FakeModel()
    monkeypatch.setenv("AUREL_AI_URL", srv.url)
    monkeypatch.setenv("AUREL_MODEL", "fake")
    yield srv
    srv.close()


def make_tool(name: str, kind: str = "read", fn=None, params=None) -> Tool:
    """A test tool; fn(args) returns the text (default: echo the arguments)."""
    def run(args, ctx):
        return ToolResult(True, fn(args) if fn else f"echo {args}", f"{name} ran")
    return Tool(name, f"test tool {name}", params or {"type": "object", "properties": {"x": {"type": "integer"}}}, kind, run)
