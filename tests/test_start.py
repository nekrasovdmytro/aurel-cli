"""`aurel -p`, `--json`, `-c` / `--resume`, `aurel do`, flag errors and model choice — through the package entry point."""
from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout

import pytest

import aurel.__main__ as entry
from aurel.harness import session as sessions
from aurel.harness import start
from aurel.harness.models import registry


class NoTTY(io.StringIO):
    def isatty(self):
        return False


def run(*argv, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with redirect_stdout(out), redirect_stderr(err), pytest.MonkeyPatch.context() as mp:
        mp.setattr("sys.stdin", NoTTY(stdin))
        try:
            entry.main(list(argv))
        except SystemExit as e:
            code = e.code or 0
    return code, out.getvalue(), err.getvalue()


def test_one_shot_prints_the_answer_and_saves_the_session(model):
    model.add({"text": "the answer", "usage": {"prompt_tokens": 1500, "completion_tokens": 20, "cost": 0.0123}})
    code, out, err = run("-p", "question")
    assert code == 0 and out == "the answer\n" and "↑ 1.5k ↓ 20 · $0.012" in err
    saved = sessions.load(sessions.find("", sessions.listing()[0]["cwd"]))
    assert saved.history[-1]["content"] == "the answer" and saved.model == "custom:fake"


def test_json_lines_end_with_a_result(model):
    model.add({"text": "hi", "usage": {"prompt_tokens": 5, "completion_tokens": 1}})
    code, out, _ = run("-p", "q", "--json")
    lines = [json.loads(x) for x in out.splitlines()]
    assert code == 0 and lines[0] == {"type": "text_delta", "text": "hi"}
    assert {"usage", "done"} <= {x["type"] for x in lines}
    assert lines[-1]["type"] == "result" and lines[-1]["text"] == "hi" and lines[-1]["tokens_in"] == 5 and lines[-1]["cost"] is None


def test_continue_and_resume(model):
    run("-p", "remember 42")
    code, _, _ = run("-c", "-p", "what number?")
    msgs = model.requests[-1]["body"]["messages"]
    assert code == 0 and [m["content"] for m in msgs if m["role"] == "user"] == ["remember 42", "what number?"]
    sid = sessions.listing()[0]["id"]
    run("--resume", sid, "-p", "and again?")
    assert len([m for m in model.requests[-1]["body"]["messages"] if m["role"] == "user"]) == 3
    assert run("--resume", "nope", "-p", "x")[0] == 1


def test_stdin_is_the_task_when_piped(model):
    model.add({"text": "from stdin"})
    code, out, _ = run(stdin="summarise this")
    assert code == 0 and out.strip() == "from stdin" and model.requests[-1]["body"]["messages"][-1]["content"] == "summarise this"


def test_do_is_an_alias_of_p(model):
    model.add({"text": "did it"})
    assert run("do", "a", "thing")[:2] == (0, "did it\n")
    assert model.requests[-1]["body"]["messages"][-1]["content"] == "a thing"


def test_errors_and_exit_codes(model):
    model.add({"status": 401, "error": "bad key"})
    code, _, err = run("-p", "x")
    assert code == 1 and "HTTP 401: bad key" in err
    assert run("-p")[0] == 2 and run("--json")[0] == 2 and run("-p", "x", "--bogus")[0] == 2 and run("--bogus")[0] == 1
    code, _, err = run("--model", "nocolon", "-p", "x")
    assert code == 1 and "provider:model" in err and "No AI model found" in err
    assert run("--model", "openai:gpt-4.1", "-p", "x")[0] == 1          # no OPENAI_API_KEY in the test env


def test_model_choice_order(home, monkeypatch):
    assert registry.default_name({"model": "ollama:llama3"}) == "ollama:llama3"
    monkeypatch.setattr(registry, "workspace", lambda: ("", ""))
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:9")                  # nothing listens: no local model either
    monkeypatch.setenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:9/v1")
    assert registry.default_name({}) == ""
    monkeypatch.setenv("OPENAI_API_KEY", "x" * 20)
    assert registry.default_name({}).startswith("openai:")
    monkeypatch.setenv("OPENROUTER_API_KEY", "x" * 20)
    assert registry.default_name({}).startswith("openrouter:")
    monkeypatch.setattr(registry, "workspace", lambda: ("https://ws.example", "k"))
    monkeypatch.setattr(registry, "workspace_has_llm", lambda url, key: True)
    assert registry.default_name({}) == "workspace:auto"
    p = registry.provider("workspace:auto", {})
    assert p.base == "https://ws.example/v1/llm" and p.model == "auto"
    monkeypatch.setenv("AUREL_AI_URL", "http://127.0.0.1:9/v1")
    assert registry.default_name({}).startswith("custom:")


def test_routing_keeps_the_01_commands():
    assert start.wants_harness([]) and start.wants_harness(["-p", "x"]) and not start.wants_harness(["status"])
    code, out, _ = run("--help")
    assert code == 0 and 'aurel -p "TASK"' in out and "aurel setup plan" in out


def test_saved_workspace_is_found_quietly(home, monkeypatch):
    assert registry.workspace() == ("", "")
    cli_cfg = {"current": "shop", "workspaces": {"shop": {"url": "https://shop.example", "key": "k1"}}}
    from aurel import cli
    cli.save_cfg(cli_cfg)
    assert registry.workspace() == ("https://shop.example", "k1")
