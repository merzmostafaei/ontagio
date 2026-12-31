"""Nobody acts after the deactivation. The session of a request is checked first, and the change is made in a later transaction;
in between the request may wait. A new route that changes something must be added here: to CHANGES, with a request that would
work, if it uses db.acting(); or to OTHERWISE, with the reason why it needs no such check."""
import asyncio

import pytest

from ontagio import billing, catalog, people
from test_people import MARTA, Crew, w          # noqa: F401
from test_signin import PW

N = "{n}"
CHANGES = {
    # first: it reads before it waits, so it must get a connection before the others hold them all
    "/api/export": ("export", {"panel": 1, "range": "24h", "format": "zip", "lang": "es", "hide": False}),
    f"/api/tickets/{N}": ("tickets/3", {"action": "resolved"}),
    f"/api/incidents/{N}": ("incidents/1", {"action": "notified"}),
    "/api/services": ("services", {"name": "late", "system": "linux", "logs": [{"from": "ssh"}]}),
    f"/api/agents/{N}/revoke": ("agents/1/revoke", {}),
    f"/api/services/{N}/command": ("services/1/command", {}), f"/api/services/{N}/cancel": ("services/1/cancel", {}),
    f"/api/services/{N}/has": ("services/1/has", {"has": ["voice"], "other": "x"}),
    "/api/settings": ("settings", {"org": "Late", "dpo": "x"}),
    "/api/backups": ("backups", {"action": "time", "at": "04:00"}),
    "/api/layout": ("layout", {"layout": {"late": 1}}),
    "/api/desk": ("desk", {"action": "new", "name": "late"}),
    "/api/alerts/{job}": ("alerts/settings", {"email_on": True, "min_severity": "low", "lang": "es"}),
    f"/api/mcp/tokens/{N}/revoke": ("mcp/tokens/1/revoke", {}),
    f"/api/tickets/{N}/responses": ("tickets/3/responses", {"action": "block_address", "agent": 1, "params": {"address": "203.0.113.50"}}),
    f"/api/responses/{N}": ("responses/2", {"decision": "refuse"}),
    "/api/soc/levels/{level}": ("soc/levels/L2", {"user": 1}),
    "/api/tickets/close": ("tickets/close", {"numbers": [4]}),
    f"/api/incidents/{N}/dora": ("incidents/1/dora", {"fields": {"cause": "x"}}),
    f"/api/ai/connections/{N}": ("ai/connections/1", {"action": "limit", "limit": 500000}),
    "/api/ai/duties": ("ai/duties", {"level": "LEAD"}),
    "/api/ai/asks": ("ai/asks", {"widget": "tk", "connection": 1}),
    "/api/ai/limits": ("ai/limits", {"passes_hour": 3}),
    "/api/ai/builds": ("ai/builds", {"level": "L1", "wish": "watch the night", "connection": 1}),
    f"/api/ai/builds/{N}": ("ai/builds/1", {"name": "Mine", "instructions": "x" * 50}),
    "/api/ai/installs": ("ai/installs", {"version": 2, "connection": 1}),
    f"/api/ai/installs/{N}": ("ai/installs/1", {"action": "pause"}),
}
MORE = [("alerts/test", {}), ("alerts/telegram-link", {}), ("alerts/telegram-unlink", {})]           # the other jobs of /api/alerts/{job}
SIGN_IN = "nobody is signed in; the person's row is locked and must be active (locked_user)"
OTHERWISE = {
    "/api/login": SIGN_IN, "/api/login/{step}": SIGN_IN, "/api/link/view": SIGN_IN, "/api/link/answer": SIGN_IN, "/api/forgot": SIGN_IN,
    "/api/account/{action}": "sign-in role: door.still() locks the active person",
    f"/api/devices/{N}/remove": "sign-in role: only the person's own devices, which a deactivation has already deleted",
    "/api/logout": "deletes only the own session",
    "/api/wazuh": "reads only, in a read-only transaction; a POST for the same reason as /api/search: test_services.py",
    "/api/search": "reads only, in a read-only transaction; a POST so that what is searched is in no address or log: test_search.py",
    "/api/ai/connections": "sign-in role: confirmed(), and then db.acting(): test_models.py", "/api/ai/catalog": "asks GitHub first; db.acting() before and after: test_catalog.py",
    "/api/mcp/tokens": "sign-in role: door.still() locks the active person",
    "/api/people": "sign-in role: confirmed(), then _may() after the company's lock", f"/api/people/{N}/deactivate": "sign-in role: confirmed(), then _may() after the company's lock",
    "/api/billing/checkout": "sign-in role: door.still() locks the active person", "/api/billing/cancel": "sign-in role: door.still() locks the active person",
    "/api/billing/test/{ref}": "sign-in role: locked_user()", "/billing/webhook": "the payment provider, no person: only a signed message counts",
    "/helper/pair": "a program of this computer without a key; it gets a code that is worth nothing until a person allows it: test_claude_code.py",
    "/helper/paired": "the same; it only fetches the key that ai/connections made for it",
    "/helper/next": "a program of this computer with its own key; it gives a question away and changes nothing: test_claude_code.py",
    "/helper/answer": "the same; the answer goes through runner.finish() like any other",
    "/ingest": "an agent, no person: ingest.take() refuses a revoked one",
    "/api/services/tailscale": "uses db.acting(), only with the tunnel: test_one_code.py",
    "/api/services/device": "uses db.acting(), only with the tunnel: test_one_code.py",
    f"/api/services/{N}/code": "uses db.acting(), only with the tunnel: test_services.py", f"/api/services/{N}/address": "uses db.acting(), only with the tunnel: test_services.py",
    "/enroll": "a one-time token, no person: enroll() asks for an active company", "/ingest/wazuh": "a program of this computer with its own key",
    "/mcp": "an AI key, no person; it only reads: owner() is asked again after the body",
}


async def test_every_changing_route_is_known(w):            # noqa: F811
    found = {r.resource.canonical for r in w.server.app.router.routes() if r.method not in ("GET", "HEAD")}
    assert found == set(CHANGES) | set(OTHERWISE), "a route is new or gone: read the text at the top of this file"
    assert not set(CHANGES) & set(OTHERWISE)


async def ready(w, monkeypatch):            # noqa: F811
    """Ana is signed in, and for each of these requests there is something to change."""
    await w.history()
    monkeypatch.setattr(w.ctx.alerts, "ready", lambda channel: True)
    w.ctx.backups.owner, w.ctx.backups.demo = 1, True          # a laptop of company one, without its files
    w.con.execute("INSERT INTO alert_settings(org_id,email_on) VALUES(1,true)")
    w.con.execute("INSERT INTO tickets(org_id,agent_id,number,rule,dedupe,severity,stage,count,first_ts,last_ts,data,hint) VALUES(1,1,4,'service_down','service_down:1:late','medium','L2',1,now(),now(),'{}','recovered')")
    catalog.put_ours(w.con)
    w.con.execute("INSERT INTO panels(org_id,user_id,name,pos,w) VALUES(1,%s,'mine',0,'[]')", (w.id["ana@one.test"],))
    w.con.execute("INSERT INTO model_connections(org_id,name,kind,url,model,month_tokens,consent_by,consent_to) VALUES(1,'x','openai','https://x.test','x',900000,1,'x.test')")
    w.con.execute("INSERT INTO agent_installs(org_id,version_id,connection_id,accepted_by) VALUES(1,1,1,1)")
    w.con.execute("INSERT INTO agent_installs(org_id,version_id,connection_id,accepted_by,tried_at) SELECT 1,id,1,1,now() FROM agent_versions WHERE level='LEAD'")
    w.con.execute("INSERT INTO soc_levels(org_id,level,user_id,changed_by,install_id) VALUES(1,'LEAD',1,1,2)")
    w.con.execute("INSERT INTO agent_builds(org_id,user_id,connection_id,model,level,wish,deadline,month,reserved_money,reserved_tokens,state,answer) VALUES(1,1,1,'x','L1','x',now(),'2026-01-01',0,0,'answered','{\"fits\":\"yes\",\"tools\":[],\"name\":\"\",\"instructions\":\"\"}')")
    return await w.person("ana@one.test"), w.id["ana@one.test"]


def after(w, me):           # noqa: F811
    """What the records say Ana did after her deactivation."""
    return w.con.execute("SELECT action FROM audit WHERE user_id=%s AND id>(SELECT id FROM audit WHERE action='user.deactivate' AND target=%s)", (me, f"user:{me}")).fetchall()


async def while_open(w, monkeypatch, c, end, requests):         # noqa: F811
    """Sends the requests while a deactivation is not saved yet. All of them pass guard() and wait in db.acting()."""
    real, waiting = w.db.acting, []

    def acting(user, *roles):
        waiting.append(user["id"])
        return real(user, *roles)
    monkeypatch.setattr(w.db, "acting", acting)
    async with w.db.door() as con:
        await end(con)
        jobs = [asyncio.create_task(w.post(c, path, **body)) for path, body in requests]
        for _ in range(100):
            if len(waiting) == len(jobs):
                break
            await asyncio.sleep(.05)
        assert len(waiting) == len(jobs), "a route in CHANGES does not use db.acting()"
        await asyncio.sleep(.3)
        assert not [requests[i][0] for i, j in enumerate(jobs) if j.done()]
    return [await j for j in jobs]


@pytest.mark.parametrize("whole", [False, True])
async def test_no_change_after_a_deactivation(w, monkeypatch, whole):           # noqa: F811
    c, me = await ready(w, monkeypatch)
    look = ("tickets", "incidents", "incident_history", "responses", "alerts", "agents", "orgs")[:5 if whole else 7]
    before = {t: w.all(t) for t in look if not (whole and t == "responses")}

    async def end(con):
        if whole:
            await people.deactivate_org(con, w.keys, 1, "local", people.deactivate_sentence("one"))
        else:
            await people.deactivate_user(con, w.keys, me, "local")
    requests = [*CHANGES.values(), *MORE]
    assert await while_open(w, monkeypatch, c, end, requests) == [(401, {"error": "signed_out"})] * len(requests)
    assert {t: w.all(t) for t in before} == before and after(w, me) == []
    assert w.n("agents", "name='late'") == 0


async def test_the_same_requests_work_for_an_active_person(w, monkeypatch):         # noqa: F811
    """Otherwise the test above would prove nothing."""
    c, me = await ready(w, monkeypatch)
    out = {}
    for path, body in (*list(CHANGES.values())[5:], *MORE, *list(CHANGES.values())[:5]):
        if path == "responses/2":
            body = body | {"hash": (await (await c.get("/api/responses/2")).json())["hash"], "password": PW}
        out[path] = await w.post(c, path, **body)
    assert {p: r for p, r in out.items() if r[0] != 200} == {}


async def test_the_role_counts_when_it_happens(w, monkeypatch):         # noqa: F811
    c, me = await ready(w, monkeypatch)

    async def end(con):
        await con.execute("SELECT pg_advisory_xact_lock(7002,1)")
        await con.execute("UPDATE users SET role='viewer' WHERE id=%s", (me,))
    requests = [r for p, r in CHANGES.items() if p not in ("/api/layout", "/api/desk", "/api/export")]             # their own things: a viewer may
    assert await while_open(w, monkeypatch, c, end, requests) == [(403, {"error": "not_allowed"})] * len(requests)


async def test_ninety_at_once(w, monkeypatch):          # noqa: F811
    """More than there are connections: most wait for one, long after their session was checked."""
    c, me = await ready(w, monkeypatch)
    w.con.execute("UPDATE incidents SET status='open',approved_by=NULL,approved_at=NULL")
    jobs = [asyncio.create_task(w.post(c, "incidents/1", action="save", fields={"nature": f"v{i}"})) for i in range(90)]
    await asyncio.sleep(.2)
    await w.end("ana@one.test")
    assert {s for s, _ in await asyncio.gather(*jobs)} <= {200, 401} and after(w, me) == []


async def test_nor_a_payment(w):            # noqa: F811
    b = w.ctx.billing
    b.mode, b.provider = "test", billing.Mock("", "http://ontagio.test")
    c, me = await w.person("ana@one.test"), w.id["ana@one.test"]
    url = (await w.post(c, "billing/checkout", plan="aepd", password=PW))[1]["url"]
    async with w.db.door() as con:
        await people.deactivate_user(con, w.keys, me, "local")
        jobs = [asyncio.create_task(w.post(c, p, **body)) for p, body in (("billing/test/" + url.split("#")[1], {"result": "paid", "n": 0}), ("billing/checkout", {"plan": "aepd", "password": PW}))]
        await asyncio.sleep(.5)
        assert not any(j.done() for j in jobs)
    assert [await j for j in jobs] == [(401, {"error": "signed_out"}), (400, {"error": "bad_password"})]
    assert w.con.execute("SELECT plan FROM orgs WHERE id=1").fetchone() == ("basico",) and w.n("billing_events") == 0 and w.n("billing_checkouts") == 1


@pytest.mark.parametrize("path,body,answer", [
    ("people", {"name": "N", "email": "n@one.test", "role": "customer"}, (400, {"error": "bad_password"})),
    ("people/{vera}/deactivate", {}, (400, {"error": "bad_password"})),
    ("mcp/tokens", {"name": "late"}, (400, {"error": "bad_password"})),
    ("account/password", {"new": "another long password"}, (400, {"error": "bad_password"})),
    ("account/email", {"email": "late@one.test"}, (400, {"error": "bad_password"})),
    ("account/totp-start", {}, (400, {"error": "bad_password"})),
    ("devices/{device}/remove", {}, (404, {"error": "not_found"})),
])
async def test_nor_in_the_sign_in_role(w, path, body, answer):          # noqa: F811
    c = await w.person("ana@one.test")
    me, device = w.id["ana@one.test"], w.con.execute("SELECT max(id) FROM devices").fetchone()[0]
    async with w.db.door() as con:
        await people.deactivate_user(con, w.keys, me, "local")
        job = asyncio.create_task(w.post(c, path.format(vera=w.id["vera@one.test"], device=device), **body, password=PW))
        await asyncio.sleep(.5)
        assert not job.done()
    assert await job == answer and after(w, me) == []
    assert w.n("users") == 7 and w.n("mcp_tokens") == 0 and w.n("mail_links") == 0
