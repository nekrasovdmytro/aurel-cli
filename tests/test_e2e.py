"""The end-to-end run against a throwaway bots_farm workspace (scripts/e2e/local.py, docs/E2E.md) — opt-in: AUREL_E2E=1."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(os.environ.get("AUREL_E2E") != "1", reason="needs a bots_farm checkout — run with AUREL_E2E=1")
def test_local_workspace_end_to_end():
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "e2e" / "local.py")], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
    assert "E2E: all checks passed" in r.stdout


def test_e2e_scripts_compile():
    for name in ("local.py", "live.py", "farm_side.py"):
        compile((REPO / "scripts" / "e2e" / name).read_text(), name, "exec")
