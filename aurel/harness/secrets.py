"""Mask secret-looking strings before anything is printed, saved to a session file or sent to a model.

Two layers: well-known key shapes (patterns below) and the exact values of key-like environment variables of this process.
"""
from __future__ import annotations

import os
import re

MASK = "‹secret›"

PATTERNS = [
    re.compile(r"sk-(?:ant-|or-|proj-)?[A-Za-z0-9_-]{20,}"),        # Anthropic, OpenRouter, OpenAI
    re.compile(r"bf_[A-Za-z0-9]{20,}"),                              # Aurel workspace keys
    re.compile(r"bfh\.[A-Za-z0-9]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),                       # GitHub
    re.compile(r"xox[abpr]-[A-Za-z0-9-]{20,}"),                      # Slack
    re.compile(r"AKIA[0-9A-Z]{16}"),                                 # AWS access key id
    re.compile(r"\b[0-9]{8,10}:AA[A-Za-z0-9_-]{30,}"),               # Telegram bot token
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{20,}"),
]

SECRET_ENV = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD)", re.I)


def _env_values() -> list:
    """Values of key-like environment variables (long enough to be real secrets)."""
    return sorted({v for k, v in os.environ.items() if SECRET_ENV.search(k) and len(v) >= 12}, key=len, reverse=True)


def mask(text: str) -> str:
    """The text with every secret-looking part replaced by ‹secret›."""
    if not text:
        return text
    for value in _env_values():
        text = text.replace(value, MASK)
    for p in PATTERNS:
        text = p.sub(lambda m: (m.group(1) if m.groups() else "") + MASK, text)
    return text


def mask_obj(obj):
    """mask() applied to every string inside a JSON-like value."""
    if isinstance(obj, str):
        return mask(obj)
    if isinstance(obj, list):
        return [mask_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {k: mask_obj(v) for k, v in obj.items()}
    return obj
