"""Access to PostgreSQL. Two pools: `tenant(org)` for the work of one company, `door()` for sign-in.

The company is set for one transaction only (set_config(..., true)), so nothing is left on a connection that goes back to
the pool, and without it Row-Level Security shows no rows at all."""
import asyncio
import contextlib
import logging
from datetime import datetime, timedelta, timezone

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from . import pg
from .errors import Refused

log = logging.getLogger("ontagio")
CHANGE = ("customer", "staff", "operator", "admin")         # a viewer changes nothing of the company
EVERYBODY = (*CHANGE, "viewer")


def now():
    return datetime.now(timezone.utc)


def ago(seconds):
    return now() - timedelta(seconds=seconds)


class DB:
    def __init__(self, cluster, database):
        self.on_ticket, self._running = [], set()          # async functions(org_id), called after tickets changed and were saved
        def pool(role, size):
            return AsyncConnectionPool(kwargs=cluster.args(database, role) | {"autocommit": True, "row_factory": dict_row, "options": "-c timezone=UTC"},
                                       min_size=1, max_size=size, open=False, timeout=15, check=AsyncConnectionPool.check_connection)
        self.app, self.login = pool(pg.APP, 6), pool(pg.LOGIN, 4)

    async def open(self):
        await self.app.open(wait=True)
        await self.login.open(wait=True)
        return self

    async def close(self):
        await self.settle()
        await self.app.close()
        await self.login.close()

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

    def tenant(self, org_id):
        return self._transaction(self.app, org_id)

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
            yield con

    def door(self):
        return self._transaction(self.login)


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
