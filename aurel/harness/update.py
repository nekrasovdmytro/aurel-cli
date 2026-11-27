"""`aurel update`: is there a newer aurel? Asks GitHub for the latest release and says how to upgrade — it never changes itself.

  aurel update          ask GitHub now; print the latest version and the upgrade command for the way aurel was installed
  aurel update --cached the last answer (at most a day old) without going online

The answer is kept in ~/.aurel/update.json so `aurel doctor` asks GitHub at most once a day. Only the public release list is read:
no key, nothing about this computer is sent. AUREL_UPDATE_URL points it somewhere else (tests).
"""
from __future__ import annotations

import json
import os
import re
import time

from .. import cli
from . import installed, paths
from .models import http
from .models.base import ModelError

LATEST = f"https://api.github.com/repos/{installed.REPO}/releases/latest"
DAY = 24 * 3600
USAGE = __doc__.split("\n\n", 1)[1].split("\n\n", 1)[0]


def version_tuple(text: str) -> tuple:
    """'v0.10.2' → (0, 10, 2); anything after the numbers (rc1, -dev) is ignored."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", str(text).strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def newer(latest: str, mine: str = cli.VERSION) -> bool:
    """True when `latest` is a higher version than `mine`."""
    a, b = version_tuple(latest), version_tuple(mine)
    return bool(a) and a > b


def _cache_file():
    return paths.home() / "update.json"


def cached(max_age: float = DAY) -> dict:
    """The last answer {"latest", "url", "checked"} when it is younger than max_age, else {}."""
    try:
        data = json.loads(_cache_file().read_text())
    except (OSError, ValueError):
        return {}
    fresh = isinstance(data, dict) and time.time() - float(data.get("checked") or 0) < max_age
    return data if fresh and data.get("latest") else {}


def check() -> dict:
    """Ask GitHub now: {"latest": "0.2.1", "url": release page, "checked": time}. Raises ModelError with a plain reason."""
    try:
        data = http.get_json(os.environ.get("AUREL_UPDATE_URL") or LATEST, {"Accept": "application/vnd.github+json"}, timeout=8)
    except ModelError as e:
        if e.status == 404:
            raise ModelError("no published release yet", 404) from None
        raise
    tag = str((data or {}).get("tag_name") or "")
    if not version_tuple(tag):
        raise ModelError("GitHub's answer has no release version")
    out = {"latest": tag.lstrip("v"), "url": str(data.get("html_url") or ""), "checked": time.time()}
    f = _cache_file()
    paths.ensure(f.parent)
    f.write_text(json.dumps(out))
    return out


def latest(max_age: float = DAY) -> dict:
    """The cached answer when fresh, else ask GitHub (raises ModelError when it can't)."""
    return cached(max_age) or check()


def summary(info: dict, how: str = "") -> str:
    """One or two lines: up to date, or the newer version + the upgrade command."""
    if not newer(info["latest"]):
        return f"aurel {cli.VERSION} is the latest version."
    return (f"aurel {info['latest']} is out (you have {cli.VERSION})" + (f" — {info['url']}" if info.get("url") else "") +
            f"\nUpgrade: {installed.upgrade_command(how)}")


def c_update(a: list) -> None:
    if a not in ([], ["--cached"]):
        cli.die(USAGE)
    if a == ["--cached"]:
        info = cached()
        if not info:
            cli.die("No answer from the last day — run `aurel update` to ask GitHub.")
    else:
        try:
            info = check()
        except ModelError as e:
            cli.die(f"✗ Couldn't ask GitHub for the latest version ({e}). Releases: https://github.com/{installed.REPO}/releases")
    print(summary(info))
