"""One busy company must not stop the others: how many connections it may hold or wait with."""
import asyncio
import time

import pytest

from ontagio import people
from ontagio.app import tick
from ontagio.db import Turns
from ontagio.errors import Refused
from test_people import MARTA, Crew, w          # noqa: F401
from test_signin import PW

LOCK = "SELECT pg_advisory_lock(7002,%s)"
FREE = "SELECT pg_advisory_unlock(7002,%s)"


def events(tag, n=500):
    return [{"uid": f"{tag}-{i:06d}", "kind": "port.new", "service": "x", "ts": time.time(), "src_ip": "203.0.113.9", "data": {"port": 1 + (i * 7) % 60000}} for i in range(n)]


async def quick(w, b, seconds=2):           # noqa: F811
    """Company Two signs in and looks at its page."""
    t = time.monotonic()
    assert (await w.start(await w.browser(), "b@two.test"))[0] == 200 and await w.inside(b)
    assert time.monotonic() - t < seconds


async def test_a_flood_from_one_company(w):         # noqa: F811
    """Big messages of its agent hold the company's lock for seconds, and meanwhile it invites, deactivates and changes things."""
    c, b = await w.history(), await w.person("b@two.test")
    head = {"Authorization": "Bearer " + w.agent}
    jobs = [asyncio.create_task(c.post("/ingest", json={"events": events(f"m{i}")}, headers=head)) for i in range(2)]
    await asyncio.sleep(.1)
    asks = [w.post(c, "people", name="n", email=f"z{i}@one.test", role="viewer", password=PW) for i in range(8)]
    asks += [w.post(c, f"people/{w.id['vera@one.test']}/deactivate", password=PW) for _ in range(3)] + [w.post(c, "layout", layout={"x": i}) for i in range(20)]
    asks = [asyncio.create_task(a) for a in asks]
    for _ in range(3):
        await asyncio.sleep(.4)
        await quick(w, b)
    assert {s for s, _ in await asyncio.gather(*asks)} <= {200, 400, 503}            # 400: Vera was already deactivated
    assert {r.status for r in await asyncio.gather(*jobs)} <= {200, 503}


async def test_the_lock_never_comes(w):         # noqa: F811
    """The worst case: company One's lock is not free at all. Every kind of waiting at once."""
    c, b = await w.person(MARTA), await w.person("b@two.test")
    w.con.execute("UPDATE users SET created=now()-interval '8 days' WHERE email='vera@one.test'")
    w.con.execute("INSERT INTO users(org_id,email,name,pw,role,joined_at,created) SELECT org_id,'old@'||org_id,'O','','viewer',NULL,now()-interval '8 days' FROM users WHERE email IN (%s,'b@two.test')", (MARTA,))
    w.con.execute(LOCK, (1,))
    try:
        asks = [asyncio.create_task(w.post(c, "people", name="n", email=f"z{i}@one.test", role="viewer", password=PW)) for i in range(8)]
        more = [asyncio.create_task(w.post(c, "layout", layout={"x": i})) for i in range(12)]
        most = {}
        for i in range(100):               # until all have arrived, however slow this machine is just now
            for role, n in w.con.execute("SELECT usename,count(*) FROM pg_locks l JOIN pg_stat_activity a USING(pid) WHERE locktype='advisory' AND NOT granted "
                                         "AND datname=current_database() GROUP BY 1").fetchall():
                most[role] = max(n, most.get(role, 0))
            await asyncio.sleep(.02)
            if most == {"ontagio_app": 3, "ontagio_login": 1} and i > 25:
                break
        assert most == {"ontagio_app": 3, "ontagio_login": 1}
        await quick(w, b)
        t = time.monotonic()                # Two's own invitation stands in line behind ONE of company One's, not behind eight
        assert (await w.post(b, "people", name="n", email="z@two.test", role="viewer", password=PW))[0] == 200
        assert time.monotonic() - t < 5
        assert await asyncio.gather(*asks) == [(503, {"error": "busy"})] * 8
        await people.tick(w.ctx)            # One is skipped, and Two is cleaned up all the same
        assert w.con.execute("SELECT email FROM users WHERE deactivated_at IS NOT NULL").fetchall() == [(f"old@{w.org['b@two.test']}",)]
    finally:
        w.con.execute(FREE, (1,))
    assert {s for s, _ in await asyncio.gather(*more)} <= {200, 503}
    assert w.n("users", "email LIKE 'z%%@one.test'") == 0            # "nothing was done" is true
    await people.tick(w.ctx)
    assert w.n("users", "email='old@1' AND deactivated_at IS NULL") == 0
    assert w.db.companies.used == w.db.leaving.used == w.db.locking.used == {} and not w.db.inside


async def test_a_busy_company_does_not_stop_the_round(w, monkeypatch):          # noqa: F811
    await w.history()
    w.con.execute("INSERT INTO events(org_id,agent_id,uid,ts,kind,service,src_ip,suspicious,data) SELECT 1,id,'old',now()-interval '31 days','port.new','x','',false,'{}' FROM agents")
    two = w.org["b@two.test"]
    agent = w.con.execute("INSERT INTO agents(org_id,name,platform,token,last_seen) VALUES(%s,'n','x','t',now()-interval '2 days') RETURNING id", (two,)).fetchone()[0]
    monkeypatch.setattr(w.db.companies, "wait", .2)
    go = asyncio.Event()

    async def hold():
        async with w.db.tenant(1):
            await go.wait()
    held = [asyncio.create_task(hold()) for _ in range(3)]
    await asyncio.sleep(.1)
    await tick(w.ctx)
    assert w.n("tickets", "org_id=%s AND agent_id=%s", two, agent) == 1 and w.n("events", "uid='old'") == 1
    go.set()
    await asyncio.gather(*held)
    await tick(w.ctx)
    assert w.n("events", "uid='old'") == 0


async def test_the_timeout_ends_with_the_lock(w):           # noqa: F811
    async with w.db.company_door(1, seconds=.5) as con:
        assert (await (await con.execute("SHOW lock_timeout")).fetchone())["lock_timeout"] == "0"
    async with w.db.door() as con:
        assert (await (await con.execute("SHOW lock_timeout")).fetchone())["lock_timeout"] == "0"


async def test_no_transaction_inside_another(w):            # noqa: F811
    async with w.db.tenant(1):
        with pytest.raises(RuntimeError, match="already open"):
            async with w.db.tenant(1):
                pass
        with pytest.raises(RuntimeError, match="already open"):
            async with w.db.acting({"id": w.id[MARTA], "org_id": 1}):
                pass
    async with w.db.tenant(1):              # one after the other is fine
        pass
    assert not w.db.inside


async def test_turns():
    turns, order = Turns(2, .2), []

    async def one(n, key="a", hold=.05):
        async with turns.take(key):
            order.append(n)
            await asyncio.sleep(hold)
    await asyncio.gather(*(one(n) for n in range(6)))
    assert order == list(range(6)) and turns.used == {}
    slow = [asyncio.create_task(one("slow", hold=1)) for _ in range(2)]
    await asyncio.sleep(.01)
    with pytest.raises(Refused, match="busy"):
        await one("late")
    await one("other", key="b")             # another key does not wait
    gone = asyncio.create_task(one("gone"))
    await asyncio.sleep(.01)
    for t in (gone, *slow):                 # the browser hung up
        t.cancel()
    await asyncio.gather(gone, *slow, return_exceptions=True)
    assert turns.used == {}
