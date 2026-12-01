"""One streaming HTTP helper (urllib): open a POST with retries, then read Server-Sent Events line by line.

Retries happen only before anything was read: 408 / 429 / 500 / 502 / 503 / 504 / 529 and connection errors (not «refused») → up
to 4 retries with backoff 1-2-4-8 s (+ jitter), honouring Retry-After. A stream that breaks after it started is never retried (the
person already saw part of the answer): it ends with a plain «connection lost» error. Error texts are short and never contain the
key or the request body.
"""
from __future__ import annotations

import http.client
import json
import random
import time
import urllib.error
import urllib.request
from typing import Iterator

from ... import cli
from .base import ModelError

RETRY = (408, 429, 500, 502, 503, 504, 529)      # 529 = Anthropic «overloaded»
sleep = time.sleep              # tests replace this


def _error_text(code: int, raw: bytes) -> str:
    """The service's own error message when it sent one, else the start of the body."""
    txt = raw.decode(errors="replace")
    try:
        body = json.loads(txt)
        err = body.get("error") if isinstance(body, dict) else None
        msg = (err.get("message") if isinstance(err, dict) else err) or body.get("detail") or txt
    except (ValueError, AttributeError):
        msg = txt
    return f"HTTP {code}: {str(msg)[:300]}"


def _ssl_ctx(url: str):
    if not url.startswith("https://"):
        return None
    try:
        return cli.ssl_context()
    except cli.ApiError as e:
        raise ModelError(str(e.detail), 0) from None


def post(url: str, body: dict, headers: dict, timeout: int = 300, retries: int = 4, notice=None):
    """POST JSON and return the open response. `notice(text)` is told about each retry."""
    data = json.dumps(body).encode()
    ctx = _ssl_ctx(url)
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": "application/json", **headers})
        try:
            return urllib.request.urlopen(req, timeout=timeout, context=ctx)
        except urllib.error.HTTPError as e:
            text = _error_text(e.code, e.read())
            if e.code not in RETRY or attempt == retries:
                raise ModelError(text, e.code) from None
            wait = _retry_after(e.headers.get("Retry-After"), attempt)
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, ConnectionRefusedError):          # nothing listens there: retrying won't help
                raise ModelError(f"can't reach {url.split('/')[2]} — is the server running?", 0) from None
            if attempt == retries:
                raise ModelError(f"can't reach {url.split('/')[2]}: {reason}", 0) from None
            wait = _retry_after(None, attempt)
        if notice:
            notice(f"model busy — retrying in {wait:.0f}s")
        sleep(wait)
    raise ModelError("gave up", 0)


def get_json(url: str, headers: dict, timeout: float = 8):
    """GET a JSON document (model lists). No retries: lists are shown to the person, who can simply ask again."""
    req = urllib.request.Request(url, headers={"User-Agent": "aurel-cli", **headers})
    ctx = _ssl_ctx(url)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise ModelError(_error_text(e.code, e.read()), e.code) from None
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, ConnectionRefusedError):
            raise ModelError(f"can't reach {url.split('/')[2]} — is the server running?", 0) from None
        raise ModelError(f"can't reach {url.split('/')[2]}: {reason}", 0) from None
    except ValueError:
        raise ModelError(f"{url.split('/')[2]} did not answer with JSON", 0) from None


def _retry_after(header, attempt: int) -> float:
    """Seconds to wait: the server's Retry-After (max 60) or 1-2-4-8 s with jitter."""
    try:
        return min(float(header), 60.0)
    except (TypeError, ValueError):
        return 2 ** attempt + random.random() * 0.5


def sse(resp) -> Iterator[dict]:
    """The JSON objects of a Server-Sent Events stream (`data: {...}` lines), until `data: [DONE]`.

    `event:` lines are skipped: both OpenAI and Anthropic repeat the event type inside the JSON.
    """
    for raw in _lines(resp):
        line = raw.decode("utf-8", errors="replace").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            return
        try:
            yield json.loads(payload)
        except ValueError:
            continue


def _lines(resp) -> Iterator[bytes]:
    """The raw lines of a response; a connection that breaks half-way becomes a ModelError the loop can show."""
    try:
        yield from resp
    except (OSError, http.client.HTTPException) as e:
        raise ModelError(f"connection lost while the answer streamed ({type(e).__name__}) — send your message again", 0) from None
