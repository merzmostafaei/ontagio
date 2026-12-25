"""Detection rules: events in, tickets out. Fixed and readable; no AI is involved.

Stages: low = L1, medium = L2, high and critical = L3 (a person). Only a person can say that something is a breach.
"""
import json
import time

from .db import audit, next_number

SEVERITIES = ("low", "medium", "high", "critical")
STAGE = {"low": "L1", "medium": "L2", "high": "L3", "critical": "L3"}
PENALTY = {"low": 1, "medium": 5, "high": 15, "critical": 30}
SILENT_AFTER = 300              # seconds without a signal from an agent
QUIET_CLOSE = 24 * 3600         # an L1 ticket without news for this long is closed by the rules
WINDOW = 600

# What an agent may send. Anything else is refused.  kind: suspicious?
KINDS = {
    "ssh.failed": True, "ssh.accepted": False, "sip.failed": True, "signin.refused": True,
    "session.start": False, "session.end": False, "service.error": False, "service.failed_start": False,
    "service.down": False, "service.up": False, "port.new": True, "disk.high": False,
}
# kind: (rule, how many events from the same address or service in ten minutes, severity)
THRESHOLD = {
    "ssh.failed": ("ssh_bruteforce", 10, "medium"),
    "sip.failed": ("sip_bruteforce", 20, "medium"),
    "signin.refused": ("signin_refused", 10, "medium"),
    "service.error": ("service_errors", 5, "low"),
    "service.failed_start": ("failed_starts", 3, "medium"),
    "service.down": ("service_down", 1, "medium"),
    "port.new": ("new_port", 1, "medium"),
    "disk.high": ("disk_high", 1, "low"),
}


def raise_ticket(con, org_id, agent_id, rule, key, severity, ts, count, data):
    dedupe = f"{rule}:{agent_id}:{key}"
    old = con.execute("SELECT * FROM tickets WHERE org_id=? AND dedupe=? AND stage<>'closed'", (org_id, dedupe)).fetchone()
    if old:
        con.execute("UPDATE tickets SET count=count+1,last_ts=MAX(last_ts,?) WHERE id=?", (ts, old["id"]))
        return old["id"]
    n = next_number(con, "tickets", org_id)
    cur = con.execute(
        "INSERT INTO tickets(org_id,agent_id,number,rule,dedupe,severity,stage,count,first_ts,last_ts,data) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (org_id, agent_id, n, rule, dedupe, severity, STAGE[severity], count, ts, ts, json.dumps(data, ensure_ascii=False)))
    audit(con, org_id, "rules", "ticket.open", f"ticket:{n}", rule=rule, severity=severity)
    return cur.lastrowid


def _recent(con, agent_id, kind, ts, src_ip, service):
    field, value = ("src_ip", src_ip) if src_ip else ("service", service)
    return con.execute(f"SELECT COUNT(*) FROM events WHERE agent_id=? AND kind=? AND {field}=? AND ts BETWEEN ? AND ?",
                       (agent_id, kind, value, ts - WINDOW, ts)).fetchone()[0]


def on_event(con, org_id, agent_id, e):
    """e: a stored event as a dict (kind, ts, service, src_ip, data)."""
    kind, ts, ip, service = e["kind"], e["ts"], e["src_ip"], e["service"]
    if kind == "ssh.accepted" and ip:
        failures = _recent(con, agent_id, "ssh.failed", ts, ip, service)
        if failures >= 5:
            raise_ticket(con, org_id, agent_id, "ssh_success_after_failures", ip, "high", ts, failures,
                         {"src_ip": ip, "service": service, "failures": failures})
        return
    if kind == "service.up":
        for t in con.execute("SELECT id,number FROM tickets WHERE org_id=? AND dedupe=? AND stage='L2' AND verdict=''",
                             (org_id, f"service_down:{agent_id}:{service}")).fetchall():
            close(con, org_id, t["id"], t["number"], "rules", "recovered")
        return
    if kind not in THRESHOLD:
        return
    rule, needed, severity = THRESHOLD[kind]
    n = _recent(con, agent_id, kind, ts, ip, service)
    if n < needed:
        return
    key = str(e["data"].get("port", "")) if kind == "port.new" else ip or service
    raise_ticket(con, org_id, agent_id, rule, key, severity, ts, n, {"src_ip": ip, "service": service, **e["data"]})


def close(con, org_id, ticket_id, number, actor, verdict):
    con.execute("UPDATE tickets SET stage='closed',verdict=?,closed_by=?,closed_at=? WHERE id=?",
                (verdict, actor, time.time(), ticket_id))
    audit(con, org_id, actor, "ticket.close", f"ticket:{number}", verdict=verdict)


def tick(con, retention_days):
    """Runs every 30 s: silent agents, quiet L1 tickets, old events."""
    now = time.time()
    for a in con.execute("SELECT * FROM agents WHERE revoked IS NULL AND last_seen IS NOT NULL").fetchall():
        key = f"agent_silent:{a['id']}:agent"
        opened = con.execute("SELECT id,number FROM tickets WHERE org_id=? AND dedupe=? AND stage<>'closed'",
                             (a["org_id"], key)).fetchone()
        silent = now - a["last_seen"] > SILENT_AFTER
        if silent and not opened:
            raise_ticket(con, a["org_id"], a["id"], "agent_silent", "agent", "medium", a["last_seen"], 1, {"service": a["name"]})
        elif opened and not silent:
            close(con, a["org_id"], opened["id"], opened["number"], "rules", "recovered")
    for t in con.execute("SELECT id,org_id,number FROM tickets WHERE stage='L1' AND last_ts<?", (now - QUIET_CLOSE,)).fetchall():
        close(con, t["org_id"], t["id"], t["number"], "rules", "quiet")
    con.execute("DELETE FROM events WHERE ts<?", (now - retention_days * 86400,))


def score(open_severities, silent, agents):
    return None if not agents else max(0, 100 - sum(PENALTY[s] for s in open_severities) - 10 * silent)
