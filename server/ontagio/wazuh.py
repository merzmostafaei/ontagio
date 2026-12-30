"""One Wazuh for all services: the manager on this computer watches the files of the connected machines, and deploy/wazuh/ontagio_wazuh.py
hands its recognised facts in here. Which service a fact belongs to is decided by the machine's address in the tunnel, which only that
machine can have. This entrance is for a program on this computer: it needs the key from the settings, and it is not open inside the tunnel.

A fact from here never says that a service is alive: that is only for its own agent to say.

Beside the facts, each alert comes with a few words for the Wazuh page: rule, level, Wazuh's own title, a system path and which properties changed.
Only people read them. The log line, contents, users and paths in home folders stay where they are."""
import hmac
import ipaddress
import time

from . import ingest
from .db import ago, lock_org, one, rows
from .errors import Refused
from .web_tools import USER, answer, body_of

DEFAULTS = {"key": ""}
KINDS = ("file.changed", "malware.suspected", "service.down", "service.up")          # the last two: the Wazuh agent of that machine
ONLY_SHOWN = "wazuh.other"          # an alert for which Ontagio has no rule: it stands on the page and nowhere else
ABOUT = ("file", "malware", "agent", "other")
CHANGED = ("size", "permission", "uid", "gid", "user_name", "group_name", "mtime", "inode", "md5", "sha1", "sha256", "symbolic_path")
SHOWN, MOST, ALIVE = 100, 20_000, 90            # on one page; kept for one company; seconds without a sign after which it counts as stopped


def clean_alert(a):
    """The words for the page, or None. A strange alert is not shown, but the fact beside it still counts."""
    try:
        return {"about": a["about"] if a["about"] in ABOUT else "other", "rule": int(ingest._num(a["rule"], 1, 10**7)), "level": int(ingest._num(a["level"], 0, 16)), "title": ingest._text(a["title"], 160),
                "path": ingest._text(a.get("path", ""), 200), "changed": [x for x in CHANGED if x in ingest._list(a.get("changed", []), 20)]}
    except (KeyError, TypeError, ValueError):
        return None


async def keep(con, org, agent, found):
    for uid, ts, a in found:
        await con.execute("INSERT INTO wazuh_alerts(org_id,agent_id,uid,ts,about,rule,level,title,path,changed) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                          (org, agent, uid, ts, a["about"], a["rule"], a["level"], a["title"], a["path"], a["changed"]))
    # A big update of a system can change thousands of files. The newest are kept.
    await con.execute("DELETE FROM wazuh_alerts WHERE org_id=%s AND id<=(SELECT id FROM wazuh_alerts WHERE org_id=%s ORDER BY id DESC OFFSET %s LIMIT 1)", (org, org, MOST))


def setup(app, ctx):
    key = ctx.cfg["wazuh"]["key"]
    if key and len(key) < 40:
        raise SystemExit("config: wazuh.key must have 40 characters or more")

    ctx.wazuh_seen, ctx.wazuh_reads = None, True

    async def take(request):
        given = request.headers.get("Authorization", "").removeprefix("Bearer ")
        try:
            near = ipaddress.ip_address(request.remote or "").is_loopback
        except ValueError:
            near = False
        if not key or not near or not hmac.compare_digest(given.encode(), key.encode()):
            raise Refused("not_allowed", 403)
        msg, by, refused = await body_of(request), {}, 0
        ctx.wazuh_seen, ctx.wazuh_reads = time.monotonic(), msg.get("reads") is not False
        found = msg.get("events", [])
        if not isinstance(found, list) or len(found) > ingest.MAX_EVENTS:
            raise ingest.Bad("too many events")
        for e in found:
            try:
                shown, only = clean_alert(e["alert"]) if "alert" in e else None, e.get("kind") == ONLY_SHOWN
                if e.get("kind") not in KINDS and not (only and shown):
                    raise ingest.Bad("unknown event")
                by.setdefault(str(ipaddress.ip_address(e["machine"])), []).append(ingest.clean_event(e | {"kind": KINDS[0], "data": {}} if only else e, time.time()) | {"shown": shown, "only": only})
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
                    if not await one(con, "SELECT id FROM agents WHERE org_id=%s AND id=%s AND revoked IS NULL", (a["org_id"], a["id"])):
                        break
                    now_ = events[i:i + ingest.PART]
                    facts = [{k: v for k, v in e.items() if k not in ("shown", "only")} for e in now_ if not e["only"]]
                    if facts:
                        await ingest.note(con, a, facts)
                        stored += await ingest._store(con, a, facts)
                    if shown := [(e["uid"], e["ts"], e["shown"]) for e in now_ if e["shown"]]:
                        await keep(con, a["org_id"], a["id"], shown)
        return answer({"stored": stored, "unknown": unknown, "refused": refused})
    app.router.add_post("/ingest/wazuh", take)

    async def look(request):
        """Reads only; a POST, so that what is searched stands in no address or log."""
        b, org = await body_of(request), request[USER]["org_id"]
        agent, about, low, before, q = b.get("agent"), b.get("about", ""), b.get("level", 0), b.get("before"), b.get("q", "")
        if any(x is not None and (isinstance(x, bool) or not isinstance(x, int) or not 0 <= x < 2**62) for x in (agent, before)) or about not in ("", *ABOUT) \
                or isinstance(low, bool) or not isinstance(low, int) or not 0 <= low <= 16 or not isinstance(q, str) or len(q) > 80 or "\x00" in q:
            raise Refused("bad_search")
        async with ctx.db.tenant(org) as con:
            await con.execute("SET TRANSACTION READ ONLY")
            found = await rows(con, "SELECT w.id,w.agent_id,a.name AS agent,w.ts,w.about,w.rule,w.level,w.title,w.path,w.changed FROM wazuh_alerts w JOIN agents a ON a.org_id=w.org_id AND a.id=w.agent_id "
                                    "WHERE w.org_id=%(org)s AND (%(agent)s::bigint IS NULL OR w.agent_id=%(agent)s) AND (%(about)s='' OR w.about=%(about)s) AND w.level>=%(low)s AND (%(before)s::bigint IS NULL OR w.id<%(before)s) "
                                    "AND (%(q)s='' OR strpos(lower(w.title||' '||w.path||' '||w.rule),lower(%(q)s))>0) ORDER BY w.id DESC LIMIT %(most)s",
                               {"org": org, "agent": agent, "about": about, "low": low, "before": before, "q": q.strip(), "most": SHOWN + 1})
        return answer({"alerts": found[:SHOWN], "more": len(found) > SHOWN})
    app.router.add_post("/api/wazuh", look)


async def state(ctx, con, user):
    """on: it was installed here. runs: its reader spoke to us a moment ago. reads: it finds the alerts of Wazuh."""
    org, week = user["org_id"], ago(7 * 86400)
    each = await rows(con, "SELECT a.id,a.name,(SELECT count(*) FROM wazuh_alerts w WHERE w.org_id=a.org_id AND w.agent_id=a.id AND w.ts>%s) AS week,(SELECT max(ts) FROM wazuh_alerts w WHERE w.org_id=a.org_id AND w.agent_id=a.id) AS last "
                           "FROM agents a WHERE a.org_id=%s AND a.revoked IS NULL AND a.wazuh ORDER BY a.id", (week, org))
    kinds = {r["about"]: r["n"] for r in await rows(con, "SELECT about,count(*) AS n FROM wazuh_alerts WHERE org_id=%s AND ts>%s GROUP BY about", (org, week))}
    runs = ctx.demo or ctx.wazuh_seen is not None and time.monotonic() - ctx.wazuh_seen < ALIVE
    return {"on": bool(ctx.cfg["wazuh"]["key"]) or ctx.demo, "runs": runs, "reads": ctx.wazuh_reads, "devices": each, "week": kinds}
