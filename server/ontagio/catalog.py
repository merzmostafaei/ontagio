"""The catalog of agents: submitting a public GitHub repository, installing what is approved, trying, pausing, replacing, reporting.

One file is read through GitHub's API at one exact commit. Nothing is cloned, unpacked or run, and a later change in the repository does
nothing until somebody submits it and the staff reviews it (staff.py). An installed agent keeps its version until its user accepts a new one."""
import hashlib
import json
import re

from psycopg.types.json import Jsonb

from . import agents_format, auth, claude_code, duties, ingest, lookups, models, outgoing, runner, soc
from .db import audit, one, rows
from .errors import Refused
from .web_tools import USER, answer, body_of

# second_approval: before the first real customer this must be on (docs/todo.md): then two people of the staff approve, and the creator does not count.
DEFAULTS = {"github_url": "https://api.github.com", "second_approval": False, "submissions_per_day": 10}
LINK = re.compile(r"https://github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)/([A-Za-z0-9._-]{1,100}?)(?:\.git)?(?:/(?:commit|tree)/([0-9a-f]{40}))?/?")
SHA = re.compile(rb"[0-9a-f]{40}")
MOST = 20                       # installed agents of one company


def put_ours(con):
    """Our own agents come with the program and go the same way as all others: a fixed version, accepted by each user. con: a superuser's connection, at the start."""
    for f in (runner.OURS / f"{level.lower()}.json" for level in (*agents_format.LEVELS, *agents_format.POSITIONS)):
        if not f.exists():
            continue
        raw = f.read_bytes()
        a, digest = agents_format.read(raw), hashlib.sha256(raw).hexdigest()
        with con.transaction():
            con.execute("SELECT pg_advisory_xact_lock(7008)")
            con.execute("INSERT INTO agent_definitions(repo) VALUES(%s) ON CONFLICT DO NOTHING", (f"ours:{f.stem}",))
            d = con.execute("SELECT id FROM agent_definitions WHERE repo=%s", (f"ours:{f.stem}",)).fetchone()[0]
            v = con.execute("INSERT INTO agent_versions(definition_id,commit,content,sha256,name,creator,version,level,state,note,checked_at,reviewed_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'approved','comes with Ontagio',now(),now()) "
                            "ON CONFLICT DO NOTHING RETURNING id", (d, "sha256:" + digest[:40], Jsonb(a), digest, a["name"], a["creator"], a["version"], a["level"])).fetchone()
            if v:
                con.execute("INSERT INTO agent_decisions(version_id,action,creator,note) VALUES(%s,'approve',true,'comes with Ontagio')", v)


class Catalog:
    def __init__(self, ctx):
        c = ctx.cfg["catalog"]
        if not isinstance(c["second_approval"], bool) or isinstance(c["submissions_per_day"], bool) or not isinstance(c["submissions_per_day"], int) or c["submissions_per_day"] < 0:
            raise SystemExit("config: catalog.second_approval is true or false, submissions_per_day a whole number")
        self.url, self.tries = c["github_url"].rstrip("/"), auth.Throttle(limit=max(1, c["submissions_per_day"]), window=86400)
        self.exact = set() if self.url == "https://api.github.com" else {outgoing.parts(self.url)[1:]}

    async def github(self, path, accept, limit=256 * 1024, **query):
        try:
            status, raw = await outgoing.ask("GET", self.url + path, headers={"Accept": accept, "User-Agent": "Ontagio-catalog", "X-GitHub-Api-Version": "2022-11-28"}, seconds=20, limit=limit, query=query, exact=self.exact)
        except outgoing.Blocked as exc:
            raise Refused("too_big" if exc.code == "too_big" else "github_down", 502) from None
        if status in (404, 301, 302, 307, 451):
            raise Refused("repo_not_found")
        if status != 200:
            raise Refused("github_down", 502)           # also when it has had too many questions
        return raw

    async def fetch(self, link):
        """(owner/name, commit, the bytes of the file). Only of a public repository."""
        m = LINK.fullmatch(link.strip()) if isinstance(link, str) else None
        if not m or m[2] in (".", ".."):
            raise Refused("bad_link")
        repo = f"{m[1]}/{m[2]}"
        raw = await self.github(f"/repos/{repo}", "application/vnd.github+json")
        try:
            r = json.loads(raw)
            public, repo, branch = r["private"] is False and r.get("visibility", "public") == "public", r["full_name"], r["default_branch"]
        except (ValueError, KeyError, TypeError, RecursionError):
            raise Refused("github_down", 502) from None
        if not public or not isinstance(repo, str) or not LINK.fullmatch("https://github.com/" + repo) or not isinstance(branch, str) or not re.fullmatch(r"[\w./-]{1,200}", branch, re.A) or ".." in branch:
            raise Refused("repo_not_found")
        commit = await self.github(f"/repos/{repo}/commits/{m[3] or branch}", "application/vnd.github.sha", limit=1000)
        if not SHA.fullmatch(commit.strip()):
            raise Refused("github_down", 502)
        commit = commit.strip().decode()
        return repo.lower(), commit, await self.github(f"/repos/{repo}/contents/{agents_format.FILE}", "application/vnd.github.raw+json", limit=agents_format.MAX_FILE + 1024, ref=commit)


async def submit(cat, db, me, link):
    org = me["org_id"]
    async with db.acting(me):               # may this person do it at all? Before anything goes out
        pass
    if cat.tries.blocked(org):
        raise Refused("too_many", 429)
    cat.tries.attempt(org)
    repo, commit, raw = await cat.fetch(link)
    try:
        a, wrong = agents_format.read(raw), ""
    except agents_format.Wrong as exc:
        a, wrong = None, str(exc)
    async with db.acting(me) as con:
        await con.execute("INSERT INTO agent_definitions(repo) VALUES(%s) ON CONFLICT DO NOTHING", (repo,))
        d = (await one(con, "SELECT id FROM agent_definitions WHERE repo=%s", (repo,)))["id"]
        await con.execute("SELECT pg_advisory_xact_lock(7008)")
        v = await con.execute("INSERT INTO agent_versions(definition_id,commit,submitted_org,submitted_by) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING", (d, commit, org, me["id"]))
        if not v.rowcount:
            raise Refused("already_submitted")
        n = (await one(con, "SELECT id FROM agent_versions WHERE definition_id=%s AND commit=%s", (d, commit)))["id"]
        await con.execute("UPDATE agent_versions SET state='checking' WHERE id=%s", (n,))
        if a and await one(con, "SELECT 1 FROM agent_versions WHERE definition_id=%s AND version=%s AND id<>%s AND state IN ('approved','disabled')", (d, a["version"], n)):
            a, wrong = None, "version: this number was used before. Give every change a new one"
        if a:
            await con.execute("UPDATE agent_versions SET state='waiting',content=%s,sha256=%s,name=%s,creator=%s,version=%s,level=%s,checked_at=now() WHERE id=%s",
                              (Jsonb(a), hashlib.sha256(raw).hexdigest(), a["name"], a["creator"], a["version"], a["level"], n))
        else:
            await con.execute("UPDATE agent_versions SET state='rejected',note=%s,checked_at=now() WHERE id=%s", (wrong[:500], n))
        await audit(con, org, me["id"], "agent.submit", f"version:{n}", repo=repo, commit=commit, checks="ok" if a else wrong)
    return {"id": n, "state": "waiting" if a else "rejected", "note": wrong}


# --- installed agents
async def _version(con, n):
    v = isinstance(n, int) and not isinstance(n, bool) and await one(con, "SELECT id,definition_id,level,state FROM agent_versions WHERE id=%s AND state=ANY(%s)", (n, list(runner.USABLE)))
    if not v:
        raise Refused("not_approved")
    return v


async def _connection(con, org, n):
    if not isinstance(n, int) or isinstance(n, bool) or not await one(con, "SELECT 1 FROM model_connections WHERE org_id=%s AND id=%s AND removed_at IS NULL", (org, n)):
        raise Refused("no_connection_chosen")
    return n


async def install(con, me, b):
    org = me["org_id"]
    v, c = await _version(con, b.get("version")), await _connection(con, org, b.get("connection"))
    if (await one(con, "SELECT count(*) AS n FROM agent_installs WHERE org_id=%s AND state<>'removed'", (org,)))["n"] >= MOST:
        raise Refused("too_many_agents")
    if await one(con, "SELECT 1 FROM agent_installs i JOIN agent_versions w ON w.id=i.version_id WHERE i.org_id=%s AND i.state<>'removed' AND w.definition_id=%s", (org, v["definition_id"])):
        raise Refused("already_installed")
    n = (await one(con, "INSERT INTO agent_installs(org_id,version_id,connection_id,accepted_by) VALUES(%s,%s,%s,%s) RETURNING id", (org, v["id"], c, me["id"])))["id"]
    await audit(con, org, me["id"], "agent.install", f"install:{n}", version=v["id"], connection=c)
    return {"id": n}


async def free_level(con, org, n, who):
    """The people of that level have its alerts again."""
    await con.execute("UPDATE soc_levels SET install_id=NULL,changed_by=%s,changed_at=now() WHERE org_id=%s AND install_id=%s", (who, org, n))


async def settings(con, org, i, b):
    """For which services it works, whether it prepares texts, and a preference in the person's own words. It stays the same tried agent."""
    services, draft, note = b.get("services"), b.get("draft", i["draft"]), b.get("note", i["note"])
    if services is not None:
        if not isinstance(services, list) or not 0 < len(services) <= 500 or any(isinstance(s, bool) or not isinstance(s, int) for s in services):
            raise Refused("services_needed")
        services = sorted(set(services))
        if (await one(con, "SELECT count(*) AS n FROM agents WHERE org_id=%s AND id=ANY(%s) AND (revoked IS NULL OR id=ANY(%s))", (org, services, i["services"] or [])))["n"] != len(services):
            raise LookupError
    if not isinstance(draft, bool) or not isinstance(note, str) or len(note := note.replace("\r\n", "\n").strip()) > 500 or agents_format.hidden(note, lines=True) or re.search(r"(job|note)\s*>", note, re.I):
        raise Refused("bad_note")
    rhythm = b.get("rhythm", i["rhythm"])
    if "rhythm" in b and rhythm not in duties.RHYTHMS.get(i["level"], ()) or services is not None and i["level"] in agents_format.POSITIONS:
        raise Refused("bad_rhythm")
    await con.execute("UPDATE agent_installs SET services=%s,draft=%s,note=%s,rhythm=%s WHERE org_id=%s AND id=%s", (services, draft, note, rhythm, org, i["id"]))
    return {"services": services or "all", "draft": draft, "note": len(note), "rhythm": rhythm}


async def set_apps(con, org, i, b):
    """What it may look up. Each new app sends addresses to another company, so it needs a yes."""
    apps = b.get("apps")
    if i["level"] not in agents_format.LEVELS:
        raise Refused("wrong_level")
    if not isinstance(apps, list) or any(not isinstance(a, str) or a not in lookups.APPS for a in apps):
        raise Refused("no_such_app")
    apps = [a for a in lookups.APPS if a in apps]
    if set(apps) - set(i["apps"]) and b.get("consent") is not True:
        raise Refused("consent_needed")
    await con.execute("UPDATE agent_installs SET apps=%s WHERE org_id=%s AND id=%s", (apps, org, i["id"]))
    return {"apps": apps, "before": i["apps"]}


async def change(con, r, me, n, b):
    org, action = me["org_id"], b.get("action")
    i = await one(con, "SELECT i.*,v.definition_id,v.level,v.state AS version_state FROM agent_installs i JOIN agent_versions v ON v.id=i.version_id WHERE i.org_id=%s AND i.id=%s AND i.state<>'removed'", (org, n))
    if not i:
        raise LookupError
    details = {}
    if action == "pause":
        await con.execute("UPDATE agent_installs SET state='paused',why='person' WHERE org_id=%s AND id=%s AND state='active'", (org, n))
    elif action == "resume":
        if i["version_state"] not in runner.USABLE:
            raise Refused("agent_disabled")
        await _connection(con, org, i["connection_id"])
        await con.execute("UPDATE agent_installs SET state='active',why='' WHERE org_id=%s AND id=%s", (org, n))
        await r.wake(con, org, n)
    elif action == "remove":
        await free_level(con, org, n, me["id"])
        await con.execute("UPDATE agent_installs SET state='removed',why='person' WHERE org_id=%s AND id=%s", (org, n))
    elif action in ("connection", "update"):
        if action == "connection":
            details = {"connection": await _connection(con, org, b.get("connection"))}
            change_, value = "connection_id=%s", details["connection"]
        else:
            v = await _version(con, b.get("version"))
            if v["definition_id"] != i["definition_id"] or v["id"] <= i["version_id"] or v["level"] != i["level"]:
                raise Refused("not_an_update")
            details, change_, value = {"version": v["id"], "before": i["version_id"]}, "version_id=%s,accepted_by=%s,accepted_at=now()", v["id"]
        await free_level(con, org, n, me["id"])         # it must be tried again as it is now
        await con.execute(f"UPDATE agent_installs SET {change_},state='active',why='' WHERE org_id=%s AND id=%s", ((value, me["id"], org, n) if action == "update" else (value, org, n)))
    elif action == "try":
        ready = await r.install(con, org, n)
        if not ready:
            raise Refused("agent_stopped")
        if ready["c"]["kind"] == "claude_code" and not r.models.helpers.on(org, ready["c"]["id"]):
            raise Refused("helper_off")
        if r.trials.get((org, n), {}).get("running") or await one(con, "SELECT 1 FROM agent_runs WHERE org_id=%(o)s AND install_id=%(n)s AND ticket_id IS NULL AND asked_at>now()-interval '20 seconds' UNION ALL "
                          "SELECT 1 FROM agent_duties WHERE org_id=%(o)s AND install_id=%(n)s AND sample<>'' AND asked_at>now()-interval '20 seconds'", {"o": org, "n": n}):
            raise Refused("wait_a_little")
    elif action == "settings":
        details = await settings(con, org, i, b)
    elif action == "apps":
        details = await set_apps(con, org, i, b)
    elif action == "report" and i["version_state"] != "private":          # nobody outside the company can read a private one
        text = ingest._text(b.get("text", ""), 1000).strip()
        if len(text) < 10:
            raise Refused("reason_needed")
        await con.execute("INSERT INTO agent_reports(org_id,user_id,version_id,text) VALUES(%s,%s,%s,%s)", (org, me["id"], i["version_id"], text))
    else:
        raise Refused("unknown_action")
    await audit(con, org, me["id"], f"agent.{action}", f"install:{n}", **details)
    return {}


async def assign(con, me, level, n):
    """The agent of a level, or None. The database asks the same again (soc_agent_fits in 0019)."""
    org = me["org_id"]
    if n is not None:
        i = isinstance(n, int) and not isinstance(n, bool) and await one(con, "SELECT i.state,i.tried_at,v.level,v.state AS version_state FROM agent_installs i JOIN agent_versions v ON v.id=i.version_id "
                                                                         "JOIN model_connections c ON c.org_id=i.org_id AND c.id=i.connection_id AND c.removed_at IS NULL WHERE i.org_id=%s AND i.id=%s", (org, n))
        if not i:
            raise LookupError
        if i["level"] != level:
            raise Refused("wrong_level")
        if i["state"] != "active" or i["version_state"] not in runner.USABLE:
            raise Refused("agent_stopped")
        if not i["tried_at"]:
            raise Refused("not_tried")
    await con.execute("INSERT INTO soc_levels(org_id,level,user_id,changed_by,install_id) VALUES(%s,%s,soc_person(%s,%s),%s,%s) ON CONFLICT (org_id,level) DO UPDATE "
                      "SET install_id=EXCLUDED.install_id,changed_by=EXCLUDED.changed_by,changed_at=now()", (org, level, org, level, me["id"], n))
    await audit(con, org, me["id"], "soc.agent", level, install=n)


def setup(app, ctx):
    r, cat = ctx.runner, Catalog(ctx)
    models.routes(app, ctx, r.models)

    async def add(request):
        b, me = await body_of(request), request[USER]
        async with ctx.db.acting(me) as con:
            return answer(await install(con, me, b))

    async def edit(request):
        b, me, n = await body_of(request), request[USER], int(request.match_info["n"])
        async with ctx.db.acting(me) as con:
            out = await change(con, r, me, n, b)
        if b["action"] == "try":
            r.trying(me["org_id"], n, me if b.get("work") is True else None)
        elif b["action"] in ("resume", "settings"):
            r.start(me["org_id"])
        return answer(out)

    async def offer(request):
        return answer(await submit(cat, ctx.db, request[USER], (await body_of(request)).get("url")))

    async def level(request):
        b, me, name = await body_of(request), request[USER], request.match_info["level"]
        async with ctx.db.acting(me) as con:
            if "agent" in b:
                await assign(con, me, name, b["agent"])
                await r.wake(con, me["org_id"], b["agent"])
            else:
                await soc.set_person(con, me, name, b.get("user"))
        r.start(me["org_id"])
        return answer({})

    async def run(request):
        """What was sent, letter for letter, and who the stand-ins are."""
        org = request[USER]["org_id"]
        async with ctx.db.tenant(org) as con:
            x = await one(con, "SELECT sent,names FROM agent_texts WHERE org_id=%s AND run_id=%s", (org, int(request.match_info["n"])))
        if not x:
            raise LookupError
        return answer(x)

    async def limits(request):
        b, me = await body_of(request), request[USER]
        async with ctx.db.acting(me) as con:
            return answer(await runner.set_rules(con, me, b))

    app.router.add_post("/api/ai/limits", limits)
    app.router.add_post("/api/ai/installs", add)
    app.router.add_post("/api/ai/installs/{n:[0-9]{1,9}}", edit)
    app.router.add_post("/api/ai/catalog", offer)
    app.router.add_post("/api/soc/levels/{level:L[123]|AEPD|LEAD}", level)
    app.router.add_get("/api/ai/runs/{n:[0-9]{1,18}}", run)


VERSION = "v.id,v.definition_id,d.repo,v.commit,v.name,v.creator,v.version,v.level,v.state,v.note,v.submitted_at,v.reviewed_at,v.content"


async def limits_of(con, org):
    n = await one(con, "SELECT count(*) FILTER (WHERE ts>now()-interval '1 hour') AS passed_hour,count(*) AS passed_day FROM handovers WHERE org_id=%s AND actor='ai' AND to_level<>from_level AND ts>now()-interval '1 day'", (org,))
    return {k: v for k, v in (await runner.rules_of(con, org)).items() if k != "changed_at"} | n | await runner.warnings(con, org)


async def state(ctx, con, user):
    org = user["org_id"]
    installs = await rows(con, "SELECT i.id,i.version_id,i.connection_id,i.state,i.why,i.tried_at,i.accepted_at,i.services,i.draft,i.note,i.rhythm,i.apps FROM agent_installs i WHERE i.org_id=%s AND i.state<>'removed' ORDER BY i.id", (org,))
    versions = await rows(con, f"SELECT {VERSION},v.submitted_org IS NOT NULL AND v.submitted_org=%s AS mine FROM agent_versions v JOIN agent_definitions d ON d.id=v.definition_id ORDER BY v.id DESC LIMIT 300", (org,))
    newest = {}
    for v in versions:
        if v["state"] == "approved":
            newest.setdefault((v["definition_id"], v["level"]), v["id"])
    by = {v["id"]: v for v in versions}
    for i in installs:
        i["trial"] = ctx.runner.trials.get((org, i["id"]))
        v = by.get(i["version_id"]) or await one(con, f"SELECT {VERSION},false AS mine FROM agent_versions v JOIN agent_definitions d ON d.id=v.definition_id WHERE v.id=%s", (i["version_id"],))
        by[v["id"]] = v
        up = newest.get((v["definition_id"], v["level"]))
        i["update"] = up if up and up > v["id"] else None
        real = "agent_duties WHERE sample=''" if v["level"] in agents_format.POSITIONS else "agent_runs WHERE ticket_id IS NOT NULL"
        last = await rows(con, f"SELECT id,state,error,asked_at FROM {real} AND org_id=%s AND install_id=%s AND state<>'asked' ORDER BY id DESC LIMIT 3", (org, i["id"]))
        i["failing"] = last[0]["error"] if len(last) == 3 and all(x["state"] == "failed" for x in last) else ""
    keep = {i["version_id"] for i in installs} | {i["update"] for i in installs}
    month = "month=date_trunc('month',now() AT TIME ZONE 'UTC')::date"
    cost = {r["level"]: r for r in await rows(con, f"SELECT level,sum(COALESCE(money,reserved_money))::bigint AS money,sum(COALESCE(tokens,reserved_tokens))::bigint AS tokens,count(*) AS runs FROM (SELECT org_id,month,level,money,reserved_money,tokens,reserved_tokens FROM agent_runs UNION ALL SELECT org_id,month,level,money,reserved_money,tokens,reserved_tokens FROM agent_duties) x WHERE org_id=%s AND {month} GROUP BY level", (org,))}
    show = "r.id,r.level,r.state,r.error,r.result,r.confidence,r.priority,r.reason,r.next_step,r.evidence,r.asked_at,r.finished_at,r.model,r.simulated,r.money,r.version_id,x.names,x.sent<>'' AS text"
    runs = {}
    for r in await rows(con, f"SELECT * FROM (SELECT DISTINCT ON (r.ticket_id,r.level) t.number,{show} FROM agent_runs r JOIN tickets t ON t.org_id=r.org_id AND t.id=r.ticket_id LEFT JOIN agent_texts x ON x.org_id=r.org_id AND x.run_id=r.id "
                        "WHERE r.org_id=%s AND t.id IN (SELECT id FROM tickets WHERE org_id=%s ORDER BY stage='closed',last_ts DESC LIMIT 200) ORDER BY r.ticket_id,r.level,r.id DESC) y ORDER BY level,id", (org, org)):
        runs.setdefault(r.pop("number"), []).append(r)
        keep.add(r["version_id"])
    tries = {}
    for r in await rows(con, f"SELECT DISTINCT ON (r.install_id,r.sample) r.install_id,r.sample,{show} FROM agent_runs r JOIN agent_installs i ON i.org_id=r.org_id AND i.id=r.install_id AND i.state<>'removed' AND i.version_id=r.version_id "
                        "AND i.connection_id=r.connection_id LEFT JOIN agent_texts x ON x.org_id=r.org_id AND x.run_id=r.id WHERE r.org_id=%s AND r.ticket_id IS NULL ORDER BY r.install_id,r.sample,r.id DESC", (org,)):
        tries.setdefault(r.pop("install_id"), []).append(r)
    looked = {}
    for x in await rows(con, "SELECT run_id,app,address,state,again,invented,known,shown FROM agent_lookups WHERE org_id=%s AND run_id=ANY(%s) ORDER BY id", (org, [r["id"] for l in (*runs.values(), *tries.values()) for r in l])):
        looked.setdefault(x.pop("run_id"), []).append(x)
    for r in (r for l in (*runs.values(), *tries.values()) for r in l):
        r["looked_up"] = looked.get(r["id"], [])
    tries |= await duties.tries(con, org)
    for v in keep - {None} - set(by):
        by[v] = await one(con, f"SELECT {VERSION},false AS mine FROM agent_versions v JOIN agent_definitions d ON d.id=v.definition_id WHERE v.id=%s", (v,))
    return {"mine": user["role"] == "customer", "demo": ctx.demo, "connections": [c | ({"helper_on": ctx.runner.models.helpers.on(org, c["id"])} if c["kind"] == "claude_code" else {}) for c in await models.view(con, org)], "installs": installs,
            "versions": {n: {k: x for k, x in v.items() if k != "content"} | ({"about": {k: v["content"][k] for k in ("instructions", "tools", "model")}} if v["content"] else {}) for n, v in by.items() if v},
            "catalog": [v["id"] for v in versions if newest.get((v["definition_id"], v["level"])) == v["id"]], "submitted": [v["id"] for v in versions if v["mine"] and v["state"] != "private"],
            "assigned": {r["level"]: r["install_id"] for r in await rows(con, "SELECT level,install_id FROM soc_levels WHERE org_id=%s AND install_id IS NOT NULL", (org,))},
            "limits": await limits_of(con, org), "cost": cost, "runs": runs, "tries": tries, "samples": [{k: s[k] for k in ("id", "levels", "title", "expect")} for s in (*runner.SAMPLES, *duties.SAMPLES)],
            "claude": [{"model": m, "input": p[0], "output": p[1]} for m, p in models.CLAUDE.items()], "price_checked": models.PRICE_CHECKED} | ({"helper_program": claude_code.program()} if user["role"] == "customer" else {})
