"""Inviting, deactivating and erasing: what must be gone, what must stay, and nobody locked out by accident."""
import asyncio
import json
import re
import time

import psycopg
import pytest
from psycopg.types.json import Jsonb

from homes import home          # noqa: F401
from ontagio import mail, pg, people, signin
from ontagio.__main__ import add_user, leaving
from ontagio.app import tick
from ontagio.errors import Refused
from homes import new_service
from test_signin import H, PW, World, app_code, deadlocks

MARTA, NAME = "marta.q@one.test", "Marta Quintanilla"
HAPPENED = ("tickets", "incidents", "incident_history", "audit", "auth_log", "response_history", "events", "agents", "mcp_calls", "alerts", "ai_calls")


class Crew(World):
    """Company One: Marta and Ana decide, Vera looks. Company Two: b@two.test. Ontagio: two admins and an operator."""
    async def ready(self):
        self.id, self.org = {}, {}
        for org, email, name, role in (("One", MARTA, NAME, "customer"), ("One", "ana@one.test", "Ana", "customer"), ("One", "vera@one.test", "Vera", "viewer"), ("Two", "b@two.test", "B", "customer"),
                                       ("", "s@staff.test", "S", "admin"), ("", "s2@staff.test", "S2", "admin"), ("", "op@staff.test", "Op", "operator")):
            u = await add_user(self.db, org or "Ontagio", email, name, PW, role)
            self.id[email], self.org[email] = u["id"], u["org_id"]
        return self

    async def do(self, f, *args):
        async with self.db.door() as con:
            return await f(con, self.keys, *args)

    async def end(self, email, who="local"):
        return await self.do(people.deactivate_user, self.id[email], who)

    async def erase(self, email, who="local", typed=None):
        n = self.id[email]
        return await self.do(people.erase_user, n, who, people.erase_sentence(n) if typed is None else typed)

    async def close_company(self, slug, who="local", typed=None):
        org = self.con.execute("SELECT id FROM orgs WHERE slug=%s", (slug,)).fetchone()[0]
        return await self.do(people.deactivate_org, org, who, typed or people.deactivate_sentence(slug))

    async def refuses(self, code, coroutine):
        with pytest.raises(Refused) as e:
            await coroutine
        assert str(e.value) == code

    async def person(self, email):
        return await self.enter(await self.browser(), email)

    async def state(self, c):
        return await (await c.get("/api/state")).json()

    async def switch_app_on(self, c):
        _, r = await self.post(c, "account/totp-start", password=PW)
        _, r2 = await self.post(c, "account/totp-confirm", password=PW, code=app_code(r["secret"]))
        return r["secret"], r2["recovery"]

    def n(self, table, where="true", *args):
        return self.con.execute(f"SELECT count(*) FROM {table} WHERE {where}", args).fetchone()[0]

    def all(self, table):
        return self.con.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()

    def everywhere(self, *words):
        """{table.column} in which one of the words is found, in any table, whatever the type of the column."""
        found = set()
        for t, c in self.con.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public'").fetchall():
            for w in words:
                if self.con.execute(f'SELECT 1 FROM "{t}" WHERE strpos(lower("{c}"::text),lower(%s))>0 LIMIT 1', (w,)).fetchone():
                    found.add(f"{t}.{c}")
        return found

    async def history(self):
        """What Marta does in some weeks, with her name and address in every place where a person could type them."""
        c = await self.person(MARTA)
        await self.post(c, "settings", org="One", dpo=f"{NAME}, {MARTA.upper()}")
        agent = await new_service(c, "host-1")
        self.agent = agent["token"]
        event = {"uid": "event-0001", "kind": "port.new", "service": "ssh", "ts": time.time(), "src_ip": "203.0.113.9", "data": {"port": 4444}}
        for n in (1, 2, 3):
            r = await c.post("/ingest", json={"events": [event | {"uid": f"event-000{n}", "data": {"port": 4444 + n}}], "snapshot": {"host": "h"}}, headers={"Authorization": "Bearer " + self.agent})
            assert r.status == 200
        ok = [await self.post(c, "tickets/1", action="resolved"), await self.post(c, "tickets/2", action="breach", aware_at=time.time() - 60),
              await self.post(c, "incidents/1", action="save", fields={"nature": f"{NAME} found it"}), await self.post(c, "incidents/1", action="approve"),
              await self.post(c, "layout", layout={"items": {}, "note": f"{NAME} {MARTA}"}),
              await self.post(c, "tickets/3/responses", action="end_sessions", agent=agent["id"], params={"user": "marta"})]
        r = await (await c.get("/api/responses/1")).json()
        ok += [await self.post(c, "responses/1", decision="refuse", hash=r["hash"], password=PW),
               await self.post(c, "tickets/3/responses", action="block_address", agent=agent["id"], params={"address": "203.0.113.9"}),
               await self.post(c, "account/email", password=PW, email="marta.new@home.test")]
        s, key = await self.post(c, "mcp/tokens", name=f"AI of {NAME}", password=PW)
        assert s == 200 and [x[0] for x in ok] == [200] * len(ok), ok
        self.ai = key["token"]
        assert (await self.mcp(c)) == 200
        return c

    async def mcp(self, c):
        r = await c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_overview"}}, headers={"Authorization": "Bearer " + self.ai, "MCP-Protocol-Version": "2025-11-25"})
        return r.status

    def telegram(self, by, linked):
        """As if this person had linked a chat, or had only made a code; with a message on its way to everybody."""
        org = self.org[by]
        self.con.execute("INSERT INTO alert_settings(org_id,email_on,chat,linked_at,code,code_until,code_by) VALUES(%s,true,%s,now(),'mac',now()+interval '9 minutes',%s)",
                         (org, self.keys.seal("77", f"telegram:{org}") if linked else "", self.id[by]))
        alert = self.con.execute("INSERT INTO alerts(org_id,kind,state) VALUES(%s,'test','out') RETURNING id", (org,)).fetchone()[0]
        for email in (e for e, o in self.org.items() if o == org):
            self.con.execute("INSERT INTO alert_sends(org_id,alert_id,channel,user_id) VALUES(%s,%s,'email',%s)", (org, alert, self.id[email]))
        self.con.execute("INSERT INTO alert_sends(org_id,alert_id,channel) VALUES(%s,%s,'telegram')", (org, alert))


@pytest.fixture
async def w(db, root):
    crew = await Crew(db, root).ready()
    yield crew
    await crew.close()
    assert (await crew.check_log())[1] is None          # whatever happened, the sign-in log is whole


def same_but_new(before, after):
    """Records only grow: every row from before is still there, letter for letter."""
    for t in before:
        assert after[t][:len(before[t])] == before[t], t


# --- deactivating

async def test_everything_that_opens_the_door_is_gone(w):
    c = await w.history()
    secret, codes = await w.switch_app_on(c)
    old = await w.browser()                                                 # a sign-in in progress
    assert (await w.start(old, MARTA))[1] == {"step": "totp"}
    me = w.id[MARTA]
    w.con.execute("UPDATE users SET setup='x',setup_until=now()+interval '1 day',totp_new='x' WHERE id=%s", (me,))
    w.con.execute("INSERT INTO mail_links(org_id,user_id,kind,token,data,expires) VALUES(1,%s,'r','t','',now()+interval '1 hour')", (me,))
    await w.end(MARTA)
    for t in ("sessions", "devices", "challenges", "mail_links", "recovery_codes"):
        assert w.n(t, "user_id=%s", me) == 0, t
    assert w.con.execute("SELECT totp,totp_new,totp_step,setup,setup_until,erased_at,deactivated_at IS NOT NULL FROM users WHERE id=%s", (me,)).fetchone() == ("", "", 0, "", None, None, True)
    assert w.n("mcp_tokens", "user_id=%s AND revoked IS NULL", me) == 0 and await w.mcp(c) == 401
    assert not await w.inside(c)                                            # the old session
    assert await w.start(c, MARTA) == (401, {"error": "bad_login"})         # the right password, and a browser that was remembered
    for code in (app_code(secret), codes[0]):
        assert (await w.post(old, "login/verify", code=code))[0] == 401
    sent = len(await w.mails())
    await w.post(c, "forgot", email=MARTA)
    assert len(await w.mails()) == sent
    assert w.con.execute("SELECT actor,user_id,target FROM audit WHERE action='user.deactivate'").fetchall() == [("local", None, f"user:{me}")]
    assert "user.deactivated" in w.actions()


@pytest.mark.parametrize("kind", ["yes", "code", "status", "reset", "email"])
async def test_a_link_or_code_from_before_opens_nothing(w, kind):
    c = await w.browser()
    if kind == "reset":
        await w.post(c, "forgot", email=MARTA)
    elif kind == "email":
        await w.enter(c, MARTA)
        await w.post(c, "account/email", password=PW, email="new@one.test")
    else:
        _, r = await w.start(c, MARTA)
        if kind == "code":
            w.con.execute("UPDATE challenges SET last_send=now()-interval '1 minute'")
            await w.post(c, "login/code")
            code = await w.code()
        if kind == "status":
            await w.post(c, "link/answer", token=await w.token(), answer="yes", number=r["number"])
    token = await w.token() if kind in ("yes", "reset", "email") else ""
    other = await w.browser()
    if token:
        assert (await w.post(other, "link/view", token=token))[0] == 200    # the page is open in front of the person
    await w.end(MARTA)
    if token:
        body = {"yes": lambda: {"answer": "yes", "number": r["number"]}, "reset": lambda: dict(password="another long password"), "email": dict}[kind]()
        assert await w.post(other, "link/answer", token=token, **body) == (400, {"error": "link_dead"})
    if kind == "code":
        assert (await w.post(c, "login/verify", code=code))[0] == 401
    assert (await w.post(c, "login/status"))[0] == 401 and not await w.inside(c)
    assert w.n("sessions", "user_id=%s", w.id[MARTA]) == 0 and w.n("devices", "user_id=%s", w.id[MARTA]) == 0


async def test_records_stay_as_they_were(w):
    await w.history()
    before = {t: w.all(t) for t in HAPPENED}
    await w.end(MARTA)
    middle = {t: w.all(t) for t in HAPPENED}
    same_but_new(before, middle)
    await w.erase(MARTA)
    same_but_new(middle, {t: w.all(t) for t in HAPPENED})
    n = w.id[MARTA]
    s = await w.state(await w.person("ana@one.test"))
    gone = f"deleted-{n}"
    assert next(t for t in s["tickets"] if t["number"] == 1)["closed_by"] == gone
    assert s["incidents"][0]["approved_by"] == gone and {h["by"] for h in s["incidents"][0]["history"]} == {gone}
    assert gone in {a["actor"] for a in s["audit"]} and {r["requester"] for r in s["response"]["requests"]} == {gone}
    assert [p["name"] for p in s["people"]["list"] if p["id"] == n] == ["Deleted user"] and MARTA not in json.dumps(s)


async def test_waiting_requests_are_withdrawn(w):
    await w.history()
    ana = await w.person("ana@one.test")
    r = await (await ana.get("/api/responses/2")).json()
    assert r["status"] == "waiting"
    await w.end(MARTA, w.id["ana@one.test"])
    assert w.con.execute("SELECT number,status,decided_by FROM responses ORDER BY number").fetchall() == [(1, "refused", w.id[MARTA]), (2, "withdrawn", None)]
    assert w.con.execute("SELECT step,user_id FROM response_history ORDER BY id DESC LIMIT 1").fetchone() == ("withdraw", w.id["ana@one.test"])
    assert w.n("audit", "action='response.withdraw' AND target='response:2' AND user_id=%s", w.id["ana@one.test"]) == 1
    assert await w.post(ana, "responses/2", decision="approve", hash=r["hash"], password=PW) == (400, {"error": "request_withdrawn"})
    assert w.n("responses", "status='withdrawn'") == 1


@pytest.mark.parametrize("linked", [True, False])
async def test_alerts_and_telegram_of_that_person_stop(w, linked):
    w.telegram(MARTA, linked)
    await w.end(MARTA)
    assert w.con.execute("SELECT email_on,chat,linked_at IS NULL OR %s,code,code_until,code_by FROM alert_settings", (not linked,)).fetchone() == (True, "", True, "", None, None)
    left = w.con.execute("SELECT channel,user_id,state FROM alert_sends ORDER BY id").fetchall()
    assert left == [("email", w.id[MARTA], "skipped"), ("email", w.id["ana@one.test"], "waiting"), ("email", w.id["vera@one.test"], "waiting"), ("telegram", None, "skipped" if linked else "waiting")]
    assert w.n("audit", "action='alerts.telegram_off'") == int(linked)


async def test_somebody_elses_telegram_stays(w):
    w.telegram("ana@one.test", True)
    await w.end(MARTA)
    assert w.con.execute("SELECT chat<>'',code_by FROM alert_settings").fetchone() == (True, w.id["ana@one.test"])
    assert w.n("alert_sends", "state='waiting' AND channel='telegram'") == 1


# --- who may do it

async def test_the_customers_page(w):
    marta, vera, b = await w.person(MARTA), await w.person("vera@one.test"), await w.person("b@two.test")
    n, stranger = w.id["vera@one.test"], w.id["b@two.test"]
    assert {p["email"] for p in (await w.state(marta))["people"]["list"]} == {MARTA, "ana@one.test", "vera@one.test"}
    assert (await w.state(vera))["people"] == {"mine": False, "list": []}
    good = {"name": "New", "email": "new@one.test", "role": "viewer", "password": PW}
    assert await w.post(vera, "people", **good) == (403, {"error": "not_allowed"})
    assert await w.post(vera, f"people/{w.id[MARTA]}/deactivate", password=PW) == (403, {"error": "not_allowed"})
    assert (await marta.post(f"/api/people/{n}/deactivate", json={"password": PW})).status == 403              # without our header
    assert (await (await w.browser()).post(f"/api/people/{n}/deactivate", json={"password": PW}, headers=H)).status == 401
    # another company's people do not exist, and neither do Ontagio's
    for x in (stranger, w.id["s@staff.test"], 9999):
        assert await w.post(marta, f"people/{x}/deactivate", password=PW) == (404, {"error": "not_found"})
    assert await w.inside(b) and w.n("users", "deactivated_at IS NOT NULL") == 0
    assert await w.post(marta, f"people/{n}/deactivate", password="wrong") == (400, {"error": "bad_password"})
    assert await w.post(marta, f"people/{n}/deactivate") == (400, {"error": "bad_password"})
    secret, codes = await w.switch_app_on(marta)
    assert await w.post(marta, f"people/{n}/deactivate", password=PW) == (400, {"error": "wrong_code"})
    assert await w.post(marta, "people", **good) == (400, {"error": "wrong_code"})
    assert await w.inside(vera) and w.n("auth_log", "action='second.failed'") == 2
    assert await w.post(marta, f"people/{n}/deactivate", password=PW, code=codes[0]) == (200, {})
    assert not await w.inside(vera)
    assert w.con.execute("SELECT user_id,org_id FROM audit WHERE action='user.deactivate'").fetchone() == (w.id[MARTA], w.org[MARTA])
    assert await w.post(marta, f"people/{n}/deactivate", password=PW, code=codes[1]) == (400, {"error": "already_deactivated"})
    for path in ("erase", "restore"):
        assert (await marta.post(f"/api/people/{n}/{path}", json={"password": PW}, headers=H)).status in (404, 405)


async def test_who_may_call_the_functions(w):
    n, admin, op, ana, b = w.id["vera@one.test"], w.id["s@staff.test"], w.id["op@staff.test"], w.id["ana@one.test"], w.id["b@two.test"]
    await w.refuses("not_allowed", w.end("vera@one.test", op))
    await w.refuses("not_allowed", w.end("vera@one.test", n))
    with pytest.raises(LookupError):
        await w.end("vera@one.test", b)
    with pytest.raises(LookupError):
        await w.do(people.deactivate_user, 9999, "local")
    await w.end("vera@one.test", admin)
    for who in (op, ana, b, n, 9999):
        await w.refuses("not_allowed", w.erase("vera@one.test", who))
        await w.refuses("not_allowed", w.close_company("one", who))
    await w.erase("vera@one.test", admin)
    await w.end("s2@staff.test", admin)
    await w.refuses("not_allowed", w.close_company("one", w.id["s2@staff.test"]))          # an admin who is no longer one
    await w.close_company("one", admin)
    assert w.con.execute("SELECT DISTINCT user_id FROM audit WHERE action IN ('user.erase','org.deactivate')").fetchall() == [(admin,)]
    assert w.con.execute("SELECT count(*) FROM audit WHERE action='user.deactivate' AND org_id=%s", (w.org[MARTA],)).fetchone()[0] == 3


async def test_a_viewer_changes_nothing_of_the_company(w):
    """Viewers can now be made in the console, so they must really only look."""
    await w.history()
    vera = await w.person("vera@one.test")
    before = {t: w.all(t) for t in ("tickets", "incidents", "agents", "orgs", "responses")}
    for path, body in (("tickets/3", {"action": "resolved"}), ("incidents/1", {"action": "notified"}), ("services", {"name": "x"}), ("services/1/command", {}), ("services/1/code", {}), ("services/1/cancel", {}), ("agents/1/revoke", {}), ("settings", {"org": "x"}),
                       ("tickets/3/responses", {}), ("ai/installs", {"version": 1}), ("anything/new", {})):
        assert await w.post(vera, path, **body) == (403, {"error": "not_allowed"}), path
    assert before == {t: w.all(t) for t in before}
    assert (await w.post(vera, "layout", layout={}))[0] == 200 and (await w.post(vera, "account/password", password=PW, new="another long password"))[0] == 200
    assert (await w.post(vera, "logout"))[0] == 200


async def test_a_slow_request_does_not_outlive_the_person(w):
    """The head of the request arrives while the person is still active, the body afterwards."""
    await w.history()
    c = await w.person("ana@one.test")
    go = asyncio.Event()

    async def slowly():
        yield b'{"action":'
        await go.wait()
        yield b'"resolved"}'
    r = asyncio.create_task(c.post("/api/tickets/3", data=slowly(), headers=H | {"Content-Type": "application/json"}))
    await asyncio.sleep(.3)
    await w.end("ana@one.test")
    go.set()
    assert (await r).status == 401 and w.n("tickets", "number=3 AND stage<>'closed'") == 1


# --- the last one

async def test_the_last_admin_and_the_last_customer_stay(w):
    await w.end("s2@staff.test")
    await w.refuses("last_admin", w.end("s@staff.test"))
    await w.refuses("last_admin", w.end("s@staff.test", w.id["s@staff.test"]))
    await w.end("op@staff.test")                                                # other staff may go
    await w.refuses("last_customer", w.end("b@two.test"))
    c = await w.person(MARTA)
    await w.end("ana@one.test")
    assert await w.post(c, f"people/{w.id[MARTA]}/deactivate", password=PW) == (400, {"error": "last_customer"})
    # somebody who has not chosen a password yet does not count
    _, r = await w.post(c, "people", name="New", email="new@one.test", role="customer", password=PW)
    assert await w.post(c, f"people/{w.id[MARTA]}/deactivate", password=PW) == (400, {"error": "last_customer"})
    assert (await w.post(c, "link/answer", token=await w.token(), password="another long password"))[1] == {"done": "joined"}
    assert await w.post(c, f"people/{w.id[MARTA]}/deactivate", password=PW) == (200, {})
    assert not await w.inside(c) and w.n("users", "deactivated_at IS NULL AND role='admin'") == 1


@pytest.mark.parametrize("two,code", [(("s@staff.test", "s2@staff.test"), "last_admin"), ((MARTA, "ana@one.test"), "last_customer")])
async def test_two_last_ones_at_the_same_moment(w, two, code):
    """Each other, and by commands: one stays, always."""
    for who in ([w.id[two[1]], w.id[two[0]]], ["local", "local"]):
        rs = await asyncio.gather(*(w.end(email, by) for email, by in zip(two, who)), return_exceptions=True)
        assert sorted(type(r) for r in rs if r) == [Refused] and str(next(r for r in rs if r)) in (code, "not_allowed")
        assert w.n("users", "id=ANY(%s) AND deactivated_at IS NULL", [w.id[e] for e in two]) == 1
        w.con.execute("UPDATE users SET deactivated_at=NULL")


# --- races

async def test_deactivation_during_many_sign_ins(w):
    """Whoever wins, nothing that opens the door is left, and nobody waits for ever."""
    before = deadlocks(w)
    known = await w.person(MARTA)
    for round in range(4):
        cs = [await w.browser() for _ in range(5)]
        rs = await asyncio.gather(*(w.start(c, MARTA) for c in cs[:3]))
        tokens = [re.search(r"/link#(\S+)", m["text"]).group(1) for m in (await w.mails())[-3:]]
        jobs = [w.start(cs[3], MARTA), w.start(known, MARTA), w.start(cs[4], "ana@one.test"), w.post(cs[4], "forgot", email=MARTA), w.post(known, "account/password", password=PW, new=PW)]
        jobs += [w.post(cs[0], "link/answer", token=t, answer="yes", number=r[1]["number"]) for t in tokens for r in rs] + [w.post(c, "login/status") for c in cs[:3]]
        jobs.insert(round * 5, w.end(MARTA))
        out = await asyncio.gather(*jobs, return_exceptions=True)
        assert not [x for x in out if isinstance(x, BaseException)] and all(x[0] < 500 for x in out if x)
        await w.door.drain()
        for t in ("sessions", "devices", "challenges", "mail_links"):
            assert w.n(t, "user_id=%s", w.id[MARTA]) == 0, t
        assert not await w.inside(known)
        w.con.execute("UPDATE users SET deactivated_at=NULL WHERE id=%s", (w.id[MARTA],))
        w.con.execute("UPDATE challenges SET status='dead'")
        w.door.throttle.seen.clear()
        w.door.links.seen.clear()                   # so many dead links from one address would stop the next round
        forget_mails(w)
        await w.enter(known, MARTA)
    assert deadlocks(w) == before


def forget_mails(w):
    """The limits per hour would stop the next round."""
    w.con.execute("SET session_replication_role=replica")
    w.con.execute("TRUNCATE auth_log")
    w.con.execute("SET session_replication_role=origin")


async def test_a_company_at_work_while_people_leave(w):
    """Tickets, responses, invitations, agents and the company's end, all at once: no deadlock, and nothing is left behind."""
    before = deadlocks(w)
    c = await w.history()
    ana = await w.person("ana@one.test")
    w.con.execute("INSERT INTO alert_settings(org_id,email_on) VALUES(1,true)")
    jobs = []
    for n in range(6):
        jobs += [w.post(ana, "tickets/3/responses", action="block_address", agent=1, params={"address": f"203.0.113.{n + 20}"}), w.post(ana, "people", name="N", email=f"n{n}@one.test", role="viewer", password=PW),
                 w.post(c, "services", name=f"h{n}", system="linux", logs=[{"from": "ssh"}]), w.post(ana, "alerts/settings", email_on=True, min_severity="low", lang="es"), tick(w.ctx),
                 c.post("/ingest", json={"events": [{"uid": f"event-10{n}", "kind": "port.new", "service": "x", "ts": time.time(), "data": {"port": 5000 + n}}]}, headers={"Authorization": "Bearer " + w.agent})]
    jobs.insert(9, w.end(MARTA))
    jobs.insert(20, w.close_company("one"))
    out = await asyncio.gather(*jobs, return_exceptions=True)
    assert not [x for x in out if isinstance(x, BaseException) and not isinstance(x, Refused)], out
    assert all((x[0] if isinstance(x, tuple) else x.status) < 500 for x in out if x and not isinstance(x, (Refused, dict)))
    await w.door.drain()
    await w.ctx.alerts.settle()
    assert w.n("users", "org_id=1 AND deactivated_at IS NULL") == 0 and w.n("responses", "status='waiting'") == 0 and w.n("mail_links", "org_id=1") == 0
    assert w.n("sessions", "org_id=1") == 0 and w.n("mcp_tokens", "revoked IS NULL") == 0 and deadlocks(w) == before


# --- erasing

async def test_erasing_leaves_no_name_and_no_address(w):
    c = await w.history()
    w.telegram(MARTA, True)
    await w.door.drain()
    words = (NAME, MARTA, "marta.new@home.test")
    # what is there before, so that the search below proves something
    assert w.everywhere(*words) >= {"users.name", "users.email", "users.layout", "mail_links.data", "mcp_tokens.name", "orgs.dpo", "incidents.fields", "incident_history.fields"}
    n = w.id[MARTA]
    await w.refuses("still_active", w.erase(MARTA))
    await w.end(MARTA)
    for typed in ("", "yes", f"erase user {n + 1}"):
        await w.refuses("confirmation_needed", w.erase(MARTA, typed=typed))
    assert "users.email" in w.everywhere(MARTA)
    await w.erase(MARTA)
    assert w.con.execute("SELECT name,email,pw,layout,erased_at IS NOT NULL,deactivated_at IS NOT NULL,role FROM users WHERE id=%s", (n,)).fetchone() == ("Deleted user", f"deleted-{n}", "", None, True, True, "customer")
    # Only what docs/decisions.md lists: the text that people typed into a breach case.
    assert w.everywhere(*words) == {"incidents.fields", "incident_history.fields"}
    assert w.con.execute("SELECT dpo FROM orgs WHERE id=1").fetchone()[0] == ""
    assert w.con.execute("SELECT actor,user_id,target,details FROM audit WHERE action='user.erase'").fetchone() == ("local", None, f"user:{n}", {"dpo_contact_removed": True})
    await w.refuses("already_erased", w.erase(MARTA))
    assert (await w.start(c, f"deleted-{n}", ""))[0] == 401 and (await w.start(c, f"deleted-{n}"))[0] == 401
    for sql in ("UPDATE users SET name='x' WHERE id=%s", "UPDATE users SET erased_at=NULL,deactivated_at=NULL WHERE id=%s", "UPDATE users SET pw='x' WHERE id=%s"):
        with pytest.raises(psycopg.Error, match="erased for good"):
            w.con.execute(sql, (n,))


async def test_somebody_elses_contact_stays(w):
    await w.end("ana@one.test")
    for dpo in ("Ana, dpo@one.test", "diana@one.test", "ana@one.test.example"):
        w.con.execute("UPDATE orgs SET dpo=%s WHERE id=1", (dpo,))
        assert not people._names(dpo, {"name": "Ana", "email": "xana@one.test"})
    ana = {"name": "Ana", "email": "ana@one.test"}
    for dpo in ("maria.ana@one.test", "dpo-ana@one.test", "x+ana@one.test", "x_ana@one.test", "ana@one.test.mx", "ana@one.testing", "ana@one.test-x.example"):
        assert not people._names(dpo, ana), dpo
    for dpo in ("ana@one.test", "Ana <ANA@one.test>", "Write to ana@one.test.", "ana@one.test, tel. 600", "mailto:ana@one.test", "(ana@one.test)"):
        assert people._names(dpo, ana), dpo
    w.con.execute("UPDATE orgs SET dpo='maria.ana@one.test' WHERE id=1")
    await w.erase("ana@one.test")
    assert w.con.execute("SELECT dpo FROM orgs WHERE id=1").fetchone()[0] == "maria.ana@one.test"


async def test_the_same_address_begins_again(w):
    await w.history()
    await w.end(MARTA)
    ana = await w.person("ana@one.test")
    for erased in (False, True):
        s, r = await w.post(ana, "people", name="Marta again", email=MARTA, role="customer", password=PW)
        assert s == 200 and r["id"] != w.id[MARTA]
        assert (await w.post(ana, "link/answer", token=await w.token(), password="another long password"))[1] == {"done": "joined"}
        assert (await w.start(await w.browser(), MARTA))[0] == 401                      # the old password
        c = await w.enter(await w.browser(), MARTA, "another long password")
        s = await w.state(c)
        assert s["user"] == {"id": r["id"], "email": MARTA, "name": "Marta again", "role": "customer", "totp": False} and s["layout"] is None
        assert not any(x["mine"] for x in s["response"]["requests"])
        assert w.n("mcp_tokens", "user_id=%s", r["id"]) == 0 and len(await (await c.get("/api/devices")).json()) == 1
        if not erased:
            w.con.execute("UPDATE orgs SET dpo=%s WHERE id=1", (MARTA,))
            await w.erase(MARTA)                                                        # the old account; the new one keeps everything
            assert await w.inside(c) and w.con.execute("SELECT email,name FROM users WHERE id=%s", (r["id"],)).fetchone() == (MARTA, "Marta again")
            assert w.con.execute("SELECT dpo FROM orgs WHERE id=1").fetchone()[0] == MARTA
            await w.do(people.deactivate_user, r["id"], "local")


# --- a whole company

async def test_a_company_ends_and_its_records_stay(w):
    c = await w.history()
    ana, b = await w.person("ana@one.test"), await w.person("b@two.test")
    w.telegram(MARTA, True)
    w.con.execute("INSERT INTO ai_settings(org_id,enabled,changed_by) VALUES(1,true,%s)", (w.id[MARTA],))
    before = {t: w.all(t) for t in HAPPENED if t != "agents"}
    await w.refuses("confirmation_needed", w.close_company("one", typed="deactivate company two"))
    assert await w.inside(ana)
    assert await w.close_company("one") == {"people": 3, "agents": 1, "cases": 1}
    same_but_new(before, {t: w.all(t) for t in before})
    assert not await w.inside(c) and not await w.inside(ana) and await w.inside(b)
    for email in (MARTA, "ana@one.test", "vera@one.test"):
        assert (await w.start(await w.browser(), email))[0] == 401
    for t in ("sessions", "devices", "challenges", "mail_links", "recovery_codes"):
        assert w.n(t, "org_id=1") == 0, t
    assert w.n("users", "org_id=1 AND deactivated_at IS NULL") == 0 and w.n("agents", "org_id=1 AND revoked IS NULL") == 0
    assert (await c.post("/ingest", json={"events": []}, headers={"Authorization": "Bearer " + w.agent})).status == 401 and await w.mcp(c) == 401
    assert w.con.execute("SELECT email_on,chat,code FROM alert_settings").fetchone() == (False, "", "") and w.n("alert_sends", "state='waiting'") == 0
    assert w.n("ai_settings", "enabled") == 0 and w.n("responses", "status='waiting'") == 0
    assert w.con.execute("SELECT name,slug,deactivated_at IS NOT NULL FROM orgs WHERE id=1").fetchone() == ("One", "one", True)
    assert w.n("audit", "action='org.deactivate' AND org_id=1") == 1 and w.n("audit", "action='agent.revoke'") == 1
    await w.refuses("already_deactivated", w.close_company("one"))
    await w.refuses("staff_company", w.close_company("_ontagio"))
    with pytest.raises(ValueError, match="deactivated"):
        await add_user(w.db, "One", "x@one.test", "X", PW)
    await w.erase(MARTA)                                                    # its people can still be erased
    await tick(w.ctx)


async def test_old_events_of_a_closed_company_still_go(w):
    """They hold IP addresses. Nothing else of a closed company changes any more."""
    await w.history()
    w.telegram(MARTA, True)
    await w.close_company("one")
    # one event is old; a quiet ticket and a silent agent would mean work in an active company
    w.con.execute("UPDATE events SET ts=now()-interval '31 days' WHERE uid='event-0001'")
    w.con.execute("UPDATE tickets SET last_ts=now()-interval '40 days' WHERE stage<>'closed'")
    w.con.execute("UPDATE agents SET revoked=NULL,last_seen=now()-interval '2 days'")
    before = {t: w.all(t) for t in HAPPENED if t != "events"}
    await tick(w.ctx)
    await w.db.settle()
    assert {t: w.all(t) for t in before} == before and w.n("events") == 2 and w.n("events", "uid='event-0001'") == 0


async def test_open_breach_cases_are_named_before_a_company_ends(w):
    async def cases(org):
        async with w.db.door() as con:
            return await people.cases_left(con, org)
    await w.history()
    assert await cases(2) == {"n": 0, "aware_at": None}
    aware = w.con.execute("SELECT aware_at FROM incidents").fetchone()[0]
    assert await cases(1) == {"n": 1, "aware_at": aware}                                      # approved, not sent
    for status, n in (("open", 1), ("notified", 0), ("dismissed", 0)):
        w.con.execute("UPDATE incidents SET status=%s,approved_by=NULL,approved_at=NULL", (status,))
        assert (await cases(1))["n"] == n, status
    with pytest.raises(psycopg.errors.InsufficientPrivilege):                 # and no more than that
        async with w.db.door() as con:
            await con.execute("SELECT 1 FROM incidents")


@pytest.mark.parametrize("hours,says", [(1.5, "1. Of the 72 hours of the oldest 70 h "), (80, "1. The 72 hours of the oldest ended 8 h 0 min ago")])
async def test_the_command_shows_the_clock_before_it_asks(w, monkeypatch, capsys, hours, says):
    await w.history()
    w.con.execute("UPDATE incidents SET aware_at=now()-make_interval(mins=>%s)", (int(hours * 60),))
    seen = []

    def typed(question):
        seen.append(capsys.readouterr().out)
        return "one" if question.startswith("Company") else "no"
    monkeypatch.setattr("builtins.input", typed)
    with pytest.raises(SystemExit, match="Nothing was changed"):
        await leaving(w.db, w.keys, "deactivate-org", None)
    assert "BREACH CASES NOT FINISHED: " + says in seen[1]
    assert await w.inside(await w.person(MARTA))


# --- inviting

async def test_an_invited_person_chooses_the_password(w):
    c = await w.person(MARTA)
    assert (await w.post(c, "people", name=" New\nOne ", email="New@one.test ", role="customer", lang="en", password=PW))[0] == 200
    m = (await w.mails())[-1]
    assert m["to"] == "new@one.test" and "24 hours" in m["text"] and "One" not in m["subject"] and MARTA not in m["text"]        # nothing that a person typed
    new = next(p for p in (await w.state(c))["people"]["list"] if p["email"] == "new@one.test")
    assert new["joined_at"] is None and new["name"] == "New One"
    other, token = await w.browser(), await w.token()
    for pw in ("", "wrong", PW):
        assert (await w.start(other, "new@one.test", pw))[0] == 401
    assert (await w.state(c))["response"]["alone"] is False and (await w.state(c))["alerts"]["people"] == 3         # not counted yet
    assert (await w.post(other, "link/view", token=token))[1] == {"kind": "i", "email": "new@one.test", "org": "One"}
    assert await w.post(other, "link/answer", token=token, password="short") == (400, {"error": "password_short"})
    assert await w.post(other, "link/answer", token="r." + token[2:], password="another long password") == (400, {"error": "link_dead"})     # another kind of link
    assert (await w.post(other, "link/answer", token=token, password="another long password"))[1] == {"done": "joined"}
    assert await w.post(other, "link/answer", token=token, password="another long password 2") == (400, {"error": "link_dead"})
    assert not await w.inside(other)                                        # the link does not sign in
    await w.enter(other, "new@one.test", "another long password")
    assert w.con.execute("SELECT user_id,target,details FROM audit WHERE action='user.invite'").fetchone() == (w.id[MARTA], f"user:{new['id']}", {"role": "customer"})
    assert "@" not in str(w.all("audit")) + str(w.all("auth_log"))


async def test_a_company_with_one_customer_and_an_open_invitation(w):
    """An invitation is no second pair of eyes, and gets no alerts."""
    c = await w.person("b@two.test")
    await w.post(c, "people", name="X", email="x@two.test", role="customer", password=PW)
    s = await w.state(c)
    assert s["response"]["alone"] is True and s["alerts"]["people"] == 1


async def test_an_invitation_ends_after_24_hours(w):
    c = await w.person(MARTA)
    await w.post(c, "people", name="N", email="new@one.test", role="viewer", password=PW)
    token = await w.token()
    w.later(24 * 3600 - 60)
    assert (await w.post(c, "link/view", token=token))[0] == 200
    w.later(61)
    assert await w.post(c, "link/answer", token=token, password="another long password") == (400, {"error": "link_dead"})
    await w.post(c, "forgot", email="new@one.test")                          # the way the message names
    assert (await w.post(c, "link/answer", token=await w.token(), password="another long password"))[1] == {"done": "password"}
    await w.enter(await w.browser(), "new@one.test", "another long password")


async def test_an_invitation_nobody_accepts_ends_after_7_days(w):
    c, other = await w.person(MARTA), await w.person("b@two.test")
    for n in ("new", "newer"):
        assert (await w.post(c, "people", name="N", email=f"{n}@x.test", role="customer", password=PW))[0] == 200
    old = w.con.execute("UPDATE users SET created=created-interval '7 days' WHERE email='new@x.test' RETURNING id").fetchone()[0]
    sent = len(await w.mails())
    await w.post(c, "forgot", email="new@x.test")                           # no way back in, also before the clean-up came
    assert len(await w.mails()) == sent
    w.con.execute("UPDATE users SET created=created-interval '400 days' WHERE joined_at IS NOT NULL")
    active = w.n("users", "deactivated_at IS NULL")
    await tick(w.ctx)
    await tick(w.ctx)
    assert w.con.execute("SELECT email FROM users WHERE deactivated_at IS NOT NULL").fetchall() == [("new@x.test",)] and w.n("users", "deactivated_at IS NULL") == active - 1
    assert w.con.execute("SELECT actor,user_id,target FROM audit WHERE action='user.deactivate'").fetchall() == [("rules", None, f"user:{old}")]
    assert await w.post(other, "people", name="N", email="newer@x.test", role="viewer", password=PW) == (400, {"error": "email_taken"})
    assert (await w.post(other, "people", name="N", email="new@x.test", role="viewer", password=PW))[0] == 200           # the address is free again
    await w.post(c, "forgot", email="newer@x.test")                         # within the 7 days it stays a way in
    assert (await w.post(c, "link/answer", token=await w.token(), password="another long password"))[0] == 200


async def test_an_invitation_accepted_at_the_last_moment_stays(w):
    c = await w.person(MARTA)
    _, r = await w.post(c, "people", name="N", email="new@one.test", role="viewer", password=PW)
    w.con.execute("UPDATE users SET created=created-interval '8 days' WHERE id=%s", (r["id"],))
    async with w.db.door() as con:
        await con.execute("UPDATE users SET pw='x',joined_at=now() WHERE id=%s", (r["id"],))
        job = asyncio.create_task(w.do(people.end_invitations, 1))
        await asyncio.sleep(.3)
        assert not job.done()
    await job
    assert w.n("users", "id=%s AND deactivated_at IS NULL", r["id"]) == 1


async def test_an_invitation_ends_with_the_invited(w):
    c = await w.person(MARTA)
    _, r = await w.post(c, "people", name="N", email="new@one.test", role="viewer", password=PW)
    token = await w.token()
    assert (await w.post(c, f"people/{r['id']}/deactivate", password=PW))[0] == 200
    assert await w.post(c, "link/answer", token=token, password="another long password") == (400, {"error": "link_dead"})


async def test_what_an_invitation_refuses(w):
    c = await w.person(MARTA)
    good = {"name": "N", "email": "new@one.test", "role": "viewer", "password": PW}
    for change, code in (({"role": "admin"}, "bad_role"), ({"role": "staff"}, "bad_role"), ({"role": None}, "bad_role"), ({"name": " \n"}, "name_needed"), ({"email": "x"}, "bad_email"),
                         ({"email": "a@b.test,c@d.test"}, "bad_email"), ({"password": "wrong"}, "bad_password"), ({"email": "ana@one.test"}, "email_taken"), ({"email": "b@two.test"}, "email_taken")):
        assert await w.post(c, "people", **(good | change)) == (400, {"error": code})
    assert w.n("users") == 7 and w.actions().count("user.invite_refused") == 2
    for n in range(18):                                                     # the refused ones count too
        assert (await w.post(c, "people", **(good | {"email": f"n{n}@one.test"})))[0] == 200
    assert await w.post(c, "people", **good) == (429, {"error": "too_many_invitations"})
    assert await w.post(await w.person("ana@one.test"), "people", **good) == (429, {"error": "too_many_invitations"})
    assert (await w.post(await w.person("b@two.test"), "people", **(good | {"email": "n@two.test"})))[0] == 200


async def test_the_same_address_invited_twice_at_once(w):
    a, b = await w.person(MARTA), await w.person("b@two.test")
    rs = await asyncio.gather(*(w.post(c, "people", name="N", email="new@x.test", role="viewer", password=PW) for c in (a, b)))
    assert sorted(s for s, _ in rs) == [200, 400] and w.n("users", "email='new@x.test'") == 1


# --- the database itself

async def test_rights(w):
    for role in ("ontagio_app", "ontagio_login"):
        for t in ("users", "orgs", "tickets", "incidents", "responses", "alert_sends", "mcp_tokens"):
            assert not w.con.execute("SELECT has_table_privilege(%s,%s,'DELETE')", (role, t)).fetchone()[0], (role, t)
    for f in ("stop_waiting(bigint,bigint[],bigint)", "cases_left(bigint)"):
        assert not w.con.execute("SELECT has_function_privilege('ontagio_app',%s,'EXECUTE')", (f,)).fetchone()[0], f
    for sql in ("DELETE FROM users WHERE id=1", "DELETE FROM orgs WHERE id=1"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            async with w.db.door() as con:
                await con.execute(sql)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):             # nor by the superuser, by mistake: the records need them
            w.con.execute("INSERT INTO audit(org_id,actor,user_id,action,target) VALUES(1,'user',1,'x','y')")
            w.con.execute(sql)
    # stopping what waits in one company touches no other
    w.telegram(MARTA, True)
    w.telegram("b@two.test", True)
    await w.close_company("two")
    assert w.con.execute("SELECT org_id FROM alert_sends WHERE state='waiting' GROUP BY 1").fetchall() == [(1,)]


LATER = ("0002", "0010", "0012", "0013", "0018", "0019", "0020", "0021", "0022", "0023", "0024", "0025", "0026", "0028", "0029", "0030", "0031", "0032", "0033", "0034")


def test_0002_runs_before_the_later_files(cluster, tmp_path):
    """On a new database it comes right after 0001; on one that has the later files it is added afterwards."""
    files = {f.name[:4]: f for f in pg.MIGRATIONS.glob("*.sql")}
    name = "ontagio_test_people"
    cluster.create_database(name)
    for n, f in files.items():
        if n not in LATER:         # these need columns of 0002
            (tmp_path / f.name).write_text(f.read_text())
    with cluster.connect(name, pg.OWNER) as con:
        pg.migrate(con, tmp_path)
        with cluster.connect(name, pg.SUPER) as boss:
            boss.execute("INSERT INTO orgs(slug,name) VALUES('x','X')")
            boss.execute("INSERT INTO users(org_id,email,name,pw) VALUES(1,'x@x.test','X','hash')")
        for n in LATER:
            (tmp_path / files[n].name).write_text(files[n].read_text())
        pg.migrate(con, tmp_path)
    with cluster.connect(name, pg.SUPER) as boss:
        assert boss.execute("SELECT joined_at IS NOT NULL FROM users").fetchone() == (True,)


# --- the local commands

def test_commands(home, monkeypatch):               # noqa: F811
    def make(email, name="Eva Prueba", company="C Uno"):
        home.run("add-user", text=f"{company}\n{email}\n{name}\n")
    monkeypatch.setitem(home.env, "PYTHONPATH", str(home.folder))
    (home.folder / "sitecustomize.py").write_text("import getpass\ngetpass.getpass = lambda *_: 'only for this test'\n")       # there is no terminal here
    make("a@c.test")
    make("b@c.test")
    letters = home.folder / "mail"
    for to in ("b@c.test", "a@c.test"):
        mail.FileMailer(letters).send(to, "x", "y")
    assert "no such deactivated user" in home.run("erase-user", text="b@c.test\n", ok=False)
    assert "Nothing was changed" in home.run("deactivate-user", text="b@c.test\nyes\n", ok=False)
    out = home.run("deactivate-user", text="b@c.test\ndeactivate user 2\n")
    assert "user 2: Eva Prueba, C Uno, customer" in out and "Deactivated." in out
    assert "last person" in home.run("deactivate-user", text="a@c.test\ndeactivate user 1\n", ok=False)
    assert "Nothing was changed" in home.run("erase-user", text="b@c.test\nerase user 1\n", ok=False)
    out = home.run("erase-user", text="b@c.test\nerase user 2\n")
    assert "Erased." in out and "1 removed" in out and [f.read_text().split("\n")[0] for f in letters.glob("*.txt")] == ["To: a@c.test"]
    assert "no such deactivated user" in home.run("erase-user", text="b@c.test\n", ok=False)
    assert "no such active company" in home.run("deactivate-org", text="Nobody\n", ok=False)
    assert "Nothing was changed" in home.run("deactivate-org", text="C Uno\nyes\n", ok=False)
    out = home.run("deactivate-org", text="C Uno\ndeactivate company c-uno\n")
    assert "1 active people, no open breach cases" in out and "1 people, 0 agents. Breach cases not finished: 0." in out
    assert "intact" in home.run("check-log")


async def test_guessed_codes_open_no_ticket_for_a_closed_company(w):
    user = {"id": w.id[MARTA], "org_id": w.org[MARTA]}
    await w.door._guessing(user)
    assert w.n("tickets", "rule='second_factor_guessing'") == 1
    w.con.execute("DELETE FROM tickets")
    await w.close_company("one")
    await w.door._guessing(user)
    assert w.n("tickets") == 0
