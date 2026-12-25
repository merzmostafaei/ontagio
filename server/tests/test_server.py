import asyncio
import json
import re
import time

import pytest
from aiohttp.test_utils import TestClient, TestServer

from ontagio import auth, db, keys, mail, rules, signin
from ontagio.app import DOOR, make_app
from ontagio.demo import seed

PW = "a long password 1"
H = {"X-Ontagio": "1"}


def user(con, org, email):
    con.execute("INSERT INTO orgs(slug,name,created) VALUES(?,?,0)", (org, org))
    oid = con.execute("SELECT id FROM orgs WHERE slug=?", (org,)).fetchone()[0]
    con.execute("INSERT INTO users(org_id,email,name,pw,created) VALUES(?,?,?,?,0)", (oid, email, org, auth.hash_password(PW)))
    return oid


async def sign_in(c, door, email, password=PW):
    """Both steps, the way a customer does them: password, link from the e-mail, number."""
    r = await (await c.post("/api/login", json={"email": email, "password": password}, headers=H)).json()
    assert r["step"] == "email"
    await asyncio.gather(*door.sending)
    token = re.search(r"/link#(\S+)", door.mailer.box[-1]["text"]).group(1)
    r = await c.post("/api/link/answer", json={"token": token, "answer": "yes", "number": r["number"]}, headers=H)
    assert r.status == 200
    r = await c.post("/api/login/status", json={}, headers=H)
    assert (await r.json()) == {"signed_in": True}
    return r


@pytest.fixture
async def env():
    con = db.connect(":memory:")
    user(con, "one", "a@one.test")
    user(con, "two", "b@two.test")
    door = signin.SignIn(con, keys.Keys(bytes(32)), mail.MemoryMailer(), "http://ontagio.test")
    server = TestServer(make_app(con, door, background=False))
    clients = []

    async def client(email=None):
        c = TestClient(server)
        await c.start_server()
        clients.append(c)
        if email:
            await sign_in(c, door, email)
        return c
    yield con, client
    for c in clients:
        await c.close()


async def new_agent(c, name="host"):
    r = await c.post("/api/agents", json={"name": name, "platform": "Lab"}, headers=H)
    return await r.json()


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
    r = await sign_in(c, c.server.app[DOOR], "A@one.test ")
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
    aware = time.time() - 3600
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
    assert a["token"] not in json.dumps([tuple(r) for r in con.execute("SELECT * FROM agents")])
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
    con.execute("UPDATE agents SET last_seen=last_seen-999")
    rules.tick(con, 30)
    rules.tick(con, 30)
    s = await state(c)
    assert [(t["rule"], t["stage"]) for t in s["tickets"]] == [("agent_silent", "L2")] and s["score"] == 90
    await send(c, a["token"], [])
    rules.tick(con, 30)
    assert (await state(c))["tickets"][0]["closed_by"] == "rules"
    con.execute("UPDATE events SET ts=ts-31*86400")
    rules.tick(con, 30)
    assert (await state(c))["events"] == []


async def test_service_down_closes_when_it_returns(env):
    _, client = env
    c = await client("a@one.test")
    a = await new_agent(c)
    await send(c, a["token"], [ev(1, "service.down", ip="", service="lab")])
    assert (await state(c))["tickets"][0]["stage"] == "L2"
    await send(c, a["token"], [ev(2, "service.up", ip="", service="lab")])
    assert (await state(c))["tickets"][0]["stage"] == "closed"


async def test_page_and_demo(env):
    con, client = env
    seed(con, 1)
    c = await client("a@one.test")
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
