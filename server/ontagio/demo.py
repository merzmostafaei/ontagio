"""Invented data for demo mode. It goes through the same door as real agents."""
import json
import random
import time

from . import auth, cases, db, ingest


def seed(con, org_id):
    rnd, now = random.Random(7), time.time()
    con.execute("UPDATE orgs SET plan='aepd' WHERE id=?", (org_id,))
    es, de, us = ({"label": "ES", "lat": 40.4, "lon": -3.7}, {"label": "DE", "lat": 50.1, "lon": 8.7}, {"label": "US-E", "lat": 38.9, "lon": -77})
    hosts = [
        ("lab-demo", "Lab (demo)", de, [("lab", True), ("nginx", True), ("ssh", True)], [(443, "nginx", True), (22, "sshd", True), (8080, "python", False)], [us, es]),
        ("voz-demo", "Voz (demo)", es, [("asterisk", True), ("api", True), ("postgres", True), ("ssh", True)],
         [(5060, "asterisk", True), (443, "nginx", True), (5432, "postgres", False)], [us, de, {"label": "GB", "lat": 51.5, "lon": -0.1}]),
    ]
    n = 0

    def ev(kind, service, ago, ip="", **data):
        nonlocal n
        n += 1
        return {"uid": f"demo-{n:06d}", "kind": kind, "service": service, "ts": now - ago, "src_ip": ip, "data": data}
    for name, platform, loc, services, ports, dest in hosts:
        aid = con.execute("INSERT INTO agents(org_id,name,platform,token,created) VALUES(?,?,?,?,?)",
                          (org_id, name, platform, auth.token_hash("demo" + name), now)).lastrowid
        events = [ev("session.start", services[0][0], rnd.random() * 86000) for _ in range(90)]
        if name == "lab-demo":
            events += [ev("ssh.failed", "ssh", 5000 - i * 9, "203.0.113.45") for i in range(34)]
            events += [ev("service.error", "lab", 9000 - i * 40) for i in range(6)]
        else:
            events += [ev("sip.failed", "asterisk", 3000 - i * 6, "198.51.100.23") for i in range(60)]
            events += [ev("ssh.failed", "ssh", 1500 - i * 8, "192.0.2.77") for i in range(12)]
            events += [ev("ssh.accepted", "ssh", 1380, "192.0.2.77"), ev("port.new", "host", 1300, port=4444, process="nc")]
        body = {"version": "demo", "events": events, "snapshot": {
            "host": name, "os": "Debian 13", "cpu": 38, "ram": 61, "disks": [{"mount": "/", "percent": 44}],
            "ports": [{"port": p, "process": x, "public": pub} for p, x, pub in ports],
            "services": [{"name": s, "up": up} for s, up in services], "location": loc, "destinations": dest}}
        with db.transaction(con):
            ingest.handle(con, {"id": aid, "org_id": org_id}, json.dumps(body).encode())
        # A demo agent has no program behind it that could go silent.
        con.execute("UPDATE agents SET last_seen=? WHERE id=?", (now + 10 * 365 * 86400, aid))
    t = con.execute("SELECT number FROM tickets WHERE rule='ssh_success_after_failures'").fetchone()
    user = {"org_id": org_id, "email": "demo@ontagio.local"}
    cases.ticket_action(con, user, t["number"], {"action": "breach", "aware_at": now - 1200})
    cases.incident_action(con, user, 1, {"action": "save", "fields": {
        "nature": "Acceso no autorizado por SSH al servidor de voz (datos inventados).", "data_types": "Transcripciones de voz"}})
