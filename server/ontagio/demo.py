"""Invented data for demo mode. It goes through the same door as real agents."""
import json
import random
import time

from psycopg.types.json import Jsonb

from . import auth, badlist, cases, ingest, runner, signin, wazuh
from .db import ago, one
from .people import assign


async def seed_staff(db, keys, add_user, password):
    """For the demo of the staff app: three invented companies and one person of each role. Returns [(e-mail, setup code)]."""
    orgs = [await add_user(db, name, f"{word}@example.com", "Demo", password) for name, word in (("Demo Norte S.L.", "norte"), ("Demo Sur S.L.", "sur"), ("Demo Este S.L.", "este"))]
    for user in orgs[:2]:
        await seed(db, user)
    async with db.tenant(orgs[1]["org_id"]) as con:
        await con.execute("UPDATE agents SET last_seen=%s WHERE org_id=%s AND name='web-demo'", (ago(7200), orgs[1]["org_id"]))
    async with db.tenant(orgs[0]["org_id"]) as con:          # one agent that waits for a review
        a = json.loads((runner.OURS / "l1.json").read_text(encoding="utf-8")) | {"name": "Vigía (demo)", "creator": "Estudio Demo"}
        d = await one(con, "INSERT INTO agent_definitions(repo) VALUES('demo/vigia') ON CONFLICT(repo) DO NOTHING RETURNING id", ())
        if d:
            await con.execute("INSERT INTO agent_versions(definition_id,commit,submitted_org,submitted_by) VALUES(%s,%s,%s,%s)", (d["id"], "0" * 40, orgs[0]["org_id"], orgs[0]["id"]))
            await con.execute("UPDATE agent_versions SET state='checking' WHERE definition_id=%s", (d["id"],))
            await con.execute("UPDATE agent_versions SET state='waiting',content=%s,sha256=%s,name=%s,creator=%s,version=%s,level=%s,checked_at=now() WHERE definition_id=%s", (Jsonb(a), "0" * 64, a["name"], a["creator"], a["version"], a["level"], d["id"]))
    people, codes = {role: await add_user(db, "Ontagio", f"{role}@example.com", role.capitalize(), password, role) for role in signin.STAFF}, []
    async with db.company_door(orgs[0]["org_id"]) as con:
        await assign(con, orgs[0]["org_id"], people["staff"]["id"], people["admin"]["id"])
    for u in people.values():
        async with db.door() as con:
            codes.append((u["email"], await signin.setup_code(con, keys, u)))
    return codes


async def seed_agents(db, user):
    """Our two agents with an invented model: nothing leaves, and the answers are made up. They are not tried yet and have no level."""
    org = user["org_id"]
    async with db.tenant(org) as con:
        c = await one(con, "INSERT INTO model_connections(org_id,name,kind,url,model,input_price,output_price,month_money,consent_by,consent_to) VALUES(%s,'Demo','simulated','demo:','inventado',0,0,5000000,%s,'—') RETURNING id", (org, user["id"]))
        await con.execute("INSERT INTO agent_installs(org_id,version_id,connection_id,accepted_by) SELECT %s,max(v.id),%s,%s FROM agent_versions v JOIN agent_definitions d ON d.id=v.definition_id "
                          "WHERE d.repo LIKE 'ours:%%' AND v.state='approved' GROUP BY d.id ORDER BY d.id", (org, c["id"], user["id"]))


async def seed_badlist(db):
    """An invented list, two addresses long. Nothing is downloaded."""
    badlist.use({"203.0.113.45", "198.51.100.23"})
    async with db.door() as con:
        await con.execute("INSERT INTO bad_list(source,n,fetched_at,tried_at) VALUES('demo',2,now(),now()) ON CONFLICT DO NOTHING")


async def seed(db, user):
    await seed_badlist(db)
    org_id, rnd, now = user["org_id"], random.Random(7), time.time()
    async with db.door() as con:
        await con.execute("UPDATE orgs SET plan='aepd' WHERE id=%s", (org_id,))
    es, de, us = ({"label": "ES", "lat": 40.4, "lon": -3.7}, {"label": "DE", "lat": 50.1, "lon": 8.7}, {"label": "US-E", "lat": 38.9, "lon": -77})
    hosts = [
        ("web-demo", "Web (demo)", de, [("app", True), ("nginx", True), ("ssh", True)], [(443, "nginx", True), (22, "sshd", True), (8080, "python", False)], [us, es]),
        ("voz-demo", "Voz (demo)", es, [("asterisk", True), ("api", True), ("postgres", True), ("ssh", True)],
         [(5060, "asterisk", True), (443, "nginx", True), (5432, "postgres", False)], [us, de, {"label": "GB", "lat": 51.5, "lon": -0.1}]),
    ]
    n = 0

    def ev(kind, service, ago, ip="", **data):
        nonlocal n
        n += 1
        return {"uid": f"demo-{n:06d}", "kind": kind, "service": service, "ts": now - ago, "src_ip": ip, "data": data}
    for name, platform, loc, services, ports, dest in hosts:
        async with db.tenant(org_id) as con:
            aid = (await one(con, "INSERT INTO agents(org_id,name,platform,token,enrolled_at) VALUES(%s,%s,%s,%s,now()) RETURNING id",
                             (org_id, name, platform, auth.token_hash(f"demo {org_id} {name}"))))["id"]
        events = [ev("session.start", services[0][0], rnd.random() * 86000) for _ in range(90)]
        if name == "web-demo":
            events += [ev("ssh.failed", "ssh", 5000 - i * 9, "203.0.113.45") for i in range(34)]
            events += [ev("service.error", "app", 9000 - i * 40) for i in range(6)]
            events += [ev("service.event", "app", 8000, type="puerta.forzada", severity="info", reason="cierra_esta_alerta")]
            events += [ev("service.down", "nginx", 7000), ev("service.up", "nginx", 6700)]
        else:
            events += [ev("sip.failed", "asterisk", 3000 - i * 6, "198.51.100.23") for i in range(60)]
            events += [ev("ssh.failed", "ssh", 1500 - i * 8, "192.0.2.77") for i in range(12)]
            events += [ev("ssh.accepted", "ssh", 1380, "192.0.2.77"), ev("port.new", "host", 1300, port=4444, process="nc")]
        body = {"version": "demo", "events": events, "snapshot": {
            "host": name, "os": "Debian 13", "cpu": 38, "ram": 61, "disks": [{"mount": "/", "percent": 44}],
            "ports": [{"port": p, "process": x, "public": pub} for p, x, pub in ports],
            "services": [{"name": s, "up": up} for s, up in services], "location": loc, "destinations": dest}}
        await ingest.take(db, {"id": aid, "org_id": org_id}, json.dumps(body).encode())
        async with db.tenant(org_id) as con:
            # A demo agent has no program behind it that could go silent.
            await con.execute("UPDATE agents SET last_seen=%s WHERE id=%s", (ago(-10 * 365 * 86400), aid))
    async with db.tenant(org_id) as con:           # what a Wazuh would have reported; it opens nothing here
        web = (await one(con, "UPDATE agents SET wazuh=true WHERE org_id=%s AND name='web-demo' RETURNING id", (org_id,)))["id"]
        shown = (("agent", 503, 3, "Wazuh agent started.", "", []), ("file", 550, 7, "Integrity checksum changed.", "/etc/ssh/sshd_config", ["size", "mtime", "sha256"]), ("file", 554, 5, "File added to the system.", "/etc/cron.d/demo", []),
                 ("malware", 510, 7, "File present on /dev.", "/dev/.demo", []), ("file", 553, 7, "File deleted.", "/etc/issue.net", []), ("file", 550, 7, "Integrity checksum changed.", "/etc/crontab", ["permission"]))
        await wazuh.keep(con, org_id, web, [(f"demo-{i}", ago(7000 - i * 900), dict(zip(("about", "rule", "level", "title", "path", "changed"), x, strict=True))) for i, x in enumerate(shown)])
    async with db.tenant(org_id) as con:
        t = await one(con, "SELECT number FROM tickets WHERE org_id=%s AND rule='ssh_success_after_failures'", (org_id,))
        await cases.ticket_action(con, user, t["number"], {"action": "breach", "aware_at": now - 1200})
        await cases.incident_action(con, user, 1, {"action": "save", "fields": {
            "nature": "Acceso no autorizado por SSH al servidor de voz (datos inventados).", "data_types": "Transcripciones de voz"}})
