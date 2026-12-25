"""HTTP: the console's API, the agents' entrance and the static page."""
import asyncio
import json
import logging
import secrets
import sqlite3
import time
from pathlib import Path

from aiohttp import web

from . import auth, cases, ingest, rules, signin
from .db import audit, transaction

log = logging.getLogger("ontagio")
WEB = Path(__file__).resolve().parents[2] / "web"
AGENT = Path(__file__).resolve().parents[2] / "agent" / "ontagio_agent.py"
CON = web.AppKey("con", sqlite3.Connection)
USER = web.RequestKey("user", sqlite3.Row)
IP = web.RequestKey("ip", str)
PROXY = web.AppKey("proxy", bool)
DOOR = web.AppKey("door", signin.SignIn)
COOKIE, PENDING, DEVICE = "ontagio_session", "ontagio_pending", "ontagio_device"
OPEN = ("/api/login", "/api/link/", "/api/forgot")          # without a session
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


@web.middleware
async def guard(request, handler):
    # Behind the HTTPS proxy every request comes from this machine; the proxy adds the real address at the end.
    forwarded = request.headers.get("X-Forwarded-For", "") if request.app[PROXY] else ""
    request[IP] = forwarded.rsplit(",", 1)[-1].strip()[:45] or request.remote or ""
    if request.path.startswith("/api/"):
        # The cookie is SameSite=Strict; the custom header is a second lock against other sites.
        if request.method != "GET" and request.headers.get("X-Ontagio") != "1":
            return web.json_response({"error": "bad_origin"}, status=403)
        if not request.path.startswith(OPEN):
            user = auth.session_user(request.app[CON], request.cookies.get(COOKIE))
            if not user:
                return web.json_response({"error": "signed_out"}, status=401)
            request[USER] = user
    try:
        response = await handler(request)
    except cases.Refused as exc:
        response = web.json_response({"error": str(exc)}, status=exc.status)
    except ingest.Bad as exc:
        response = web.json_response({"error": str(exc)}, status=400)
    except LookupError:
        response = web.json_response({"error": "not_found"}, status=404)
    except web.HTTPException as exc:
        response = exc
    response.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff",
                             "Referrer-Policy": "no-referrer", "Cache-Control": "no-store" if request.path.startswith("/api/") else "no-cache"})
    if isinstance(response, web.HTTPException):
        raise response
    return response


async def body_of(request):
    try:
        data = await request.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ingest.Bad("bad_body")
    return data


def make_app(con, door, *, demo=False, secure_cookie=False, retention_days=30, background=True):
    app = web.Application(middlewares=[guard], client_max_size=ingest.MAX_BODY)
    app[CON], app[PROXY], app[DOOR] = con, secure_cookie, door
    routes = web.RouteTableDef()

    def cookies(r, out):
        """The tokens go only into cookies that scripts cannot read, never into the answer."""
        for name, key, age in ((COOKIE, "session", auth.SESSION_SECONDS), (PENDING, "pending", signin.LIVE), (DEVICE, "device", signin.DEVICE_SECONDS)):
            if key in out:
                r.set_cookie(name, out[key], max_age=age, httponly=True, samesite="Strict", secure=secure_cookie, path="/")
        if "session" in out:
            r.del_cookie(PENDING, path="/")
        return r

    def answer(out):
        return cookies(web.json_response({k: v for k, v in out.items() if k not in ("session", "pending", "device")} | ({"signed_in": True} if "session" in out else {})), out)

    @routes.post("/api/login")
    async def login(request):
        return answer(await door.login(await body_of(request), request[IP], request.headers.get("User-Agent"), request.cookies.get(DEVICE)))

    @routes.post("/api/login/{step:status|link|code|verify|setup}")
    async def second(request):
        b, pending, ip, step = await body_of(request), request.cookies.get(PENDING), request[IP], request.match_info["step"]
        if step == "status":
            return answer(door.status(pending, ip))
        if step in ("link", "code"):
            return answer(door.resend(pending, "code" if step == "code" else "email"))
        return answer(door.verify(pending, b, ip) if step == "verify" else door.setup(pending, b, ip))

    @routes.post("/api/link/view")
    async def link_view(request):
        return web.json_response(door.view_link((await body_of(request)).get("token", ""), request[IP]))

    @routes.post("/api/link/answer")
    async def link_answer(request):
        return web.json_response(await door.answer_link(await body_of(request), request[IP]))

    @routes.post("/api/forgot")
    async def forgot(request):
        return web.json_response(door.forgot(await body_of(request), request[IP]))

    @routes.post("/api/account/{action:[a-z-]{1,20}}")
    async def account(request):
        out = await door.account(request[USER], request.match_info["action"], await body_of(request), request[IP], auth.token_hash(request.cookies[COOKIE]))
        return web.json_response(out)

    @routes.get("/api/devices")
    async def devices(request):
        return web.json_response(door.devices(request[USER], auth.token_hash(request.cookies[COOKIE])))

    @routes.post("/api/devices/{n:[0-9]{1,9}}/remove")
    async def device_remove(request):
        return web.json_response(door.remove_device(request[USER], int(request.match_info["n"]), request[IP]))

    @routes.post("/api/logout")
    async def logout(request):
        con.execute("DELETE FROM sessions WHERE token=?", (auth.token_hash(request.cookies[COOKIE]),))
        r = web.json_response({})
        r.del_cookie(COOKIE, path="/")
        return r

    @routes.get("/api/state")
    async def state(request):
        return web.json_response(overview(con, request[USER], demo))

    @routes.post("/api/tickets/{n:[0-9]{1,9}}")
    async def ticket(request):
        b = await body_of(request)
        with transaction(con):
            out = cases.ticket_action(con, request[USER], int(request.match_info["n"]), b)
        return web.json_response(out)

    @routes.post("/api/incidents/{n:[0-9]{1,9}}")
    async def incident(request):
        b = await body_of(request)
        with transaction(con):
            out = cases.incident_action(con, request[USER], int(request.match_info["n"]), b)
        return web.json_response(out)

    @routes.post("/api/agents")
    async def add_agent(request):
        b, u = await body_of(request), request[USER]
        name, platform = str(b.get("name", "")).strip()[:60], str(b.get("platform", "")).strip()[:60]
        if not name or not platform:
            raise cases.Refused("name_needed")
        token = "ont_" + secrets.token_urlsafe(32)
        with transaction(con):
            n = con.execute("INSERT INTO agents(org_id,name,platform,token,created) VALUES(?,?,?,?,?)",
                            (u["org_id"], name, platform, auth.token_hash(token), time.time())).lastrowid
            audit(con, u["org_id"], u["email"], "agent.add", f"agent:{n}", name=name)
        return web.json_response({"id": n, "token": token})

    @routes.post("/api/agents/{n:[0-9]{1,9}}/revoke")
    async def revoke(request):
        u, n = request[USER], int(request.match_info["n"])
        with transaction(con):
            if not con.execute("UPDATE agents SET revoked=? WHERE id=? AND org_id=? AND revoked IS NULL",
                               (time.time(), n, u["org_id"])).rowcount:
                raise LookupError
            audit(con, u["org_id"], u["email"], "agent.revoke", f"agent:{n}")
            t = con.execute("SELECT id,number FROM tickets WHERE org_id=? AND dedupe=? AND stage<>'closed'",
                            (u["org_id"], f"agent_silent:{n}:agent")).fetchone()
            if t:
                rules.close(con, u["org_id"], t["id"], t["number"], u["email"], "resolved")
        return web.json_response({})

    @routes.post("/api/settings")
    async def settings(request):
        b, u = await body_of(request), request[USER]
        name = str(b.get("org", "")).strip()[:100]
        if not name:
            raise cases.Refused("name_needed")
        with transaction(con):
            con.execute("UPDATE orgs SET name=?,dpo=? WHERE id=?", (name, str(b.get("dpo", "")).strip()[:200], u["org_id"]))
            audit(con, u["org_id"], u["email"], "settings.save", "org")
        return web.json_response({})

    @routes.post("/api/layout")
    async def layout(request):
        b = await body_of(request)
        text = json.dumps(b.get("layout"), ensure_ascii=False)
        if len(text) > 20000:
            raise cases.Refused("too_big")
        con.execute("UPDATE users SET layout=? WHERE id=?", (text, request[USER]["id"]))
        return web.json_response({})

    @routes.post("/ingest")
    async def take(request):
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        agent = con.execute("SELECT * FROM agents WHERE token=? AND revoked IS NULL", (auth.token_hash(token),)).fetchone()
        if not agent:
            return web.json_response({"error": "unknown_agent"}, status=401)
        raw = await request.read()
        with transaction(con):
            out = ingest.handle(con, agent, raw)
        return web.json_response(out)

    @routes.get("/healthz")
    async def health(request):
        con.execute("SELECT 1")
        return web.json_response({"ok": True})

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
            return web.json_response(door.mailer.box[::-1])

    @routes.get("/agent/ontagio_agent.py")
    async def agent_file(request):
        return web.FileResponse(AGENT, headers={"Content-Disposition": "attachment"})

    app.add_routes(routes)
    app.router.add_static("/static", WEB)

    async def ticker(app):
        async def loop():
            while True:
                try:
                    with transaction(con):
                        rules.tick(con, retention_days)
                except Exception:
                    log.exception("tick failed")
                await asyncio.sleep(30)
        task = asyncio.create_task(loop())
        yield
        task.cancel()
    if background:
        app.cleanup_ctx.append(ticker)
    return app


def overview(con, user, demo):
    org, now = user["org_id"], time.time()
    day = now - 86400
    agents = []
    for a in con.execute("SELECT * FROM agents WHERE org_id=? AND revoked IS NULL ORDER BY id", (org,)):
        status = "waiting" if a["last_seen"] is None else "silent" if now - a["last_seen"] > rules.SILENT_AFTER else "active"
        flows = {r["service"]: {"events": r["n"], "suspicious": r["s"]} for r in con.execute(
            "SELECT service,COUNT(*) n,SUM(suspicious) s FROM events WHERE agent_id=? AND ts>? GROUP BY service", (a["id"], day))}
        agents.append({"id": a["id"], "name": a["name"], "platform": a["platform"], "last_seen": a["last_seen"], "status": status,
                       "version": a["version"], "snapshot": json.loads(a["snapshot"]), "flows": flows})
    tickets = [dict(t) | {"data": json.loads(t["data"])} for t in con.execute(
        "SELECT t.number,t.rule,t.severity,t.stage,t.verdict,t.count,t.first_ts,t.last_ts,t.data,t.closed_by,t.closed_at,t.agent_id,"
        "COALESCE(a.name,'Ontagio') agent,i.number incident FROM tickets t LEFT JOIN agents a ON a.id=t.agent_id LEFT JOIN incidents i ON i.ticket_id=t.id "
        "WHERE t.org_id=? ORDER BY t.stage='closed',t.last_ts DESC LIMIT 200", (org,))]
    incidents = [cases.incident_view(r, user["dpo"]) for r in con.execute(
        "SELECT i.*,t.rule,t.data,t.number ticket FROM incidents i JOIN tickets t ON t.id=i.ticket_id WHERE i.org_id=? ORDER BY i.number DESC", (org,))]
    hours = [{"n": 0, "s": 0} for _ in range(24)]
    for r in con.execute("SELECT CAST((?-ts)/3600 AS INT) h,COUNT(*) n,SUM(suspicious) s FROM events WHERE org_id=? AND ts>? GROUP BY h", (now, org, day)):
        if 0 <= r["h"] < 24:
            hours[23 - r["h"]] = {"n": r["n"], "s": r["s"]}
    sources = con.execute("SELECT COUNT(DISTINCT src_ip) FROM events WHERE org_id=? AND ts>? AND suspicious=1 AND src_ip<>''", (org, day)).fetchone()[0]
    events = [dict(e) | {"data": json.loads(e["data"])} for e in con.execute(
        "SELECT e.ts,e.kind,e.service,e.src_ip,e.suspicious,e.data,a.name agent FROM events e JOIN agents a ON a.id=e.agent_id "
        "WHERE e.org_id=? ORDER BY e.ts DESC,e.id DESC LIMIT 60", (org,))]
    severities = [r["severity"] for r in con.execute("SELECT severity FROM tickets WHERE org_id=? AND stage<>'closed' AND rule<>'agent_silent'", (org,))]
    seen = [a for a in agents if a["status"] != "waiting"]
    log_rows = [dict(r) for r in con.execute("SELECT ts,actor,action,target FROM audit WHERE org_id=? ORDER BY id DESC LIMIT 30", (org,))]
    return {"now": now, "demo": demo, "user": {"email": user["email"], "name": user["name"], "role": user["role"], "totp": bool(user["has_totp"])},
            "org": {"name": user["org"], "plan": user["plan"], "dpo": user["dpo"]},
            "layout": json.loads(user["layout"]) if user["layout"] else None,
            "agents": agents, "tickets": tickets, "incidents": incidents, "hours": hours, "events": events, "audit": log_rows,
            "score": rules.score(severities, sum(a["status"] == "silent" for a in agents), len(seen)),
            "suspicious": sum(h["s"] for h in hours), "sources": sources}
