"""`aurel doctor`, `aurel update` and how aurel was installed — against fake servers, never GitHub or a real workspace."""
from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from aurel import __main__ as entry
from aurel import cli
from aurel.harness import doctor, installed, sandbox, update
from fakes.workspace import KEY, FakeWorkspace


class FakeGitHub:
    """GET anything → the release JSON (or `status`)."""

    def __init__(self, tag="v9.9.9", status=200):
        self.hits = 0
        gh = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                gh.hits += 1
                body = json.dumps({"tag_name": tag, "html_url": "https://example.test/r"} if status == 200 else {"message": "Not Found"}).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/latest"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture()
def github(home, monkeypatch):
    made = []

    def start(**kw):
        gh = FakeGitHub(**kw)
        made.append(gh)
        monkeypatch.setenv("AUREL_UPDATE_URL", gh.url)
        return gh
    yield start
    for gh in made:
        gh.close()


def run_main(argv, capsys):
    try:
        entry.main(argv)
        code = 0
    except SystemExit as e:
        code = e.code
    out = capsys.readouterr()
    return code, out.out + out.err


# ── versions + install method ──
def test_versions_compare():
    assert update.version_tuple("v0.10.2") == (0, 10, 2) and update.version_tuple("0.2.0rc1") == (0, 2, 0)
    assert update.newer("0.10.0", "0.9.9") and not update.newer("0.2.0", "0.2.0") and not update.newer("junk", "0.1.0")


def test_install_method(tmp_path):
    def place(*parts):
        p = tmp_path.joinpath(*parts)
        p.mkdir(parents=True, exist_ok=True)
        return p
    assert installed.method(place("opt", "Cellar", "aurel", "0.2.0", "libexec", "aurel"), place("py")) == "brew"
    curl = place("home", ".aurel", "app")
    (curl / installed.MARKER).write_text("curl\n")
    assert installed.method(place("site", "aurel"), curl) == "curl"
    assert installed.method(place("site", "aurel"), place(".local", "pipx", "venvs", "aurel-cli")) == "pipx"
    repo = place("repo")
    (repo / ".git").mkdir()
    (repo / "pyproject.toml").write_text("")
    assert installed.method(place("repo", "aurel"), place("venv")) == "source"
    assert installed.method(place("lib", "aurel"), place("venv")) == "pip"
    assert installed.upgrade_command("brew") == "brew upgrade aurel" and "install.sh | sh" in installed.upgrade_command("curl")


def test_version_flag(capsys):
    assert run_main(["--version"], capsys) == (0, f"aurel {cli.VERSION}\n")


# ── aurel update ──
def test_update_says_how_to_upgrade_and_caches(github, capsys):
    gh = github(tag="v9.9.9")
    code, out = run_main(["update"], capsys)
    assert code == 0 and "aurel 9.9.9 is out" in out and "Upgrade: " in out and gh.hits == 1
    code, out = run_main(["update", "--cached"], capsys)
    assert code == 0 and "9.9.9" in out and gh.hits == 1                 # no second request
    assert update.latest()["latest"] == "9.9.9" and gh.hits == 1         # doctor reuses the day-old answer


def test_update_up_to_date_and_errors(github, capsys, monkeypatch):
    github(tag="v" + cli.VERSION)
    assert run_main(["update"], capsys) == (0, f"aurel {cli.VERSION} is the latest version.\n")
    github(status=404)
    code, out = run_main(["update"], capsys)
    assert code == 1 and "no published release yet" in out
    monkeypatch.setenv("AUREL_UPDATE_URL", "http://127.0.0.1:9/latest")
    code, out = run_main(["update"], capsys)
    assert code == 1 and "Couldn't ask GitHub" in out
    assert run_main(["update", "--now"], capsys)[0] == 1


def test_stale_cache_is_not_used(github):
    gh = github(tag="v9.9.9")
    (update.paths.home()).mkdir(parents=True, exist_ok=True)
    update._cache_file().write_text(json.dumps({"latest": "5.0.0", "checked": time.time() - update.DAY - 5}))
    assert update.cached() == {} and update.latest()["latest"] == "9.9.9" and gh.hits == 1


# ── aurel doctor ──
def by_what(checks):
    return {c.what: c for c in checks}


def test_doctor_all_good_with_workspace_and_model(model, github, monkeypatch, capsys):
    github(tag="v" + cli.VERSION)
    ws = FakeWorkspace([], caps=("tools", "llm"))
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", KEY)
    monkeypatch.setattr(sandbox, "detect", lambda: "sandbox-exec")
    try:
        c = by_what(doctor.run())
    finally:
        ws.close()
    assert c["workspace"].status == "ok" and "«tasks»" in c["workspace"].found
    assert c["connection tools"].status == "ok" and c["AI credit"].status == "ok"
    assert c["model"].status == "ok" and "custom:fake" in c["model"].found
    assert c["updates"].status == "ok" and c["sandbox"].status == "ok"
    assert KEY not in json.dumps([vars(x) for x in c.values()])         # the key is never printed


def test_doctor_finds_problems(home, github, monkeypatch, capsys):
    github(tag="v9.9.9")
    ws = FakeWorkspace([], caps=())
    monkeypatch.setenv("AUREL_URL", ws.url)
    monkeypatch.setenv("AUREL_KEY", "bf_wrong")
    monkeypatch.setenv("AUREL_AI_URL", "http://127.0.0.1:9/v1")          # a model server that doesn't run
    monkeypatch.setattr(sandbox, "detect", lambda: "")
    aurel_home = home / "home"
    aurel_home.mkdir()
    (aurel_home / "permissions.json").write_text('{"allow": "shell(ls)"}')
    os.chmod(aurel_home / "permissions.json", 0o600)
    (aurel_home / "config.json").write_text("{broken")
    os.chmod(aurel_home / "config.json", 0o644)
    try:
        c = by_what(doctor.run())
        code, out = run_main(["doctor"], capsys)
    finally:
        ws.close()
    assert c["updates"].status == "warn" and "9.9.9" in c["updates"].found
    assert c["workspace"].status == "bad" and "refused" in c["workspace"].found
    assert c["model"].status == "bad" and "custom:" in c["model"].found
    assert c["sandbox"].status == "warn" and "asks first" in c["sandbox"].found
    assert c["permissions.json"].status == "warn" and "«allow» must be a list" in c["permissions.json"].found
    assert c["config.json"].status == "warn" and "not valid JSON" in c["config.json"].found
    assert code == 1 and "broken" in out.splitlines()[-1]


def test_doctor_without_workspace_and_offline(home, capsys, monkeypatch):
    monkeypatch.setattr(sandbox, "detect", lambda: "")
    monkeypatch.setenv("AUREL_UPDATE_URL", "http://127.0.0.1:9/never")
    monkeypatch.setattr(update, "check", lambda: pytest.fail("--offline went online"))
    cfg_dir = home / "home"
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text(json.dumps({"model": "ollama:qwen3:8b", "sandbox": "strict"}))
    os.chmod(cfg_dir / "config.json", 0o600)
    c = by_what(doctor.run(offline=True))
    assert "workspace" not in c and "updates" not in c
    assert c["model"].status == "ok" and "not asked" in c["model"].found
    assert c["sandbox"].status == "bad" and c["config.json"].status == "ok"
    code, out = run_main(["doctor", "--offline"], capsys)
    assert code == 1 and run_main(["doctor", "--what"], capsys)[0] == 1


def test_doctor_counts_old_conversations(home):
    folder = home / "home" / "sessions"
    folder.mkdir(parents=True)
    for name, age in (("new.jsonl", 0), ("old.jsonl", 40 * 86400)):
        (folder / name).write_text("{}\n")
        os.utime(folder / name, (time.time() - age, time.time() - age))
    c = by_what(doctor.check_sessions())
    assert "2 saved" in c["conversations"].found and "1 older than 30 days" in c["conversations"].found
    assert (folder / "old.jsonl").exists()                                 # never deleted


def test_harness_outside_the_repo_says_so(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(entry, "ROOT", tmp_path)
    code, out = run_main(["harness", "list"], capsys)
    assert code == 1 and "developer tool" in out
