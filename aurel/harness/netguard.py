"""SSRF guard for fetch_url: which web addresses the AI may open (DESIGN-0.2 §11).

Only http(s). The host name is resolved here and EVERY address it resolves to must be public — no loopback, private networks,
link-local (cloud metadata 169.254.169.254), CGNAT 100.64/10, NAT64 64:ff9b::/96, multicast or reserved ranges. The fetcher then
connects to the checked address itself (so a second DNS answer can't swap in 127.0.0.1), and checks again on every redirect.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

EXTRA_BLOCKED = [ipaddress.ip_network(n) for n in ("100.64.0.0/10", "64:ff9b::/96", "64:ff9b:1::/48", "192.0.0.0/24", "198.18.0.0/15")]


class Blocked(Exception):
    """The address may not be fetched; the message says why in plain words."""


def why_not(ip: str) -> str:
    """'' when the address is public, else why it is blocked."""
    try:
        a = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return f"«{ip}» is not an IP address"
    mapped = getattr(a, "ipv4_mapped", None) or getattr(a, "sixtofour", None)
    if mapped:
        return why_not(str(mapped))
    if a.is_loopback:
        return "it is this computer (loopback)"
    if a.is_link_local:
        return "it is a link-local address (cloud metadata lives there)"
    if a.is_private or any(a in n for n in EXTRA_BLOCKED if n.version == a.version):
        return "it is a private / internal network address"
    if a.is_multicast or a.is_reserved or a.is_unspecified or not a.is_global:
        return "it is not a public internet address"
    return ""


def resolve(host: str, port: int) -> list:
    """Every address the host name resolves to."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(i[4][0] for i in infos))


def check_url(url: str) -> tuple:
    """(scheme, host, port, ip) for a URL that may be fetched — raises Blocked otherwise."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise Blocked("only http:// and https:// addresses can be fetched")
    if not parts.hostname:
        raise Blocked("the address has no host name")
    if parts.username or parts.password:
        raise Blocked("addresses with a user name or password are not fetched")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        ips = resolve(parts.hostname, port)
    except (socket.gaierror, UnicodeError) as e:
        raise Blocked(f"can't find {parts.hostname} ({e})") from None
    if not ips:
        raise Blocked(f"can't find {parts.hostname}")
    for ip in ips:
        why = why_not(ip)
        if why:
            raise Blocked(f"{parts.hostname} → {ip}: {why}")
    return parts.scheme, parts.hostname, port, ips[0]
