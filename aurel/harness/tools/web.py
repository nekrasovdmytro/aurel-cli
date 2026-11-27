"""fetch_url: read one web page as text (DESIGN-0.2 §5, §11).

Every hop goes through netguard: http(s) only, public addresses only, and the connection is made to the address that was checked.
Max 5 redirects, 5 MB, text-like answers only (HTML is turned into plain text). No cookies, no proxies, nothing sent but a GET.
"""
from __future__ import annotations

import http.client
import re
import socket
import ssl
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .. import netguard
from ..netguard import Blocked
from .base import Tool, ToolResult

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5
TIMEOUT = 20
TEXT_TYPES = ("text/", "application/json", "application/xml", "application/javascript", "application/xhtml", "+json", "+xml")
AGENT = "aurel-cli (fetch_url; +https://github.com/nekrasovdmytro/aurel-cli)"
CHECK = netguard.check_url          # tests swap this to reach a local server


class _Pinned(http.client.HTTPConnection):
    """HTTP to the address netguard checked (not a fresh DNS answer)."""

    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self.ip = ip

    def connect(self):
        self.sock = socket.create_connection((self.ip, self.port), self.timeout)


class _PinnedTLS(http.client.HTTPSConnection):
    """HTTPS to the checked address; the certificate is still checked against the host name."""

    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self.ip, self.tls = ip, ssl.create_default_context()

    def connect(self):
        raw = socket.create_connection((self.ip, self.port), self.timeout)
        self.sock = self.tls.wrap_socket(raw, server_hostname=self.host)


class _Text(HTMLParser):
    """HTML → readable text: drops scripts/styles, keeps line breaks at block tags, links as «text (url)»."""
    SKIP = {"script", "style", "noscript", "svg", "head", "template"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "pre", "table", "ul", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.href = [], 0, ""

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")
        if tag == "a":
            self.href = dict(attrs).get("href") or ""
        if tag in ("h1", "h2", "h3"):
            self.out.append("#" * int(tag[1]) + " ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.out.append("\n")
        if tag == "a" and self.href.startswith("http"):
            self.out.append(f" ({self.href})")
            self.href = ""

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.out))
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def get(url: str) -> tuple:
    """(final url, content type, body bytes) — every hop checked. Raises Blocked or OSError-like errors with a plain message."""
    for _ in range(MAX_REDIRECTS + 1):
        scheme, host, port, ip = CHECK(url)
        conn = (_PinnedTLS if scheme == "https" else _Pinned)(host, port, ip, TIMEOUT)
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        try:
            conn.request("GET", path, headers={"Host": parts.netloc.rsplit("@", 1)[-1], "User-Agent": AGENT,
                                               "Accept": "text/html,text/plain,application/json;q=0.9,*/*;q=0.5"})
            r = conn.getresponse()
            if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                url = urljoin(url, r.getheader("Location"))
                continue
            ctype = (r.getheader("Content-Type") or "").lower()
            body = r.read(MAX_BYTES + 1)
            if r.status >= 400:
                raise OSError(f"HTTP {r.status} {r.reason}")
            return url, ctype, body
        finally:
            conn.close()
    raise Blocked(f"more than {MAX_REDIRECTS} redirects")


def fetch(args: dict, ctx) -> ToolResult:
    url = str(args["url"]).strip()
    limit = max(1000, min(int(args.get("max_chars") or 20_000), 100_000))
    try:
        final, ctype, body = get(url)
    except Blocked as e:
        return ToolResult(False, f"blocked: {e}", "✗ blocked: " + str(e)[:80])
    except (OSError, http.client.HTTPException, ssl.SSLError, ValueError) as e:
        return ToolResult(False, f"error: {e}", f"✗ {str(e)[:80]}")
    if ctype and not any(t in ctype for t in TEXT_TYPES):
        return ToolResult(False, f"not a text page ({ctype}) — fetch_url only reads text", f"✗ {ctype}")
    cut = len(body) > MAX_BYTES
    charset = re.search(r"charset=([\w-]+)", ctype)
    try:
        text = body[:MAX_BYTES].decode(charset.group(1) if charset else "utf-8", errors="replace")
    except LookupError:
        text = body[:MAX_BYTES].decode("utf-8", errors="replace")
    if "html" in ctype or (not ctype and text.lstrip().lower().startswith(("<!doctype html", "<html"))):
        text = html_text(text)
    more = len(text) > limit
    head = f"{final}\n({len(body):,} bytes{', cut at 5 MB' if cut else ''})\n\n"
    out = head + text[:limit] + (f"\n…(cut: {len(text) - limit} more characters — ask with a bigger max_chars)" if more else "")
    return ToolResult(True, out, f"{urlsplit(final).hostname} · {len(text):,} characters")


def domain(args: dict, ctx=None) -> str:
    """What permission rules match: «domain:docs.python.org»."""
    return "domain:" + (urlsplit(str(args.get("url") or "")).hostname or "")


def fetch_url_tool() -> Tool:
    return Tool("fetch_url", "Read a public web page (http/https) as plain text. Private and local addresses are blocked.",
                {"type": "object", "required": ["url"], "properties": {
                    "url": {"type": "string", "description": "the full address, https://…"},
                    "max_chars": {"type": "integer", "description": "how much text to return (default 20000)"}}},
                "net", fetch, preview=lambda a, ctx=None: f"GET {a.get('url')}", target=domain)
