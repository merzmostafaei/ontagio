"""The app of Ontagio's own staff: a program, a port, a page, cookies and a database role of its own. Customers never see it.

  staff     L1/L2: tickets, agents and events of the companies assigned to them; may comment, raise to L3 and close a ticket
  operator  the same for all active companies, and reads breach cases with their 72 hours
  admin     people and companies: who may look where, deactivating, erasing. No tickets, unless also assigned: managing accounts is
            no reason to read what happens in a company, and an assignment leaves a line that the company can see

Nobody here can confirm, change, approve or send a breach case, decide on a response, switch the AI, change a plan or see a password,
key or secret. There is no route for it, and ontagio_staff has no right to it (0010_staff.sql).

Every opening goes through db.looking() and every change of a ticket through db.acting_for(); both write to the company's own log.
Changes of people and companies are functions of people.py inside door.work(company=...), after password and app code."""
from datetime import timedelta

from aiohttp import web

from . import agents_format, auth, cases, ingest, people, rules, signin
from .app import CTX, GATE, PROXY, WEB, address, respond, signed_in
from .db import ago, audit, now, one, rows
from .errors import Refused
from .web_tools import IP, USER, answer, body_of

COOKIE, PENDING = "ontagio_staff_session", "ontagio_staff_pending"
OWN = WEB.parent / "web-staff"          # not inside web/: the console gives out everything in there
FILES = ("words.js", "lang.js", "watch.json", "app.css", "vendor/space-grotesk-latin-wght-normal.woff2", "vendor/jetbrains-mono-latin-wght-normal.woff2")
DAYS = 90               # how far back the notices for the admin go
AEPD = timedelta(seconds=cases.AEPD_SECONDS)
SILENT = "a.revoked IS NULL AND a.last_seen<%s"


@web.middleware
async def guard(request, handler):
    request[IP] = address(request)
    if request.path.startswith("/api/"):
        ours = request.headers.get("X-Ontagio") == "1"
        if request.method != "GET" and not ours:
            return answer({"error": "bad_origin"}, status=403)
        if request.path != "/api/login" and not request.path.startswith("/api/login/"):
            try:
                # The page sends our header with a GET only if somebody used it since the last one: a page left open signs out.
                user = await signed_in(request, COOKIE, "staff", awake=ours)
            except Refused as exc:
                return answer({"error": str(exc)}, status=exc.status)
            if not user:
                return answer({"error": "signed_out"}, status=401)
            request[USER] = user
    return await respond(request, handler)


# --- what each page shows
async def overview(ctx, con, me, role):
    """Numbers only. The tickets themselves are read in company(), which is written down."""
    companies = {r["id"]: r | {"open": {}, "oldest": None, "silent": 0, "deadline": None, "cases": 0}
                 for r in await rows(con, "SELECT o.id,o.name FROM orgs o WHERE o.id IN (SELECT staff_companies()) ORDER BY o.name,o.id")}
    ages = {"day": 0, "week": 0, "older": 0}
    for r in await rows(con, "SELECT org_id,severity,count(*) AS n,min(first_ts) AS oldest,count(*) FILTER (WHERE first_ts>%s) AS day,count(*) FILTER (WHERE first_ts<=%s) AS older "
                        "FROM tickets WHERE stage<>'closed' GROUP BY org_id,severity", (ago(86400), ago(7 * 86400))):
        if not (c := companies.get(r["org_id"])):           # it was made a moment ago, between two questions
            continue
        c["open"][r["severity"]] = r["n"]
        c["oldest"] = min(c["oldest"] or r["oldest"], r["oldest"])
        for k, n in (("day", r["day"]), ("older", r["older"]), ("week", r["n"] - r["day"] - r["older"])):
            ages[k] += n
    for r in await rows(con, f"SELECT org_id,count(*) AS n FROM agents a WHERE {SILENT} GROUP BY org_id", (ago(rules.SILENT_AFTER),)):
        companies.get(r["org_id"], {})["silent"] = r["n"]
    if role == "operator":
        for r in await rows(con, "SELECT org_id,count(*) AS n,min(aware_at)+interval '72 hours' AS deadline FROM incidents WHERE status IN ('open','approved') GROUP BY org_id"):
            companies.get(r["org_id"], {}).update({"cases": r["n"], "deadline": r["deadline"]})
    return {"now": now(), "demo": ctx.demo, "user": {k: me[k] for k in ("id", "email", "name")} | {"role": role}, "companies": list(companies.values()), "ages": ages,
            "admin": await management(con) if role == "admin" else None}


async def management(con):
    """Accounts and companies, and what somebody should look at. No amounts of money and nothing of the companies' work."""
    return {
        "companies": await rows(con, "SELECT o.id,o.slug,o.name,o.plan,o.created,o.deactivated_at,o.slug=%s AS ontagio,(SELECT count(*) FROM users u WHERE u.org_id=o.id AND u.deactivated_at IS NULL) AS people,"
                                "ARRAY(SELECT a.user_id FROM staff_assignments a WHERE a.org_id=o.id AND a.ended_at IS NULL ORDER BY a.user_id) AS assigned "
                                "FROM orgs o ORDER BY o.deactivated_at IS NOT NULL,o.name,o.id", (people.STAFF_ORG,)),
        "staff": await rows(con, "SELECT id,email,name,role,created,deactivated_at,erased_at FROM users WHERE role IN ('staff','operator','admin') ORDER BY deactivated_at IS NOT NULL,id"),
        "payments": await rows(con, "SELECT * FROM (SELECT NULL::bigint AS org_id,received AS ts,'unknown_checkout' AS what,event AS target FROM billing_events WHERE result='unknown_checkout' AND received>%(t)s "
                               "UNION ALL SELECT org_id,ts,details->>'reason',target FROM audit WHERE actor='billing' AND action='billing.message_refused' AND details->>'reason' IN ('mismatch','second_payment') "
                               "AND ts>%(t)s) x ORDER BY ts DESC LIMIT 50", {"t": ago(DAYS * 86400)}),
        "failed_alerts": await rows(con, "SELECT org_id,count(*) AS n,max(done) AS last FROM alert_sends WHERE state='failed' AND done>%s GROUP BY org_id ORDER BY last DESC", (ago(7 * 86400),)),
    }


# A colleague is shown by e-mail, somebody of the company only as "customer".
def who(column):
    return f"COALESCE((SELECT w.email FROM users w WHERE w.id={column} AND w.role IN ('staff','operator','admin')),'customer')"


async def company(con, org, role):
    tickets = await rows(con, "SELECT t.id,t.number,t.rule,t.severity,t.stage,t.verdict,t.count,t.first_ts,t.last_ts,t.data,t.closed_at,COALESCE(a.name,'Ontagio') AS agent,"
                         f"CASE WHEN t.stage<>'closed' THEN '' WHEN t.closed_by IS NULL THEN 'rules' ELSE {who('t.closed_by')} END AS closed_by "
                         "FROM tickets t LEFT JOIN agents a ON a.org_id=t.org_id AND a.id=t.agent_id WHERE t.org_id=%s ORDER BY t.stage='closed',t.last_ts DESC LIMIT 200", (org,))
    comments = {}
    for c in await rows(con, f"SELECT c.ticket_id,c.ts,c.text,{who('c.user_id')} AS by FROM ticket_comments c WHERE c.org_id=%s ORDER BY c.id DESC LIMIT 500", (org,)):
        comments.setdefault(c.pop("ticket_id"), []).insert(0, c)
    for t in tickets:
        t["comments"] = comments.get(t.pop("id"), [])
    agents = [a | {"status": "waiting" if a["last_seen"] is None else "silent" if a["last_seen"] < ago(rules.SILENT_AFTER) else "active"} for a in await rows(
        con, "SELECT id,name,platform,last_seen,version,snapshot FROM agents WHERE org_id=%s AND revoked IS NULL ORDER BY id", (org,))]
    events = await rows(con, "SELECT e.ts,e.kind,e.service,e.src_ip,e.suspicious,a.name AS agent FROM events e JOIN agents a ON a.org_id=e.org_id AND a.id=e.agent_id "
                        "WHERE e.org_id=%s ORDER BY e.ts DESC,e.id DESC LIMIT 100", (org,))
    breaches = None
    if role == "operator":
        breaches = [i | {"deadline": i["aware_at"] + AEPD, "fields": {k: i["fields"].get(k, "") for k in cases.FIELDS}} for i in await rows(
            con, "SELECT i.number,i.status,i.aware_at,i.fields,i.approved_at,i.notified_at,i.dismiss_reason,t.number AS ticket,t.rule FROM incidents i "
            "JOIN tickets t ON t.org_id=i.org_id AND t.id=i.ticket_id WHERE i.org_id=%s ORDER BY i.number DESC LIMIT 100", (org,))]
    # Asked last: if the access ended while we read, the lists above are not complete.
    if not (o := await one(con, "SELECT id,name FROM orgs WHERE id=%s", (org,))):
        raise LookupError
    return o | {"tickets": tickets, "agents": agents, "events": events, "cases": breaches}


async def ticket_action(con, me, org, number, body):
    """The caller holds acting_for(). The database knows the same limits: staff_limits() in 0010_staff.sql."""
    t = await one(con, "SELECT id,stage,verdict FROM tickets WHERE org_id=%s AND number=%s", (org, number))
    if not t:
        raise LookupError
    action, target = body.get("action"), f"ticket:{number}"
    if action == "comment":
        text = str(body.get("text", "")).strip()
        if not text:
            raise Refused("text_needed")
        if len(text) > 2000:
            raise Refused("too_big")
        await con.execute("INSERT INTO ticket_comments(org_id,ticket_id,user_id,text) VALUES(%s,%s,%s,%s)", (org, t["id"], me["id"], text))
        await audit(con, org, me["id"], "ticket.comment", target)
        return {}
    if action not in ("escalate", "resolved", "false_positive"):
        raise Refused("unknown_action")
    if t["stage"] == "closed":
        raise Refused("ticket_closed")
    if action == "escalate":
        if t["stage"] == "L3":
            raise Refused("already_l3")
        await con.execute("UPDATE tickets SET stage='L3' WHERE org_id=%s AND id=%s", (org, t["id"]))
        await audit(con, org, me["id"], "ticket.escalate", target)
        return {}
    if t["verdict"]:                # the company said breach or risk, and only the company can finish it
        raise Refused("is_breach" if t["verdict"] == "breach" else "is_risk", 403)
    await rules.close(con, org, t["id"], number, me["id"], action)
    return {}


# --- the catalog of agents: only an admin
async def reviews(ctx, con):
    """What waits, what is approved, and what users reported. The staff has no right to see who uses an agent."""
    versions = await rows(con, "SELECT v.id,v.definition_id,d.repo,v.commit,v.content,v.sha256,v.name,v.creator,v.version,v.level,v.state,v.note,v.submitted_at,v.checked_at,v.reviewed_at "
                          "FROM agent_versions v JOIN agent_definitions d ON d.id=v.definition_id ORDER BY v.state<>'waiting',v.id DESC LIMIT 300")
    decisions, reports = {}, {}
    for d in await rows(con, f"SELECT d.version_id,d.ts,d.action,d.creator,d.note,CASE WHEN d.user_id IS NULL THEN 'Ontagio' ELSE {who('d.user_id')} END AS by FROM agent_decisions d ORDER BY d.id"):
        decisions.setdefault(d.pop("version_id"), []).append(d)
    for r in await rows(con, "SELECT version_id,ts,text FROM agent_reports ORDER BY id DESC LIMIT 200"):
        reports.setdefault(r.pop("version_id"), []).append(r)
    return {"second_approval": ctx.cfg["catalog"]["second_approval"], "file": agents_format.FILE,
            "versions": [v | {"decisions": decisions.get(v["id"], []), "reports": reports.get(v["id"], [])} for v in versions]}


async def review(con, me, n, b, second):
    """The database knows the same steps (agent_version_fixed in 0019) and keeps every decision."""
    action, note = b.get("action"), ingest._text(b.get("note", ""), 500).strip()
    v = await one(con, "SELECT state,sha256 FROM agent_versions WHERE id=%s FOR UPDATE", (n,))
    if not v:
        raise LookupError
    if action not in ("approve", "reject", "disable"):
        raise Refused("unknown_action")
    if v["state"] != ("approved" if action == "disable" else "waiting"):
        raise Refused("already_decided")
    if len(note) < 5:                       # the creator or the users read it
        raise Refused("note_needed")
    if action == "approve" and b.get("sha256") != v["sha256"]:             # exactly what was read on the page
        raise Refused("already_decided")
    creator = b.get("creator") is True
    if action == "approve" and await one(con, "SELECT 1 FROM agent_decisions WHERE version_id=%s AND user_id=%s AND action='approve'", (n, me["id"])):
        raise Refused("second_person")
    await con.execute("INSERT INTO agent_decisions(version_id,user_id,action,creator,note) VALUES(%s,%s,%s,%s,%s)", (n, me["id"], action, creator, note))
    if action == "approve" and second:
        yes = await one(con, "SELECT count(DISTINCT user_id) AS n FROM agent_decisions WHERE version_id=%s AND action='approve' AND NOT creator AND user_id IS NOT NULL", (n,))
        if yes["n"] < 2:
            return {"state": "waiting", "approvals": yes["n"]}
    state = {"approve": "approved", "reject": "rejected", "disable": "disabled"}[action]
    await con.execute("UPDATE agent_versions SET state=%s,note=%s,reviewed_at=now() WHERE id=%s", (state, note, n))
    return {"state": state}


def make_app(ctx, *, secure_cookie=False, letters=None):
    """letters: the folder of messages that were only saved; an erasure looks there too."""
    app = web.Application(middlewares=[guard], client_max_size=128 * 1024)
    app[CTX], app[PROXY], app[GATE] = ctx, secure_cookie, auth.Gate()
    db, door = ctx.db, ctx.door
    routes = web.RouteTableDef()
    N, T, U = "{n:[0-9]{1,9}}", "{t:[0-9]{1,9}}", "{u:[0-9]{1,9}}"

    def number(request, key="n"):
        return int(request.match_info[key])

    # --- signing in: password and authenticator app, always both
    def signed(out):
        r = answer({k: v for k, v in out.items() if k not in ("session", "pending")} | ({"signed_in": True} if "session" in out else {}))
        for name, key, age in ((COOKIE, "session", auth.SECONDS["staff"]), (PENDING, "pending", signin.LIVE)):
            if key in out:
                r.set_cookie(name, out[key], max_age=age, httponly=True, samesite="Strict", secure=secure_cookie, path="/")
        if "session" in out:
            app[GATE].remember(out["session"])
            r.del_cookie(PENDING, path="/")
        return r

    @routes.post("/api/login")
    async def login(request):
        return signed(await door.login(await body_of(request), request[IP], request.headers.get("User-Agent"), None))

    @routes.post("/api/login/{step:verify|setup}")
    async def second(request):
        step = door.verify if request.match_info["step"] == "verify" else door.setup
        return signed(await step(request.cookies.get(PENDING), await body_of(request), request[IP]))

    @routes.post("/api/logout")
    async def logout(request):
        async with db.door() as con:
            await con.execute("DELETE FROM sessions WHERE token=%s", (auth.token_hash(request.cookies[COOKIE]),))
        r = answer({})
        r.del_cookie(COOKIE, path="/")
        return r

    @routes.post("/api/account/{action:password|recovery}")
    async def account(request):
        return answer(await door.account(request[USER], request.match_info["action"], await body_of(request), request[IP], auth.token_hash(request.cookies[COOKIE])))

    # --- looking, and tickets
    @routes.get("/api/state")
    async def state(request):
        async with db.staff(request[USER]) as con:
            return answer(await overview(ctx, con, request[USER], await db.role(con)))

    @routes.get(f"/api/companies/{N}")
    async def look(request):
        org = number(request)
        async with db.looking(request[USER], org, "company") as con:
            return answer(await company(con, org, await db.role(con)))

    @routes.post(f"/api/companies/{N}/tickets/{T}")
    async def ticket(request):
        b, me, org = await body_of(request), request[USER], number(request)
        async with db.acting_for(me, org) as con:
            return answer(await ticket_action(con, me, org, number(request, "t"), b))

    # --- admin
    def admin(request):
        """A first look, so that nobody else gets as far as the password. The functions of people.py ask again under the lock."""
        if request[USER]["role"] != "admin":
            raise Refused("not_allowed", 403)
        return request[USER]

    async def proven(request, sentence=None, org=None, ending=False):
        """org: the company whose lock is needed next; without it, the one of the person in the path."""
        me, b = admin(request), await body_of(request)
        if sentence and b.get("typed") != sentence:
            raise Refused("confirmation_needed")
        org = org or await org_of(number(request))
        await people.confirmed(door, me, b, request[IP], org, ending)
        return me, b.get("typed"), org

    async def org_of(user_id):
        async with db.door() as con:
            return await people.org_of(con, user_id)

    @routes.get(f"/api/admin/companies/{N}")
    async def members(request):
        me, org = admin(request), number(request)
        async with db.looking(me, org, "people", "admin") as con:
            found = await rows(con, "SELECT id,email,name,role,created,joined_at,deactivated_at,erased_at FROM users WHERE org_id=%s ORDER BY deactivated_at IS NOT NULL,id LIMIT 500", (org,))
            if not (out := await one(con, "SELECT id,slug,name,deactivated_at,slug=%s AS ontagio FROM orgs WHERE id=%s", (people.STAFF_ORG, org))):
                raise LookupError           # as in company()
            out["people"] = found
        async with db.door() as con:
            left = await people.cases_left(con, org)
        out["cases_left"] = {"n": left["n"], "deadline": left["aware_at"] and left["aware_at"] + AEPD}
        return answer(out)

    @routes.post(f"/api/admin/companies/{N}/assign/{U}")
    async def assign(request):
        me, _, _ = await proven(request, org=number(request))
        async with door.work(company=number(request), who=me["id"]) as con:
            await people.assign(con, number(request), number(request, "u"), me["id"])
        return answer({})

    @routes.post(f"/api/admin/companies/{N}/unassign/{U}")
    async def unassign(request):
        me, _, _ = await proven(request, org=number(request))
        async with door.work(company=number(request), who=me["id"]) as con:
            await people.unassign(con, number(request), number(request, "u"), me["id"])
        return answer({})

    @routes.post(f"/api/admin/companies/{N}/deactivate")
    async def end_company(request):
        admin(request)
        async with db.door() as con:
            o = await one(con, "SELECT slug FROM orgs WHERE id=%s", (number(request),))
        if not o:
            raise LookupError
        me, typed, org = await proven(request, people.deactivate_sentence(o["slug"]), number(request), ending=True)
        async with door.work(company=org, ending=True, who=me["id"]) as con:
            return answer(await people.deactivate_org(con, door.keys, number(request), me["id"], typed))

    @routes.post(f"/api/admin/users/{N}/deactivate")
    async def end_person(request):
        n = number(request)
        me, _, org = await proven(request, people.end_sentence(n), ending=True)
        async with door.work(company=org, ending=True, who=me["id"]) as con:
            await people.deactivate_user(con, door.keys, n, me["id"])
        return answer({})

    @routes.post(f"/api/admin/users/{N}/erase")
    async def erase_person(request):
        n = number(request)
        me, typed, org = await proven(request, people.erase_sentence(n))
        async with door.work(company=org, who=me["id"]) as con:
            email = (await one(con, "SELECT email FROM users WHERE id=%s", (n,)))["email"]
            await people.erase_user(con, door.keys, n, me["id"], typed)
        return answer({"letters": await people.drop_letters(db, letters, email) if letters else 0})

    @routes.get("/api/admin/agents")
    async def catalog(request):
        async with db.staff(admin(request)) as con:
            await db.role(con, "admin")
            return answer(await reviews(ctx, con))

    @routes.post(f"/api/admin/agents/{N}")
    async def decide(request):
        me, b = admin(request), await body_of(request)
        await people.confirmed(door, me, b, request[IP], me["org_id"])
        async with db.staff(me) as con:
            await con.execute("SELECT pg_advisory_xact_lock_shared(7002,%s)", (int(me["org_id"]),))         # the deactivation of a colleague takes it alone
            await db.role(con, "admin")
            return answer(await review(con, me, number(request), b, ctx.cfg["catalog"]["second_approval"]))

    # --- the page: these files and no others
    @routes.get("/")
    async def index(request):
        return web.FileResponse(OWN / "staff.html")

    @routes.get("/static/{file:.+}")
    async def static(request):
        file = request.match_info["file"]
        if file != "staff.js" and file not in FILES:
            raise LookupError
        return web.FileResponse((OWN if file == "staff.js" else WEB) / file)

    @routes.get("/healthz")
    async def health(request):
        await db.alive()
        return answer({"ok": True})

    app.add_routes(routes)
    return app
