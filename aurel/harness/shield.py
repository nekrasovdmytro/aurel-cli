"""🛡 Personal-data shield: the model sees {email1}, {phone1}, {card1}… — never the real values (same idea as the workspace's PII shield).

Why: workspace tool results (a CRM look-up, an inbox read) and files carry customers' emails, phones, cards and login codes. They
would otherwise go to whatever model provider this terminal uses. The shield replaces them with typed placeholders on the way TO the
model and puts the real values back on the way OUT — tool arguments before they run (and before you are asked), the text you read.

    to the model   your message · every tool result                 → masked (also what is saved in ~/.aurel/sessions)
    from the model tool-call arguments · the answer on your screen  → restored (only values this conversation masked)

Kinds: email, phone (international +…), card (Luhn or 4-4-4-4), iban, otp (login / 2FA codes next to their label), auth_link (password
reset, magic links, URLs carrying a token). API keys and passwords are not placeholders: secrets.py replaces them with ‹secret› for good.
Names and street addresses are NOT masked here — in code they collide with identifiers («Path Exists»). The workspace does mask them
for its own agents.

Off: AUREL_SHIELD=0 (e.g. a local model on this computer). A resumed session keeps its placeholders (the map lives in memory only).
"""
from __future__ import annotations

import os
import re

PREFIXES = ("email", "phone", "card", "iban", "otp", "auth_link")
TOKEN_RX = re.compile(r"\{(?:" + "|".join(PREFIXES) + r")\d+\}")

AUTH_URL_RX = re.compile(
    r"https?://(?:[^\s:/@\"'<>]+:[^\s/@\"'<>]+@[^\s\"'<>)\]]+"
    r"|[^\s\"'<>)\]]*(?:[?&](?:token|access_token|id_token|refresh_token|code|auth|auth_token|api_key|apikey|key|secret|sig|signature|magic|otp|"
    r"session|session_id|invite|reset_token|verify_token)=[A-Za-z0-9._~%+/-]{6,}"
    r"|/(?:reset[-_]?password|password[-_]?reset|magic[-_]?link|verify[-_]?email|confirm[-_]?email|login/magic|activate)/[A-Za-z0-9._~%-]{10,}"
    r")[^\s\"'<>)\]]*)", re.I)
_OTP_LABEL = (r"(?:verification\s+code|security\s+code|confirmation\s+code|login\s+code|sign[- ]in\s+code|one[- ]time\s+(?:code|password|passcode)|"
              r"passcode|2fa(?:\s+code)?|otp(?:\s+code)?|recovery\s+code|your\s+code|bestätigungscode|sicherheitscode|anmeldecode|einmalcode|"
              r"код\s+підтвердження|код\s+входу|код\s+подтверждения|код\s+входа)")
OTP_RX = re.compile(rf"({_OTP_LABEL}(?:\s+(?:is|ist|це|это))?\s*[:=—-]?\s*[\"'«`*]?)(\d{{3}}[- ]\d{{3}}|\d{{4,8}})(?!\d)", re.I)
OTP_BEFORE_RX = re.compile(r"(?<!\d)(\d{4,8})(\s+(?:is\s+your|ist\s+Ihr|ist\s+dein)\s+(?:verification|security|confirmation|login|sign[- ]in|one[- ]time|2fa|"
                           r"bestätigungs|sicherheits|anmelde)[\w-]*\s+code)", re.I)
IBAN_RX = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")
CARD_RX = re.compile(r"\b(?:\d{4}[ -]){3}\d{1,4}\b|\b\d{13,19}\b")
EMAIL_RX = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RX = re.compile(r"(?<![\w+])\+\d{1,3}(?:[ .-]?\(?\d{1,4}\)?){2,5}(?!\w)")
SKIP_EMAIL = re.compile(r"@(?:example\.(?:com|org|net)|localhost|users\.noreply\.github\.com)$|^noreply@|^no-reply@|^git@", re.I)    # placeholders, bots, SSH remotes


def _luhn(d: str) -> bool:
    s, alt = 0, False
    for ch in reversed(d):
        n = int(ch)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        s += n
        alt = not alt
    return s % 10 == 0


def enabled() -> bool:
    return os.environ.get("AUREL_SHIELD", "1").strip().lower() not in ("0", "off", "false", "no")


class Shield:
    """One conversation's placeholders: real value ↔ {kindN}. Masking the same value twice gives the same placeholder."""

    def __init__(self, on: bool | None = None):
        self.on = enabled() if on is None else on
        self.to_token: dict = {}
        self.to_raw: dict = {}
        self.counts: dict = {}

    def _token(self, kind: str, raw: str) -> str:
        raw = raw.strip()
        if raw in self.to_token:
            return self.to_token[raw]
        self.counts[kind] = self.counts.get(kind, 0) + 1
        tok = "{%s%d}" % (kind, self.counts[kind])
        self.to_token[raw], self.to_raw[tok] = tok, raw
        return tok

    def _sub(self, rx, repl, text: str) -> str:
        """Substitute only outside placeholders that are already there."""
        out, pos = [], 0
        for m in TOKEN_RX.finditer(text):
            out.append(rx.sub(repl, text[pos:m.start()]))
            out.append(m.group(0))
            pos = m.end()
        out.append(rx.sub(repl, text[pos:]))
        return "".join(out)

    def mask(self, text):
        if not self.on or not isinstance(text, str) or not text:
            return text
        t = self._sub(AUTH_URL_RX, lambda m: self._token("auth_link", m.group(0)), text)
        t = self._sub(OTP_RX, lambda m: m.group(1) + self._token("otp", m.group(2)), t)
        t = self._sub(OTP_BEFORE_RX, lambda m: self._token("otp", m.group(1)) + m.group(2), t)
        t = self._sub(IBAN_RX, lambda m: self._token("iban", m.group(0)), t)

        def card(m):
            raw = m.group(0)
            d = re.sub(r"\D", "", raw)
            return self._token("card", raw) if 13 <= len(d) <= 19 and (_luhn(d) or " " in raw or "-" in raw) else raw
        t = self._sub(CARD_RX, card, t)
        t = self._sub(EMAIL_RX, lambda m: m.group(0) if SKIP_EMAIL.search(m.group(0)) else self._token("email", m.group(0)), t)

        def phone(m):
            raw = m.group(0)
            return self._token("phone", raw) if 8 <= len(re.sub(r"\D", "", raw)) <= 15 else raw
        return self._sub(PHONE_RX, phone, t)

    def unmask(self, text):
        if not isinstance(text, str) or "{" not in text or not self.to_raw:
            return text
        return TOKEN_RX.sub(lambda m: self.to_raw.get(m.group(0), m.group(0)), text)

    def unmask_obj(self, obj):
        if isinstance(obj, str):
            return self.unmask(obj)
        if isinstance(obj, list):
            return [self.unmask_obj(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self.unmask_obj(v) for k, v in obj.items()}
        return obj

    def summary(self) -> str:
        return ", ".join(f"{k}: {v}" for k, v in sorted(self.counts.items())) or "nothing"


class Stream:
    """Restores placeholders in streamed text that may split one across two pieces: holds back an unfinished «{…» (at most 24 chars)."""

    def __init__(self, shield: Shield):
        self.shield, self.held = shield, ""

    def feed(self, piece: str) -> str:
        text = self.held + piece
        cut = text.rfind("{")
        if cut != -1 and "}" not in text[cut:] and len(text) - cut <= 24:
            self.held, text = text[cut:], text[:cut]
        else:
            self.held = ""
        return self.shield.unmask(text)

    def flush(self) -> str:
        out, self.held = self.shield.unmask(self.held), ""
        return out
