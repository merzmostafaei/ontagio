"""Known bad addresses. Once a day Ontagio downloads a public list and compares it HERE with the addresses that the services report: no address of
the company is ever sent anywhere, and nobody opens a website. What follows from a match is in rules.py and is fixed: no AI is involved.

The list is only a hint. An address can be listed by mistake or belong to somebody else tomorrow; a missing one can still be bad."""
import asyncio
import ipaddress
import logging
import os
import time

from . import outgoing
from .db import ago, one, rows

log = logging.getLogger("ontagio")
# The list: addresses that stand on at least three of about thirty public lists. Its files are in the public domain (Unlicense), renewed daily.
DEFAULTS = {"on": True, "url": "https://raw.githubusercontent.com/stamparm/ipsum/master/levels/3.txt", "hours": 24}
MAX_BYTES, MOST, LEAST = 8 * 1024 * 1024, 500_000, 100          # fewer lines than LEAST are no list but an error page
AGAIN = 3600            # seconds after a try that failed
SHOWN, DAYS = 50, 7
ENTERED = ("ssh.accepted", "signin.accepted")

known = frozenset()             # the list in use: the same for all companies


def read(raw):
    """The addresses of a list: one per line, the rest of a line is a comment. Only public ones: a list must not be able to accuse the own network."""
    out = set()
    for line in raw.decode("ascii", "replace").splitlines()[:MOST * 2]:
        word = line.split("#")[0].split()
        try:
            ip = ipaddress.ip_address(word[0]) if word else None
        except ValueError:
            continue
        if ip is not None and ip.is_global:
            out.add(str(ip))
    if not LEAST <= len(out) <= MOST:
        raise outgoing.Blocked("bad_answer")
    return frozenset(out)


def use(addresses):
    global known
    known = frozenset(addresses)


def is_known(ip):
    if not ip or not known:
        return False
    if ip in known:
        return True
    try:
        return str(outgoing.inner(ipaddress.ip_address(ip))) in known          # ::ffff:1.2.3.4 is 1.2.3.4
    except ValueError:
        return False


async def note(con, org_id, agent_id, e):
    """The caller holds lock_org and has asked is_known()."""
    await con.execute("INSERT INTO bad_seen(org_id,agent_id,address,first_ts,last_ts,entered) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (org_id,agent_id,address) DO UPDATE SET n=bad_seen.n+1,"
                      "first_ts=LEAST(bad_seen.first_ts,EXCLUDED.first_ts),last_ts=GREATEST(bad_seen.last_ts,EXCLUDED.last_ts),entered=bad_seen.entered OR EXCLUDED.entered",
                      (org_id, agent_id, e["src_ip"], e["ts"], e["ts"], e["kind"] in ENTERED))


class List:
    def __init__(self, ctx):
        c = ctx.cfg["badlist"]
        if not isinstance(c["on"], bool) or isinstance(c["hours"], bool) or not isinstance(c["hours"], int) or not 1 <= c["hours"] <= 720:
            raise SystemExit("config: badlist.on is true or false, badlist.hours a whole number from 1 to 720")
        try:
            if not isinstance(c["url"], str) or c["on"] and outgoing.parts(c["url"])[0] != "https":
                raise outgoing.Blocked("https_needed")
        except outgoing.Blocked:
            raise SystemExit("config: badlist.url must be an address that begins with https://") from None
        self.db, self.on, self.url, self.every = ctx.db, c["on"] and not ctx.demo and not os.environ.get("ONTAGIO_NO_DOWNLOADS"), c["url"], c["hours"] * 3600
        self.next, self.loaded, self.task, self.where = 0, False, None, {}

    async def load(self):
        """After a start: the last good list, also if there is no internet now."""
        async with self.db.door() as con:
            r = await one(con, "SELECT addresses,extract(epoch FROM now()-tried_at)::float8 AS age,error FROM bad_list")
        self.loaded = True
        if r and r["addresses"]:
            use(r["addresses"].split("\n"))
        if r and r["age"] is not None:
            self.next = time.monotonic() + max(0, (AGAIN if r["error"] else self.every) - r["age"])

    async def fetch(self):
        found, error = None, ""
        try:
            status, raw = await outgoing.ask("GET", self.url, headers={"User-Agent": "Ontagio"}, seconds=60, limit=MAX_BYTES, **self.where)
            if status != 200:
                raise outgoing.Blocked(f"http_{status}")
            found = await asyncio.to_thread(read, raw)
        except outgoing.Blocked as exc:
            error = exc.code
        self.next = time.monotonic() + (AGAIN if error else self.every)
        async with self.db.door() as con:
            await con.execute("INSERT INTO bad_list(one) VALUES(true) ON CONFLICT DO NOTHING")
            if found:
                await con.execute("UPDATE bad_list SET source=%s,addresses=%s,n=%s,fetched_at=now(),tried_at=now(),error=''", (outgoing.parts(self.url)[1], "\n".join(sorted(found)), len(found)))
            else:
                await con.execute("UPDATE bad_list SET tried_at=now(),error=%s", (error,))          # the last good one stays in use
        if found:
            use(found)
        else:
            log.warning("the list of bad addresses could not be downloaded: %s", error)

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)


def setup(app, ctx):
    b = ctx.badlist = List(ctx)
    if not ctx.demo:
        use(())

    async def life(app):
        if b.on:
            await b.load()          # before the first event comes in
        yield
        await b.close()
    app.cleanup_ctx.append(life)


async def tick(ctx):
    b = ctx.badlist
    if not b.on:
        return
    if not b.loaded:
        await b.load()
    if time.monotonic() >= b.next and (not b.task or b.task.done()):          # beside the clock: a slow download holds up nothing
        b.next = time.monotonic() + AGAIN
        b.task = asyncio.create_task(_fetch(b))


async def _fetch(b):
    try:
        await b.fetch()
    except Exception:
        log.exception("the list of bad addresses: the download failed")


async def seen(con, org, since=None):
    """The listed addresses that came, those that got in first."""
    return await rows(con, "SELECT s.address,s.agent_id,a.name AS agent,s.first_ts,s.last_ts,s.n,s.entered,(SELECT t.number FROM tickets t WHERE t.org_id=s.org_id AND t.agent_id=s.agent_id AND t.data->>'src_ip'=s.address "
                      "ORDER BY t.stage='closed',t.last_ts DESC LIMIT 1) AS ticket,count(*) OVER() AS total FROM bad_seen s JOIN agents a ON a.org_id=s.org_id AND a.id=s.agent_id WHERE s.org_id=%s AND s.last_ts>%s "
                      "ORDER BY s.entered DESC,s.last_ts DESC LIMIT %s", (org, since or ago(DAYS * 86400), SHOWN))


async def state(ctx, con, user):
    r = await one(con, "SELECT source,n,fetched_at,tried_at,error FROM bad_list") or {"source": "", "n": 0, "fetched_at": None, "tried_at": None, "error": ""}
    found = await seen(con, user["org_id"])
    return r | {"on": ctx.badlist.on or ctx.demo, "days": DAYS, "total": found[0]["total"] if found else 0, "seen": [{k: v for k, v in x.items() if k != "total"} for x in found]}
