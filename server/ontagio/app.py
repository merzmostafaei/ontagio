"""HTTP: the console's API, the agents' entrance and the static page."""
import asyncio
import ipaddress
import json
import logging
import re
import time
from pathlib import Path

from aiohttp import web
from psycopg.types.json import Jsonb

from . import auth, cases, features, ingest, rules, services, signin
from .db import EVERYBODY, WORK, ago, audit, one, rows
from .errors import Refused
from .web_tools import IP, USER, Ctx, answer, body_of

log = logging.getLogger("ontagio")
WEB = Path(__file__).resolve().parents[2] / "web"
PROXY = web.AppKey("proxy", bool)
CTX = web.AppKey("ctx", Ctx)
GATE = web.AppKey("gate", auth.Gate)
COOKIE, PENDING, DEVICE = "ontagio_session", "ontagio_pending", "ontagio_device"
OPEN = ("/api/login", "/api/link/", "/api/forgot")          # without a session
VIEWER = ("/api/account/", "/api/devices/", "/api/layout", "/api/desk", "/api/search", "/api/wazuh", "/api/export", "/api/logout")       # all that a viewer may change: only their own things
ANALYST = re.compile(r"/api/tickets/(?:[0-9]{1,9}|close)")          # and what an analyst may, besides that
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def address(request):
    """Behind the HTTPS proxy every request comes from this machine; the proxy adds the real address at the end."""
    if request.app[PROXY]:
        try:
            return str(ipaddress.ip_address(request.headers.get("X-Forwarded-For", "").rsplit(",", 1)[-1].strip()))
        except ValueError:
            pass
    return request.remote or ""


@web.middleware
async def guard(request, handler):
    request[IP] = address(request)
    try:
        refused = await admit(request)
    except Refused as exc:              # too many unknown sessions from this address, or a long line
        refused = answer({"error": str(exc)}, status=exc.status)
    return await respond(request, handler) if refused is None else refused


async def signed_in(request, cookie, app="console", awake=False):
    """The person of this session, or None. The staff app uses it too."""
    token, gate = request.cookies.get(cookie), request.app[GATE]

    async def find():
        async with request.app[CTX].db.door() as con:
            return await auth.session_user(con, token, app, awake)
    if not token or not gate.good(token) and request.can_read_body and not await gate.look(request[IP], token, find):
        return None             # nobody: the body is not worth reading
    # The look that counts comes after the body: one that arrives slowly must not outlive the session it came with.
    await request.read()
    return await gate.look(request[IP], token, find)


async def admit(request):
    """None: go on. Otherwise the answer that ends the request here."""
    if request.path.startswith("/api/"):
        # The cookie is SameSite=Strict; the custom header is a second lock against other sites.
        if request.method != "GET" and request.headers.get("X-Ontagio") != "1":
            return answer({"error": "bad_origin"}, status=403)
        if not request.path.startswith(OPEN):
            user = await signed_in(request, COOKIE)
            if not user:
                return answer({"error": "signed_out"}, status=401)
            if user["role"] != "customer" and request.method != "GET" and not request.path.startswith(VIEWER) and not (user["role"] == "analyst" and ANALYST.fullmatch(request.path)):
                return answer({"error": "not_allowed"}, status=403)
            request[USER] = user


async def respond(request, handler):
    """Runs it, turns every expected "no" into an answer, and adds the security headers. The staff app uses it too."""
    try:
        response = await handler(request)
    except cases.Refused as exc:
        response = answer({"error": str(exc)}, status=exc.status)
    except ingest.Bad as exc:
        response = answer({"error": str(exc)}, status=400)
    except LookupError:
        response = answer({"error": "not_found"}, status=404)
    except web.HTTPException as exc:
        response = exc
    response.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff",
                             "Referrer-Policy": "no-referrer", "Cache-Control": "no-store" if request.path.startswith(("/api/", "/mcp")) else "no-cache"})
    if isinstance(response, web.HTTPException):
        raise response
    return response


def make_app(ctx, *, secure_cookie=False, retention_days=30, background=True):
    app = web.Application(middlewares=[guard], client_max_size=ingest.MAX_BODY)
    app[CTX], app[PROXY], app[GATE] = ctx, secure_cookie, auth.Gate()
    db, door, demo = ctx.db, ctx.door, ctx.demo
    routes = web.RouteTableDef()

    def cookies(r, out):
        """The tokens go only into cookies that scripts cannot read, never into the answer."""
        for name, key, age in ((COOKIE, "session", auth.SECONDS["console"]), (PENDING, "pending", signin.LIVE), (DEVICE, "device", signin.DEVICE_SECONDS)):
            if key in out:
                r.set_cookie(name, out[key], max_age=age, httponly=True, samesite="Strict", secure=secure_cookie, path="/")
        if "session" in out:
            app[GATE].remember(out["session"])
            r.del_cookie(PENDING, path="/")
        return r

    def signed(out):
        return cookies(answer({k: v for k, v in out.items() if k not in ("session", "pending", "device")} | ({"signed_in": True} if "session" in out else {})), out)

    @routes.post("/api/login")
    async def login(request):
        return signed(await door.login(await body_of(request), request[IP], request.headers.get("User-Agent"), request.cookies.get(DEVICE)))

    @routes.post("/api/login/{step:status|link|code|verify|setup}")
    async def second(request):
        b, pending, ip, step = await body_of(request), request.cookies.get(PENDING), request[IP], request.match_info["step"]
        if step == "status":
            return signed(await door.status(pending, ip))
        if step in ("link", "code"):
            return signed(await door.resend(pending, "code" if step == "code" else "email"))
        return signed(await door.verify(pending, b, ip) if step == "verify" else await door.setup(pending, b, ip))

    @routes.post("/api/link/view")
    async def link_view(request):
        return answer(await door.view_link((await body_of(request)).get("token", ""), request[IP]))

    @routes.post("/api/link/answer")
    async def link_answer(request):
        return answer(await door.answer_link(await body_of(request), request[IP]))

    @routes.post("/api/forgot")
    async def forgot(request):
        return answer(await door.forgot(await body_of(request), request[IP]))

    @routes.post("/api/account/{action:[a-z-]{1,20}}")
    async def account(request):
        return answer(await door.account(request[USER], request.match_info["action"], await body_of(request), request[IP], auth.token_hash(request.cookies[COOKIE])))

    @routes.get("/api/devices")
    async def devices(request):
        return answer(await door.devices(request[USER], auth.token_hash(request.cookies[COOKIE])))

    @routes.post("/api/devices/{n:[0-9]{1,9}}/remove")
    async def device_remove(request):
        return answer(await door.remove_device(request[USER], int(request.match_info["n"]), request[IP]))

    @routes.post("/api/logout")
    async def logout(request):
        async with db.door() as con:
            await con.execute("DELETE FROM sessions WHERE token=%s", (auth.token_hash(request.cookies[COOKIE]),))
        r = answer({})
        r.del_cookie(COOKIE, path="/")
        return r

    @routes.get("/api/state")
    async def state(request):
        async with db.tenant(request[USER]["org_id"]) as con:
            return answer(await overview(ctx, con, request[USER]))

    @routes.get("/api/tickets/{n:[0-9]{1,9}}")          # one that the search found and the page does not hold
    async def one_ticket(request):
        org = request[USER]["org_id"]
        async with db.tenant(org) as con:
            found = await ticket_views(con, org, int(request.match_info["n"]))
        return answer(found[0]) if found else answer({"error": "not_found"}, status=404)

    @routes.post("/api/tickets/{n:[0-9]{1,9}}")
    async def ticket(request):
        b, u = await body_of(request), request[USER]
        async with db.acting(u, WORK) as con:
            return answer(await cases.ticket_action(con, u, int(request.match_info["n"]), b))

    @routes.post("/api/incidents/{n:[0-9]{1,9}}")
    async def incident(request):
        b, u = await body_of(request), request[USER]
        async with db.acting(u) as con:
            return answer(await cases.incident_action(con, u, int(request.match_info["n"]), b))

    @routes.post("/api/incidents/{n:[0-9]{1,9}}/dora")
    async def dora(request):
        b, u = await body_of(request), request[USER]
        async with db.acting(u) as con:
            return answer(await cases.dora_save(con, u, int(request.match_info["n"]), b))

    @routes.post("/api/agents/{n:[0-9]{1,9}}/revoke")
    async def revoke(request):
        u = request[USER]
        async with db.acting(u) as con:
            await services.remove(con, u, int(request.match_info["n"]))
        await ctx.services.tell()
        return answer({})

    @routes.post("/api/settings")
    async def settings(request):
        b, u = await body_of(request), request[USER]
        name = str(b.get("org", "")).strip()[:100]
        if not name:
            raise cases.Refused("name_needed")
        async with db.acting(u) as con:
            await con.execute("UPDATE orgs SET name=%s,dpo=%s WHERE id=%s", (name, str(b.get("dpo", "")).strip()[:200], u["org_id"]))
            await audit(con, u["org_id"], u["id"], "settings.save", "org")
        return answer({})

    @routes.post("/api/layout")
    async def layout(request):
        b, u = await body_of(request), request[USER]
        if len(json.dumps(b.get("layout"))) > 20000:
            raise cases.Refused("too_big")
        async with db.acting(u, EVERYBODY) as con:
            await con.execute("UPDATE users SET layout=%s WHERE org_id=%s AND id=%s", (Jsonb(b.get("layout")), u["org_id"], u["id"]))
        return answer({})

    @routes.get("/healthz")
    async def health(request):
        await db.alive()
        return answer({"ok": True})

    @routes.get("/")
    async def index(request):
        return web.FileResponse(WEB / "index.html")

    @routes.get("/link")
    async def link_page(request):
        return web.FileResponse(WEB / "link.html")

    if demo:
        @routes.get("/demo/mail")
        async def demo_mail(request):
            return web.FileResponse(WEB / "demo-mail.html")

        @routes.get("/demo/mail.json")
        async def demo_mail_list(request):
            return answer(ctx.mailer.box[::-1])

    app.add_routes(routes)
    ctx.retention_days = retention_days
    features.setup(app, ctx)
    app.router.add_static("/static", WEB)

    async def ticker(app):
        async def loop():
            while True:
                try:
                    await tick(ctx, retention_days)
                except Exception:
                    log.exception("tick failed")
                await asyncio.sleep(30)
        task = asyncio.create_task(loop())
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    if background:
        app.cleanup_ctx.append(ticker)
    return app


def make_entrance(ctx):
    """For the address inside the tunnel: agents may sign in, send, and load their program. The console is not here."""
    @web.middleware
    async def guard_inside(request, handler):
        request[IP] = request.remote or ""
        return await respond(request, handler)
    app = web.Application(middlewares=[guard_inside], client_max_size=ingest.MAX_BODY)
    services.entrance(app, ctx, inside=True)
    return app


async def tick(ctx, retention_days=30):
    await auth.clean(ctx.db)
    async with ctx.db.door() as con:
        orgs = [r["id"] for r in await rows(con, "SELECT id FROM orgs")]
    for org in orgs:
        try:
            async with ctx.db.tenant(org) as con:
                await rules.tick(con, org, retention_days)
        except cases.Refused:               # busy: this company waits for the next round, the others do not
            log.warning("company %s is busy: its clean-up waits", org)
    await features.tick(ctx)


# How a person is shown: the e-mail, or "Ontagio" for somebody of the staff, whom this company's transaction cannot see.
def who(column, table):
    return f"(CASE WHEN {column} IS NULL THEN NULL ELSE COALESCE((SELECT w.email FROM users w WHERE w.id={column}),'Ontagio') END) AS {table}"


async def ticket_views(con, org, number=None):
    """The tickets as the pages get them: the open ones first, at most 200; or the one with this number, however old."""
    tickets = await rows(con, "SELECT t.number,t.rule,t.severity,t.stage,t.verdict,t.count,t.first_ts,t.last_ts,t.data,t.closed_at,t.agent_id,"
                         f"COALESCE(a.name,'Ontagio') AS agent,i.number AS incident,{who('t.closed_by', 'closer')},"
                         "(SELECT l.actor FROM audit l WHERE l.org_id=t.org_id AND l.action='ticket.close' AND l.target='ticket:'||t.number ORDER BY l.id DESC LIMIT 1) AS closing_part "
                         "FROM tickets t LEFT JOIN agents a ON a.org_id=t.org_id AND a.id=t.agent_id LEFT JOIN incidents i ON i.org_id=t.org_id AND i.ticket_id=t.id "
                         "WHERE t.org_id=%s AND (%s::bigint IS NULL OR t.number=%s) ORDER BY t.stage='closed',t.last_ts DESC LIMIT 200", (org, number, number))
    for t in tickets:
        closer, part = t.pop("closer"), t.pop("closing_part")
        t["closed_by"] = "" if t["stage"] != "closed" else closer or (part if part and part != "user" else "rules")
    comments = {}
    for c in await rows(con, "SELECT t.number,c.ts,c.text FROM ticket_comments c JOIN tickets t ON t.org_id=c.org_id AND t.id=c.ticket_id WHERE c.org_id=%s AND (%s::bigint IS NULL OR t.number=%s) "
                             "ORDER BY c.id DESC LIMIT 500", (org, number, number)):
        comments.setdefault(c.pop("number"), []).insert(0, c)
    for t in tickets:
        t["comments"] = comments.get(t["number"], [])           # written by Ontagio's staff
    return tickets


async def overview(ctx, con, user):
    org, day = user["org_id"], ago(86400)
    agents, flows = [], {}
    for r in await rows(con, "SELECT agent_id,service,COUNT(*) AS n,SUM(suspicious::int) AS s FROM events WHERE org_id=%s AND ts>%s GROUP BY agent_id,service", (org, day)):
        flows.setdefault(r["agent_id"], {})[r["service"]] = {"events": r["n"], "suspicious": r["s"]}
    for a in await rows(con, "SELECT * FROM agents WHERE org_id=%s AND revoked IS NULL ORDER BY id", (org,)):
        status = "waiting" if a["last_seen"] is None else "silent" if a["last_seen"] < ago(rules.SILENT_AFTER) else "active"
        agents.append({k: a[k] for k in ("id", "name", "platform", "last_seen", "version", "snapshot")} | {"status": status, "flows": flows.get(a["id"], {})})
    tickets = await ticket_views(con, org)
    history = {}
    for h in await rows(con, f"SELECT h.incident_id,h.ts,h.action,h.status,h.note,{who('h.user_id', 'by')} FROM incident_history h WHERE h.org_id=%s ORDER BY h.id", (org,)):
        history.setdefault(h.pop("incident_id"), []).append(h)
    incidents = [cases.incident_view(r | {"approved_by": r["approver"]}, user["dpo"], history.get(r["id"], [])) for r in await rows(
        con, f"SELECT i.*,t.rule,t.data,t.number AS ticket,{who('i.approved_by', 'approver')} FROM incidents i JOIN tickets t ON t.org_id=i.org_id AND t.id=i.ticket_id "
        "WHERE i.org_id=%s ORDER BY i.number DESC", (org,))]
    if incidents:
        by, proposals = {i["ticket"]: i for i in incidents}, {}
        for p in await rows(con, "SELECT t.number,p.field,p.text,p.ts,v.name,v.version,COALESCE(d.names,x.names) AS names FROM case_proposals p JOIN tickets t ON t.org_id=p.org_id AND t.id=p.ticket_id JOIN incidents i ON i.org_id=t.org_id AND i.ticket_id=t.id "
                            "LEFT JOIN agent_runs r ON r.org_id=p.org_id AND r.id=p.run_id LEFT JOIN agent_duties d ON d.org_id=p.org_id AND d.id=p.duty_id JOIN agent_versions v ON v.id=COALESCE(r.version_id,d.version_id) LEFT JOIN agent_texts x ON x.org_id=r.org_id AND x.run_id=r.id WHERE p.org_id=%s ORDER BY p.id", (org,)):
            proposals.setdefault(p.pop("number"), []).append(p)
        dora = {r["number"]: r for r in await rows(con, f"SELECT DISTINCT ON (d.incident_id) i.number,d.ts,d.fields,{who('d.user_id', 'by')} FROM case_dora d JOIN incidents i ON i.org_id=d.org_id AND i.id=d.incident_id "
                                                   "WHERE d.org_id=%s ORDER BY d.incident_id,d.id DESC", (org,))}
        for n, i in by.items():
            i["proposals"], i["dora"] = proposals.get(n, []), dora.get(i["number"])
    hours = [{"n": 0, "s": 0} for _ in range(24)]
    for r in await rows(con, "SELECT floor(extract(epoch FROM now()-ts)/3600)::int AS h,COUNT(*) AS n,SUM(suspicious::int) AS s FROM events WHERE org_id=%s AND ts>%s GROUP BY h", (org, day)):
        if 0 <= r["h"] < 24:
            hours[23 - r["h"]] = {"n": r["n"], "s": r["s"]}
    sources = (await one(con, "SELECT COUNT(DISTINCT src_ip) AS n FROM events WHERE org_id=%s AND ts>%s AND suspicious AND src_ip<>''", (org, day)))["n"]
    events = await rows(con, "SELECT e.ts,e.kind,e.service,e.src_ip,e.suspicious,e.data,a.name AS agent FROM events e JOIN agents a ON a.org_id=e.org_id AND a.id=e.agent_id "
                        "WHERE e.org_id=%s ORDER BY e.ts DESC,e.id DESC LIMIT 60", (org,))
    severities = [r["severity"] for r in await rows(con, "SELECT severity FROM tickets WHERE org_id=%s AND stage<>'closed' AND rule<>'agent_silent' AND hint=''", (org,))]
    seen = [a for a in agents if a["status"] != "waiting"]
    log_rows = await rows(con, f"SELECT l.ts,l.action,l.target,l.actor,{who('l.user_id', 'person')} FROM audit l WHERE l.org_id=%s ORDER BY l.id DESC LIMIT 30", (org,))
    for r in log_rows:
        r["actor"] = r.pop("person") or r["actor"]
    return {"now": time.time(), "demo": ctx.demo, "user": {"id": user["id"], "email": user["email"], "name": user["name"], "role": user["role"], "totp": bool(user["has_totp"])},
            "org": {"name": user["org"], "plan": user["plan"], "dpo": user["dpo"]}, "layout": user["layout"],
            "agents": agents, "tickets": tickets, "incidents": incidents, "hours": hours, "events": events, "audit": log_rows,
            "score": rules.score(severities, sum(a["status"] == "silent" for a in agents), len(seen)),
            "suspicious": sum(h["s"] for h in hours), "sources": sources,
            "score_rules": rules.PENALTY | {"silent": rules.SILENT_PENALTY}} | await features.state(ctx, con, user)
