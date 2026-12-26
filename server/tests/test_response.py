"""The response console: every rule of asking and approving, and the proof that nothing is ever carried out."""
import ast
import asyncio
import re
import shlex
import sys
import time
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

from ontagio import response, signin, totp
from ontagio.__main__ import add_user
from ontagio.db import rows
from ontagio.errors import Refused
from homes import new_service
from test_signin import PW, World

SRC = Path(response.__file__).parent
SERVICES = ["asterisk", "nginx", "wg-quick@wg0", "x; rm -rf /", "$(reboot)", "--now", "a\u2028b"]
GOOD = {"block_address": {"address": "203.0.113.9"}, "end_sessions": {"user": "deploy"}, "restart_service": {"service": "asterisk"},
        "isolate_server": {"keep": "198.51.100.7"}, "rotate_key": dict(key="ssh_host")}


class Room(World):
    """Company One: two customers and a viewer. Company Two: one customer. Each with a server and an open ticket #1."""
    async def ready(self):
        self.id = {}
        for org, mail, role in (("One", "a@one.test", "customer"), ("One", "a2@one.test", "customer"), ("One", "v@one.test", "viewer"), ("Two", "b@two.test", "customer")):
            u = await add_user(self.db, org, mail, mail, PW, role)
            self.id[mail] = (u["org_id"], u["id"])
        self.agent = {}
        for mail in ("a@one.test", "b@two.test"):
            org, me = self.id[mail]
            snap = {"services": [{"name": s, "up": True} for s in SERVICES], "ports": [{"port": 2222, "proto": "tcp", "process": "sshd", "public": True}]}
            self.agent[mail] = self.con.execute("INSERT INTO agents(org_id,name,platform,token,snapshot,last_seen) VALUES(%s,'host-1','x',%s,%s,now()) RETURNING id", (org, mail, Jsonb(snap))).fetchone()[0]
            self.con.execute("INSERT INTO tickets(org_id,agent_id,number,rule,dedupe,severity,stage,count,first_ts,last_ts,data) VALUES(%s,%s,1,'ssh_bruteforce','d','medium','L2',1,now(),now(),'{}')", (org, self.agent[mail]))
        return self

    async def person(self, mail):
        c = await self.enter(await self.browser(), mail)
        c.mail = mail
        return c

    async def ask(self, c, action="block_address", params=None, ticket=1, agent=None, **more):
        agent = agent or self.agent.get(c.mail) or self.agent["a@one.test"]
        return await self.post(c, f"tickets/{ticket}/responses", action=action, agent=agent, params=GOOD.get(action) if params is None else params, **more)

    async def asked(self, c, *a, **k):
        status, r = await self.ask(c, *a, **k)
        assert status == 200, r
        return await self.see(c, r["number"])

    async def see(self, c, n):
        return await (await c.get(f"/api/responses/{n}")).json()

    async def decide(self, c, r, decision="approve", password=PW, **more):
        return await self.post(c, f"responses/{r['number']}", **({"decision": decision, "hash": r["hash"], "password": password} | more))

    def table(self):
        return self.con.execute("SELECT number,status,requested_by,decided_by,self_approved FROM responses ORDER BY id").fetchall()

    def steps(self):
        return self.con.execute("SELECT step,user_id FROM response_history ORDER BY id").fetchall()

    def audit(self):
        return self.con.execute("SELECT action,target,actor,user_id FROM audit WHERE action LIKE 'response.%' ORDER BY id").fetchall()


@pytest.fixture
async def w(db, root):
    room = await Room(db, root).ready()
    yield room
    for c in room.clients:
        await c.close()
    await room.door.drain()


# --- the way it should go

async def test_ask_look_approve(w):
    a, b = await w.person("a@one.test"), await w.person("a2@one.test")
    r = await w.asked(a)
    assert r["status"] == "waiting" and r["ticket"] == 1 and r["mine"] and 29 * 60 < r["expires"] - r["created"] < 30 * 60 + 5
    assert "203.0.113.9" in r["preview"]["es"]["what"] and "host-1" in r["preview"]["en"]["what"] and any("203.0.113.9 drop" in c for c in r["preview"]["commands"])
    assert await w.decide(b, r) == (200, {"status": "simulated"})
    seen = await w.see(a, 1)
    assert (seen["status"], seen["requester"], seen["decider"], seen["self_approved"]) == ("simulated", "a@one.test", "a2@one.test", False)
    one, two = w.id["a@one.test"][1], w.id["a2@one.test"][1]
    assert w.table() == [(1, "simulated", one, two, False)] and w.steps() == [("request", one), ("approve", two)]
    assert w.audit() == [("response.request", "response:1", "user", one), ("response.approve", "response:1", "user", two)]
    r = await w.asked(a, "restart_service")
    assert await w.decide(b, r, "refuse") == (200, {"status": "refused"})
    assert w.steps()[-1] == ("refuse", two) and w.audit()[-1][0] == "response.refuse"


@pytest.mark.parametrize("action", GOOD)
async def test_every_action_says_everything_in_both_languages(w, action):
    a = await w.person("a@one.test")
    r = await w.asked(a, action)
    texts = await (await a.get("/api/responses/catalogue")).json()
    for lang in ("es", "en"):
        p = r["preview"][lang]
        assert all(len(p[k]) > 20 for k in ("what", "effect", "risk", "undo")) and p["steps"] is not None and texts[action][lang]["name"]
        assert p["effect"] == texts[action][lang]["effect"]
    assert r["preview"]["es"]["what"] != r["preview"]["en"]["what"] and r["preview"]["commands"]


async def test_agent_key_has_steps_and_no_commands(w):
    r = await w.asked(await w.person("a@one.test"), "rotate_key", {"key": "agent"})
    assert r["preview"]["commands"] == [] and len(r["preview"]["es"]["steps"]) == len(r["preview"]["en"]["steps"]) == 3


async def test_isolation_keeps_the_way_in_and_undoes_itself(w):
    a = await w.person("a@one.test")
    cmds = (await w.asked(a, "isolate_server"))["preview"]["commands"]
    assert "--on-active=15min" in cmds[0]
    allow, drop = next(i for i, c in enumerate(cmds) if "saddr 198.51.100.7 tcp dport 2222 accept" in c), next(i for i, c in enumerate(cmds) if c.endswith(" drop"))
    assert 0 < allow < drop
    v6 = (await w.asked(a, "isolate_server", {"keep": "fd00::5"}))["preview"]["commands"]
    assert any("ip6 saddr fd00::5" in c for c in v6) and sum("nd-neighbor-solicit" in c for c in v6) == 2


# --- who may

async def test_four_eyes(w):
    a, b = await w.person("a@one.test"), await w.person("a2@one.test")
    r = await w.asked(a)
    assert await w.decide(a, r) == (403, {"error": "own_request"}) and w.table()[0][1] == "waiting"
    assert (await w.decide(a, r, "refuse"))[0] == 200                       # taking one's own request back is always safe
    # the other one leaves: what needed a second person still does, and cannot be made to need none
    r = await w.asked(a)
    w.con.execute("UPDATE users SET deactivated_at=now() WHERE email='a2@one.test'")
    assert (await w.decide(b, r))[0] == 401
    assert await w.decide(a, r) == (403, {"error": "own_request"}) and (await w.see(a, 2))["needs_second"] is True
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        async with w.db.tenant(1) as con:
            await con.execute("UPDATE responses SET needs_second=false WHERE number=2")
    assert (await w.decide(a, r, "refuse"))[0] == 200
    # a request made when there is nobody else: allowed, and it is marked
    assert (await w.decide(a, await w.asked(a)))[0] == 200
    assert w.table()[2][1] == "simulated" and w.table()[2][4] is True
    with pytest.raises(psycopg.errors.CheckViolation):                      # the mark cannot be left out
        w.con.execute("INSERT INTO responses(org_id,number,ticket_id,agent_id,action,params,preview,hash,requested_by,expires,status,decided_by,self_approved) "
                      "SELECT org_id,99,ticket_id,agent_id,action,params,preview,hash,requested_by,expires,'simulated',requested_by,false FROM responses WHERE number=2")


async def test_a_viewer_only_looks(w):
    a, v, b = await w.person("a@one.test"), await w.person("v@one.test"), await w.person("a2@one.test")
    assert await w.ask(v) == (403, {"error": "not_allowed"})
    r = await w.asked(a)
    assert (await w.see(v, 1))["status"] == "waiting"
    for d in ("approve", "refuse"):
        assert await w.decide(v, r, d) == (403, {"error": "not_allowed"})
    s = (await (await v.get("/api/state")).json())["response"]
    assert s["may"] is False and len(s["requests"]) == 1
    # a viewer is no second pair of eyes
    w.con.execute("UPDATE users SET deactivated_at=now() WHERE email='a2@one.test'")
    assert (await (await a.get("/api/state")).json())["response"]["alone"] is True
    # the right is looked up at the moment of the decision, not at sign-in
    w.con.execute("UPDATE users SET role='viewer' WHERE email='a@one.test'")
    assert (await w.decide(a, r))[0] == 403


async def test_two_companies(w):
    a, b = await w.person("a@one.test"), await w.person("b@two.test")
    r = await w.asked(a)
    assert (await b.get("/api/responses/1")).status == 404 and (await w.decide(b, r))[0] == 404 and (await w.decide(b, r, "refuse"))[0] == 404
    assert (await (await b.get("/api/state")).json())["response"]["requests"] == []
    w.con.execute("UPDATE tickets SET number=7 WHERE org_id=%s", (w.id["a@one.test"][0],))
    assert await w.ask(b, ticket=7) == (404, {"error": "not_found"})                                        # the ticket of another company
    assert await w.ask(b, agent=w.agent["a@one.test"]) == (400, {"error": "server_unknown"})                # and its server
    assert len(w.table()) == 1
    # the same in the database itself
    async with w.db.tenant(w.id["b@two.test"][0]) as con:
        assert await rows(con, "SELECT * FROM responses") == [] and await rows(con, "SELECT * FROM response_history") == []
        assert (await con.execute("UPDATE responses SET status='expired'")).rowcount == 0
    async with w.db.app.connection() as con:
        assert await rows(con, "SELECT * FROM responses") == []
    # each company counts from 1
    assert (await w.asked(b))["number"] == 1


async def test_only_a_signed_in_person(w):
    c = await w.browser()
    w.con.execute("UPDATE agents SET token=%s WHERE org_id=%s", (response.hashlib.sha256(b"ont_x").hexdigest(), w.id["a@one.test"][0]))
    for headers in ({"X-Ontagio": "1"}, {"X-Ontagio": "1", "Authorization": "Bearer ont_x"}):
        for method, path in (("POST", "/api/tickets/1/responses"), ("POST", "/api/responses/1"), ("GET", "/api/responses/1"), ("GET", "/api/responses/catalogue")):
            assert (await c.request(method, path, headers=headers, **({"json": {}} if method == "POST" else {}))).status == 401
    a = await w.person("a@one.test")
    assert (await a.post("/api/tickets/1/responses", json={})).status == 403                # another site cannot send it
    # the table wants the number of a person, for the request and for the decision
    org = w.id["a@one.test"][0]
    await w.asked(a)
    for sql in ("INSERT INTO responses(org_id,number,ticket_id,agent_id,action,params,preview,hash,expires) SELECT org_id,50,ticket_id,agent_id,action,params,preview,hash,expires FROM responses",
                "UPDATE responses SET status='simulated'", "INSERT INTO response_history(org_id,response_id,step,hash) SELECT org_id,id,'approve','x' FROM responses",
                "UPDATE responses SET status='executed'"):
        with pytest.raises(psycopg.errors.IntegrityError):
            async with w.db.tenant(org) as con:
                await con.execute(sql)
    # no other part of the program knows these tables or functions
    for f in SRC.glob("*.py"):
        if f.name not in ("response.py", "features.py"):
            assert not re.search(r"\bresponses\b|response_history|request_action|import .*\bresponse\b", f.read_text()), f.name


# --- the second step

async def test_wrong_password_and_wrong_app_code_are_counted(w):
    a, b = await w.person("a@one.test"), await w.person("a2@one.test")
    r = await w.asked(a)
    assert await w.decide(b, r, password="wrong") == (400, {"error": "bad_password"}) and await w.decide(b, r, password=None) == (400, {"error": "bad_password"})
    assert w.actions().count("confirm.failed") == 2 and w.table()[0][1] == "waiting"
    secret, me = totp.new_secret(), w.id["a2@one.test"][1]
    w.con.execute("UPDATE users SET totp=%s WHERE id=%s", (w.keys.seal(secret, me), me))
    assert await w.decide(b, r) == (400, {"error": "wrong_code"}) and await w.decide(b, r, code="000") == (400, {"error": "wrong_code"})
    assert w.actions().count("second.failed") == 2 and w.table()[0][1] == "waiting"
    code = totp.code_at(secret, int(time.time() // totp.STEP))
    assert (await w.decide(b, r, code=code))[0] == 200
    again = await w.asked(a)
    assert await w.decide(b, again, code=code) == (400, {"error": "wrong_code"})             # a code works once
    for _ in range(signin.FAILS - 3):
        await w.decide(b, again, code="000")
    assert await w.decide(b, again, code=totp.code_at(secret, int(time.time() // totp.STEP) + 1)) == (429, {"error": "too_many"})


async def test_many_wrong_passwords_stop_it(w):
    a, b = await w.person("a@one.test"), await w.person("a2@one.test")
    r = await w.asked(a)
    for _ in range(8):
        assert (await w.decide(b, r, password="wrong"))[0] == 400
    assert await w.decide(b, r) == (429, {"error": "too_many"}) and w.table()[0][1] == "waiting"


async def test_decided_once(w):
    a, b = await w.person("a@one.test"), await w.person("a2@one.test")
    r = await w.asked(a)
    got = [x[0] for x in await asyncio.gather(*(w.decide(b, r, d) for d in ("approve", "refuse", "approve", "refuse", "approve", "approve")))]
    assert got.count(200) == 1 and set(got) == {200, 400}
    assert len(w.steps()) == 2 and len(w.audit()) == 2
    for d in ("approve", "refuse"):                                                         # the same message again
        assert await w.decide(b, r, d) == (400, {"error": "already_decided"})
    second = await w.asked(a)                                                               # and it is no good for another request
    assert second["hash"] != r["hash"]
    assert await w.decide(b, second, hash=r["hash"]) == (400, {"error": "request_changed"})
    with pytest.raises(psycopg.Error, match="already decided"):
        w.con.execute("UPDATE responses SET status='waiting',decided_by=NULL,self_approved=false WHERE number=1")


async def test_simultaneous_decisions_without_the_password_step(w):
    """The password check is slow and could hide a race, so the last step alone is tried many times at once."""
    r = await w.asked(await w.person("a@one.test"))
    org, me = w.id["a2@one.test"]

    async def go(n):
        async with w.db.tenant(org) as con:
            return await response.decide(con, {"org_id": org, "id": me}, 1, {"decision": ("approve", "refuse")[n % 2], "hash": r["hash"]}, own=[], ip="")
    done = await asyncio.gather(*(go(n) for n in range(12)), return_exceptions=True)
    assert sum(isinstance(d, dict) for d in done) == 1 and sum(isinstance(d, Refused) and str(d) == "already_decided" for d in done) == 11
    assert len(w.steps()) == 2


async def test_expiry(w):
    a, b = await w.person("a@one.test"), await w.person("a2@one.test")
    r1, r2 = await w.asked(a), await w.asked(a, "end_sessions")
    past = lambda n: w.con.execute("UPDATE responses SET expires=now()-interval '1 second' WHERE number=%s", (n,))           # noqa: E731
    past(1)
    assert (await w.see(a, 1))["status"] == "expired"                                       # shown as such at once
    for d in ("approve", "refuse", "approve"):
        assert await w.decide(b, r1, d) == (400, {"error": "request_expired"})
    assert w.table()[0][1] == "expired" and w.steps()[-1] == ("expire", None) and w.audit()[-1] == ("response.expire", "response:1", "rules", None)
    past(2)
    await response.tick(w.ctx)
    await response.tick(w.ctx)
    assert w.table()[1][1] == "expired" and [s for s, _ in w.steps()].count("expire") == 2
    assert await w.decide(b, r2) == (400, {"error": "request_expired"})
    # it runs out between the two looks at it, while the password is being typed
    r3 = await w.asked(a)
    past(3)
    org, me = w.id["a2@one.test"]
    with pytest.raises(Refused, match="request_expired"):
        async with w.db.tenant(org) as con:
            await response.decide(con, {"org_id": org, "id": me}, 3, {"decision": "approve", "hash": r3["hash"]}, own=[], ip="")


async def test_a_changed_request_cannot_be_approved(w):
    a, b = await w.person("a@one.test"), await w.person("a2@one.test")
    changes = ("params='{\"address\":\"198.51.100.1\"}'", "preview=jsonb_set(preview,'{commands,0}','\"reboot\"')", "expires=expires+interval '1 day'", "action='end_sessions'",
               f"requested_by={w.id['a2@one.test'][1]}")
    for n, change in enumerate(changes, 1):
        r = await w.asked(a)
        w.con.execute(f"UPDATE responses SET {change} WHERE number={n}")
        assert await w.decide(b, r) == (400, {"error": "request_changed"}), change
    r = await w.asked(a)
    for bad in ("", None, 0, True, [], r["hash"].upper(), r["hash"][:-1]):
        assert await w.decide(b, r, hash=bad) == (400, {"error": "request_changed"})
    # the server changed: what would be done now is not what was shown
    r = await w.asked(a, "isolate_server")
    w.con.execute("UPDATE agents SET snapshot=jsonb_set(snapshot,'{ports,0,port}','22')")
    assert await w.decide(b, r) == (400, {"error": "request_changed"})
    r = await w.asked(a, "restart_service")
    w.con.execute("UPDATE agents SET snapshot='{}'")
    assert await w.decide(b, r) == (400, {"error": "service_unknown"})
    r = await w.asked(a)
    w.con.execute("UPDATE agents SET revoked=now()")
    assert await w.decide(b, r) == (400, {"error": "server_unknown"})
    assert (await w.decide(b, r, "refuse"))[0] == 200                                       # refusing is still possible
    assert "simulated" not in [t[1] for t in w.table()]


async def test_closed_ticket(w):
    a, b = await w.person("a@one.test"), await w.person("a2@one.test")
    r = await w.asked(a)
    assert (await w.post(a, "tickets/1", action="resolved"))[0] == 200
    assert await w.decide(b, r) == (400, {"error": "ticket_closed"}) and await w.ask(a) == (400, {"error": "ticket_closed"})
    assert (await w.decide(b, r, "refuse"))[0] == 200


async def test_not_too_many_waiting(w):
    a = await w.person("a@one.test")
    for _ in range(response.MAX_WAITING):
        await w.asked(a)
    assert await w.ask(a) == (400, {"error": "too_many_waiting"})
    w.con.execute("UPDATE responses SET expires=now()-interval '1 second' WHERE number<3")
    assert (await w.ask(a))[0] == 200


# --- parameters

ADDRESSES = {
    "address_loopback": ["127.0.0.1", "127.9.9.9", "::1", "0.0.0.0", "::", "::ffff:127.0.0.1"],
    "address_private": ["10.0.0.1", "192.168.1.1", "172.16.0.1", "172.31.255.255", "100.64.0.1", "169.254.169.254", "fd00::1", "fe80::1", "::ffff:10.0.0.1"],
    "address_ontagio": ["198.51.100.77", "192.0.2.5", "::ffff:192.0.2.5"],
    "address_yours": ["203.0.113.50"],
    "address_bad": ["", "x", "203.0.113.9/24", "203.0.113.9; reboot", "203.0.113.9\nreboot", "2001:db8::1%$(reboot)", "fe80::1%eth0;reboot", "0x7f.1", "3405803785", "203.0.113", "224.0.0.1",
                    "255.255.255.255", "ff02::1", "2002:7f00:1::", "64:ff9b::7f00:1", "example.com", "２０３.0.113.9", "0" * 5000],
}


@pytest.mark.parametrize("code,address", [(c, a) for c, many in ADDRESSES.items() for a in many])
def test_addresses_that_may_not_be_blocked(code, address):
    own = response.own_networks({"own_addresses": ["192.0.2.0/29"]}, "https://198.51.100.77:8443")
    with pytest.raises(Refused) as e:
        response.clean("block_address", {"address": address}, {}, own, "203.0.113.50")
    assert str(e.value) == code


def test_own_addresses():
    assert response.own_networks({"own_addresses": []}, "https://ontagio.example") == [] == response.own_networks({"own_addresses": []}, "")
    with pytest.raises(SystemExit):
        response.own_networks({"own_addresses": ["ontagio.example"]}, "")
    agent = {"name": "h", "snapshot": {}}
    assert response.preview("block_address", {"address": "203.0.113.9"}, 1, agent, [])["es"]["steps"]               # unknown: the person is told to check
    assert not response.preview("block_address", {"address": "203.0.113.9"}, 1, agent, response._nets("192.0.2.1"))["es"]["steps"]


async def test_hostile_parameters(w):
    a = await w.person("a@one.test")
    bad = [("restart_service", {"service": s}, "service_unsafe") for s in SERVICES[3:]] + [("restart_service", {"service": "unknown"}, "service_unknown")]
    bad += [("end_sessions", {"user": u}, "user_bad") for u in ("a;reboot", "$(id)", "`id`", "-a", "--all", "a b", "a\nreboot", "", "A", "1000", "../x", "ñ", "a" * 33, "a\n")]
    bad += [("end_sessions", {"user": "root"}, "user_root"), ("isolate_server", {"keep": "127.0.0.1"}, "address_bad"), ("isolate_server", {"keep": "fe80::1"}, "address_bad"),
            ("rotate_key", {"key": "x"}, "bad_params"), ("reboot", {}, "unknown_action"), ("commands", {}, "unknown_action"), (["block_address"], {}, "unknown_action")]
    bad += [("block_address", p, "bad_params") for p in ([], "x", {"address": 3405803785}, {"address": None}, {"address": ["203.0.113.9"]}, {}, {"address": "203.0.113.9", "command": "reboot"}, {"user": "x"})]
    for action, params, code in bad:
        assert await w.post(a, "tickets/1/responses", action=action, agent=w.agent["a@one.test"], params=params) == (400, {"error": code}), (action, params)
    for agent in (None, True, "1", 0, -1, 1.5, 2**70, {}):
        assert await w.post(a, "tickets/1/responses", action="end_sessions", agent=agent, params={"user": "x"}) == (400, {"error": "server_unknown"})
    assert w.table() == []
    r = await w.asked(a, "restart_service", {"service": "wg-quick@wg0"})
    for d in ("Approve", None, "execute", True):
        assert await w.decide(a, r, d) == (400, {"error": "unknown_action"})


def test_commands_are_safe_to_copy():
    """Whatever the parameters: one command per line, and only known programs at its start."""
    names = ["good", "x\nreboot", "x'; reboot #", "$(reboot)", "x\u2028reboot", "\u202egnp.x", "\r\nreboot"]
    params = [("block_address", {"address": a}) for a in ("203.0.113.9", "2001:db8::9")] + [("isolate_server", {"keep": k}) for k in ("198.51.100.7", "2001:db8::7")]
    params += [("end_sessions", {"user": "deploy-1"}), ("restart_service", {"service": "wg-quick@wg0"}), ("rotate_key", dict(key="ssh_host")), ("rotate_key", {"key": "agent"})]
    seen = set()
    for name in names:
        for action, p in params:
            v = response.preview(action, p, 4, {"name": name, "snapshot": {}}, [])
            for line in v["commands"] + v["undo_commands"]:
                words = shlex.split(line)
                assert line.isascii() and line.isprintable() and "reboot" not in line and shlex.join(words) == line
                seen.add(words[1] if words[0] == "sudo" else words[0])
            for lang in ("es", "en"):
                assert all(t.isprintable() for t in [v[lang]["what"], *v[lang]["steps"]])
    assert seen == {"nft", "loginctl", "systemctl", "systemd-run", "journalctl", "mkdir", "sh", "ssh-keygen", "sshd"}
    # and if a check were ever forgotten, quoting still holds
    line = response._cmd("sudo", "loginctl", "terminate-user", "x; reboot\n$(id)")
    assert shlex.split(line) == ["sudo", "loginctl", "terminate-user", "x; reboot\n$(id)"]


# --- the records

async def test_the_records_stay(w):
    a = await w.person("a@one.test")
    await w.asked(a)
    org = w.id["a@one.test"][0]
    for sql in ("UPDATE response_history SET step='refuse'", "DELETE FROM response_history", "TRUNCATE response_history", "DELETE FROM responses", "TRUNCATE responses CASCADE"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            async with w.db.tenant(org) as con:
                await con.execute(sql)
        with pytest.raises(psycopg.Error, match="append only"):
            w.con.execute(sql)
    for column in ("params", "preview", "hash", "action", "requested_by", "expires", "ticket_id", "agent_id", "created"):          # what was asked never changes
        assert not w.con.execute("SELECT has_column_privilege('ontagio_app','responses',%s,'UPDATE')", (column,)).fetchone()[0]
    for t in ("responses", "response_history"):
        assert not w.con.execute("SELECT has_any_column_privilege('ontagio_login',%s,'SELECT,INSERT,UPDATE')", (t,)).fetchone()[0]
    text = str(w.con.execute("SELECT * FROM response_history").fetchall()) + str(w.con.execute("SELECT * FROM responses").fetchall()) + str(w.audit())
    assert "@" not in text                                                                  # numbers of persons, no addresses of theirs
    assert "203.0.113.9" not in str(w.con.execute("SELECT * FROM audit").fetchall())


# --- nothing is ever carried out

def test_the_module_cannot_do_anything():
    tree = ast.parse((SRC / "response.py").read_text())
    names, calls = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            names |= {f"{'.' * n.level}{n.module or ''}.{a.name}" for a in n.names}
        elif isinstance(n, ast.Call):
            calls.add(ast.unparse(n.func) if ast.unparse(n.func) == "re.compile" else n.func.id if isinstance(n.func, ast.Name) else n.func.attr if isinstance(n.func, ast.Attribute) else "?")
    # an exact list: a new import has to be thought about here
    assert names == {"hashlib", "ipaddress", "json", "re", "shlex", "urllib.parse.urlsplit", "psycopg.types.json.Jsonb", ".db.ago", ".db.audit", ".db.lock_org", ".db.now", ".db.one", ".db.rows",
                     ".errors.Refused", ".web_tools.IP", ".web_tools.USER", ".web_tools.answer", ".web_tools.body_of"}
    assert "re.compile" in calls and not calls & {"eval", "exec", "compile", "__import__", "open", "system", "popen", "Popen", "run", "create_subprocess_exec", "create_subprocess_shell", "create_connection", "open_connection",
                        "connect", "urlopen", "send", "sendall", "post", "background", "to_thread", "run_in_executor", "globals", "vars", "import_module"}
    source = (SRC / "response.py").read_text()
    assert not re.search(r"outbox|mailer|\bos\.|subprocess|socket|ClientSession|__\w+__", source)


watched = []
sys.addaudithook(lambda event, args: watched[0].append((event, args)) if watched and event.split(".")[0] in ("subprocess", "os", "pty", "socket") else None)


async def test_nothing_runs_and_nothing_is_sent(w):
    """Every action through the whole flow, while Python itself reports each program started and each connection made."""
    a, b = await w.person("a@one.test"), await w.person("a2@one.test")
    mails, before = len(await w.mails()), w.con.execute("SELECT id,name,token,snapshot,revoked FROM agents ORDER BY id").fetchall()
    allowed = {w.server.port, w.con.info.port}
    watched.append([])
    try:
        for action in GOOD:
            assert (await w.decide(b, await w.asked(a, action)))[0] == 200
        await response.tick(w.ctx)
        seen = watched[0]
    finally:
        watched.clear()
    assert [t[1] for t in w.table()] == ["simulated"] * 5
    assert [e for e in seen if e[0].startswith(("subprocess", "pty", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.kill"))] == []
    assert {e[1][1][1] for e in seen if e[0] == "socket.connect"} <= allowed
    assert len(await w.mails()) == mails and before == w.con.execute("SELECT id,name,token,snapshot,revoked FROM agents ORDER BY id").fetchall()


async def test_the_agent_gets_no_orders(w):
    a, b = await w.person("a@one.test"), await w.person("a2@one.test")
    token = await new_service(a, "real")
    assert (await w.decide(b, await w.asked(a, agent=token["id"])))[0] == 200
    r = await a.post("/ingest", json={"events": [], "snapshot": {}}, headers={"Authorization": "Bearer " + token["token"]})
    assert await r.json() == {"stored": 0, "duplicates": 0, "refused": 0}                   # nothing about the response
    # and of the answer the agent only counts how many events were refused: a number
    step = next(n for n in ast.walk(ast.parse((SRC.parents[1] / "agent" / "ontagio_agent.py").read_text())) if isinstance(n, ast.FunctionDef) and n.name == "step")
    used = [ast.unparse(n) for n in ast.walk(step) if isinstance(n, (ast.Call, ast.Subscript, ast.Attribute)) and any(isinstance(x, ast.Name) and x.id == "answer" for x in ast.iter_child_nodes(n))]
    assert sorted(used) == ["answer.get", "isinstance(answer, dict)"] and "answer.get('refused')" in ast.unparse(step)


async def test_the_page_says_simulation(w):
    page = (SRC.parents[1] / "web" / "parts" / "response.js").read_text()
    assert "SIMULACIÓN" in page and "SIMULATION" in page and "No se ha cambiado nada en tu servidor" in page and "Nothing was changed on your server" in page
    assert page.count("sim()") >= 4                                                         # the page and its three windows
    for code in {c for c in re.findall(r'Refused\("(\w+)"', (SRC / "response.py").read_text())} - {"unknown_action", "bad_params"}:
        assert f"  {code}: [" in page or f" {code}: [" in page, code


def test_settings_are_checked(w):
    from aiohttp import web
    for wrong in ({"minutes": 0}, {"minutes": True}, {"minutes": "30"}, {"own_addresses": ["x"]}, {"own_addresses": 3}):
        w.ctx.cfg["response"] = response.DEFAULTS | wrong
        with pytest.raises(SystemExit):
            response.setup(web.Application(), w.ctx)
