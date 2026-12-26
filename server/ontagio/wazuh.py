"""One Wazuh for all services: the manager on this computer watches the files of the connected machines, and deploy/wazuh/ontagio_wazuh.py
hands its recognised facts in here. Which service a fact belongs to is decided by the machine's address in the tunnel, which only that
machine can have. This entrance is for a program on this computer: it needs the key from the settings, and it is not open inside the tunnel.

A fact from here never says that a service is alive: that is only for its own agent to say."""
import hmac
import ipaddress
import time

from . import ingest
from .db import lock_org, one
from .errors import Refused
from .web_tools import answer, body_of

DEFAULTS = {"key": ""}
KINDS = ("file.changed", "malware.suspected", "service.down", "service.up")          # the last two: the Wazuh agent of that machine


def setup(app, ctx):
    key = ctx.cfg["wazuh"]["key"]
    if key and len(key) < 40:
        raise SystemExit("config: wazuh.key must have 40 characters or more")

    async def take(request):
        given = request.headers.get("Authorization", "").removeprefix("Bearer ")
        try:
            near = ipaddress.ip_address(request.remote or "").is_loopback
        except ValueError:
            near = False
        if not key or not near or not hmac.compare_digest(given.encode(), key.encode()):
            raise Refused("not_allowed", 403)
        msg, by, refused = await body_of(request), {}, 0
        found = msg.get("events", [])
        if not isinstance(found, list) or len(found) > ingest.MAX_EVENTS:
            raise ingest.Bad("too many events")
        for e in found:
            try:
                if e.get("kind") not in KINDS:
                    raise ingest.Bad("unknown event")
                by.setdefault(str(ipaddress.ip_address(e["machine"])), []).append(ingest.clean_event(e, time.time()))
            except (ValueError, TypeError, KeyError, AttributeError):
                refused += 1
        stored = unknown = 0
        for address, events in by.items():
            async with ctx.db.door() as con:
                # The oldest service of that machine that has Wazuh speaks for the machine; so nothing counts twice.
                a = await one(con, "SELECT a.id,a.org_id FROM agents a JOIN tunnels t ON t.org_id=a.org_id AND t.id=a.tunnel_id JOIN orgs o ON o.id=a.org_id "
                                   "WHERE t.address=%s AND a.revoked IS NULL AND a.wazuh AND o.deactivated_at IS NULL ORDER BY a.id LIMIT 1", (address,))
            if not a:
                unknown += len(events)
                continue
            events.sort(key=lambda e: e["ts"])
            for i in range(0, len(events), ingest.PART):
                async with ctx.db.tenant(a["org_id"]) as con:
                    await lock_org(con, a["org_id"])
                    if not await one(con, "UPDATE agents SET last_event=GREATEST(last_event,%s) WHERE org_id=%s AND id=%s AND revoked IS NULL RETURNING id",
                                     (max(e["ts"] for e in events[i:i + ingest.PART]), a["org_id"], a["id"])):
                        break
                    stored += await ingest._store(con, a, events[i:i + ingest.PART])
        return answer({"stored": stored, "unknown": unknown, "refused": refused})
    app.router.add_post("/ingest/wazuh", take)
