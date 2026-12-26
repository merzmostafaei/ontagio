import asyncio
import json
import re
import time

import pytest
from aiohttp.test_utils import TestClient, TestServer
from psycopg.errors import RaiseException

from ontagio import auth, config, keys, mail, rules, signin
from ontagio.__main__ import add_user
from ontagio.app import CTX, make_app, tick
from ontagio.demo import seed
from ontagio.web_tools import Ctx
from homes import new_service

PW = "a long password 1"
H = {"X-Ontagio": "1"}


async def sign_in(c, door, email, password=PW):
    """Both steps, the way a customer does them: password, link from the e-mail, number."""
    r = await (await c.post("/api/login", json={"email": email, "password": password}, headers=H)).json()
    assert r["step"] == "email"
    await door.drain()
    token = re.search(r"/link#(\S+)", door.mailer.box[-1]["text"]).group(1)
    r = await c.post("/api/link/answer", json={"token": token, "answer": "yes", "number": r["number"]}, headers=H)
    assert r.status == 200
    r = await c.post("/api/login/status", json={}, headers=H)
    assert (await r.json()) == {"signed_in": True}
    return r


@pytest.fixture
async def env(db, root):
    mailer, k = mail.MemoryMailer(), keys.Keys(bytes(32))
    door = signin.SignIn(db, k, mailer, "http://ontagio.test")
    ctx = Ctx(db, k, config.defaults(), mailer, door)
    await add_user(db, "one", "a@one.test", "one", PW)
    await add_user(db, "two", "b@two.test", "two", PW)
    server = TestServer(make_app(ctx, background=False))
    clients = []

    async def client(email=None):
        c = TestClient(server)
        await c.start_server()
        clients.append(c)
        if email:
            await sign_in(c, door, email)
        return c
    yield root, client
    for c in clients:
        await c.close()
    await door.drain()


async def new_agent(c, name="host"):
    return await new_service(c, name)


def ev(i, kind="ssh.failed", ago=0, ip="203.0.113.9", service="ssh", **data):
    return {"uid": f"event-{i:05d}", "kind": kind, "service": service, "ts": time.time() - ago, "src_ip": ip, "data": data}


async def send(c, token, events, **more):
    return await c.post("/ingest", json={"events": events, **more}, headers={"Authorization": "Bearer " + token})


async def state(c):
    return await (await c.get("/api/state")).json()


async def test_sign_in_and_locks(env):
    con, client = env
    c = await client()
    assert (await c.get("/api/state")).status == 401
    assert (await c.post("/api/login", json={"email": "a@one.test", "password": PW})).status == 403     # no header
    assert (await c.post("/api/login", json={"email": "a@one.test", "password": "wrong"}, headers=H)).status == 401
    r = await c.post("/api/login", json={"email": "A@one.test ", "password": PW}, headers=H)
    assert r.status == 200 and (await c.get("/api/state")).status == 401            # the password alone opens nothing
    r = await sign_in(c, c.server.app[CTX].door, "A@one.test ")
    session = next(v for v in r.headers.getall("Set-Cookie") if v.startswith("ontagio_session="))
    assert "HttpOnly" in session and "SameSite=Strict" in session
    assert (await c.get("/api/state")).status == 200
    assert (await c.post("/api/logout", json={})).status == 403
    assert (await c.post("/api/logout", json={}, headers=H)).status == 200
    assert (await c.get("/api/state")).status == 401


async def test_too_many_wrong_passwords(env):
    _, client = env
    c = await client()
    codes = [(await c.post("/api/login", json={"email": "a@one.test", "password": "x"}, headers=H)).status for _ in range(9)]
    assert codes == [401] * 8 + [429]


async def test_brute_force_makes_one_ticket_and_repeats_are_dropped(env):
    _, client = env
    c = await client("a@one.test")
    a = await new_agent(c)
    events = [ev(i, ago=100 - i) for i in range(9)]
    assert await (await send(c, a["token"], events)).json() == {"stored": 9, "duplicates": 0, "refused": 0}
    assert (await state(c))["tickets"] == []
    assert (await (await send(c, a["token"], events + [ev(10)])).json())["duplicates"] == 9
    await send(c, a["token"], [ev(11)])
    s = await state(c)
    assert [(t["rule"], t["stage"], t["count"]) for t in s["tickets"]] == [("ssh_bruteforce", "L2", 11)]
    assert s["score"] == 95 and s["suspicious"] == 11 and s["sources"] == 1
    await send(c, a["token"], [ev(12, "ssh.accepted")])
    s = await state(c)
    assert {t["rule"]: t["stage"] for t in s["tickets"]}["ssh_success_after_failures"] == "L3"


async def test_slow_failures_are_no_attack(env):
    _, client = env
    c = await client("a@one.test")
    a = await new_agent(c)
    await send(c, a["token"], [ev(i, ago=i * 300) for i in range(30)])
    assert (await state(c))["tickets"] == []


async def test_one_client_never_sees_another(env):
    _, client = env
    a, b = await client("a@one.test"), await client("b@two.test")
    agent = await new_agent(a)
    await send(a, agent["token"], [ev(1, "port.new", port=4444, process="nc")])
    await a.post("/api/tickets/1", json={"action": "breach", "aware_at": time.time()}, headers=H)
    s = await state(b)
    assert s["agents"] == s["tickets"] == s["incidents"] == s["events"] == [] and s["score"] is None
    for url, body in (("/api/tickets/1", {"action": "resolved"}), ("/api/incidents/1", {"action": "approve"}),
                      (f"/api/agents/{agent['id']}/revoke", {})):
        assert (await b.post(url, json=body, headers=H)).status == 404
    assert (await state(a))["incidents"][0]["status"] == "open"


async def test_breach_case(env):
    _, client = env
    c = await client("a@one.test")
    a = await new_agent(c)
    await send(c, a["token"], [ev(1, "port.new", port=4444)])

    async def t(**b):
        r = await c.post("/api/tickets/1", json=b, headers=H)
        return r.status, (await r.json()).get("error")

    async def i(**b):
        r = await c.post("/api/incidents/1", json=b, headers=H)
        return r.status, (await r.json()).get("error")
    assert await t(action="breach") == (400, "bad_aware_at")
    assert await t(action="breach", aware_at=time.time() + 9999) == (400, "bad_aware_at")
    aware = int(time.time()) - 3600             # the database keeps microseconds, a float a little more
    assert (await t(action="breach", aware_at=aware))[0] == 200
    assert await t(action="breach", aware_at=aware) == (400, "already_breach")
    assert await t(action="resolved") == (400, "open_incident")
    case = (await state(c))["incidents"][0]
    assert case["deadline"] == aware + 72 * 3600 and "subjects" in case["missing"] and "dpo" in case["missing"]
    assert await i(action="notified") == (400, "not_approved")
    await i(action="save", fields={"nature": "x", "subjects": "12", "other": "no"})
    await i(action="approve")
    await i(action="save", fields={"nature": "y"})                  # a change needs a new approval
    assert await i(action="notified") == (400, "not_approved")
    await i(action="approve")
    assert (await i(action="notified"))[0] == 200
    assert await i(action="save", fields={}) == (400, "incident_finished")
    assert (await t(action="resolved"))[0] == 200
    s = await state(c)
    assert s["tickets"][0]["stage"] == "closed" and s["tickets"][0]["verdict"] == "breach"
    assert "incident.notified" in [x["action"] for x in s["audit"]]
    case = s["incidents"][0]
    assert case["approved_by"] == s["tickets"][0]["closed_by"] == "a@one.test"
    assert [h["action"] for h in case["history"]] == ["open", "save", "approve", "save", "approve", "notified"] and case["history"][0]["by"] == "a@one.test"


@pytest.mark.parametrize("closed_by", ["person", "rules"])
@pytest.mark.parametrize("end", ["notified", "dismiss"])
async def test_a_closed_ticket_can_still_be_a_breach(env, root, closed_by, end):
    """Closing says nothing about personal data. The ticket stays closed, also because a newer one of the same kind may be open."""
    _, client = env
    c = await client("a@one.test")
    a = await new_agent(c)
    await send(c, a["token"], [ev(1, "port.new", port=4444)])

    async def do(path, **b):
        r = await c.post("/api/" + path, json=b, headers=H)
        return r.status, (await r.json()).get("error")
    if closed_by == "person":
        assert (await do("tickets/1", action="false_positive"))[0] == 200
    else:
        root.execute("UPDATE tickets SET stage='closed',verdict='quiet',closed_at=now()")
    await send(c, a["token"], [ev(2, "port.new", port=4444)])
    before = {t["number"]: t for t in (await state(c))["tickets"]}
    assert before[1]["stage"] == "closed" and before[2]["stage"] != "closed"
    assert await do("tickets/1", action="breach", aware_at=time.time() + 9999) == (400, "bad_aware_at") and await do("tickets/1", action="breach") == (400, "bad_aware_at")
    for other in ("resolved", "risk", "escalate", None):
        assert await do("tickets/1", action=other) == (400, "ticket_closed")
    aware = int(time.time()) - 71 * 3600
    root.execute("UPDATE users SET role='viewer' WHERE email='a@one.test'")
    assert await do("tickets/1", action="breach", aware_at=aware) == (403, "not_allowed")
    root.execute("UPDATE users SET role='customer' WHERE email='a@one.test'")
    assert (await do("tickets/1", action="breach", aware_at=aware))[0] == 200 and await do("tickets/1", action="breach", aware_at=aware) == (400, "already_breach")
    s = await state(c)
    t = next(t for t in s["tickets"] if t["number"] == 1)
    assert (t["stage"], t["verdict"], t["incident"]) == ("closed", "breach", 1) and (t["closed_by"], t["closed_at"]) == (before[1]["closed_by"], before[1]["closed_at"])
    assert root.execute("SELECT details->>'closed_as' FROM audit WHERE action='incident.open'").fetchone() == (before[1]["verdict"],)
    assert s["incidents"][0]["deadline"] == aware + 72 * 3600 and await do("tickets/1", action="resolved") == (400, "ticket_closed")
    assert (await do("incidents/1", action="save", fields={"nature": "x"}))[0] == 200
    if end == "notified":
        assert (await do("incidents/1", action="approve"))[0] == (await do("incidents/1", action="notified"))[0] == 200
    else:
        assert (await do("incidents/1", action="dismiss", reason="It was our own test."))[0] == 200
    s = await state(c)
    t = next(t for t in s["tickets"] if t["number"] == 1)
    assert (t["stage"], t["verdict"], t["closed_by"]) == ("closed", "breach" if end == "notified" else "risk", before[1]["closed_by"])
    assert s["incidents"][0]["status"] == ("notified" if end == "notified" else "dismissed") and next(t for t in s["tickets"] if t["number"] == 2)["stage"] != "closed"


@pytest.mark.parametrize("hours", [1, 100])
@pytest.mark.parametrize("closed", [False, True])
async def test_a_case_dismissed_by_mistake(env, db, hours, closed):
    """It can be opened again: same clock, a new approval, everything in the history, and the ticket says "breach" again."""
    con, client = env
    c, b = await client("a@one.test"), await client("b@two.test")
    a = await new_agent(c)
    await send(c, a["token"], [ev(1, "port.new", port=4444)])
    aware = int(time.time() - hours * 3600)

    async def do(path, who=c, **body):
        r = await who.post("/api/" + path, json=body, headers=H)
        return r.status, (await r.json()).get("error")
    why = "It was a mistake, sorry."
    assert (await do("tickets/1", action="breach", aware_at=aware))[0] == (await do("incidents/1", action="save", fields={"nature": "x"}))[0] == 200
    assert await do("incidents/1", action="reopen", reason=why) == (400, "not_dismissed")
    assert (await do("incidents/1", action="approve"))[0] == (await do("incidents/1", action="dismiss", reason="It was our own test."))[0] == 200
    if closed:
        assert (await do("tickets/1", action="resolved"))[0] == 200
    assert await do("incidents/1", action="reopen", reason=" too short ") == (400, "reason_needed") == await do("incidents/1", action="reopen")
    assert await do("incidents/1", who=b, action="reopen", reason=why) == (404, "not_found")
    await add_user(db, "one", "v@one.test", "v", PW, "viewer")
    assert await do("incidents/1", who=await client("v@one.test"), action="reopen", reason=why) == (403, "not_allowed")
    got = await asyncio.gather(*(do("incidents/1", action="reopen", reason=why) for _ in range(3)))
    assert sorted(got, key=str) == [(200, None), (400, "not_dismissed"), (400, "not_dismissed")]
    s = await state(c)
    case, t = s["incidents"][0], s["tickets"][0]
    assert (case["status"], case["aware_at"], case["deadline"], case["approved_at"], case["approved_by"], case["dismiss_reason"], case["fields"]["nature"]) == (
        "open", aware, aware + 72 * 3600, None, None, "", "x")
    assert (t["stage"], t["verdict"]) == ("closed" if closed else "L3", "breach")
    assert [(h["action"], h["note"]) for h in case["history"]][-2:] == [("dismiss", "It was our own test."), ("reopen", why)]
    assert con.execute("SELECT user_id IS NOT NULL,target FROM audit WHERE action='incident.reopen'").fetchall() == [(True, "incident:1")]
    assert await do("incidents/1", action="notified") == (400, "not_approved")
    if not closed:
        assert await do("tickets/1", action="resolved") == (400, "open_incident")
    assert (await do("incidents/1", action="approve"))[0] == (await do("incidents/1", action="notified"))[0] == 200
    assert await do("incidents/1", action="reopen", reason=why) == (400, "incident_finished")            # what was notified stays notified


async def test_dismissing_needs_a_reason(env):
    _, client = env
    c = await client("a@one.test")
    a = await new_agent(c)
    await send(c, a["token"], [ev(1, "port.new", port=4444)])
    await c.post("/api/tickets/1", json={"action": "breach", "aware_at": time.time()}, headers=H)
    assert (await c.post("/api/incidents/1", json={"action": "dismiss", "reason": "no"}, headers=H)).status == 400
    assert (await c.post("/api/incidents/1", json={"action": "dismiss", "reason": "It was our own test."}, headers=H)).status == 200
    assert (await c.post("/api/tickets/1", json={"action": "breach", "aware_at": time.time()}, headers=H)).status == 400
    assert (await c.post("/api/tickets/1", json={"action": "false_positive"}, headers=H)).status == 200


async def test_agents(env):
    con, client = env
    c = await client("a@one.test")
    a = await new_agent(c)
    assert a["token"] not in str(con.execute("SELECT * FROM agents").fetchall())
    assert (await send(c, "wrong", [])).status == 401
    bad = [ev(1, "rm -rf"), ev(2, ip="<script>"), "text", ev(3, ago=99 * 86400), {**ev(4), "data": {"port": "x"}}, ev(5)]
    assert await (await send(c, a["token"], bad)).json() == {"stored": 1, "duplicates": 0, "refused": 5}
    for snap in ([], {"ports": 5}, {"ports": [{}]}, {"location": {"label": "x", "lat": 999, "lon": 0}}, {"cpu": "x"}):
        assert (await send(c, a["token"], [], snapshot=snap)).status == 400
    assert (await c.post("/ingest", data=b"[" * 100000, headers={"Authorization": "Bearer " + a["token"]})).status == 400
    assert (await send(c, a["token"], [], snapshot={"host": "h", "ports": [{"port": 22}]})).status == 200
    await c.post(f"/api/agents/{a['id']}/revoke", json={}, headers=H)
    assert (await send(c, a["token"], [])).status == 401


async def test_silent_agent_and_old_data(env):
    con, client = env
    c = await client("a@one.test")
    a = await new_agent(c)
    await send(c, a["token"], [ev(1)])
    con.execute("UPDATE agents SET last_seen=last_seen-interval '999 seconds'")
    await tick(c.server.app[CTX], 30)
    await tick(c.server.app[CTX], 30)
    s = await state(c)
    assert [(t["rule"], t["stage"]) for t in s["tickets"]] == [("agent_silent", "L2")] and s["score"] == 90
    await send(c, a["token"], [])
    await tick(c.server.app[CTX], 30)
    s = await state(c)
    assert s["tickets"][0]["stage"] == "L2" and s["soc"]["suggested"] == {"1": "recovered"} and s["score"] == 100          # a person confirms it
    con.execute("UPDATE agents SET last_seen=last_seen-interval '999 seconds'")
    await tick(c.server.app[CTX], 30)
    s = await state(c)
    assert [(t["number"], t["count"]) for t in s["tickets"]] == [(1, 2)] and s["soc"]["suggested"] == {}                   # silent again: the same alert, no longer "over"
    con.execute("UPDATE events SET ts=ts-interval '31 days'")
    await tick(c.server.app[CTX], 30)
    assert (await state(c))["events"] == []


@pytest.mark.parametrize("mark", ["breach", "risk", "escalate"])
@pytest.mark.parametrize("what", ["agent back", "quiet", "agent removed", "service back"])
async def test_a_decision_of_a_person_stays(env, what, mark):
    """Whatever the rules see, and also when the agent is removed: what a person marked is neither closed nor changed, and no second ticket is opened for it."""
    con, client = env
    c = await client("a@one.test")
    a, ctx = await new_agent(c), c.server.app[CTX]
    await send(c, a["token"], {"quiet": [ev(i, "service.error", ip="") for i in range(5)], "service back": [ev(1, "service.down", ip="")]}.get(what, []))
    if what.startswith("agent"):
        con.execute("UPDATE agents SET last_seen=last_seen-interval '999 seconds'")
        await tick(ctx)
    assert (await c.post("/api/tickets/1", json={"action": mark, "aware_at": time.time() - 60}, headers=H)).status == 200
    look = "SELECT number,stage,verdict,closed_at FROM tickets"
    before = con.execute(look).fetchall()
    assert len(before) == 1 and before[0][2] == ("" if mark == "escalate" else mark)
    for _ in range(3):
        await tick(ctx)
    assert con.execute(look).fetchall() == before
    if what == "quiet":
        con.execute("UPDATE tickets SET last_ts=last_ts-interval '25 hours'")
    elif what == "agent removed":
        assert (await c.post(f"/api/agents/{a['id']}/revoke", json={}, headers=H)).status == 200
    else:
        await send(c, a["token"], [ev(9, "service.up", ip="")] if what == "service back" else [])
    await tick(ctx)
    after = con.execute(look).fetchall()
    if (what, mark) == ("agent removed", "escalate"):           # a person removed it, and nobody had decided anything about the ticket
        assert after[0][1:3] == ("closed", "resolved")
    else:
        assert after == before
        assert con.execute("SELECT count(*) FROM audit WHERE action='ticket.close'").fetchone()[0] == 0
    if mark == "breach":
        assert (await state(c))["incidents"][0]["status"] == "open"


async def test_the_database_keeps_the_decision_of_a_person(env, db):
    """0014_decisions.sql: even a mistake in the program cannot do it."""
    con, client = env
    c = await client("a@one.test")
    a = await new_agent(c)
    await send(c, a["token"], [ev(1, "service.down", ip="", service="app")])
    await add_user(db, "one", "v@one.test", "v", PW, "viewer")
    marta, viewer, two = (con.execute("SELECT id FROM users WHERE email=%s", (e,)).fetchone()[0] for e in ("a@one.test", "v@one.test", "b@two.test"))
    for verdict in ("breach", "risk"):
        con.execute("UPDATE tickets SET verdict=%s,stage='L3'", (verdict,))
        for change in ("verdict='resolved'", "verdict=''", "stage='closed'", "stage='closed',verdict='recovered'"):
            for who in ("", viewer, two, 999999):
                with pytest.raises(RaiseException, match="only a person of the company"):
                    async with db.tenant(1) as x:
                        await x.execute("SELECT set_config('app.user_id',%s,true)", (str(who),))
                        await x.execute(f"UPDATE tickets SET {change}")
        async with db.tenant(1) as x:
            await x.execute("UPDATE tickets SET count=count+1")             # news about it are still counted
    async with db.acting({"id": marta, "org_id": 1}) as x:
        await x.execute("UPDATE tickets SET stage='closed',verdict='resolved'")
    async with db.tenant(1) as x:           # the name does not stay on the connection
        assert (await (await x.execute("SELECT current_setting('app.user_id',true) AS u")).fetchone())["u"] in (None, "")


async def test_service_down_is_only_suggested_when_it_returns(env):
    _, client = env
    c = await client("a@one.test")
    a = await new_agent(c)
    await send(c, a["token"], [ev(1, "service.down", ip="", service="app")])
    assert (await state(c))["tickets"][0]["stage"] == "L2"
    await send(c, a["token"], [ev(2, "service.up", ip="", service="app")])
    s = await state(c)
    assert s["tickets"][0]["stage"] == "L2" and s["soc"]["suggested"] == {"1": "recovered"}


async def test_unknown_tokens_do_not_reach_the_database(env, monkeypatch):
    """Invented sessions and keys: a few a minute are looked up. Those who are in, also behind the same address, notice nothing."""
    con, client = env
    c, nobody = await client("a@one.test"), await client()
    app, a = c.server.app, await new_agent(c)
    db, asked, real = app[CTX].db, [], app[CTX].db.door
    monkeypatch.setattr(db, "door", lambda: asked.append(1) or real())

    async def body():
        yield b"{"
        await asyncio.sleep(30)
    async with asyncio.timeout(5):          # no cookie, or an invented one: the answer does not wait for the body
        assert (await nobody.post("/api/layout", data=body(), headers=H)).status == 401 and not asked
        assert (await nobody.post("/api/layout", data=body(), headers=H | {"Cookie": "ontagio_session=invented"})).status == 401 and len(asked) == 1
    for path, headers in (("/api/state", lambda i: {"Cookie": f"ontagio_session=x{i}"}), ("/ingest", lambda i: {"Authorization": f"Bearer ont_x{i}"})):
        asked.clear()
        got = await asyncio.gather(*((nobody.get if path == "/api/state" else nobody.post)(path, headers=headers(i)) for i in range(100)))
        assert {r.status for r in got} == {401, 429} and 55 < len(asked) <= 60
        assert (await c.get("/api/state")).status == 200 and (await send(c, a["token"], [])).status == 200           # they come from the same address
    assert (await sign_in(await client(), app[CTX].door, "b@two.test")).status == 200           # and somebody can still come in
    b = await new_agent(c, "second")
    assert (await send(c, b["token"], [])).status == 200                # a new key works at once
    await c.post(f"/api/agents/{b['id']}/revoke", json={}, headers=H)
    assert (await send(c, b["token"], [])).status == 401
    assert [r.status for r in await asyncio.gather(*(send(c, b["token"], []) for _ in range(80)))] == [401] * 80           # a key that has ended is no guessing


async def test_health_is_cheap_and_true(env, monkeypatch):
    con, client = env
    c = await client()
    db, asked = c.server.app[CTX].db, []
    real = db.door

    def door():
        asked.append(1)
        return real()
    monkeypatch.setattr(db, "door", door)
    assert {r.status for r in await asyncio.gather(*(c.get("/healthz") for _ in range(50)))} == {200} and len(asked) == 1
    db.pulse_at -= 2
    assert (await c.get("/healthz")).status == 200 and len(asked) == 2

    def broken():
        raise OSError("no database")
    monkeypatch.setattr(db, "door", broken)
    db.pulse_at -= 2
    assert {(await c.get("/healthz")).status for _ in range(2)} == {500}
    monkeypatch.setattr(db, "door", door)
    db.pulse_at -= 2
    assert (await c.get("/healthz")).status == 200


async def test_page_and_demo(env):
    _, client = env
    c = await client("a@one.test")
    ctx = c.server.app[CTX]
    async with ctx.db.door() as d:
        me = await signin.user_by_email(d, "a@one.test")
    await seed(ctx.db, me)
    s = await state(c)
    assert {t["rule"] for t in s["tickets"]} >= {"ssh_bruteforce", "sip_bruteforce", "ssh_success_after_failures", "new_port", "service_errors"}
    r = await c.get("/")
    assert r.status == 200 and "script-src 'self'" in r.headers["Content-Security-Policy"]
    assert (await c.get("/static/../server/ontagio/db.py")).status == 404
    assert (await c.get("/healthz")).status == 200


def test_password_cost():
    from conftest import REAL_COST
    assert REAL_COST >= 2**15
    with pytest.raises(ValueError):
        auth.hash_password("short")


async def test_odd_text_is_refused_not_stored(env):
    _, client = env
    c = await client("a@one.test")
    for name in ("a\x00b", "a\ud800"):
        assert (await c.post("/api/services", json={"name": name, "system": "linux", "logs": [{"from": "ssh"}]}, headers=H)).status == 400
    a = await new_agent(c, r"a\u0000b")          # just letters
    assert await (await send(c, a["token"], [ev(1, service="x\x00y\ud800")])).json() == {"stored": 1, "duplicates": 0, "refused": 0}


async def test_many_messages_at_once(env):
    """The same attack reported by parallel requests is one ticket with one number."""
    _, client = env
    c = await client("a@one.test")
    agents = [await new_agent(c, f"h{n}") for n in range(3)]
    batch = [ev(i, ago=1) for i in range(12)]
    rs = await asyncio.gather(*(send(c, a["token"], batch) for a in agents for _ in range(4)))
    assert [r.status for r in rs] == [200] * 12
    s = await state(c)
    assert sorted(t["number"] for t in s["tickets"]) == [1, 2, 3] and {t["count"] for t in s["tickets"]} == {12} and s["suspicious"] == 36


async def test_ticket_news_after_saving(env):
    con, client = env
    c = await client("a@one.test")
    db, heard = c.server.app[CTX].db, []

    async def listener(org):
        heard.append((org, con.execute("SELECT count(*) FROM tickets").fetchone()[0]))      # another connection sees it already
    db.on_ticket.append(listener)
    a = await new_agent(c)
    await send(c, a["token"], [ev(1, "ssh.accepted")])
    await db.settle()
    assert heard == []
    await send(c, a["token"], [ev(2, "port.new", port=4444)])
    await db.settle()
    assert heard == [(1, 1)]


async def test_a_feature_module_is_plugged_in(db, root, monkeypatch):
    """The contract that later parts build on (features.py)."""
    from types import SimpleNamespace

    from ontagio import features
    from ontagio.web_tools import USER, answer
    ticks = []

    def setup(app, ctx):
        async def hello(request):
            return answer({"org": request[USER]["org_id"], "limit": ctx.cfg["thing"]["limit"]})
        app.router.add_get("/api/thing", hello)

    async def tick_(ctx):
        ticks.append(ctx)
        raise RuntimeError("one part must not stop the others")

    async def state_(ctx, con, user):
        return {"tickets": (await (await con.execute("SELECT count(*) AS n FROM tickets")).fetchone())["n"]}
    monkeypatch.setitem(features.ALL, "thing", SimpleNamespace(DEFAULTS={"limit": 3}, setup=setup, tick=tick_, state=state_))
    k, mailer = keys.Keys(bytes(32)), mail.MemoryMailer()
    door = signin.SignIn(db, k, mailer, "http://ontagio.test")
    ctx = Ctx(db, k, config.defaults(), mailer, door)
    await add_user(db, "one", "a@one.test", "one", PW)
    c = TestClient(TestServer(make_app(ctx, background=False)))
    await c.start_server()
    try:
        assert (await c.get("/api/thing")).status == 401
        await sign_in(c, door, "a@one.test")
        assert await (await c.get("/api/thing")).json() == {"org": 1, "limit": 3}
        assert (await state(c))["thing"] == {"tickets": 0}
        await tick(ctx)
        assert ticks == [ctx]
    finally:
        await c.close()
