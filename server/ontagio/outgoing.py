"""The only place that opens connections to addresses that people type in (models) or that come from a submission (GitHub).

The name is looked up once, every address it has is checked, and exactly the checked one is used: a name that changes its answer in between
changes nothing. No redirects, no proxy, no cookies, a limit of time and size. An answer never says more than a fixed word."""
import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver

MAX_ANSWER = 256 * 1024
METADATA = {ipaddress.ip_address(a) for a in ("169.254.169.254", "100.100.100.200", "fd00:ec2::254", "192.0.0.192")}
NAT64 = ipaddress.ip_network("64:ff9b::/96")


class Blocked(Exception):
    """code: a fixed word, for the page and the record."""
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def inner(ip):
    """The IPv4 address that is hidden in an IPv6 one."""
    if ip.version == 4:
        return ip
    if ip in NAT64:
        return ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
    if ip.teredo:
        return ip.teredo[1]
    compatible = int(ip) >> 32 == 0 and int(ip) > 0xFFFF
    return ip.ipv4_mapped or ip.sixtofour or (ipaddress.ip_address(int(ip)) if compatible else ip)


def is_own(ip):
    """Is it an address of this computer? Then binding to it works."""
    try:
        with socket.socket(socket.AF_INET if ip.version == 4 else socket.AF_INET6, socket.SOCK_DGRAM) as s:
            s.bind((str(ip), 0))
        return True
    except OSError:
        return False


def check(ip, private=False, networks=()):
    """Raises Blocked, or returns nothing. private: the person said yes to an address of the own network."""
    for a in {ip, inner(ip)}:
        if a in METADATA or a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified or any(a.version == n.version and a in n for n in networks) or is_own(a):
            raise Blocked("address_refused")
        if not a.is_global and (not a.is_private and a not in ipaddress.ip_network("100.64.0.0/10") or a.is_reserved):
            raise Blocked("address_refused")
    if not private and not (ip.is_global and inner(ip).is_global):          # only after all refusals: a disguise must not offer the permission
        raise Blocked("private_address")


def parts(url):
    """(scheme, host, port) of a clean address, or Blocked."""
    try:
        u = urlsplit(url)
        port = u.port or (443 if u.scheme == "https" else 80)
    except ValueError:
        raise Blocked("bad_url") from None
    if u.scheme not in ("https", "http") or not u.hostname or u.username is not None or u.password is not None or u.query or u.fragment or "?" in url or "#" in url \
            or len(url) > 300 or not url.isascii() or not url.isprintable() or any(c in url for c in " \\\"'<>") or ".." in u.path:
        raise Blocked("bad_url")
    return u.scheme, u.hostname.lower(), port


class _One(AbstractResolver):
    def __init__(self, ip):
        self.ip = ip

    async def resolve(self, host, port=0, family=socket.AF_INET):
        return [{"hostname": host, "host": str(self.ip), "port": port, "family": socket.AF_INET if self.ip.version == 4 else socket.AF_INET6, "proto": 0, "flags": socket.AI_NUMERICHOST}]

    async def close(self):
        pass


async def address_of(url, *, private=False, networks=(), exact=()):
    """The address that may be used for this URL. exact: {(host, port)} that the owner of the server allowed by name, whatever they are."""
    scheme, host, port = parts(url)
    try:
        found = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM), 5)
        ips = [ipaddress.ip_address(f[4][0].split("%")[0]) for f in found]
    except (OSError, ValueError, TimeoutError, UnicodeError):
        raise Blocked("no_connection") from None
    if not ips:
        raise Blocked("no_connection")
    if (host, port) in exact:
        return ips[0]
    for ip in ips:                  # one bad address among good ones is enough to refuse
        check(ip, private, networks)
    if scheme == "http" and any(inner(ip).is_global for ip in ips):
        raise Blocked("https_needed")
    return ips[0]


async def ask(method, url, *, headers=None, body=None, query=None, seconds=30, limit=MAX_ANSWER, **where):
    """(status, bytes). Raises Blocked: also "timeout", "no_connection" (nothing was sent), "broken" (it may have arrived), "too_big"."""
    ip = await address_of(url, **where)
    connector = aiohttp.TCPConnector(resolver=_One(ip), use_dns_cache=False, force_close=True)
    try:
        async with aiohttp.ClientSession(connector=connector, timeout=aiohttp.ClientTimeout(total=seconds, connect=10), cookie_jar=aiohttp.DummyCookieJar(), trust_env=False) as http:
            async with http.request(method, url, params=query, data=body, headers=headers, allow_redirects=False) as r:
                raw = b""
                async for piece in r.content.iter_chunked(8192):
                    raw += piece
                    if len(raw) > limit:
                        raise Blocked("too_big")
                return r.status, raw
    except aiohttp.ClientConnectorError:
        raise Blocked("no_connection") from None
    except aiohttp.ConnectionTimeoutError:
        raise Blocked("no_connection") from None
    except TimeoutError:
        raise Blocked("timeout") from None
    except (aiohttp.ClientError, OSError, ValueError):
        raise Blocked("broken") from None
