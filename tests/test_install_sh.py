"""scripts/install.sh refuses before anything is installed: a wheel whose SHA-256 doesn't match, odd file names, an old Python.

The full install (build → serve → install → aurel --version, plus pipx and Homebrew) is scripts/test-install.sh, run in CI.
"""
from __future__ import annotations

import functools
import hashlib
import shutil
import subprocess
import sys
import threading
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "install.sh"
pytestmark = pytest.mark.skipif(not shutil.which("sh"), reason="needs sh")


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture()
def release(tmp_path):
    """A folder served over http; returns (folder, url)."""
    folder = tmp_path / "release"
    folder.mkdir()
    srv = HTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield folder, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def install(tmp_path, url, python=sys.executable):
    env = {"HOME": str(tmp_path / "h"), "PATH": "/usr/bin:/bin", "AUREL_RELEASE_URL": url, "AUREL_PYTHON": python}
    return subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=120)


def test_wrong_hash_installs_nothing(tmp_path, release):
    folder, url = release
    wheel = folder / "aurel_cli-9.9.9-py3-none-any.whl"
    wheel.write_bytes(b"not the real wheel")
    (folder / "SHA256SUMS").write_text(f"{hashlib.sha256(b'the real wheel').hexdigest()}  {wheel.name}\n")
    r = install(tmp_path, url)
    assert r.returncode == 1 and "doesn't match SHA256SUMS" in r.stderr and "nothing was installed" in r.stderr
    assert not (tmp_path / "h" / ".aurel" / "app").exists() and not (tmp_path / "h" / ".local").exists()


def test_odd_file_names_are_not_downloaded(tmp_path, release):
    folder, url = release
    h = hashlib.sha256(b"x").hexdigest()
    (folder / "SHA256SUMS").write_text(f"{h}  ../../evil-1.0-py3-none-any.whl\n{h}  aurel_cli-1.0-py3-none-any.whl.sh\n")
    r = install(tmp_path, url)
    assert r.returncode == 1 and "lists no aurel wheel" in r.stderr


def test_missing_release_and_missing_python(tmp_path, release):
    folder, url = release
    r = install(tmp_path, url)
    assert r.returncode == 1 and "couldn't download" in r.stderr
    r = install(tmp_path, url, python="/nonexistent/python3")
    assert r.returncode == 1 and "not found" in r.stderr
