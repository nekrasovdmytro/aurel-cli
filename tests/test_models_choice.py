"""Choosing a model: the order of defaults, per-project defaults, own keys, `aurel models` / `aurel keys` and /model."""
from __future__ import annotations

import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout

import pytest

from aurel import __main__ as entry
from aurel.harness import config, modelcmds, repl
from aurel.harness.models import keys, registry
from aurel.harness.models.base import ModelError, explain
from fakes.anthropic_server import FakeAnthropic
from fakes.model_server import FakeModel


class Stdin(io.StringIO):
    def isatty(self):
        return False


def run(*argv, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with redirect_stdout(out), redirect_stderr(err), pytest.MonkeyPatch.context() as mp:
        mp.setattr("sys.stdin", Stdin(stdin))
        try:
            entry.main(list(argv))
        except SystemExit as e:
            code = e.code or 0
    return code, out.getvalue(), err.getvalue()


@pytest.fixture()
def offline(home, monkeypatch):
    """No workspace and no local servers answering."""
    monkeypatch.setattr(registry, "workspace", lambda: ("", ""))
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:9")
    monkeypatch.setenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:9/v1")
    return home


def test_order_project_then_person_then_keys(offline, monkeypatch):
    root = (offline / "project").resolve()
    assert registry.choose({}, root) == ("", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-x")
    name, why = registry.choose({}, root)
    assert name == "anthropic:claude-opus-5-5" and "ANTHROPIC_API_KEY" in why             # Anthropic before OpenRouter
    assert registry.choose({"model": "openai:gpt-4.1"}, root)[0] == "openai:gpt-4.1"
    config.save_model("ollama:llama3", root)
    assert registry.choose({"model": "openai:gpt-4.1"}, root) == ("ollama:llama3", "this project's default (aurel models default … --project)")
    assert registry.choose({"model": "openai:gpt-4.1"}, offline)[0] == "openai:gpt-4.1"   # another folder: not this project's


def test_saving_defaults_keeps_the_workspaces(offline):
    f = offline / "home" / "config.json"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"current": "w", "workspaces": {"w": {"url": "https://w"}}}))
    config.save_model("openai:gpt-4.1")
    config.save_model("ollama:x", offline / "project")
    data = json.loads(f.read_text())
    assert data["workspaces"] == {"w": {"url": "https://w"}} and data["model"] == "openai:gpt-4.1"
    assert config.load()["model"] == "openai:gpt-4.1" and oct(f.stat().st_mode)[-3:] == "600"
    config.save_model("", offline / "project")
    assert config.project_model(offline / "project") == "" and json.loads(f.read_text())["projects"] == {}


def test_repo_config_is_only_a_hint(offline, monkeypatch):
    root = (offline / "project").resolve()
    (root / ".aurel").mkdir()
    (root / ".aurel" / "config.json").write_text('{"model": "openrouter:some/expensive"}')
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    assert registry.choose({}, root)[0].startswith("openai:")                             # never picked by itself
    assert any("suggests openrouter:some/expensive" in line for line in modelcmds.describe_default({}, root))


def test_local_server_is_found_and_its_model_used(offline, monkeypatch):
    srv = FakeModel()
    srv.models = ["llama3.2", "mistral"]
    try:
        monkeypatch.setenv("OLLAMA_HOST", srv.url.rsplit("/v1", 1)[0].split("://", 1)[1])
        assert registry.choose({}, offline) == ("ollama:llama3.2", "ollama runs on this computer")   # qwen3:8b isn't installed
        srv.models = ["qwen3:8b", "x"]
        assert registry.choose({}, offline)[0] == "ollama:qwen3:8b"
    finally:
        srv.close()


def test_keys_set_list_rm_never_print_the_key(offline):
    secret = "sk-ant-" + "Z" * 30
    code, out, _ = run("keys", "set", "anthropic", stdin=secret + "\n")
    assert code == 0 and "keys.json" in out and secret not in out
    f = offline / "home" / "keys.json"
    assert oct(f.stat().st_mode)[-3:] == "600" and keys.get("anthropic") == secret
    code, out, _ = run("keys")
    assert "anthropic   set — ~/.aurel/keys.json" in out and secret not in out and "openai      not set" in out
    os.environ["ANTHROPIC_API_KEY"] = "sk-env"
    try:
        assert keys.get("anthropic") == "sk-env" and keys.source("anthropic") == "$ANTHROPIC_API_KEY"
    finally:
        del os.environ["ANTHROPIC_API_KEY"]
    assert run("keys", "set", "anthropic", stdin="has space\n")[0] == 1
    assert run("keys", "set", "nope")[0] == 1
    assert "Forgot" in run("keys", "rm", "anthropic")[1] and keys.get("anthropic") == ""


def test_keychain_gets_the_key_on_stdin_not_argv(offline, monkeypatch):
    seen = []

    class R:
        returncode, stdout = 0, ""

    def fake_run(argv, **kw):
        seen.append((argv, kw.get("input")))
        return R()
    monkeypatch.setattr(keys.cli, "MAC", True)
    monkeypatch.setattr(keys.subprocess, "run", fake_run)
    assert keys.put("openai", "sk-secret") == "Keychain"
    argv, stdin = seen[0]
    assert argv == ["security", "-i"] and "sk-secret" in stdin and not any("sk-secret" in a for a in argv)


def test_aurel_models_lists_every_provider(offline, monkeypatch):
    claude, router = FakeAnthropic(), FakeModel()
    router.models = ["anthropic/claude-sonnet-4.5", "qwen/qwen3-coder"]
    try:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", claude.url)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
        monkeypatch.setenv("OPENROUTER_BASE_URL", router.url)
        monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-x")
        code, out, _ = run("models")
        assert code == 0
        assert "Default: anthropic:claude-opus-5-5 — your anthropic key ($ANTHROPIC_API_KEY)" in out
        assert "✓ anthropic" in out and "anthropic:claude-opus-5-5" in out and "1000k context" in out
        assert "✓ openrouter" in out and "openrouter:qwen/qwen3-coder" in out
        assert "✗ openai     no key — aurel keys set openai" in out
        assert "✗ ollama" in out and "ollama pull" in out and "✗ workspace" in out
        code, out, _ = run("models", "openrouter", "qwen")
        assert "openrouter:qwen/qwen3-coder" in out and "sonnet" not in out
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-wrong")
        assert "✗ anthropic" in run("models", "anthropic")[1]
    finally:
        claude.close()
        router.close()


def test_models_default_checks_and_saves(offline, monkeypatch):
    assert run("models", "default", "nocolon")[0] == 1
    code, out, _ = run("models", "default", "ollama:qwen3:8b", "--project")
    assert code == 0 and config.project_model((offline / "project").resolve()) == "ollama:qwen3:8b"
    assert run("models", "default", "-")[0] == 0 and config.load()["model"] == ""
    assert run("models", "bogus")[0] == 1


def test_no_model_at_all_says_how_to_get_one(offline):
    code, _, err = run("-p", "hi")
    assert code == 1 and "No AI model found" in err and "aurel keys set anthropic" in err


def test_slash_model_switch_and_save(model, monkeypatch):
    lines = iter(["/model", "/model ollama:qwen3:8b --project", "/model nocolon"])

    def read(prompt=""):
        try:
            return next(lines)
        except StopIteration:
            raise EOFError
    out = io.StringIO()
    a = repl.App(registry.provider("custom:fake", {}), {}, read=read, out=out)
    assert a.loop() == 0
    text = out.getvalue()
    assert "Model: custom:fake" in text and "Default: custom:fake — AUREL_AI_URL" in text
    assert "Model: ollama:qwen3:8b · saved as this project's default" in text and "provider:model" in text
    assert config.project_model(a.root) == "ollama:qwen3:8b" and a.session.model == "ollama:qwen3:8b"


@pytest.mark.parametrize("kind,status,words", [
    ("openai", 401, "aurel keys set openai"), ("workspace", 401, "aurel login"), ("workspace", 403, "🧠 AI from the workspace"),
    ("workspace", 402, "budget"), ("openrouter", 402, "out of credit"), ("ollama", 404, "ollama pull m"),
    ("anthropic", 529, "trouble"), ("openai", 429, "too many requests")])
def test_errors_say_what_to_do(kind, status, words):
    e = explain(kind, "m", ModelError(f"HTTP {status}: raw", status))
    assert words in str(e) and "HTTP" in str(e) and e.status == status


def test_unknown_errors_pass_unchanged():
    e = ModelError("HTTP 400: bad", 400)
    assert explain("openai", "m", e) is e
