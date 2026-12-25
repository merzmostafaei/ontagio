"""One busy company must not stop the others: how many connections it may hold or wait with."""
import asyncio
import time
from unittest.mock import ANY

import pytest

from ontagio import ingest, people, signin
from ontagio.app import tick
from ontagio.db import Turns
from ontagio.errors import Refused
from test_people import MARTA, Crew, w          # noqa: F401
from test_signin import PW, app_code

SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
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


async def flood(c, token, tag, stop, seen):
    """One of several programs that send big messages without a pause."""
    i = 0
    while not stop.is_set():
        i += 1
        r = await c.post("/ingest", json={"events": events(f"{tag}x{i:03d}")}, headers={"Authorization": "Bearer " + token})
        seen.append(r.status)
        await asyncio.sleep(.02)


@pytest.mark.parametrize("program", ["console", "staff"])
async def test_who_floods_can_be_deactivated(w, program):           # noqa: F811
    """Ana made an agent key, keeps four big messages running and sends invitations; she is deactivated at the first try."""
    marta, ana, two = await w.person(MARTA), await w.person("ana@one.test"), await w.person("b@two.test")
    n = w.id["ana@one.test"]
    if program == "staff":
        w.con.execute("UPDATE users SET totp=%s,totp_step=0 WHERE email='s@staff.test'", (w.keys.seal(SECRET, w.id["s@staff.test"]),))
        admin = await w.staff_browser()
        await w.start(admin, "s@staff.test")
        assert (await w.post(admin, "login/verify", code=app_code(SECRET)))[1] == {"signed_in": True}
        w.con.execute("UPDATE users SET totp_step=0 WHERE email='s@staff.test'")
    token = (await w.post(ana, "agents", name="mine", platform="x"))[1]["token"]
    stop, seen = asyncio.Event(), []
    jobs = [asyncio.create_task(flood(ana, token, f"flood{k}", stop, seen)) for k in range(4)]
    jobs += [asyncio.create_task(w.post(ana, "people", name="n", email=f"z{i}@one.test", role="viewer", password=PW)) for i in range(12)]
    try:
        await asyncio.sleep(1)
        t = time.monotonic()
        if program == "staff":
            r = await w.post(admin, f"admin/users/{n}/deactivate", password=PW, code=app_code(SECRET), typed=f"deactivate user {n}")
        else:
            r = await w.post(marta, f"people/{n}/deactivate", password=PW)
        assert r[0] == 200 and time.monotonic() - t < 8, (r, time.monotonic() - t)
        await quick(w, two)
        assert not await w.inside(ana)
        if program == "console":
            t = time.monotonic()
            assert (await w.post(marta, "agents/1/revoke"))[0] == 200 and time.monotonic() - t < 4
            assert (await ana.post("/ingest", json={"events": []}, headers={"Authorization": "Bearer " + token})).status == 401
    finally:
        stop.set()
        await asyncio.gather(*jobs)
    assert set(seen) <= {200, 401, 503} and not w.db.messages.used


async def test_a_message_cut_in_the_middle(w, monkeypatch):         # noqa: F811
    """The agent is revoked, or the company is busy, between two parts. What was stored stays, and sending all of it again counts nothing twice."""
    c = await w.person(MARTA)
    token = (await w.post(c, "agents", name="a", platform="x"))[1]["token"]
    now, head = time.time(), {"Authorization": "Bearer " + token}
    body = {"events": [{"uid": f"message-{i:04d}", "kind": "ssh.failed", "service": "ssh", "ts": now - 400 + i, "src_ip": "203.0.113.9", "data": {}} for i in range(250)], "version": "7", "snapshot": {"host": "h"}}
    real, parts = ingest._store, []

    async def store(con, *a):
        parts.append(1)
        if len(parts) == 3:
            raise Refused("busy", 503)
        return await real(con, *a)
    monkeypatch.setattr(ingest, "_store", store)
    r = await c.post("/ingest", json=body, headers=head)
    assert (r.status, await r.json()) == (503, {"error": "busy"}) and w.n("events") == 200
    ticket = "SELECT number,count,first_ts,last_ts,data->>'src_ip' FROM tickets"
    assert [x[1] for x in w.con.execute(ticket).fetchall()] == [200]
    monkeypatch.setattr(ingest, "_store", real)
    r = await c.post("/ingest", json=body, headers=head)
    assert await r.json() == {"stored": 50, "duplicates": 200, "refused": 0}
    assert await (await c.post("/ingest", json=body, headers=head)).json() == {"stored": 0, "duplicates": 250, "refused": 0}
    whole = w.con.execute(ticket).fetchall()
    assert [x[1] for x in whole] == [250]                    # as with one message in one piece
    assert w.con.execute("SELECT version,snapshot->>'host',last_seen IS NOT NULL FROM agents").fetchone() == ("7", "h", True)
    # now the revocation comes between the first part and the second
    async def revoked(con, *a):
        n = await real(con, *a)
        cut.append(asyncio.create_task(w.post(c, "agents/1/revoke")))
        await asyncio.sleep(.3)             # it stands in line for the lock that this part holds
        return n
    cut = []
    monkeypatch.setattr(ingest, "_store", revoked)
    body["events"] = events("again", 300)
    r = await c.post("/ingest", json=body, headers=head)
    assert (r.status, await r.json()) == (401, {"error": "unknown_agent"}) and len(cut) == 1 and (await cut[0])[0] == 200
    assert w.n("events") == 350 and not w.db.messages.used


async def test_waiting_messages_take_little_memory(w, monkeypatch, caplog):         # noqa: F811
    """Many big messages at once while the company is busy: a few wait, unread, and the others hear it at once. Also a full server, and a slow sender."""
    c, two = await w.person(MARTA), await w.person("b@two.test")
    mine, other = [{"Authorization": "Bearer " + (await w.post(x, "agents", name="a", platform="x"))[1]["token"]} for x in (c, two)]
    raw, read, real = b'{"events":[],"x":[' + b",".join([b"[]"] * 170000) + b"]}", [], ingest.read
    monkeypatch.setattr(ingest, "read", lambda body: read.append(1) or real(body))
    w.con.execute(LOCK, (1,))
    try:
        jobs = {asyncio.create_task(c.post("/ingest", data=raw, headers=mine)) for _ in range(40)}
        t, done = time.monotonic(), set()
        while len(done) < 28 and time.monotonic() - t < 5:
            done, _ = await asyncio.wait(jobs, timeout=.05)
        assert [j.result().status for j in done] == [503] * 28 and len(read) == 1
        assert (await two.post("/ingest", json={"events": []}, headers=other)).status == 200            # another company has its own places
    finally:
        w.con.execute(FREE, (1,))
    assert [r.status for r in await asyncio.gather(*jobs - done)] == [200] * 12 and len(read) == 13
    monkeypatch.setattr(w.db.all_bodies, "most", 1)
    assert "places for messages" not in caplog.text
    monkeypatch.setattr(w.db, "full_said", -60)
    async with w.db.bodies.take(1), w.db.all_bodies.take(None):          # the server is full
        for _ in range(2):
            assert (await two.post("/ingest", json={"events": []}, headers=other)).status == 503
    assert [m.getMessage() for m in caplog.records if "places for messages" in m.getMessage()] == ["all 1 places for messages of agents are taken; most by company 1 (1)"]

    async def slow():
        yield b'{"events":'
        await asyncio.sleep(1)
        yield b"[]}"
    monkeypatch.setattr(ingest, "BODY_SECONDS", .2)
    assert (await c.post("/ingest", data=slow(), headers=mine)).status == 503 and len(read) == 13
    assert w.db.bodies.used == w.db.all_bodies.used == w.db.messages.used == {}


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
    assert w.db.companies.used == w.db.asking.used == w.db.leaving.used == w.db.locking.used == {} and not w.db.inside


async def test_nobody_fills_the_place_for_deactivations(w):         # noqa: F811
    """Ana asks again and again to deactivate somebody who does not exist, so that Marta cannot deactivate her."""
    marta, ana, vera = await w.person(MARTA), await w.person("ana@one.test"), w.id["vera@one.test"]
    assert (await w.post(marta, f"people/{vera}/deactivate", password=PW))[0] == 200
    w.con.execute(LOCK, (1,))
    order, a, m = [], w.id["ana@one.test"], w.id[MARTA]
    try:
        t = time.monotonic()
        for n, answer in ((999999, (404, ANY)), (w.id["b@two.test"], (404, ANY)), (vera, (400, {"error": "already_deactivated"}))):         # nobody, another company's, already gone
            assert await asyncio.gather(*(w.post(ana, f"people/{n}/deactivate", password=PW) for _ in range(20))) == [answer] * 20
        assert time.monotonic() - t < 5 and not w.db.asking.used             # none of them asked for the lock

        async def ask(who):
            async with w.db.company_door(1, True, who):
                order.append(who)
        jobs = [asyncio.create_task(ask(who)) for who in [a] * 20 + [m] + list(range(1000, 1010))]
        await asyncio.sleep(.3)
        assert w.db.leaving.used[1, True][1] == 12 and w.db.locking.used[None][1] == 1          # one of each person; and one company is one in the common line
    finally:
        w.con.execute(FREE, (1,))
    await asyncio.gather(*jobs)
    assert order[:2] == [a, m] and order.count(a) == 20          # only one of Ana's twenty was before Marta
    assert w.db.asking.used == w.db.leaving.used == w.db.locking.used == {}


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


@pytest.mark.parametrize("kind", ["signin_denied", "second_factor_guessing"])
async def test_a_ticket_waits_for_a_busy_company(w, monkeypatch, caplog, kind):            # noqa: F811
    x, ana = await w.browser(), w.id["ana@one.test"]
    _, r = await w.start(x, "ana@one.test")
    token = await w.token()
    monkeypatch.setattr(w.db.companies, "wait", .1)
    monkeypatch.setattr(signin, "TICKET_GAPS", (0, .2, .2, .2, 60))
    go = asyncio.Event()

    async def hold():
        async with w.db.tenant(1):
            await go.wait()

    async def cause():
        if kind == "signin_denied":
            assert await w.post(x, "link/answer", token=token, answer="no") == (200, {"done": "no"})        # the answer does not wait
        else:
            w.door.tickets.add(w.door.background(w.door._guessing({"id": ana, "org_id": 1})))

    def tickets():
        return w.n("tickets", "rule=%s", kind)
    held = [asyncio.create_task(hold()) for _ in range(3)]
    await asyncio.sleep(.05)
    await cause()
    await asyncio.sleep(.3)
    assert tickets() == 0 and w.door.tickets
    go.set()
    await asyncio.gather(*held, *w.door.tickets)
    assert tickets() == 1 and not w.door.tickets and "was not opened" not in caplog.text
    # the program stops while the company is still busy: a line in the log, nobody's name, and no long wait
    w.con.execute("DELETE FROM tickets")
    go.clear()
    monkeypatch.setattr(signin, "TICKET_GAPS", (0, 60))
    held = [asyncio.create_task(hold()) for _ in range(3)]
    await asyncio.sleep(.05)
    w.door.tickets.add(w.door.background(w.door.ticket({"id": ana, "org_id": 1}, kind, "k", 1)))
    await asyncio.sleep(.2)
    t = time.monotonic()
    await w.door.close()
    assert time.monotonic() - t < 2 and tickets() == 0
    assert [m.getMessage() for m in caplog.records if "was not opened" in m.getMessage()] == [f"company 1: the ticket {kind} was not opened (Refused); the sign-in log has the line"]
    # it stops after the company is free again: the last try opens it
    w.door.closing.clear()
    w.door.tickets.add(w.door.background(w.door.ticket({"id": ana, "org_id": 1}, kind, "k", 1)))
    await asyncio.sleep(.2)
    go.set()
    await asyncio.gather(*held)
    await w.door.close()
    assert tickets() == 1


async def test_a_busy_company_uses_up_no_code(w):           # noqa: F811
    """The console with a recovery code, the staff app with a code from the app: 'busy' first, and the same code works afterwards."""
    marta, vera = await w.person(MARTA), w.id["vera@one.test"]
    _, codes = await w.switch_app_on(marta)
    boss = w.id["s@staff.test"]
    w.con.execute("UPDATE users SET totp=%s,totp_step=0 WHERE id=%s", (w.keys.seal(SECRET, boss), boss))
    admin = await w.staff_browser()
    await w.start(admin, "s@staff.test")
    assert (await w.post(admin, "login/verify", code=app_code(SECRET)))[1] == {"signed_in": True}
    w.con.execute("UPDATE users SET totp_step=0 WHERE id=%s", (boss,))
    for client, path, body, code in (
            (marta, "people", {"name": "n", "email": "q@one.test", "role": "viewer"}, codes[0]), (marta, f"people/{vera}/deactivate", {}, codes[1]),
            (admin, f"admin/companies/1/assign/{boss}", {}, app_code(SECRET)), (admin, f"admin/users/{w.id['ana@one.test']}/deactivate", {"typed": f"deactivate user {w.id['ana@one.test']}"}, None)):
        if code is None:
            w.con.execute("UPDATE users SET totp_step=0 WHERE id=%s", (boss,))
            code = app_code(SECRET)
        used = "SELECT count(*) FROM recovery_codes WHERE used IS NOT NULL UNION ALL SELECT totp_step FROM users WHERE id=%s"
        before = w.con.execute(used, (boss,)).fetchall()
        w.con.execute(LOCK, (1,))
        try:
            assert await w.post(client, path, **body, password=PW, code=code) == (503, {"error": "busy"}), path
        finally:
            w.con.execute(FREE, (1,))
        assert w.con.execute(used, (boss,)).fetchall() == before, path
        if client is admin:                 # half a minute may have passed
            code = app_code(SECRET)
        assert await w.post(client, path, **body, password=PW, code=code) == (200, ANY), path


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
