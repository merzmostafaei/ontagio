"""Connect a service: one-time tokens, the command that the person copies, the tunnel's other end, and how far each one has come.

Two ways, chosen by the settings:
- tunnel (Ontagio on a computer at home, which nobody can reach): the command makes a WireGuard key on the service's machine and prints
  one line. The person pastes it here, and THIS side opens the tunnel, so no router here needs an open port. This program only writes
  down which tunnels it wants (`wanted`); a small root service (deploy/laptop/tunnel.py) reads that and sets up WireGuard.
- direct: Ontagio has a public https:// address, so nothing has to come back.
With the tunnel, this computer itself can be a service too ("here"): its agent talks to the console's port on this computer, without a tunnel.

A third way needs no command: the device installs everything by itself and shows ONE code; pairing.py reads it and calls the device (`device`).

The one-time token is good for one machine and one day, and only its hash is stored. With it the agent registers a key that it made
itself. A service that connects again keeps its number, its tickets and its events.
"""
import asyncio
import base64
import gzip
import hashlib
import io
import ipaddress
import json
import logging
import os
import re
import secrets
import shlex
import tarfile
import time
import urllib.parse
from pathlib import Path

from aiohttp import web
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from . import auth, ingest, pairing, rules, watch
from .db import ago, audit, lock_org, now, one, rows
from .errors import Refused
from .web_tools import IP, USER, answer, body_of

log = logging.getLogger("ontagio")
# wanted and state: files between this program and the tunnel service of this computer. port: where agents talk to us inside the tunnel.
DEFAULTS = {"tunnel": False, "network": "10.77.0.0/20", "port": 8092, "wanted": "/run/ontagio/tunnels.json", "state": "/run/ontagio-tunnel/state.json"}
AGENT = Path(__file__).resolve().parents[2] / "agent"
TAILSCALE_LINK = re.compile(r"https://login\.tailscale\.com/[A-Za-z0-9/_-]{1,200}")
BUNDLE = ("ontagio_agent.py", "install.sh", "install.ps1", "linux/ontagio-agent@.service", "linux/window.py", "linux/ontagio-agent.desktop", "linux/ontagio.svg", "macos/com.ontagio.agent.plist", "wazuh/ossec.conf")
TOKEN_HOURS = 24
MOST = 50                                   # services of one company
SYSTEMS = {"linux": "Linux", "macos": "macOS", "windows": "Windows"}
SOURCES = {"linux": ("file", "docker", "journal"), "macos": ("file", "docker"), "windows": ("file", "docker")}
PARSERS = ("app", "web", "asterisk")
ALIVE = 200                                 # seconds since the last handshake: with keepalive there is one about every two minutes
KEY = re.compile(r"ont_[A-Za-z0-9_-]{40,60}")
WG_KEY = re.compile(r"[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=")


class Program:
    """The agent that we hand out: one archive, always the same bytes for the same files, and its checksum."""
    def __init__(self, folder=AGENT):
        self.version = self.sum = ""
        if not all((folder / name).is_file() for name in BUNDLE):
            log.warning("the folder agent/ is empty: no service can be connected. Run: git submodule update --init")
            return
        self.files = {name: (folder / name).read_bytes().replace(b"\r\n", b"\n") for name in BUNDLE}
        self.version = re.search(rb'^VERSION = "([0-9.]+)"', self.files["ontagio_agent.py"], re.M).group(1).decode()
        out = io.BytesIO()
        with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as z, tarfile.open(fileobj=z, mode="w", format=tarfile.USTAR_FORMAT) as t:
            for name, data in self.files.items():
                i = tarfile.TarInfo(name)
                i.size, i.mode = len(data), 0o755 if name.endswith(".sh") else 0o644
                t.addfile(i, io.BytesIO(data))
        self.bundle = out.getvalue()
        self.sum = hashlib.sha256(self.bundle).hexdigest()

    def inline(self, name):
        return base64.b64encode(gzip.compress(self.files[name], 9, mtime=0)).decode()


def clean_logs(system, given):
    """[{from, parser, name}] as the person chose them. The first entry can be {"from": "ssh"}: the sign-ins to the machine itself."""
    if not isinstance(given, list) or not 1 <= len(given) <= 10:
        raise Refused("log_needed")
    out = []
    for g in given:
        if not isinstance(g, dict):
            raise Refused("log_needed")
        if g.get("from") == "ssh":
            one = {"from": "ssh"}
        else:
            name = str(g.get("name", "")).strip()
            if g.get("from") not in SOURCES[system] or g.get("parser") not in PARSERS:
                raise Refused("log_needed")
            if g["from"] == "file":
                good = re.fullmatch(r"[A-Za-z]:\\[^\x00-\x1f\"<>|?*:]{1,250}" if system == "windows" else r"/[^\x00-\x1f]{1,250}", name)
                if not good or ".." in re.split(r"[\\/]", name):
                    raise Refused("bad_path")
            elif not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}" if g["from"] == "docker" else r"[A-Za-z0-9][A-Za-z0-9:_.@-]{0,100}", name):
                raise Refused("bad_container" if g["from"] == "docker" else "bad_unit")
            if g["from"] == "journal" and "." not in name:
                name += ".service"
            one = {"from": g["from"], "parser": g["parser"], "name": name}
        if one not in out:
            out.append(one)
    return out


def read_code(text, service, own):
    """The line that the installer prints -> (public key, port, address in the tunnel, [addresses of the machine])."""
    text = re.sub(r"\s+", "", text) if isinstance(text, str) else ""             # a terminal may have broken the line
    found = re.search(r"ontagio~[^~]*~[^~]*~[^~]*~[^~]*~[^~]*~[0-9a-f]{8}", text)
    if not found or len(text) > 2000:
        raise Refused("bad_code")
    body, _, check = found.group().rpartition("~")
    if hashlib.sha256(body.encode()).hexdigest()[:8] != check:
        raise Refused("bad_code")
    _, number, key, port, address, ends = body.split("~")
    if number != str(service):
        raise Refused("code_of_other_service")
    if not WG_KEY.fullmatch(key) or not re.fullmatch(r"\d{1,5}", port) or not 0 < int(port) < 65536:
        raise Refused("bad_code")
    try:
        if ipaddress.ip_address(address) not in own:
            raise Refused("bad_code")
    except ValueError:
        raise Refused("bad_code") from None
    return key, int(port), address, [a for a in map(lambda e: endpoint(e, own), ends.split(",")[:4]) if a]


def endpoint(text, own):
    """An address where a machine can be, or "": not this computer itself, and not inside our own tunnel."""
    try:
        a = ipaddress.ip_address(text.strip())
    except ValueError:
        return ""
    return "" if a.is_loopback or a.is_unspecified or a.is_multicast or a.is_link_local or a in own else str(a)


def private(a):
    return not ipaddress.ip_address(a).is_global


class Services:
    def __init__(self, ctx):
        cfg = ctx.cfg["services"]
        self.db, self.cfg, self.base = ctx.db, cfg, ctx.door.base
        self.tunnel, self.program = cfg["tunnel"] is True, Program()
        self.network = ipaddress.ip_network(cfg["network"])
        if self.network.version != 4 or not self.network.is_private or self.network.num_addresses < 256:
            raise SystemExit("config: services.network must be a private IPv4 network of 256 addresses or more")
        self.own = str(self.network.network_address + 1)
        self.wazuh = bool(ctx.cfg["wazuh"]["key"])
        self.caller, self.jobs = pairing.Caller(self.heard), set()
        u = urllib.parse.urlsplit(self.base or "")
        self.local = f"http://127.0.0.1:{u.port or 80}" if self.tunnel and u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1") else ""

    # --- what the tunnel service of this computer needs and tells
    async def tell(self):
        """Writes the tunnels that should be open: those of services that were not removed, of companies that are active."""
        if not self.tunnel:
            return
        async with self.db.door() as con:
            found = await rows(con, "SELECT t.address,t.public_key,t.port,t.endpoints FROM tunnels t JOIN orgs o ON o.id=t.org_id WHERE t.public_key IS NOT NULL AND o.deactivated_at IS NULL "
                               "AND EXISTS(SELECT 1 FROM agents a WHERE a.revoked IS NULL AND (a.tunnel_id=t.id OR a.new_tunnel_id=t.id)) ORDER BY t.id")
            calls = await rows(con, "SELECT a.knock,t.port,t.endpoints FROM agents a JOIN tunnels t ON t.id=a.new_tunnel_id JOIN orgs o ON o.id=a.org_id WHERE a.knock<>'' AND a.revoked IS NULL "
                               "AND a.enroll_used IS NULL AND a.enroll_until>now() AND o.deactivated_at IS NULL ORDER BY a.id")
        self.caller.want([(c["knock"], c["port"], c["endpoints"]) for c in calls])
        text = json.dumps({"network": str(self.network), "peers": found}, indent=1)
        path = Path(self.cfg["wanted"])
        try:
            if path.exists() and path.read_text(encoding="utf-8") == text:
                return
            part = path.with_name(path.name + ".part")
            part.write_text(text, encoding="utf-8")
            part.chmod(0o644)                   # public keys and addresses only
            os.replace(part, path)
        except OSError as exc:
            log.error("the list of tunnels cannot be written: %s", exc.strerror)

    # --- one code from the device
    async def device(self, user, b):
        """The device has installed everything and waits. A device that was here before keeps its number, its tickets and its events."""
        if not self.tunnel:
            raise Refused("not_available", 404)
        c, wire, org = pairing.read(b.get("code"), self.network), self.wire(), user["org_id"]
        if not wire:
            raise Refused("tunnel_off", 503)
        if not self.program.version:
            raise Refused("agent_missing", 503)
        token = auth.token_hash(pairing.token(c["secret"]))
        try:
            async with self.db.acting(user) as con:
                t = await one(con, "SELECT id,address,codes FROM tunnels WHERE org_id=%s AND public_key=%s", (org, c["key"]))
                if t and token in t["codes"]:
                    raise Refused("code_used")
                a = await one(con, "SELECT id FROM agents WHERE org_id=%s AND revoked IS NULL AND NOT here AND (tunnel_id=%s OR new_tunnel_id=%s) ORDER BY id=ANY(%s) DESC,id LIMIT 1",
                              (org, t["id"], t["id"], c["kept"])) if t else None
                if not t:
                    host = (await one(con, "SELECT nextval('tunnel_hosts') AS n"))["n"]
                    if host >= self.network.num_addresses - 1:
                        raise Refused("network_full")
                    t = await one(con, "INSERT INTO tunnels(org_id,address) VALUES(%s,%s) RETURNING id,address", (org, str(self.network.network_address + host)))
                await con.execute("UPDATE tunnels SET public_key=%s,port=%s,endpoints=%s,opened_at=now(),codes=array_append(codes,%s) WHERE org_id=%s AND id=%s", (c["key"], c["port"], Jsonb(c["ends"]), token, org, t["id"]))
                if not a:
                    if (await one(con, "SELECT count(*) AS n FROM agents WHERE org_id=%s AND revoked IS NULL", (org,)))["n"] >= MOST:
                        raise Refused("too_many_services")
                    a = await one(con, "INSERT INTO agents(org_id,name,platform,system,logs,token) VALUES(%s,%s,'Linux','linux',%s,%s) RETURNING id",
                                  (org, c["name"], Jsonb([{"from": "ssh"}]), auth.token_hash(secrets.token_hex(32))))
                elif a["id"] not in c["kept"]:          # the agent was removed there: it starts again with the sign-ins only
                    await con.execute("UPDATE agents SET logs=%s WHERE org_id=%s AND id=%s", (Jsonb([{"from": "ssh"}]), org, a["id"]))
                call = pairing.knock(c["secret"], key=wire["key"], ip=self.own, my=t["address"], port=self.cfg["port"], service=a["id"], sum=self.program.sum, wazuh=self.wazuh)
                await con.execute("UPDATE agents SET enroll=%s,enroll_until=%s,enroll_used=NULL,tested_at=NULL,new_tunnel_id=%s,knock=%s,wazuh=%s WHERE org_id=%s AND id=%s",
                                  (token, ago(-3600 * TOKEN_HOURS), t["id"], call, self.wazuh, org, a["id"]))
                await audit(con, org, user["id"], "agent.code", f"agent:{a['id']}", name=c["name"])
        except UniqueViolation:
            raise Refused("other_account") from None
        await self.tell()
        return {"id": a["id"]}

    def heard(self, call, address):
        """The device answered from this address, so the tunnel tries that one first."""
        async def first():
            async with self.db.door() as con:
                a = await one(con, "SELECT org_id,new_tunnel_id FROM agents WHERE knock=%s", (call,))
            if a:
                async with self.db.tenant(a["org_id"]) as con:
                    t = await one(con, "SELECT endpoints FROM tunnels WHERE org_id=%s AND id=%s FOR UPDATE", (a["org_id"], a["new_tunnel_id"]))
                    await con.execute("UPDATE tunnels SET endpoints=%s WHERE org_id=%s AND id=%s", (Jsonb([address, *(e for e in t["endpoints"] if e != address)]), a["org_id"], a["new_tunnel_id"]))
                await self.tell()
        job = asyncio.create_task(first())
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)

    def wire(self):
        """What WireGuard says now: {"key": our public key, "peers": {public key: seconds of the last handshake}}, or None if its service is not running."""
        try:
            with open(self.cfg["state"], encoding="utf-8") as f:
                s = json.load(f)
            return s if time.time() - s["now"] < 60 and WG_KEY.fullmatch(s["key"]) and isinstance(s["peers"], dict) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def tailscale(self, wire):
        """"running", "sign_in", "wait" (an administrator of that account must allow this computer), "none" (not installed) or "" (not known)."""
        t = (wire or {}).get("tailscale")
        state = t.get("state") if isinstance(t, dict) else None
        return {"Running": "running", "NeedsLogin": "sign_in", "Stopped": "sign_in", "NeedsMachineAuth": "wait", "none": "none"}.get(state, "") if isinstance(state, str) else ""

    async def tailscale_sign_in(self, user):
        """Asks the tunnel service for the sign-in, and gives the link of Tailscale's page to the browser. The link is not stored."""
        if not self.tunnel:
            raise Refused("not_available", 404)
        async with self.db.acting(user) as con:
            await audit(con, user["org_id"], user["id"], "tailscale.sign_in", "computer")
        if not self.wire():
            raise Refused("tunnel_off", 503)
        path = Path(self.cfg["wanted"]).with_name("tailscale")
        try:
            path.unlink(missing_ok=True)
            path.touch(0o644)
        except OSError:
            raise Refused("tunnel_off", 503) from None
        for _ in range(50):
            wire = self.wire()
            if self.tailscale(wire) == "running":
                return {"state": "running"}
            link = wire["tailscale"].get("link") if self.tailscale(wire) else None
            if isinstance(link, str) and TAILSCALE_LINK.fullmatch(link):
                return {"state": "sign_in", "link": link}
            await asyncio.sleep(.5)
        raise Refused("no_link", 503)

    # --- the command
    async def command(self, con, user, a, token):
        if not self.program.version:
            raise Refused("agent_missing", 503)
        pairs = [("service", a["id"]), ("token", token)]
        if a["here"]:
            pairs += [("url", self.local), ("sum", self.program.sum)]
        elif self.tunnel:
            wire = self.wire()
            if not wire:
                raise Refused("tunnel_off", 503)
            host = (await one(con, "SELECT nextval('tunnel_hosts') AS n"))["n"]
            if host >= self.network.num_addresses - 1:
                raise Refused("network_full")
            address = str(self.network.network_address + host)
            t = await one(con, "INSERT INTO tunnels(org_id,address) VALUES(%s,%s) RETURNING id", (user["org_id"], address))
            await con.execute("UPDATE agents SET new_tunnel_id=%s WHERE org_id=%s AND id=%s", (t["id"], user["org_id"], a["id"]))
            pairs += [("url", f"http://{self.own}:{self.cfg['port']}"), ("sum", self.program.sum), ("tunnel-key", wire["key"]), ("tunnel-ip", self.own), ("my-ip", address)]
        else:
            pairs += [("url", self.base), ("sum", self.program.sum)]
        logs = ["ssh" if g["from"] == "ssh" else f"{g['from']}:{g['parser']}:{g['name']}" for g in a["logs"]]
        if a["system"] == "windows":
            def quoted(v):
                return "'" + str(v).replace("'", "''") + "'"
            names = "".join(f" -{k.title().replace('-', '')} {quoted(v)}" for k, v in pairs)
            return ("& ([scriptblock]::Create((New-Object IO.StreamReader((New-Object IO.Compression.GZipStream([IO.MemoryStream]::new([Convert]::FromBase64String('" + self.program.inline("install.ps1") +
                    "')),[IO.Compression.CompressionMode]::Decompress)),[Text.Encoding]::UTF8)).ReadToEnd())) install" + names + " -Log " + ",".join(map(quoted, logs)) + (" -Wazuh" if a["wazuh"] else ""))
        args = [x for k, v in pairs for x in (f"--{k}", str(v))] + [x for g in logs for x in ("--log", g)] + (["--wazuh"] if a["wazuh"] else [])
        # Without sudo on the machine (signed in as root) the first word is simply empty.
        return f"$(command -v sudo) sh -c \"$(printf %s '{self.program.inline('install.sh')}' | base64 --decode | gzip -dc)\" ontagio " + " ".join(map(shlex.quote, args))

    async def fresh(self, con, user, n):
        """A new token for this service; an older one that was not used stops working. Returns what the page needs."""
        token = "once_" + secrets.token_urlsafe(32)
        a = await one(con, "UPDATE agents SET enroll=%s,enroll_until=%s,enroll_used=NULL,new_tunnel_id=NULL,tested_at=NULL,knock='' WHERE org_id=%s AND id=%s AND revoked IS NULL RETURNING id,system,logs,wazuh,here",
                      (auth.token_hash(token), ago(-3600 * TOKEN_HOURS), user["org_id"], n))
        if not a:
            raise LookupError
        return {"id": a["id"], "command": await self.command(con, user, a, token)}

    async def add(self, user, b):
        name, system = str(b.get("name", "")).strip()[:60], b.get("system")
        if not name:
            raise Refused("name_needed")
        if system not in SYSTEMS:
            raise Refused("system_needed")
        here = b.get("here") is True
        if here and (not self.local or system != "linux"):
            raise Refused("not_here")
        logs, (has, other) = clean_logs(system, b.get("logs")), watch.clean_has(b.get("has", []), b.get("other", ""))
        async with self.db.acting(user) as con:
            if (await one(con, "SELECT count(*) AS n FROM agents WHERE org_id=%s AND revoked IS NULL", (user["org_id"],)))["n"] >= MOST:
                raise Refused("too_many_services")
            n = (await one(con, "INSERT INTO agents(org_id,name,platform,system,logs,wazuh,here,token,has,other,other_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,CASE WHEN %s='' THEN NULL ELSE now() END) RETURNING id",
                           (user["org_id"], name, SYSTEMS[system], system, Jsonb(logs), self.wazuh and self.tunnel and not here and b.get("wazuh") is not False, here, auth.token_hash(secrets.token_hex(32)), Jsonb(has), other, other)))["id"]
            await audit(con, user["org_id"], user["id"], "agent.add", f"agent:{n}", name=name)
            return await self.fresh(con, user, n)

    async def again(self, user, n, b):
        """A new command: the old one expired or was lost, the logs change, or the service moved to another machine."""
        async with self.db.acting(user) as con:
            a = await one(con, "SELECT system,here FROM agents WHERE org_id=%s AND id=%s AND revoked IS NULL", (user["org_id"], n))
            if not a:
                raise LookupError
            system = b.get("system", a["system"])
            if system not in SYSTEMS:
                raise Refused("system_needed")
            if a["here"] and (system != "linux" or not self.local):
                raise Refused("not_here")
            if "logs" in b or system != a["system"]:
                await con.execute("UPDATE agents SET system=%s,platform=%s,logs=%s WHERE org_id=%s AND id=%s",
                                  (system, SYSTEMS[system], Jsonb(clean_logs(system, b.get("logs"))), user["org_id"], n))
            await audit(con, user["org_id"], user["id"], "agent.command", f"agent:{n}")
            return await self.fresh(con, user, n)

    async def cancel(self, user, n):
        """The token stops working at once. A service that was connected before stays connected."""
        async with self.db.acting(user) as con:
            if not (await con.execute("UPDATE agents SET enroll=NULL,enroll_until=NULL,new_tunnel_id=NULL,knock='' WHERE org_id=%s AND id=%s AND revoked IS NULL AND enroll_used IS NULL AND enroll IS NOT NULL",
                                      (user["org_id"], n))).rowcount:
                raise LookupError
            await audit(con, user["org_id"], user["id"], "agent.command_cancel", f"agent:{n}")
        await self.tell()
        return {}

    async def code(self, user, n, b):
        """The line from the service's machine: from now on we try to open its tunnel."""
        if not self.tunnel:
            raise Refused("not_available", 404)
        key, port, address, ends = read_code(b.get("code"), n, self.network)
        org = user["org_id"]
        try:
            async with self.db.acting(user) as con:
                a = await one(con, "SELECT new_tunnel_id FROM agents WHERE org_id=%s AND id=%s AND revoked IS NULL AND enroll IS NOT NULL AND enroll_used IS NULL AND enroll_until>now()", (org, n))
                if not a:
                    raise Refused("command_expired")
                t = await one(con, "SELECT id,address FROM tunnels WHERE org_id=%s AND public_key=%s", (org, key))          # this machine has one already
                if not t:
                    t = await one(con, "SELECT id,address FROM tunnels WHERE org_id=%s AND id=%s", (org, a["new_tunnel_id"]))
                if not t or t["address"] != address:
                    raise Refused("code_of_old_command")
                await con.execute("UPDATE tunnels SET public_key=%s,port=%s,endpoints=%s,opened_at=now() WHERE org_id=%s AND id=%s", (key, port, Jsonb(ends), org, t["id"]))
                await con.execute("UPDATE agents SET new_tunnel_id=%s WHERE org_id=%s AND id=%s", (t["id"], org, n))
                await audit(con, org, user["id"], "agent.tunnel", f"agent:{n}")
        except UniqueViolation:
            raise Refused("other_account") from None
        await self.tell()
        return {}

    async def address(self, user, n, b):
        """The person knows a better address of the machine than the machine itself."""
        a = endpoint(str(b.get("address", "")), self.network)
        if not a:
            raise Refused("bad_address")
        async with self.db.acting(user) as con:
            t = await one(con, "SELECT t.id,t.endpoints FROM agents a JOIN tunnels t ON t.org_id=a.org_id AND t.id=COALESCE(a.new_tunnel_id,a.tunnel_id) "
                          "WHERE a.org_id=%s AND a.id=%s AND a.revoked IS NULL AND t.public_key IS NOT NULL", (user["org_id"], n))
            if not t:
                raise LookupError
            await con.execute("UPDATE tunnels SET endpoints=%s,opened_at=now() WHERE org_id=%s AND id=%s", (Jsonb([a, *(e for e in t["endpoints"] if e != a)][:4]), user["org_id"], t["id"]))
            await audit(con, user["org_id"], user["id"], "agent.tunnel", f"agent:{n}")
        await self.tell()
        return {}

    # --- the service's machine comes in
    async def enroll(self, b, peer):
        """peer: the address in the tunnel that the request came from, or None. With WireGuard nobody can choose it freely."""
        token, key = b.get("token"), b.get("key")
        if not isinstance(token, str) or not isinstance(key, str) or not KEY.fullmatch(key):
            raise Refused("unknown_token", 401)
        mine = "enroll=%s AND revoked IS NULL AND enroll_until>now() AND (enroll_used IS NULL OR token=%s)"         # the same machine may ask again if our answer was lost
        async with self.db.door() as con:
            a = await one(con, f"SELECT a.id,a.org_id FROM agents a JOIN orgs o ON o.id=a.org_id WHERE a.{mine} AND o.deactivated_at IS NULL", (auth.token_hash(token), auth.token_hash(key)))
        if not a:
            return None
        org, n = a["org_id"], a["id"]
        async with self.db.tenant(org) as con:
            await lock_org(con, org)
            t = await one(con, "SELECT id FROM tunnels WHERE org_id=%s AND address=%s AND public_key IS NOT NULL", (org, peer)) if peer else None
            if peer and not t:
                raise Refused("other_account", 403)
            try:
                async with con.transaction():
                    a = await one(con, f"UPDATE agents SET token=%s,enroll_used=COALESCE(enroll_used,now()),enrolled_at=now(),tunnel_id=%s,new_tunnel_id=NULL,problems='[]',knock='',version=%s "
                                  f"WHERE org_id=%s AND id=%s AND {mine} RETURNING name",
                                  (auth.token_hash(key), t and t["id"], ingest._text(b.get("version", ""), 20), org, n, auth.token_hash(token), auth.token_hash(key)))
            except UniqueViolation:
                a = None
            if not a:
                return None
            await audit(con, org, "agent", "agent.connect", f"agent:{n}")
        await self.tell()
        return {"id": n, "name": a["name"]}

    # --- how far each one is
    def view(self, a, t, wire):
        """step: run (the command) -> tunnel (we knock) -> agent (it installs) -> test -> connected; or expired."""
        live = a["enroll"] and not a["enroll_used"]
        if live:
            if a["enroll_until"] < now():
                step = "expired"
            elif not self.tunnel or not t or not t["public_key"]:
                step = "run"
            else:
                step = "agent" if self.answers(t, wire) else "tunnel"
        else:
            step = "expired" if not a["enrolled_at"] else "connected" if a["tested_at"] or not a["enroll_used"] and a["last_seen"] else "test"
        out = {"step": step, "until": a["enroll_until"] if live else None, "again": bool(live and a["enrolled_at"])}
        if t and t["public_key"] and self.tunnel:
            out |= {"tunnel": self.answers(t, wire), "endpoints": t["endpoints"], "port": t["port"]}
            waited = (now() - t["opened_at"]).total_seconds()
            if not out["tunnel"] and (waited > 45 or not wire):
                ends = t["endpoints"]
                out["why"] = "tunnel_off" if not wire else "no_address" if not ends else "behind_router" if all(map(private, ends)) else "no_answer"
        return out

    @staticmethod
    def answers(t, wire):
        seen = wire["peers"].get(t["public_key"]) if wire else None
        return isinstance(seen, (int, float)) and 0 < time.time() - seen < ALIVE

    async def one_service(self, user, n):
        """The page of one service: what is known, and its own last events and tickets."""
        org = user["org_id"]
        async with self.db.tenant(org) as con:
            a = await one(con, "SELECT system,logs,wazuh,problems,has,not_has,seen FROM agents WHERE org_id=%s AND id=%s AND revoked IS NULL", (org, n))
            if not a:
                raise LookupError
            events = await rows(con, "SELECT ts,kind,service,src_ip,suspicious,data FROM events WHERE org_id=%s AND agent_id=%s ORDER BY ts DESC,id DESC LIMIT 100", (org, n))
            tickets = await rows(con, "SELECT number,rule,severity,stage,verdict,count,last_ts FROM tickets WHERE org_id=%s AND agent_id=%s ORDER BY stage='closed',array_position(ARRAY['critical','high','medium','low'],severity),last_ts DESC LIMIT 50", (org, n))
            other = {r["field"]: r["n"] for r in await rows(con, "SELECT field,sum(n)::bigint AS n FROM unknown_words WHERE org_id=%s AND agent_id=%s AND day>%s GROUP BY field", (org, n, ago(30 * 86400)))}
        return {"other_words": other, "events": events, "tickets": tickets, "watch": watch.view(a), "suggest": watch.suggest(a)}


async def state(ctx, con, user):
    s = ctx.services
    wire = s.wire() if s.tunnel else None
    out = {}
    for a in await rows(con, "SELECT id,system,logs,wazuh,here,has,other,enroll IS NOT NULL AS enroll,enroll_until,enroll_used,enrolled_at,tested_at,knock<>'' AS code,last_seen,last_event,lost_events,lost_gaps,lost_at,problems,"
                        "to_jsonb(t) AS t FROM agents a LEFT JOIN LATERAL (SELECT public_key,port,endpoints,extract(epoch FROM opened_at) AS opened FROM tunnels t WHERE t.org_id=a.org_id "
                        "AND t.id=CASE WHEN a.enroll IS NOT NULL AND a.enroll_used IS NULL THEN a.new_tunnel_id ELSE a.tunnel_id END) t ON true WHERE a.org_id=%s AND a.revoked IS NULL", (user["org_id"],)):
        t = a["t"] and a["t"] | {"opened_at": ago(time.time() - (a["t"]["opened"] or 0))}
        out[a["id"]] = {k: a[k] for k in ("system", "logs", "wazuh", "here", "code", "has", "other", "last_event", "lost_events", "lost_gaps", "lost_at", "problems")} | s.view(a, t, wire)
    return {"tunnel": s.tunnel, "local": bool(s.local), "wazuh": s.wazuh and s.tunnel, "tailscale": s.tailscale(wire), "version": s.program.version, "ready": bool(s.program.version) and (not s.tunnel or bool(wire)), "each": out}


# --- HTTP. The entrance for agents is the same on the console's port and inside the tunnel; inside there is nothing else.
def entrance(app, ctx, inside=False):
    s, agents, tokens = ctx.services, auth.Gate(), auth.Gate()
    db = ctx.db

    async def version(request):
        if not s.program.version:
            raise LookupError
        return answer({"version": s.program.version, "sha256": s.program.sum})

    async def bundle(request):
        if not s.program.version:
            raise LookupError
        return web.Response(body=s.program.bundle, content_type="application/gzip")

    async def enroll(request):
        b = await body_of(request)
        done = await tokens.look(request[IP], b.get("token") if isinstance(b.get("token"), str) else "", lambda: s.enroll(b, request.remote if inside else None))
        if done:
            agents.remember(b["key"])               # its first message does not wait behind invented keys
        return answer(done) if done else answer({"error": "unknown_token"}, status=401)

    async def take(request):
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")

        async def find():
            async with db.door() as con:
                return await one(con, "SELECT a.id,a.org_id FROM agents a JOIN orgs o ON o.id=a.org_id WHERE a.token=%s AND a.revoked IS NULL AND o.deactivated_at IS NULL",
                                 (auth.token_hash(token),))
        agent = await agents.look(request[IP], token, find)
        if not agent:
            return answer({"error": "unknown_agent"}, status=401)
        db.say_if_full()
        async with db.bodies.take(agent["org_id"]), db.all_bodies.take(None):
            try:
                async with asyncio.timeout(ingest.BODY_SECONDS):
                    raw = await request.read()
            except TimeoutError:
                raise Refused("busy", 503) from None
            return answer(await ingest.take(db, agent, raw))
    app.router.add_get("/agent/version", version)
    app.router.add_get("/agent/bundle", bundle)
    app.router.add_post("/enroll", enroll)
    app.router.add_post("/ingest", take)


def setup(app, ctx):
    s = ctx.services = Services(ctx)

    def job(f):
        async def handler(r):
            return answer(await f(r))
        return handler
    n = r"/api/services/{n:[0-9]{1,9}}"

    async def add(r):
        return await s.add(r[USER], await body_of(r))

    async def device(r):
        return await s.device(r[USER], await body_of(r))

    async def again(r):
        return await s.again(r[USER], int(r.match_info["n"]), await body_of(r))

    async def cancel(r):
        return await s.cancel(r[USER], int(r.match_info["n"]))

    async def code(r):
        return await s.code(r[USER], int(r.match_info["n"]), await body_of(r))

    async def address(r):
        return await s.address(r[USER], int(r.match_info["n"]), await body_of(r))

    async def has(r):
        b = await body_of(r)
        async with ctx.db.acting(r[USER]) as con:
            return await watch.change(con, r[USER], int(r.match_info["n"]), b)

    async def look(r):
        return await s.one_service(r[USER], int(r.match_info["n"]))
    app.router.add_post("/api/services", job(add))
    app.router.add_post("/api/services/device", job(device))

    async def tailscale(r):
        return await s.tailscale_sign_in(r[USER])
    app.router.add_post("/api/services/tailscale", job(tailscale))

    async def stop(app):
        await s.caller.stop()
    app.on_cleanup.append(stop)
    app.router.add_post(n + "/command", job(again))
    app.router.add_post(n + "/cancel", job(cancel))
    app.router.add_post(n + "/code", job(code))
    app.router.add_post(n + "/address", job(address))
    app.router.add_post(n + "/has", job(has))
    app.router.add_get(n, job(look))
    entrance(app, ctx)


async def tick(ctx):
    await ctx.services.tell()


async def remove(con, user, n):
    """The key and any open command stop working now. Events, tickets and cases stay, and other services do not notice."""
    if not (await con.execute("UPDATE agents SET revoked=now(),enroll=NULL,enroll_until=NULL,knock='' WHERE id=%s AND org_id=%s AND revoked IS NULL", (n, user["org_id"]))).rowcount:
        raise LookupError
    await audit(con, user["org_id"], user["id"], "agent.revoke", f"agent:{n}")
    t = await one(con, "SELECT id,number FROM tickets WHERE org_id=%s AND dedupe=%s AND stage<>'closed' AND verdict=''", (user["org_id"], f"agent_silent:{n}:agent"))
    if t:               # one that is marked as breach or risk stays open: removing an agent says nothing about that
        await rules.close(con, user["org_id"], t["id"], t["number"], user["id"], "resolved")
