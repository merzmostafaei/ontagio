"""The app of Ontagio's own staff: who gets in, who sees what, and what the database itself refuses.
A new route must be added to ROUTES, with the answer that each role gets; if it changes something, also to WAITS or to OWN."""
import asyncio
import time
from datetime import timedelta

import psycopg
import pytest

from ontagio import auth, cases, people, pg, signin, staff
from ontagio.__main__ import add_user
from ontagio.db import audit, lock_org, one, rows
from test_people import MARTA, Crew
from test_signin import H, PW, app_code, deadlocks, wrong_codes

ADMIN, ADMIN2, OP, L1, L1B = "s@staff.test", "s2@staff.test", "op@staff.test", "l1@staff.test", "l1b@staff.test"
SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


class Team(Crew):
    """The crew of test_people.py, and two people of the support, one of them assigned to company One. Each company has an agent and
    tickets #1 (L1), #2 (L2) and #3 (a breach with an open case)."""
    async def ready(self):
        self.con.execute("INSERT INTO orgs(slug,name) VALUES('one','One'),('two','Two'),('_ontagio','Ontagio')")         # so that their numbers are 1, 2 and 3
        await super().ready()
        for email in (L1, L1B):
            self.id[email] = (await add_user(self.db, "Ontagio", email, email[:3], PW, "staff"))["id"]
        self.own = self.org[ADMIN]
        for org in (1, 2):
            a = self.con.execute("INSERT INTO agents(org_id,name,platform,token,last_seen) VALUES(%s,%s,'x',%s,now()-interval '1 hour') RETURNING id", (org, f"host-{org}", f"token-{org}")).fetchone()[0]
            self.con.execute("INSERT INTO events(org_id,agent_id,uid,ts,kind,service,src_ip,suspicious,data) VALUES(%s,%s,'u',now(),'k','s','203.0.113.9',true,'{}')", (org, a))
            for n, stage, verdict in ((1, "L1", ""), (2, "L2", ""), (3, "L3", "breach")):
                t = self.con.execute("INSERT INTO tickets(org_id,agent_id,number,rule,dedupe,severity,stage,verdict,count,first_ts,last_ts,data) "
                                     "VALUES(%s,%s,%s,'new_port',%s,'high',%s,%s,1,now()-interval '1 hour',now(),'{}') RETURNING id", (org, a, n, f"d{n}", stage, verdict)).fetchone()[0]
            self.con.execute("INSERT INTO incidents(org_id,ticket_id,number,status,aware_at,fields) VALUES(%s,%s,1,'open',now()-interval '1 hour','{\"nature\":\"secret nature\"}')", (org, t))
        self.assign(L1)
        return self

    def assign(self, email, org=1):
        self.con.execute("INSERT INTO staff_assignments(org_id,user_id,assigned_by) VALUES(%s,%s,%s)", (org, self.id[email], self.id[ADMIN]))

    def code(self, email):
        """The app code of this person. A code works once in 30 seconds; the tests cannot wait."""
        self.con.execute("UPDATE users SET totp=%s,totp_step=0,setup='' WHERE id=%s", (self.keys.seal(SECRET, self.id[email]), self.id[email]))
        return app_code(SECRET)

    def proof(self, email, **more):
        return {"password": PW, "code": self.code(email)} | more

    async def at_work(self, email):
        c = await self.staff_browser()
        code = self.code(email)
        assert (await self.start(c, email))[1] == {"step": "totp"}
        assert (await self.post(c, "login/verify", code=code))[1] == {"signed_in": True}
        return c

    async def get(self, c, path, header=True):
        r = await c.get("/api/" + path, headers=H if header else {})
        return r.status, await r.json()

    def lines(self, org, action=None):
        return self.con.execute("SELECT user_id,action,target FROM audit WHERE org_id=%s AND (action=%s OR %s::text IS NULL) ORDER BY id", (org, action, action)).fetchall()

    def cookie(self, c, name):
        return next(k.value for k in c.session.cookie_jar if k.key == name)

    async def sql(self, email, org, text, *args):
        """As the program's role would do it, whatever the program checks."""
        async with self.inner.staff({"id": self.id[email]} if email else {"id": 0}, org) as con:
            cur = await con.execute(text, args)
            return await cur.fetchall() if cur.description else cur.rowcount


@pytest.fixture
async def w(db, root):
    team = await Team(db, root).ready()
    await team.staff_browser()
    yield team
    await team.close()
    assert (await team.check_log())[1] is None


# --- every role, every route

N, T, U = "{n}", "{t}", "{u}"
NO, GONE, OK = (403, "not_allowed"), (404, "not_found"), (200, None)
# route: (path, body, answers of staff, operator, admin). L1 is assigned to company One; the operator sees all; the admin is assigned to nothing.
ROUTES = {
    ("GET", "/api/state"): [("state", None, OK, OK, OK)],
    ("GET", f"/api/companies/{N}"): [("companies/1", None, OK, OK, GONE), ("companies/2", None, GONE, OK, GONE), ("companies/999", None, GONE, GONE, GONE)],
    ("POST", f"/api/companies/{N}/tickets/{T}"): [
        ("companies/1/tickets/1", {"action": "comment", "text": "hello"}, OK, OK, GONE), ("companies/2/tickets/1", {"action": "comment", "text": "hello"}, GONE, OK, GONE),
        ("companies/1/tickets/99", {"action": "comment", "text": "hello"}, GONE, GONE, GONE),
        ("companies/1/tickets/3", {"action": "resolved"}, (403, "is_breach"), (403, "is_breach"), GONE), ("companies/2/tickets/1", {"action": "resolved"}, GONE, OK, GONE),
        *[("companies/1/tickets/1", {"action": a}, (400, "unknown_action"), (400, "unknown_action"), GONE) for a in ("breach", "risk", "dismiss", "approve", None)]],
    ("GET", f"/api/admin/companies/{N}"): [("admin/companies/1", None, NO, NO, OK), ("admin/companies/999", None, NO, NO, GONE)],
    ("POST", f"/api/admin/companies/{N}/assign/{U}"): [("admin/companies/2/assign/{l1b}", {}, NO, NO, OK)],
    ("POST", f"/api/admin/companies/{N}/unassign/{U}"): [("admin/companies/1/unassign/{l1}", {}, NO, NO, OK)],
    ("POST", f"/api/admin/users/{N}/deactivate"): [("admin/users/{vera}/deactivate", {"typed": "deactivate user {vera}"}, NO, NO, OK)],
    ("POST", f"/api/admin/users/{N}/erase"): [("admin/users/{vera}/erase", {"typed": "erase user {vera}"}, NO, NO, OK)],
    ("POST", f"/api/admin/companies/{N}/deactivate"): [("admin/companies/2/deactivate", {"typed": "deactivate company two"}, NO, NO, OK)],
    ("GET", "/api/admin/agents"): [("admin/agents", None, NO, NO, OK)],
    ("POST", f"/api/admin/agents/{N}"): [("admin/agents/999", {"action": "approve", "note": "looks fine"}, NO, NO, GONE)],
    ("POST", "/api/account/{action}"): [("account/password", {"new": "short"}, *[(400, "password_short")] * 3)],
    ("POST", "/api/logout"): [("logout", {}, OK, OK, OK)],
}
OPEN = {("POST", "/api/login"), ("POST", "/api/login/{step}"), ("GET", "/"), ("GET", "/static/{file}"), ("GET", "/healthz")}         # nobody is signed in


async def test_every_route_is_known(w):
    found = {(r.method, r.resource.canonical) for r in w.staff_server.app.router.routes() if r.method != "HEAD"}
    assert found == set(ROUTES) | OPEN, "a route is new or gone: read the text at the top of this file"


@pytest.mark.parametrize("place,email", [(2, L1), (3, OP), (4, ADMIN)])
async def test_every_role_on_every_route(w, place, email):
    c, wrong = await w.at_work(email), []
    names = {"l1": w.id[L1], "l1b": w.id[L1B], "vera": w.id["vera@one.test"]}
    for (method, _), requests in ROUTES.items():
        for request in requests:
            path, body, want = request[0].format(**names), request[1], request[place]
            if method == "GET":
                s, r = await w.get(c, path)
            else:
                body = {k: v.format(**names) if isinstance(v, str) else v for k, v in body.items()}
                s, r = await w.post(c, path, **(w.proof(email) if path.startswith("a") else {}), **body)
            if (s, r.get("error")) != want:
                wrong.append((path, body, s, r, want))
    assert wrong == []


@pytest.mark.parametrize("cookie", [None, "x" * 43])
async def test_without_a_session_there_is_nothing(w, cookie):
    c = await w.staff_browser()
    if cookie:
        c.session.cookie_jar.update_cookies({"ontagio_staff_session": cookie})
    for (method, _), requests in ROUTES.items():
        path = requests[0][0].format(l1=1, l1b=1, vera=1)
        assert (await w.get(c, path) if method == "GET" else await w.post(c, path)) == (401, {"error": "signed_out"})


async def test_changes_need_our_header(w):
    c = await w.at_work(OP)
    for path in ("companies/1/tickets/1", "logout", "login"):
        r = await c.post("/api/" + path, json={"action": "resolved"})
        assert (r.status, await r.json()) == (403, {"error": "bad_origin"})
    assert await w.inside(c)


async def test_only_its_own_files_and_a_strict_page(w):
    staff, console = await w.staff_browser(), await w.browser()
    page = await staff.get("/")
    assert "/static/staff.js" in await page.text() and "script-src 'self'" in page.headers["Content-Security-Policy"] and "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    for f in ("staff.js", "words.js", "app.css"):
        assert (await staff.get("/static/" + f)).status == 200
    for f in ("app.js", "index.html", "staff.html", "parts/billing.js", "../server/ontagio/staff.py", "%2e%2e/README.md"):
        assert (await staff.get("/static/" + f)).status == 404, f
    for f in ("staff.js", "staff.html", "%73taff.js", "./staff.js", "vendor/../staff.js", "parts/%2e%2e/staff.js"):
        assert (await console.get("/static/" + f)).status == 404, f
    # The test client tidies a path before it sends it, an attacker does not.
    async def raw(server, path):
        r, out = await asyncio.open_connection("127.0.0.1", server.port)
        out.write(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
        found = await asyncio.wait_for(r.read(), 10)
        out.close()
        return int(found.split()[1]), b"web-staff" in found or b"RULE, KIND" in found or b"staff.js" in found
    assert (await raw(w.server, "/static/./words.js"))[0] == (await raw(w.staff_server, "/static/staff.js"))[0] == 200
    up = ("", "./", "x/../", "x%2f..%2f", "/", "%2f", "parts%2f../", "../web-staff/", "%2e%2e/web-staff/", "..%2fweb-staff%2f", "x/../../web-staff/", "%2e%2e%2f%2e%2e%2fweb-staff/")
    for path in [f"/static/{u}{f}" for u in up for f in ("staff.js", "staff.html")] + ["/web-staff/staff.js", "/static/../web-staff/staff.js", "//web-staff/staff.js"]:
        status, shown = await raw(w.server, path)
        assert status in (403, 404) and not shown, path
    assert not list((pg.MIGRATIONS.parents[1] / "web").rglob("staff.*"))
    assert (await console.get("/static/words.js")).status == 200 and (await staff.get("/healthz")).status == 200


# --- two apps, two doors

async def test_each_app_refuses_the_others_people_without_saying_so(w):
    """Right password, wrong app: letter for letter the answer to a wrong password. It counts, and it is written down."""
    w.code(OP)
    clear = (w.door.throttle.seen.clear, w.staff_door.throttle.seen.clear)
    for c, email in ((await w.staff_browser(), MARTA), (await w.staff_browser(), "vera@one.test"), (await w.browser(), OP), (await w.browser(), ADMIN), (await w.browser(), L1)):
        for f in clear:             # not the limit for one address, that is another test
            f()
        answers = [await c.post("/api/login", json=b, headers=H) for b in ({"email": email, "password": PW}, {"email": email, "password": "wrong"}, {"email": "nobody@x.test", "password": PW})]
        assert [(r.status, await r.json()) for r in answers] == [(401, {"error": "bad_login"})] * 3
        assert len({tuple(sorted((k, v) for k, v in r.headers.items() if k != "Date")) for r in answers}) == 1 and not list(c.session.cookie_jar)
    await w.door.drain()
    await w.staff_door.drain()
    assert w.n("challenges") == 0 and w.n("sessions") == 0 and await w.mails() == []
    assert w.n("auth_log", "action='login.failed' AND user_id=%s", w.id[OP]) == 2


async def test_the_other_app_does_the_same_work(w, monkeypatch):
    """The time must not tell either: one costly check of a password each time."""
    seen, real = [], auth.check_password

    def check(password, stored):
        seen.append(bool(stored))
        return real(password, stored)
    monkeypatch.setattr(auth, "check_password", check)
    for c, email in ((await w.staff_browser(), MARTA), (await w.browser(), OP), (await w.browser(), "nobody@x.test")):
        await w.start(c, email)
    assert seen == [False] * 3


async def test_a_session_of_one_app_is_worth_nothing_in_the_other(w):
    marta, op = await w.person(MARTA), await w.at_work(OP)
    customer, staff = w.cookie(marta, "ontagio_session"), w.cookie(op, "ontagio_staff_session")
    names = ("ontagio_session", "ontagio_staff_session")
    for server, good, name in ((w.server, customer, names[0]), (w.staff_server, staff, names[1])):
        for value in (customer, staff):
            c = await w.browser(server)
            headers = H | {"Cookie": "; ".join(f"{n}={value}" for n in names)}
            assert (await c.get("/api/state", headers=headers)).status == (200 if value == good else 401)
        c = await w.browser(server)
        assert (await c.get("/api/state", headers=H | {"Cookie": f"{names[name == names[0]]}={good}"})).status == 401             # right value, name of the other app
        assert (await c.get("/api/state", headers=H | {"Authorization": f"Bearer {good}", "X-Forwarded-User": OP, "X-Ontagio-Staff": "1", "X-Forwarded-For": "127.0.0.1"})).status == 401
    # a role that changed after the sign-in
    w.con.execute("UPDATE users SET role='operator' WHERE email=%s", (MARTA,))
    w.con.execute("UPDATE users SET role='customer' WHERE email=%s", (OP,))
    assert not await w.inside(marta) and not await w.inside(op)
    with pytest.raises(psycopg.errors.RaiseException, match="does not belong to the app"):
        w.con.execute("INSERT INTO sessions(token,org_id,user_id,expires,app) VALUES('t',1,%s,now(),'staff')", (w.id["ana@one.test"],))


async def test_a_sign_in_in_progress_belongs_to_its_app(w):
    code = w.code(OP)
    c, b = await w.staff_browser(), await w.browser()
    await w.start(c, OP)
    pending = w.cookie(c, "ontagio_staff_pending")
    for name in ("ontagio_pending", "ontagio_staff_pending"):
        r = await b.post("/api/login/verify", json={"code": code}, headers=H | {"Cookie": f"{name}={pending}"})
        assert (r.status, await r.json()) == (401, {"error": "signin_expired"})
    await w.start(b, MARTA)
    r = await (await w.staff_browser()).post("/api/login/verify", json={"code": "1"}, headers=H | {"Cookie": f"ontagio_staff_pending={w.cookie(b, 'ontagio_pending')}"})
    assert (r.status, await r.json()) == (401, {"error": "signin_expired"})
    assert (await w.post(c, "login/verify", code=code))[0] == 200


async def test_thirty_minutes_without_use_and_eight_hours_at_most(w):
    c = await w.at_work(OP)
    assert w.con.execute("SELECT round(extract(epoch FROM expires-now())/3600) FROM sessions").fetchone() == (8,)

    def later(minutes):
        by = timedelta(minutes=minutes)
        w.con.execute("UPDATE sessions SET seen=seen-%s,expires=expires-%s", (by, by))
    later(29)
    assert (await w.get(c, "state", header=False))[0] == 200            # the page asks by itself: this keeps nobody signed in
    later(2)
    assert (await w.get(c, "state"))[0] == 401
    c = await w.at_work(OP)
    for _ in range(16):
        later(29)
        assert (await w.get(c, "state"))[0] == 200                      # somebody used it
    later(29)
    assert (await w.get(c, "state"))[0] == 401                          # more than 8 hours
    marta = await w.person(MARTA)
    w.con.execute("UPDATE sessions SET seen=now()-interval '3 hours'")
    assert await w.inside(marta)                                        # customers have no such limit
    await auth.clean(w.db)
    assert {r[0] for r in w.con.execute("SELECT app FROM sessions")} == {"console"}


async def test_staff_accounts_can_do_little_with_themselves(w):
    c = await w.at_work(OP)
    for a in ("email", "totp-off", "totp-start"):
        assert (await c.post("/api/account/" + a, json=w.proof(OP) | {"email": "x@y.test"}, headers=H)).status == 404
    assert (await w.post(c, "account/recovery", password=PW))[0] in (400, 401)
    s, r = await w.post(c, "account/recovery", **w.proof(OP))
    assert s == 200 and len(r["recovery"]) == 10
    assert (await w.post(c, "account/password", **w.proof(OP, new="another long password")))[0] == 200 and w.n("devices") == 0


async def test_an_old_key_for_an_ai_ends(w):
    """In the console somebody of the staff could once make one."""
    w.ai = "ontmcp_" + "a" * 43
    w.con.execute("INSERT INTO mcp_tokens(org_id,user_id,name,token,expires) VALUES(1,%s,'x',%s,now()+interval '9 days')", (w.id[MARTA], auth.token_hash(w.ai)))
    c = await w.browser()
    assert await w.mcp(c) == 200
    for role in ("staff", "operator", "admin"):
        w.con.execute("UPDATE users SET role=%s WHERE email=%s", (role, MARTA))
        assert await w.mcp(c) == 401


def test_the_migration_revokes_them(cluster, tmp_path):
    name = "ontagio_test_staff_keys"
    cluster.create_database(name)
    files = sorted(pg.MIGRATIONS.glob("*.sql"))
    for f in files:
        if f.name < "0010":
            (tmp_path / f.name).write_text(f.read_text())
    with cluster.connect(name, pg.OWNER) as con, cluster.connect(name, pg.SUPER) as boss:
        pg.migrate(con, tmp_path)
        boss.execute("INSERT INTO orgs(slug,name) VALUES('x','X')")
        for i, role in enumerate(("customer", "viewer", "staff", "operator", "admin"), 1):
            boss.execute("INSERT INTO users(org_id,email,name,pw,role) VALUES(1,%s,'X','hash',%s)", (f"{role}@x.test", role))
            boss.execute("INSERT INTO mcp_tokens(org_id,user_id,name,token,expires) VALUES(1,%s,'x',%s,now()+interval '9 days')", (i, role))
        for f in files:
            (tmp_path / f.name).write_text(f.read_text())
        pg.migrate(con, tmp_path)
        assert boss.execute("SELECT token FROM mcp_tokens WHERE revoked IS NULL ORDER BY id").fetchall() == [("customer",), ("viewer",)]
        assert boss.execute("SELECT count(*) FROM pg_class WHERE relname IN ('users','mcp_tokens') AND relforcerowsecurity").fetchone() == (2,)


# --- what the database itself allows

READS = {
    "tickets": "id org_id agent_id number rule severity stage verdict count first_ts last_ts data closed_by closed_at",
    "agents": "id org_id name platform created last_seen version snapshot revoked", "events": "id org_id agent_id ts kind service src_ip suspicious data",
    "incidents": "id org_id ticket_id number status aware_at created fields approved_at notified_at dismiss_reason", "orgs": "id slug name plan created deactivated_at",
    "users": "id org_id email name role created joined_at deactivated_at erased_at", "staff_assignments": "id org_id user_id assigned_by assigned_at ended_at ended_by",
    "ticket_comments": "id org_id ticket_id user_id ts text", "alert_sends": "id org_id state done", "audit": "id org_id ts user_id actor action target details",
    "billing_events": "id org_id event type result received",
    # The catalog holds what creators made public; of the companies only the text of their reports is seen, not whose it is.
    "agent_definitions": "id repo created", "agent_versions": "id definition_id commit content sha256 name creator version level state note submitted_org submitted_by submitted_at checked_at reviewed_at",
    "agent_decisions": "id version_id ts user_id action creator note", "agent_reports": "id version_id ts text",
}
WRITES = {("tickets", "UPDATE", c) for c in ("stage", "verdict", "closed_by", "closed_at")} | {("ticket_comments", "INSERT", c) for c in ("org_id", "ticket_id", "user_id", "text")} \
    | {("audit", "INSERT", c) for c in ("org_id", "actor", "user_id", "action", "target", "details")} \
    | {("agent_versions", "UPDATE", c) for c in ("state", "note", "reviewed_at")} | {("agent_decisions", "INSERT", c) for c in ("version_id", "user_id", "action", "creator", "note")}


def test_the_rights_are_exactly_these(root):
    """No password, secret, code, token, key, amount or setting: whatever is not in the list is refused, also in tables of later versions."""
    found = root.execute("SELECT table_name,privilege_type,column_name FROM information_schema.column_privileges WHERE grantee IN ('ontagio_staff','PUBLIC') AND table_schema='public'").fetchall()
    assert {f for f in found if f[1] == "SELECT"} == {(t, "SELECT", c) for t, cs in READS.items() for c in cs.split()}
    assert {f for f in found if f[1] != "SELECT"} == WRITES
    assert root.execute("SELECT table_name FROM information_schema.table_privileges WHERE grantee IN ('ontagio_staff','PUBLIC') AND table_schema='public' AND privilege_type NOT IN ('SELECT')").fetchall() == []
    assert root.execute("SELECT rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolreplication,rolinherit FROM pg_roles WHERE rolname='ontagio_staff'").fetchone() == (False,) * 6
    for table, using, check in root.execute("SELECT tablename,qual,with_check FROM pg_policies WHERE 'ontagio_staff'=ANY(roles)").fetchall():
        for rule in (using, check):
            assert rule is None or "staff_role()" in rule or "staff_companies()" in rule, (table, rule)
    may = root.execute("SELECT p.proname FROM pg_proc p WHERE p.prosecdef AND has_function_privilege('ontagio_staff',p.oid,'EXECUTE')").fetchall()
    assert {m[0] for m in may} == {"staff_role", "staff_companies"}


async def test_nothing_without_a_named_person(w):
    async with w.inner.pools[pg.STAFF].connection() as con:
        for t, columns in READS.items():
            assert await rows(con, f"SELECT {columns.split()[0]} FROM {t}") == [], t
    w.con.execute("UPDATE users SET deactivated_at=now() WHERE email=%s", (L1,))
    w.con.execute("UPDATE users SET joined_at=NULL,pw='' WHERE email=%s", (OP,))
    for email in (None, MARTA, "vera@one.test", L1, OP):             # nobody, customers, a deactivated colleague, one who has not joined
        for t, columns in READS.items():
            assert await w.sql(email, None, f"SELECT {columns.split()[0]} FROM {t}") == [], (email, t)
            assert await w.sql(email, 1, f"SELECT {columns.split()[0]} FROM {t}") == [], (email, t)


async def test_each_role_sees_only_its_companies(w):
    w.con.execute("INSERT INTO ticket_comments(org_id,ticket_id,user_id,text) SELECT org_id,id,%s,'x' FROM tickets", (w.id[OP],))
    for email, orgs in ((L1, {1}), (L1B, set()), (ADMIN, set()), (OP, {1, 2})):
        for t in ("tickets", "agents", "events", "ticket_comments"):
            assert {r["org_id"] for r in await w.sql(email, None, f"SELECT org_id FROM {t}")} == orgs, (email, t)
            assert {r["org_id"] for r in await w.sql(email, 2, f"SELECT org_id FROM {t}")} == orgs & {2}
        assert {r["org_id"] for r in await w.sql(email, None, "SELECT org_id FROM incidents")} == ({1, 2} if email == OP else set())
        found = {r["role"] for r in await w.sql(email, None, "SELECT role FROM users")}
        assert found == ({"admin", "operator", "staff"} | ({"customer", "viewer"} if email == ADMIN else set()))
        assert len(await w.sql(email, None, "SELECT id FROM staff_assignments")) == (email in (L1, ADMIN))
        assert {r["org_id"] for r in await w.sql(email, 1, "SELECT org_id FROM audit WHERE user_id IS DISTINCT FROM %s", w.id[email])} == set()
    assert {r["id"] for r in await w.sql(L1, None, "SELECT id FROM orgs")} == {1} and len(await w.sql(ADMIN, None, "SELECT id FROM orgs")) == 3
    w.assign(ADMIN, 2)
    assert {r["org_id"] for r in await w.sql(ADMIN, None, "SELECT org_id FROM tickets")} == {2}
    w.con.execute("UPDATE orgs SET deactivated_at=now() WHERE id=1")
    assert await w.sql(L1, None, "SELECT id FROM tickets") == [] and {r["org_id"] for r in await w.sql(OP, None, "SELECT org_id FROM tickets")} == {2}


async def test_what_the_staff_role_cannot_write(w):
    me, op = w.id[L1], w.id[OP]
    denied, limits, rls = psycopg.errors.InsufficientPrivilege, psycopg.errors.RaiseException, psycopg.errors.InsufficientPrivilege
    for email, org, error, text in (
            (OP, 1, limits, "UPDATE tickets SET verdict='breach',stage='L3' WHERE number=1"), (OP, 1, limits, "UPDATE tickets SET verdict='breach' WHERE number=1"),
            (OP, 1, limits, f"UPDATE tickets SET stage='closed',verdict='resolved',closed_by={op},closed_at=now() WHERE number=3"), (OP, 1, limits, "UPDATE tickets SET verdict='' WHERE number=3"),
            (OP, 1, limits, f"UPDATE tickets SET stage='closed',verdict='resolved',closed_by={me},closed_at=now() WHERE number=1"), (OP, 1, limits, "UPDATE tickets SET stage='L1' WHERE number=2"),
            (OP, 1, limits, f"UPDATE tickets SET stage='closed',verdict='breach',closed_by={op},closed_at=now() WHERE number=1"),
            (OP, 1, denied, "UPDATE incidents SET status='approved'"), (OP, 1, denied, "UPDATE tickets SET severity='low'"), (OP, 1, denied, "DELETE FROM tickets"), (OP, 1, denied, "DELETE FROM audit"),
            (ADMIN, 1, denied, f"INSERT INTO staff_assignments(org_id,user_id,assigned_by) VALUES(1,{me},{me})"), (ADMIN, 1, denied, "UPDATE users SET role='admin'"), (ADMIN, 1, denied, "UPDATE orgs SET plan='dora'"),
            (L1, 1, rls, f"INSERT INTO ticket_comments(org_id,ticket_id,user_id,text) VALUES(1,1,{op},'as somebody else')"),
            (L1, 1, rls, f"INSERT INTO ticket_comments(org_id,ticket_id,user_id,text) VALUES(2,4,{me},'another company')"),
            (L1, 2, rls, f"INSERT INTO ticket_comments(org_id,ticket_id,user_id,text) VALUES(2,4,{me},'not assigned')"),
            (L1, None, rls, f"INSERT INTO ticket_comments(org_id,ticket_id,user_id,text) VALUES(1,1,{me},'no company named')"),
            (L1, 1, rls, f"INSERT INTO audit(org_id,actor,user_id,action,target) VALUES(1,'user',{op},'x','y')"), (L1, 2, rls, f"INSERT INTO audit(org_id,actor,user_id,action,target) VALUES(2,'user',{me},'x','y')"),
            (OP, 1, denied, "SELECT pw FROM users"), (OP, 1, denied, "SELECT totp FROM users"), (OP, 1, denied, "SELECT token FROM agents"), (OP, 1, denied, "SELECT * FROM mcp_tokens"),
            (OP, 1, denied, "SELECT * FROM sessions"), (OP, 1, denied, "SELECT * FROM auth_log"), (OP, 1, denied, "SELECT * FROM incident_history"), (OP, 1, denied, "SELECT * FROM responses"),
            (OP, 1, denied, "SET ROLE ontagio_owner"), (OP, 1, denied, "ALTER TABLE tickets DISABLE ROW LEVEL SECURITY"), (OP, 1, denied, "SELECT cases_left(1)")):
        with pytest.raises(error):
            await w.sql(email, org, text)
    before = w.all("tickets")
    assert await w.sql(OP, None, "UPDATE tickets SET stage='L3' WHERE number=1") == 0 and await w.sql(L1, 2, "UPDATE tickets SET stage='L3'") == 0
    assert w.all("tickets") == before
    for sql, match in (("DELETE FROM staff_assignments", "append only"), ("DELETE FROM ticket_comments", "append only"), ("UPDATE ticket_comments SET text='x'", "append only")):
        with pytest.raises(psycopg.Error, match=match):         # not even the superuser, by mistake
            w.con.execute(sql)
    w.con.execute("UPDATE staff_assignments SET ended_at=now()")
    with pytest.raises(psycopg.Error, match="has ended"):
        w.con.execute("UPDATE staff_assignments SET ended_at=NULL")


async def test_a_connection_given_back_names_nobody(w):
    async def work(i):
        email, orgs = ((L1, {1}), (OP, {1, 2}), (L1B, set()))[i % 3]
        assert {r["org_id"] for r in await w.sql(email, None, "SELECT org_id FROM tickets")} == orgs
    await asyncio.gather(*(work(i) for i in range(60)))
    pool = w.inner.pools[pg.STAFF]
    held = [await pool.getconn() for _ in range(pool.max_size)]
    try:
        for con in held:
            assert await one(con, "SELECT current_staff() AS who,current_org() AS org,(SELECT count(*) FROM tickets) AS n") == {"who": None, "org": None, "n": 0}
    finally:
        for con in held:
            await pool.putconn(con)


# --- looking and working

async def test_overview(w):
    w.con.execute("UPDATE tickets SET first_ts=now()-interval '3 days' WHERE number=2")
    w.con.execute("UPDATE tickets SET first_ts=now()-interval '9 days',severity='critical' WHERE number=3")
    before = w.lines(1)
    s, r = await w.get(await w.at_work(L1), "state")
    assert s == 200 and [c["id"] for c in r["companies"]] == [1] and r["ages"] == {"day": 1, "week": 1, "older": 1} and r["admin"] is None
    one_ = r["companies"][0]
    assert one_["open"] == {"high": 2, "critical": 1} and one_["silent"] == 1 and (one_["deadline"], one_["cases"]) == (None, 0)           # clocks are for operators
    _, r = await w.get(await w.at_work(OP), "state")
    assert {c["id"]: c["cases"] for c in r["companies"]} == {1: 1, 2: 1, w.own: 0} and abs(r["companies"][-1]["deadline"] - time.time() - 71 * 3600) < 60
    _, r = await w.get(await w.at_work(ADMIN), "state")
    assert r["companies"] == [] and set(r["ages"].values()) == {0}
    assert "host-1" not in str(r) and "@one.test" not in str(r) and w.lines(1) == before            # numbers are not an opening


async def test_notices_for_the_admin(w):
    """Payment messages and lost alerts: that they exist, whose, and nothing to press. No amounts."""
    w.con.execute("INSERT INTO billing_events(event,type,at,plan,result,amount,currency) VALUES('evt_1','payment.failed',now(),'aepd','unknown_checkout',424242,'eur')")
    for reason in ("mismatch", "second_payment", "stale"):
        w.con.execute("INSERT INTO audit(org_id,actor,action,target,details) VALUES(1,'billing','billing.message_refused',%s,jsonb_build_object('reason',%s::text))", (f"evt_{reason}", reason))
    alert = w.con.execute("INSERT INTO alerts(org_id,kind,state) VALUES(1,'test','out') RETURNING id").fetchone()[0]
    w.con.execute("INSERT INTO alert_sends(org_id,alert_id,channel,user_id,state,done) VALUES(1,%s,'email',%s,'failed',now())", (alert, w.id[MARTA]))
    c = await w.at_work(ADMIN)
    r = (await w.get(c, "state"))[1]["admin"]
    assert {(p["org_id"], p["what"]) for p in r["payments"]} == {(None, "unknown_checkout"), (1, "mismatch"), (1, "second_payment")} and "4242" not in str(r)
    assert [(a["org_id"], a["n"]) for a in r["failed_alerts"]] == [(1, 1)] and MARTA not in str(r)
    assert [(p["email"], p["role"]) for p in r["staff"]][0] == (ADMIN, "admin") and {tuple(o["assigned"]) for o in r["companies"]} == {(w.id[L1],), ()}
    for email in (L1, OP):
        assert (await w.get(await w.at_work(email), "state"))[1]["admin"] is None
        assert await w.sql(email, None, "SELECT id FROM billing_events") == [] and await w.sql(email, None, "SELECT id FROM alert_sends") == []


async def test_every_opening_is_in_the_companys_log_once_an_hour(w):
    c, op, admin = await w.at_work(L1), await w.at_work(OP), await w.at_work(ADMIN)
    rs = await asyncio.gather(*(w.get(c, "companies/1") for _ in range(6)))
    assert {s for s, _ in rs} == {200}
    await w.get(op, "companies/1")
    await w.get(admin, "admin/companies/1")
    await w.get(admin, "companies/1")           # refused: not an opening
    assert w.lines(1, "staff.view") == [(w.id[L1], "staff.view", "company"), (w.id[OP], "staff.view", "company"), (w.id[ADMIN], "staff.view", "people")] and w.lines(2, "staff.view") == []
    w.con.execute("SET session_replication_role=replica")
    w.con.execute("UPDATE audit SET ts=ts-interval '61 minutes'")
    w.con.execute("SET session_replication_role=origin")
    await w.get(c, "companies/1")
    assert len(w.lines(1, "staff.view")) == 4
    # the customer sees that Ontagio looked, without a name
    log = (await w.state(await w.person(MARTA)))["audit"]
    assert [(a["actor"], a["target"]) for a in log if a["action"] == "staff.view"][0] == ("Ontagio", "company") and "staff.test" not in str(log)
    assert "@" not in str(w.lines(1))


async def test_what_a_company_shows(w):
    s, r = await w.get(await w.at_work(L1), "companies/1")
    assert s == 200 and [t["number"] for t in r["tickets"]] == [1, 2, 3] or {t["number"] for t in r["tickets"]} == {1, 2, 3}
    assert r["agents"][0]["status"] == "silent" and r["events"][0]["src_ip"] == "203.0.113.9" and r["cases"] is None and "secret nature" not in str(r) and "token" not in str(r)
    _, r = await w.get(await w.at_work(OP), "companies/2")
    assert r["cases"][0]["fields"]["nature"] == "secret nature" and set(r["cases"][0]["fields"]) == set(cases.FIELDS) and abs(r["cases"][0]["deadline"] - time.time() - 71 * 3600) < 60


async def test_tickets(w):
    c = await w.at_work(L1)
    text = "<b>Port 4444</b>\nis a test"
    assert (await w.post(c, "companies/1/tickets/1", action="comment", text=text))[0] == 200
    assert (await w.post(c, "companies/1/tickets/1", action="escalate"))[0] == 200
    assert (await w.post(c, "companies/1/tickets/1", action="escalate"))[1] == {"error": "already_l3"}
    assert (await w.post(c, "companies/1/tickets/1", action="false_positive"))[0] == 200
    assert (await w.post(c, "companies/1/tickets/1", action="resolved"))[1] == {"error": "ticket_closed"}
    assert (await w.post(c, "companies/1/tickets/1", action="comment", text="after the end"))[0] == 200
    for bad, code in ((" ", "text_needed"), ("x" * 2001, "too_big")):
        assert (await w.post(c, "companies/1/tickets/1", action="comment", text=bad)) == (400, {"error": code})
    me = w.id[L1]
    assert w.lines(1)[-4:] == [(me, "ticket.comment", "ticket:1"), (me, "ticket.escalate", "ticket:1"), (me, "ticket.close", "ticket:1"), (me, "ticket.comment", "ticket:1")]
    assert w.con.execute("SELECT stage,verdict,closed_by FROM tickets WHERE org_id=1 AND number=1").fetchone() == ("closed", "false_positive", me)
    assert w.con.execute("SELECT stage FROM tickets WHERE org_id=2 AND number=1").fetchone() == ("L1",)
    t = next(t for t in (await w.get(c, "companies/1"))[1]["tickets"] if t["number"] == 1)
    assert [x["text"] for x in t["comments"]] == [text, "after the end"] and t["closed_by"] == t["comments"][0]["by"] == L1
    # and the company can still say that it was a breach
    marta = await w.person(MARTA)
    assert (await w.post(marta, "tickets/1", action="breach", aware_at=time.time() - 60))[0] == 200
    t = next(t for t in (await w.get(c, "companies/1"))[1]["tickets"] if t["number"] == 1)
    assert (t["stage"], t["verdict"], t["closed_by"]) == ("closed", "breach", L1)
    # the customer reads it, from "Ontagio"; the other company does not
    s = await w.state(await w.person(MARTA))
    t = next(t for t in s["tickets"] if t["number"] == 1)
    assert t["comments"][0]["text"] == text and t["closed_by"] == "Ontagio" and "staff.test" not in str(s)
    assert "4444" not in str(await w.state(await w.person("b@two.test")))


@pytest.mark.parametrize("verdict,code", [("risk", "is_risk"), ("breach", "is_breach")])
async def test_what_the_company_said_stays(w, verdict, code):
    """The staff may still comment and raise it, not close it: then the company would lose its own decision."""
    c, marta = await w.at_work(L1), await w.person(MARTA)
    assert (await w.post(marta, "tickets/1", action=verdict, aware_at=time.time() - 60))[0] == 200
    for action in ("resolved", "false_positive"):
        assert await w.post(c, "companies/1/tickets/1", action=action) == (403, {"error": code})
        with pytest.raises(psycopg.errors.RaiseException, match="may only raise or close"):
            await w.sql(L1, 1, "UPDATE tickets SET stage='closed',verdict=%s,closed_by=%s,closed_at=now() WHERE number=1", action, w.id[L1])
    assert (await w.post(c, "companies/1/tickets/1", action="comment", text="call us"))[0] == 200
    assert (await w.post(c, "companies/1/tickets/1", action="escalate"))[0] == (200 if verdict == "risk" else 400)
    assert w.con.execute("SELECT stage,verdict FROM tickets WHERE org_id=1 AND number=1").fetchone() == ("L3", verdict)
    assert (await w.post(marta, "tickets/1", action="resolved"))[0] == (200 if verdict == "risk" else 400)          # a breach has an open case


# --- something changes while a request waits

WAITS = [("companies/1/tickets/1", {"action": "comment", "text": "late"}), ("companies/1/tickets/1", {"action": "escalate"}), ("companies/1/tickets/2", {"action": "resolved"})]
OWN = {f"/api/admin/companies/{N}/assign/{U}", f"/api/admin/companies/{N}/unassign/{U}", f"/api/admin/companies/{N}/deactivate", f"/api/admin/users/{N}/deactivate", f"/api/admin/users/{N}/erase"}


def test_the_lists_are_complete():
    """Each route that changes something is tested while a change waits: tickets with WAITS, the admin's with OWN."""
    changing = {p for m, p in ROUTES if m == "POST"} - {"/api/logout", "/api/account/{action}", f"/api/admin/agents/{N}"}         # the own account, and the catalog, which belongs to no company: test_catalog.py
    assert changing == OWN | {f"/api/companies/{N}/tickets/{T}"}


async def role_lowered(w, con):
    await con.execute("UPDATE users SET role='customer' WHERE id=%s", (w.id[L1],))

ENDS = {
    "unassigned": (lambda w, con: people.unassign(con, 1, w.id[L1], w.id[ADMIN]), (404, {"error": "not_found"})),
    "deactivated": (lambda w, con: people.deactivate_user(con, w.keys, w.id[L1], "local"), (401, {"error": "signed_out"})),
    "company closed": (lambda w, con: people.deactivate_org(con, w.keys, 1, "local", people.deactivate_sentence("one")), (404, {"error": "not_found"})),
    "role lowered": (role_lowered, (401, {"error": "signed_out"})),
}


@pytest.mark.parametrize("how", ENDS)
async def test_nothing_happens_after_the_end(w, monkeypatch, how):
    c, (end, answer) = await w.at_work(L1), ENDS[how]
    real, waiting = w.inner.acting_for, []

    def acting_for(*args, **more):
        waiting.append(args)
        return real(*args, **more)
    monkeypatch.setattr(w.inner, "acting_for", acting_for)
    before = w.all("tickets"), w.all("ticket_comments")
    async with w.db.door() as con:
        await lock_org(con, w.own if how == "deactivated" else 1)
        await end(w, con)
        jobs = [asyncio.create_task(w.post(c, path, **body)) for path, body in WAITS]
        for _ in range(100):
            if len(waiting) == len(jobs):
                break
            await asyncio.sleep(.02)
        await asyncio.sleep(.3)
        assert len(waiting) == len(jobs) and not any(j.done() for j in jobs)
    assert [await j for j in jobs] == [answer] * len(jobs)
    assert (w.all("tickets"), w.all("ticket_comments")) == before
    assert not [a for a in w.lines(1) if a[0] == w.id[L1] and a[1].startswith("ticket.")]


async def test_the_same_requests_work_otherwise(w):
    c = await w.at_work(L1)
    assert [(await w.post(c, path, **body))[0] for path, body in WAITS] == [200] * len(WAITS)


@pytest.mark.parametrize("path,typed", [("admin/companies/1/assign/{l1b}", ""), ("admin/companies/1/unassign/{l1}", ""), ("admin/companies/1/deactivate", "deactivate company one"),
                                        ("admin/users/{vera}/deactivate", "deactivate user {vera}"), ("admin/users/{gone}/erase", "erase user {gone}")])
@pytest.mark.parametrize("lowered", [False, True])
async def test_nor_what_an_admin_does(w, monkeypatch, path, typed, lowered):
    """The admin has proved who it is; while the request waits for the company, somebody deactivates the admin or takes the role."""
    await w.end("ana@one.test")
    c, body = await w.at_work(ADMIN2), w.proof(ADMIN2)
    names = {"l1": w.id[L1], "l1b": w.id[L1B], "vera": w.id["vera@one.test"], "gone": w.id["ana@one.test"]}
    look = ("orgs", "staff_assignments", "tickets")
    before = {t: w.all(t) for t in look}
    who = w.con.execute("SELECT id,email,name,deactivated_at,erased_at FROM users WHERE id<>%s ORDER BY id", (w.id[ADMIN2],)).fetchall()
    async with w.db.door() as con:
        await lock_org(con, 1)
        job = asyncio.create_task(w.post(c, path.format(**names), **body, typed=typed.format(**names)))
        await asyncio.sleep(.6)
        assert not job.done()
        if lowered:
            w.con.execute("UPDATE users SET role='operator' WHERE id=%s", (w.id[ADMIN2],))
        else:
            await w.end(ADMIN2)
    assert await job == ((403, {"error": "not_allowed"}))
    assert {t: w.all(t) for t in look} == before
    assert w.con.execute("SELECT id,email,name,deactivated_at,erased_at FROM users WHERE id<>%s ORDER BY id", (w.id[ADMIN2],)).fetchall() == who


# --- what an admin does

async def test_password_code_and_sentence_are_needed(w):
    c, vera = await w.at_work(ADMIN), w.id["vera@one.test"]
    for path, typed in ((f"admin/users/{vera}/deactivate", f"deactivate user {vera}"), ("admin/companies/1/deactivate", "deactivate company one"), (f"admin/companies/1/assign/{w.id[L1B]}", None),
                        (f"admin/companies/1/unassign/{w.id[L1]}", None)):
        if typed:
            assert (await w.post(c, path, **w.proof(ADMIN, typed="yes")))[1] == {"error": "confirmation_needed"}
        assert (await w.post(c, path, password="wrong", code=w.code(ADMIN), typed=typed))[1] == {"error": "bad_password"}
        w.code(ADMIN)
        assert (await w.post(c, path, password=PW, typed=typed))[0] in (400, 401)
        assert (await w.post(c, path, password=PW, code="123", typed=typed))[1] == {"error": "wrong_code"}
    assert w.n("users", "deactivated_at IS NOT NULL") == 0 and w.n("orgs", "deactivated_at IS NOT NULL") == 0 and w.n("staff_assignments", "ended_at IS NULL") == 1


async def test_assigning(w):
    c, new = await w.at_work(ADMIN), await w.at_work(L1B)

    async def do(verb, email, org=1):
        return await w.post(c, f"admin/companies/{org}/{verb}/{w.id[email]}", **w.proof(ADMIN))
    assert (await w.get(new, "companies/1"))[0] == 404
    assert (await do("assign", L1B))[0] == 200 and (await w.get(new, "companies/1"))[0] == 200 and (await w.get(new, "companies/2"))[0] == 404
    assert await do("assign", L1B) == (400, {"error": "already_assigned"})
    for email, code in ((OP, "sees_all"), (MARTA, "not_staff")):
        assert await do("assign", email) == (400, {"error": code})
    assert (await do("assign", L1B, 999))[0] == 404 and (await do("unassign", OP))[0] == 404
    assert (await do("unassign", L1B))[0] == 200 and (await w.get(new, "companies/1"))[0] == 404 and (await do("assign", L1B))[0] == 200
    assert w.n("staff_assignments", "user_id=%s", w.id[L1B]) == 2                       # a new row; the old one stays
    me, target = w.id[ADMIN], f"user:{w.id[L1B]}"
    assert [x for x in w.lines(1) if x[1] in ("staff.assign", "staff.unassign")] == [(me, "staff.assign", target), (me, "staff.unassign", target), (me, "staff.assign", target)]
    # an admin too sees tickets only when assigned, and that is written down
    assert (await w.get(c, "companies/1"))[0] == 404 and (await do("assign", ADMIN))[0] == 200 and (await w.get(c, "companies/1"))[0] == 200
    assert (me, "staff.assign", f"user:{me}") in w.lines(1)
    rs = await asyncio.gather(*(w.sql(L1, None, "SELECT id FROM tickets") for _ in range(3)))
    assert all(len(r) == 3 for r in rs)


async def test_people_and_companies(w, tmp_path):
    c, vera = await w.at_work(ADMIN), w.id["vera@one.test"]
    s, r = await w.get(c, "admin/companies/1")
    assert s == 200 and len(r["people"]) == 3 and r["cases_left"]["n"] == 1 and abs(r["cases_left"]["deadline"] - time.time() - 71 * 3600) < 60 and "pw" not in str(r)
    looker = await w.person("vera@one.test")
    assert (await w.post(c, f"admin/users/{vera}/erase", **w.proof(ADMIN, typed=f"erase user {vera}")))[1] == {"error": "still_active"}
    assert (await w.post(c, f"admin/users/{vera}/deactivate", **w.proof(ADMIN, typed=f"deactivate user {vera}")))[0] == 200 and not await w.inside(looker)
    assert (await w.post(c, f"admin/users/{vera}/erase", **w.proof(ADMIN, typed=f"erase user {vera}")))[0] == 200 and w.everywhere("vera@one.test") == set()
    assert (await w.post(c, "admin/companies/1/deactivate", **w.proof(ADMIN, typed="deactivate company one")))[1] == {"people": 2, "agents": 1, "cases": 1}
    assert w.n("staff_assignments", "ended_at IS NULL") == 0 and w.con.execute("SELECT ended_by FROM staff_assignments").fetchone() == (w.id[ADMIN],)
    assert (w.id[ADMIN], "staff.unassign", f"user:{w.id[L1]}") in w.lines(1)
    assert (await w.post(c, f"admin/companies/{w.own}/deactivate", **w.proof(ADMIN, typed="deactivate company _ontagio")))[1] == {"error": "staff_company"}
    assert (await w.get(c, "admin/companies/1"))[0] == 200              # the admin may still see who was there


async def test_a_colleague_leaves(w):
    """Assignments end in every company, sessions at once, erasing keeps the number."""
    w.assign(L1, 2)
    c, gone, n = await w.at_work(ADMIN), await w.at_work(L1), w.id[L1]
    await w.post(gone, "companies/1/tickets/1", action="comment", text="mine")
    assert (await w.post(c, f"admin/users/{n}/deactivate", **w.proof(ADMIN, typed=f"deactivate user {n}")))[0] == 200
    assert not await w.inside(gone) and (await w.start(gone, L1))[0] == 401
    assert w.con.execute("SELECT org_id,ended_by FROM staff_assignments WHERE ended_at IS NOT NULL ORDER BY org_id").fetchall() == [(1, w.id[ADMIN]), (2, w.id[ADMIN])]
    for org in (1, 2):
        assert w.lines(org)[-1] == (w.id[ADMIN], "staff.unassign", f"user:{n}")
    assert (await w.post(c, f"admin/companies/1/assign/{n}", **w.proof(ADMIN)))[1] == {"error": "not_staff"}
    assert (await w.post(c, f"admin/users/{n}/erase", **w.proof(ADMIN, typed=f"erase user {n}")))[0] == 200
    assert w.everywhere(L1) == set() and w.n("ticket_comments", "user_id=%s", n) == 1 and w.n("staff_assignments", "user_id=%s", n) == 2


async def test_the_last_admin_stays(w):
    c, a, b = await w.at_work(ADMIN), w.id[ADMIN], w.id[ADMIN2]
    assert (await w.post(c, f"admin/users/{b}/deactivate", **w.proof(ADMIN, typed=f"deactivate user {b}")))[0] == 200
    assert (await w.post(c, f"admin/users/{a}/deactivate", **w.proof(ADMIN, typed=f"deactivate user {a}")))[1] == {"error": "last_admin"} and await w.inside(c)


async def test_two_admins_at_once_from_both_programs(w):
    """The staff app here, a local command there: one of the two admins is always left, and nothing hangs."""
    before = deadlocks(w)
    a, b = w.id[ADMIN], w.id[ADMIN2]
    for turn in range(8):
        c = await w.at_work(ADMIN)
        body = w.proof(ADMIN, typed=f"deactivate user {b}")
        rs = await asyncio.wait_for(asyncio.gather(w.post(c, f"admin/users/{b}/deactivate", **body), w.end(ADMIN), return_exceptions=True), 30)
        assert w.n("users", "role='admin' AND deactivated_at IS NULL") == 1, rs
        w.con.execute("UPDATE users SET deactivated_at=NULL WHERE id=ANY(%s)", ([a, b],))
    assert deadlocks(w) == before


# --- the two programs side by side

async def test_no_deadlocks_with_the_console_at_work(w):
    before = deadlocks(w)
    marta, ana = await w.person(MARTA), await w.person("ana@one.test")
    l1, op = await w.at_work(L1), await w.at_work(OP)
    for turn in range(4):
        n = 10 + turn
        w.con.execute("INSERT INTO tickets(org_id,number,rule,dedupe,severity,stage,count,first_ts,last_ts,data) VALUES(1,%s,'r',%s,'low','L1',1,now(),now(),'{}')", (n, f"t{n}"))
        admin, extra = await w.at_work(ADMIN), w.proof(ADMIN)

        async def assign():
            async with w.staff_door.work(company=1) as con:
                await (people.assign if turn % 2 == 0 else people.unassign)(con, 1, w.id[L1B], w.id[ADMIN])
            return 200, {}
        rs = await asyncio.wait_for(asyncio.gather(
            w.post(marta, f"tickets/{n}", action="resolved"), w.post(l1, f"companies/1/tickets/{n}", action="false_positive"), w.post(op, f"companies/1/tickets/{n}", action="comment", text="x"),
            w.post(ana, "settings", org="One", dpo="d"), w.get(l1, "companies/1"), w.get(op, "companies/1"), w.get(op, "companies/2"), w.get(admin, "state"), assign(),
            w.start(await w.browser(), MARTA, "wrong"), w.post(admin, "account/recovery", **extra), auth.clean(w.db)), 40)
        assert [r[0] for r in rs[2:9]] == [200] * 7 and sorted(r[0] for r in rs[:2]) == [200, 400], rs
    for i, email in enumerate((L1B, OP, "vera@one.test")):          # and people who leave meanwhile
        rs = await asyncio.wait_for(asyncio.gather(w.end(email), w.post(l1, "companies/1/tickets/1", action="comment", text="x"), w.post(marta, "layout", layout={}), w.get(l1, "companies/1")), 40)
        assert [r[0] for r in rs[1:]] == [200] * 3
    assert deadlocks(w) == before


async def test_a_busy_company_blocks_nobody_else(w):
    """Somebody holds the lock of company One for a long time, and many wait for it."""
    op, marta, bob, admin = await w.at_work(OP), await w.person(MARTA), await w.person("b@two.test"), await w.at_work(ADMIN)
    async with w.db.door() as con:
        await lock_org(con, 1)
        jobs = [asyncio.create_task(w.post(op, "companies/1/tickets/1", action="comment", text=str(i))) for i in range(20)]
        jobs += [asyncio.create_task(w.post(marta, "layout", layout={"a": i})) for i in range(10)]
        await asyncio.sleep(.3)
        began = time.monotonic()
        for good in (w.get(op, "companies/2"), w.get(op, "companies/1"), w.get(op, "state"), w.post(op, "companies/2/tickets/1", action="comment", text="other company"),
                     w.get(admin, "admin/companies/2"), w.post(bob, "tickets/2", action="resolved")):
            assert (await asyncio.wait_for(good, 5))[0] == 200
        assert (await asyncio.wait_for(bob.get("/api/state"), 5)).status == 200
        assert time.monotonic() - began < 4
    assert {(await j)[0] for j in jobs} <= {200, 503}


async def test_a_wait_has_an_end(w, monkeypatch):
    real = w.inner.acting_for
    monkeypatch.setattr(w.inner, "acting_for", lambda *a: real(*a, seconds=.3))
    c = await w.at_work(L1)
    async with w.db.door() as con:
        await lock_org(con, 1)
        assert await w.post(c, "companies/1/tickets/1", action="escalate") == (503, {"error": "busy"})
    assert (await w.post(c, "companies/1/tickets/1", action="escalate"))[0] == 200


async def test_without_the_right_there_is_no_wait(w):
    """Somebody without an assignment learns nothing from a busy company, not even that it is busy, and takes nobody's place."""
    c, admin, op = await w.at_work(L1), await w.at_work(ADMIN), await w.at_work(OP)
    async with w.db.door() as con:
        await lock_org(con, 2)
        began = time.monotonic()
        rs = await asyncio.gather(*(w.post(x, f"companies/{n}/tickets/1", action="escalate") for x in (c, admin) for n in (2, 999) for _ in range(4)))
        assert rs == [(404, {"error": "not_found"})] * 16 and time.monotonic() - began < 1.5 and not w.inner.changing.used
        assert (await w.post(op, "companies/1/tickets/1", action="escalate"))[0] == 200


async def test_three_busy_companies_hold_up_a_fourth_only_shortly(w):
    op = await w.at_work(OP)
    third, fourth = [r[0] for r in w.con.execute("INSERT INTO orgs(slug,name) VALUES('three','Three'),('four','Four') RETURNING id").fetchall()]
    for n in (third, fourth):
        w.con.execute("INSERT INTO tickets(org_id,number,rule,dedupe,severity,stage,count,first_ts,last_ts,data) VALUES(%s,1,'r','d','low','L1',1,now(),now(),'{}')", (n,))
    async with w.db.door() as con:
        for org in (1, 2, third):
            await lock_org(con, org)
        jobs = [asyncio.create_task(w.post(op, f"companies/{org}/tickets/1", action="comment", text="x")) for org in (1, 2, third)]
        await asyncio.sleep(.3)
        began = time.monotonic()
        assert (await w.post(op, f"companies/{fourth}/tickets/1", action="comment", text="x"))[0] == 200 and time.monotonic() - began < 4
        assert [(await j)[0] for j in jobs] == [503] * 3


@pytest.mark.parametrize("part", ["company", "people"])
async def test_the_access_ends_while_a_page_is_read(w, monkeypatch, part):
    """Not a 500, no half page, and no line in the log about an opening that did not happen."""
    email, path = (L1, "companies/1") if part == "company" else (ADMIN, "admin/companies/1")
    c, real, before = await w.at_work(email), staff.rows, len(w.lines(1))

    async def slow(con, sql, args=()):
        if "FROM tickets t" in sql or "joined_at" in sql:
            w.con.execute("UPDATE staff_assignments SET ended_at=now() WHERE ended_at IS NULL")
            if part == "people":
                w.con.execute("UPDATE users SET role='staff' WHERE email=%s", (ADMIN,))
        return await real(con, sql, args)
    monkeypatch.setattr(staff, "rows", slow)
    assert await w.get(c, path) == (404, {"error": "not_found"}) and len(w.lines(1)) == before


async def test_guessing_a_colleagues_codes_raises_a_ticket(w):
    """The only thing for which the staff app uses the console's role."""
    w.code(OP)
    c = await w.staff_browser()
    await wrong_codes(w, signin.FAILS_PER_DAY - 1, OP)
    w.con.execute("SET session_replication_role=replica")
    w.con.execute("UPDATE auth_log SET ts=ts-interval '1 hour'")
    w.con.execute("SET session_replication_role=origin")
    await w.start(c, OP)
    await w.post(c, "login/verify", code="000000")
    await w.staff_door.drain()
    w.con.execute("SET session_replication_role=replica")           # its times were changed above, so its proof is broken
    w.con.execute("TRUNCATE auth_log")
    w.con.execute("SET session_replication_role=origin")
    assert w.n("tickets", "org_id=%s AND rule='second_factor_guessing'", w.own) == 1 and w.n("tickets", "org_id<>%s", w.own) == 6
