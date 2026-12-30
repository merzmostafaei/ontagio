"""Access to PostgreSQL. Two pools: `tenant(org)` for the work of one company, `door()` for sign-in.

The company is set for one transaction only (set_config(..., true)), so nothing is left on a connection that goes back to
the pool, and without it Row-Level Security shows no rows at all."""
import asyncio
import contextlib
import logging
import time
from datetime import datetime, timedelta, timezone

from psycopg.errors import LockNotAvailable
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from . import pg
from .errors import Refused

log = logging.getLogger("ontagio")
CHANGE = ("customer",)         # a viewer changes nothing of the company, and the staff has its own app
WORK = (*CHANGE, "analyst")      # works on alerts; no settings, keys, breach cases or payments
EVERYBODY = (*WORK, "viewer")


def now():
    return datetime.now(timezone.utc)


def ago(seconds):
    return now() - timedelta(seconds=seconds)


class Turns:
    """At most `most` at the same time for one key; the others stand in line, first come first served, for at most `wait` seconds.
    With wait=0 there is no line: a place at once, or "busy". A key that nobody uses takes no memory."""
    def __init__(self, most, wait):
        self.most, self.wait, self.used = most, wait, {}

    @contextlib.asynccontextmanager
    async def take(self, key):
        s = self.used.setdefault(key, [asyncio.Semaphore(self.most), 0])
        s[1] += 1
        try:
            try:
                async with asyncio.timeout(self.wait):
                    await s[0].acquire()
            except TimeoutError:
                raise Refused("busy", 503) from None
            try:
                yield
            finally:
                s[0].release()
        finally:
            s[1] -= 1
            if not s[1]:
                del self.used[key]


class DB:
    SIZES = {pg.APP: (1, 6), pg.LOGIN: (1, 4)}          # connections: always, and at most

    def __init__(self, cluster, database):
        self.cluster, self.database = cluster, database
        self.on_ticket, self._running = [], set()          # async functions(org_id), called after tickets changed and were saved
        def pool(role, least, size):
            return AsyncConnectionPool(kwargs=cluster.args(database, role) | {"autocommit": True, "row_factory": dict_row, "options": "-c timezone=UTC"},
                                       min_size=least, max_size=size, open=False, timeout=15, check=AsyncConnectionPool.check_connection)
        self.pools = {role: pool(role, *size) for role, size in self.SIZES.items()}
        self.app, self.login = self.pools[pg.APP], self.pools[pg.LOGIN]
        # Turns are taken BEFORE a connection: whoever stands in line must not keep one from the other companies.
        self.companies, self.inside = Turns(3, 15), set()          # one company never has more than 3 of the 6; inside: (task, company)
        self.asking, self.leaving, self.locking = Turns(1, 5), Turns(1, 5), Turns(1, 20)     # see company_door(); 20: also behind two that wait for 8 seconds
        self.messages = Turns(1, 8)         # agents' messages, one per company (ingest.py); an agent gives up after 15 seconds
        # Messages in memory, counted before their body is read: of one company the one at work and 11 that wait; and of all companies together.
        self.bodies, self.all_bodies = Turns(12, 0), Turns(60, 0)
        self.full_said = -60
        self.pulse, self.pulse_at = None, 0         # alive()

    async def open(self):
        for p in self.pools.values():
            await p.open(wait=True)
        return self

    async def close(self):
        await self.settle()
        for p in self.pools.values():
            await p.close()

    @contextlib.asynccontextmanager
    async def _transaction(self, pool, org_id=None):
        kept = None
        async with pool.connection() as con:
            con.tickets_changed = False
            async with con.transaction():
                if org_id is not None:
                    await con.execute("SELECT set_config('app.org_id', %s, true)", (str(int(org_id)),))
                try:
                    yield con
                except Refused as exc:
                    if not exc.keep:
                        raise
                    kept = exc          # a counted wrong try must be saved although the answer is no
            changed = con.tickets_changed
        if changed:
            for f in self.on_ticket:
                self._background(f, org_id)
        if kept:
            raise kept

    def _background(self, f, org_id):
        async def go():
            try:
                await f(org_id)
            except Exception:
                log.exception("%s failed after a ticket change", f.__qualname__)
        task = asyncio.create_task(go())
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def settle(self):
        """Waits for the work that follows a ticket change."""
        while self._running:
            await asyncio.gather(*self._running)
            await asyncio.sleep(0)          # since Python 3.12 gather() does not pause for tasks that ended already: without this they never leave the set

    @contextlib.asynccontextmanager
    async def tenant(self, org_id):
        """Never one inside another for the same company: with three such requests each would wait for the others' second turn."""
        org_id = int(org_id)
        me = (asyncio.current_task(), org_id)
        if me in self.inside:
            raise RuntimeError("a transaction of this company is already open here: use its connection")
        async with self.companies.take(org_id):
            self.inside.add(me)
            try:
                async with self._transaction(self.app, org_id) as con:
                    yield con
            finally:
                self.inside.discard(me)

    @contextlib.asynccontextmanager
    async def acting(self, user, roles=CHANGE):
        """EVERY change that a signed-in person makes in the company's data goes through here (tests/test_acting.py checks it).
        The session was checked before, in another transaction; while this one waited, the person or the company may have been
        deactivated. Deactivating takes the same lock, so either the change was first, or it does not happen."""
        async with self.tenant(user["org_id"]) as con:
            await lock_org(con, user["org_id"])
            # A statement of its own: it must see what was saved while we waited for the lock.
            u = await one(con, "SELECT u.role FROM users u JOIN orgs o ON o.id=u.org_id WHERE u.id=%s AND u.org_id=%s AND u.deactivated_at IS NULL "
                          "AND u.joined_at IS NOT NULL AND o.deactivated_at IS NULL", (user["id"], user["org_id"]))
            if not u:
                raise Refused("signed_out", 401)
            if u["role"] not in roles:
                raise Refused("not_allowed", 403)
            con.role = u["role"]
            await con.execute("SELECT set_config('app.user_id',%s,true)", (str(int(user["id"])),))         # the database asks for it: 0014_decisions.sql
            yield con

    def door(self):
        return self._transaction(self.login)

    async def alive(self):
        """For /healthz: does the database answer? Asked at most once a second and never twice at the same time, however many want to know."""
        if not self.pulse or self.pulse.done() and time.monotonic() > self.pulse_at + 1:
            self.pulse = asyncio.create_task(self._beat())
        await asyncio.shield(self.pulse)

    async def _beat(self):
        try:
            async with self.door() as con:
                await con.execute("SELECT 1")
        finally:
            self.pulse_at = time.monotonic()

    def say_if_full(self):
        """A line in the log, at most one a minute, when no company can send: who holds the places for messages. Numbers only."""
        if self.all_bodies.used.get(None, (None, 0))[1] < self.all_bodies.most or time.monotonic() < self.full_said + 60:
            return
        self.full_said = time.monotonic()
        most = sorted(((held[1], org) for org, held in self.bodies.used.items()), reverse=True)[:5]
        log.warning("all %d places for messages of agents are taken; most by %s", self.all_bodies.most, ", ".join(f"company {org} ({n})" for n, org in most))

    @contextlib.asynccontextmanager
    async def company_door(self, org_id, ending=False, who=None, seconds=None):
        """door() with the company's lock already taken. In a server EVERY sign-in-role transaction that needs that lock begins here
        (or with SignIn.work(company=...), which also sends mail). The lock can be busy for a while, and everybody's session is checked
        over these 4 connections: so only one of them ever waits for a company. Each company has one place in the line for it, and one
        more for deactivating a person or the company (ending=True): that waits longer, and invitations cannot stand before it.
        who: the number of the person who asks. Each has only one request there at a time, so nobody fills the company's place alone.
        Refused("busy", 503): nothing was done, try again."""
        seconds = seconds or (8 if ending else 3)
        place = int(org_id), ending
        async with self.asking.take((*place, who)), self.leaving.take(place), self.locking.take(None), self.door() as con:
            await con.execute("SELECT set_config('lock_timeout',%s,true)", (f"{int(seconds * 1000)}ms",))
            try:
                await lock_org(con, org_id)
            except LockNotAvailable:
                raise Refused("busy", 503) from None
            await con.execute("SET LOCAL lock_timeout TO DEFAULT")          # what comes now is held only for moments
            yield con


class StaffDB(DB):
    """The connections of the staff app. Its work goes through the role ontagio_staff, which sees only what the person named in the
    transaction may see. The console's role is used for one thing: a ticket when somebody guesses a colleague's codes."""
    SIZES = {pg.APP: (0, 1), pg.LOGIN: (1, 4), pg.STAFF: (1, 6)}

    def __init__(self, cluster, database):
        super().__init__(cluster, database)
        # Of the 6: one company never has more than 2 looking and 1 changing, and all changes together not more than 3, so looking never waits for a lock.
        self.opened, self.changing, self.changes = Turns(2, 10), Turns(1, 10), Turns(3, 10)

    @contextlib.asynccontextmanager
    async def staff(self, me, org_id=None):
        """One transaction of this person: what they may see of all companies, or of one."""
        async with self._transaction(self.pools[pg.STAFF]) as con:
            await con.execute("SELECT set_config('app.staff_id',%s,true),set_config('app.org_id',%s,true)", (str(int(me["id"])), "" if org_id is None else str(int(org_id))))
            yield con

    @staticmethod
    async def role(con, *allowed):
        role = (await one(con, "SELECT staff_role() AS role"))["role"]
        if not role:
            raise Refused("signed_out", 401)
        if allowed and role not in allowed:
            raise Refused("not_allowed", 403)
        return role

    async def _may_change(self, con, org_id, roles):
        await self.role(con, *roles)
        if not await one(con, "SELECT 1 FROM staff_companies() c WHERE c=%s", (org_id,)):
            raise LookupError

    @contextlib.asynccontextmanager
    async def looking(self, me, org_id, what, *roles):
        """EVERY opening of a company's data goes through here: it is written in that company's log in the same transaction, one line per
        person, company, part and hour. what: 'company' (tickets, agents, events, cases) or 'people', for which no assignment is needed."""
        async with self.opened.take(int(org_id)), self.staff(me, org_id) as con:
            await self.role(con, *roles)
            seen = "SELECT 1 FROM orgs WHERE id=%s" if what == "people" else "SELECT 1 FROM staff_companies() c WHERE c=%s"
            if not await one(con, seen, (org_id,)):
                raise LookupError
            await con.execute("SELECT pg_advisory_xact_lock(7013,%s)", (int(me["id"]),))           # not two lines from two requests at once
            if not await one(con, "SELECT 1 FROM audit WHERE org_id=%s AND user_id=%s AND action='staff.view' AND target=%s AND ts>%s LIMIT 1", (org_id, me["id"], what, ago(3600))):
                await audit(con, org_id, me["id"], "staff.view", what)
            yield con

    @contextlib.asynccontextmanager
    async def acting_for(self, me, org_id, *roles, seconds=2):
        """EVERY change that a person of the staff makes in a company's data goes through here (tests/test_staff.py checks it). Like acting(),
        with two locks: the company's, which an ended assignment and a closed company take too, and then a shared one of Ontagio's own,
        which the deactivation of a colleague takes alone. Only then the database is asked again what this person may do. It is asked before
        too: whoever has no right gets the answer at once, and takes no place in the line of that company. The wait is short, because three busy companies hold all places of `changes`."""
        async with self.staff(me, org_id) as con:
            await self._may_change(con, org_id, roles)
        async with self.changing.take(int(org_id)), self.changes.take(None), self.staff(me, org_id) as con:
            await con.execute("SELECT set_config('lock_timeout',%s,true)", (f"{int(seconds * 1000)}ms",))
            try:
                await lock_org(con, org_id)
                await con.execute("SELECT pg_advisory_xact_lock_shared(7002,%s)", (int(me["org_id"]),))
            except LockNotAvailable:
                raise Refused("busy", 503) from None
            await con.execute("SET LOCAL lock_timeout TO DEFAULT")
            await self._may_change(con, org_id, roles)
            yield con


async def one(con, sql, args=()):
    return await (await con.execute(sql, args)).fetchone()


async def rows(con, sql, args=()):
    return await (await con.execute(sql, args)).fetchall()


async def lock_org(con, org_id):
    """Ticket numbers and repeated alerts are decided by one transaction at a time per company."""
    await con.execute("SELECT pg_advisory_xact_lock(7002, %s)", (int(org_id),))


async def audit(con, org_id, who, action, target, **details):
    """who: a user number, or 'rules', 'local', ... Never a name or an e-mail address, here or in the details."""
    person = who if isinstance(who, int) else None
    await con.execute("INSERT INTO audit(org_id,actor,user_id,action,target,details) VALUES(%s,%s,%s,%s,%s,%s)",
                      (org_id, "user" if person else who, person, action, target, Jsonb(details)))


async def next_number(con, table, org_id):
    assert table in ("tickets", "incidents")
    return (await one(con, f"SELECT COALESCE(MAX(number),0)+1 AS n FROM {table} WHERE org_id=%s", (org_id,)))["n"]
