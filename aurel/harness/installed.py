"""How this copy of aurel was installed, and the one command that upgrades it.

  brew     Homebrew (the package lives under …/Cellar/aurel/…)          brew upgrade aurel
  pipx     pipx (its own venv under …/pipx/venvs/aurel-cli)             pipx upgrade aurel-cli
  curl     scripts/install.sh (~/.aurel/app with a `installed-by` file)   run the installer again
  source   a git checkout of aurel-cli (python -m aurel, pip install -e)  git pull
  pip      anything else (pip install into some Python)                  python3 -m pip install -U aurel-cli

aurel never upgrades itself: `aurel update` and `aurel doctor` only say which command to run.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = "nekrasovdmytro/aurel-cli"
INSTALLER = f"https://raw.githubusercontent.com/{REPO}/main/scripts/install.sh"
MARKER = "installed-by"                    # the curl installer writes this file into its venv
PACKAGE = Path(__file__).resolve().parent.parent          # …/aurel
UPGRADE = {
    "brew": "brew upgrade aurel",
    "pipx": "pipx upgrade aurel-cli",
    "uv": "uv tool upgrade aurel-cli",
    "curl": f"curl -fsSL {INSTALLER} | sh",
    "source": f"git -C {PACKAGE.parent} pull",
    "pip": f"{Path(sys.executable).name} -m pip install -U aurel-cli",
}


def method(package: Path = PACKAGE, prefix: Path | None = None) -> str:
    """brew | pipx | uv | curl | source | pip — worked out from where the package and its Python live."""
    prefix = Path(prefix or sys.prefix).resolve()
    if "Cellar" in package.parts:
        return "brew"
    if (prefix / MARKER).is_file():
        return "curl"
    if prefix.parent.name == "venvs" and "pipx" in prefix.parts:
        return "pipx"
    if prefix.parent.name == "tools" and "uv" in prefix.parts:
        return "uv"
    if (package.parent / ".git").exists() and (package.parent / "pyproject.toml").is_file():
        return "source"
    return "pip"


def upgrade_command(how: str = "") -> str:
    """The command that upgrades this copy."""
    return UPGRADE[how or method()]
