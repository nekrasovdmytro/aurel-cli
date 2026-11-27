"""shell (output, exit code, timeout, clean env), fetch_url + the SSRF guard, todo."""
from __future__ import annotations

import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from aurel.harness import netguard
from aurel.harness.tools import shell, todo, web
from aurel.harness.tools.base import ToolContext


@pytest.fixture()
def ctx(home):
    return ToolContext((home / "project").resolve())


# ── shell ──
def test_shell_output_and_exit_code(ctx):
    r = shell.run({"command": "echo out; echo err >&2; pwd"}, ctx)
    assert r.ok and "out" in r.text and "err" in r.text and str(ctx.root) in r.text and "(exit code 0)" in r.text
    r = shell.run({"command": "exit 3"}, ctx)
    assert not r.ok and r.summary.startswith("exit 3")


def test_shell_timeout_kills_the_group(ctx):
    r = shell.run({"command": "sleep 30 & sleep 30; echo never", "timeout": 1}, ctx)
    assert not r.ok and "timed out" in r.summary and "never" not in r.text


def test_shell_does_not_pass_keys(ctx, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-value-for-the-test-1234")
    monkeypatch.setenv("PLAIN_SETTING", "visible")
    r = shell.run({"command": "env"}, ctx)
    assert "PLAIN_SETTING=visible" in r.text and "fake-value-for-the-test" not in r.text


def test_shell_tail_keeps_both_ends():
    t = shell.tail("A" * 20_000 + "B" * 20_000 + "END")
    assert t.startswith("A") and t.endswith("END") and "characters cut" in t


# ── the SSRF guard ──
@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0",
                                "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "64:ff9b::7f00:1", "224.0.0.1", "2002:7f00:1::"])
def test_private_addresses_are_blocked(ip):
    assert netguard.why_not(ip)


def test_public_addresses_pass():
    assert netguard.why_not("93.184.216.34") == "" and netguard.why_not("2606:4700:4700::1111") == ""


def test_check_url(monkeypatch):
    monkeypatch.setattr(netguard, "resolve", lambda host, port: {"good.example": ["93.184.216.34"],
                                                                 "rebind.example": ["93.184.216.34", "127.0.0.1"]}.get(host, [host]))
    assert netguard.check_url("https://good.example/x") == ("https", "good.example", 443, "93.184.216.34")
    for bad, why in [("file:///etc/passwd", "only http"), ("http://rebind.example/", "loopback"), ("ftp://good.example", "only http"),
                     ("http://user:pw@good.example/", "user name"), ("http://169.254.169.254/latest", "link-local")]:
        with pytest.raises(netguard.Blocked, match=why):
            netguard.check_url(bad)


# ── fetch_url against a local server (the guard is told this one address is fine) ──
class Page(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        routes = {"/page": (200, "text/html; charset=utf-8", "<html><head><style>x{}</style><script>evil()</script></head>"
                            "<body><h1>Title</h1><p>Hello <a href='https://example.com/a'>link</a></p></body></html>"),
                  "/json": (200, "application/json", '{"a": 1}'),
                  "/img": (200, "image/png", "\x89PNG"),
                  "/gone": (404, "text/plain", "nope")}
        if self.path.startswith("/hop"):
            n = int(self.path[4:] or 0)
            self.send_response(302)
            self.send_header("Location", "/page" if n == 0 else f"/hop{n - 1}")
            self.end_headers()
            return
        if self.path == "/meta":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data")
            self.end_headers()
            return
        code, ctype, body = routes.get(self.path, (404, "text/plain", "?"))
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


@pytest.fixture()
def site(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real = netguard.check_url

    def check(url):
        if url.startswith(f"http://localtest:{srv.server_port}/"):
            return "http", "localtest", srv.server_port, "127.0.0.1"
        return real(url)
    monkeypatch.setattr(web, "CHECK", check)
    yield f"http://localtest:{srv.server_port}"
    srv.shutdown()


def test_fetch_html_as_text(site):
    r = web.fetch({"url": site + "/page"}, None)
    assert r.ok and "# Title" in r.text and "Hello link (https://example.com/a)" in r.text
    assert "evil" not in r.text and "x{}" not in r.text


def test_fetch_json_redirects_and_errors(site):
    assert '{"a": 1}' in web.fetch({"url": site + "/json"}, None).text
    assert "# Title" in web.fetch({"url": site + "/hop3"}, None).text
    assert "more than 5 redirects" in web.fetch({"url": site + "/hop9"}, None).text
    assert "not a text page" in web.fetch({"url": site + "/img"}, None).text
    assert "HTTP 404" in web.fetch({"url": site + "/gone"}, None).text


def test_redirect_to_metadata_is_blocked(site):
    r = web.fetch({"url": site + "/meta"}, None)
    assert not r.ok and "blocked" in r.text and "link-local" in r.text


def test_fetch_real_dns_to_loopback_is_blocked(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 80))])
    r = web.fetch({"url": "http://looks-public.example/"}, None)
    assert not r.ok and "loopback" in r.text


# ── todo ──
def test_todo_keeps_the_whole_list(ctx):
    r = todo.run({"items": [{"text": "read code", "status": "done"}, {"text": "fix bug", "status": "in_progress"},
                            {"text": "test", "status": "pending"}]}, ctx)
    assert r.ok and r.text == "☑ read code\n◐ fix bug\n☐ test" and r.summary == "todo: 1/3 done"
    assert ctx.state["todo"][1]["status"] == "in_progress"
    assert not todo.run({"items": [{"text": "x", "status": "later"}]}, ctx).ok
    assert not todo.run({"items": ["just text"]}, ctx).ok
