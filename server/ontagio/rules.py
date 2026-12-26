"""Detection rules: events in, tickets out. Fixed and readable; no AI is involved.

Stages: low = L1, medium = L2, high and critical = L3 (a person). Only a person can say that something is a breach.
"""
from datetime import timedelta

from psycopg.types.json import Jsonb

from .db import ago, audit, lock_org, next_number, now, one, rows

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
    "file.changed": False, "malware.suspected": True, "test.event": False,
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
    "file.changed": ("file_changed", 1, "low"),
    "malware.suspected": ("malware_suspected", 1, "medium")          # these scans are often wrong: a person must look,
}


def mark(con):
    """Tells db.on_ticket, once this transaction is saved, that tickets of this company changed."""
    con.tickets_changed = True


async def raise_ticket(con, org_id, agent_id, rule, key, severity, ts, count, data):
    """agent_id None: Ontagio itself opens the ticket. The caller holds lock_org."""
    dedupe = f"{rule}:{agent_id or 0}:{key}"
    old = await one(con, "UPDATE tickets SET count=count+1,last_ts=GREATEST(last_ts,%s) WHERE org_id=%s AND dedupe=%s AND stage<>'closed' RETURNING id",
                    (ts, org_id, dedupe))
    if old:
        return old["id"]
    n = await next_number(con, "tickets", org_id)
    new = await one(con, "INSERT INTO tickets(org_id,agent_id,number,rule,dedupe,severity,stage,count,first_ts,last_ts,data) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                    (org_id, agent_id, n, rule, dedupe, severity, STAGE[severity], count, ts, ts, Jsonb(data)))
    await audit(con, org_id, "rules", "ticket.open", f"ticket:{n}", rule=rule, severity=severity)
    mark(con)
    return new["id"]


async def _recent(con, org_id, agent_id, kind, ts, src_ip, service):
    field, value = ("src_ip", src_ip) if src_ip else ("service", service)
    return (await one(con, f"SELECT COUNT(*) AS n FROM events WHERE org_id=%s AND agent_id=%s AND kind=%s AND {field}=%s AND ts BETWEEN %s AND %s",
                      (org_id, agent_id, kind, value, ts - timedelta(seconds=WINDOW), ts)))["n"]


async def on_event(con, org_id, agent_id, e):
    """e: a stored event as a dict (kind, ts, service, src_ip, data)."""
    kind, ts, ip, service = e["kind"], e["ts"], e["src_ip"], e["service"]
    if kind == "ssh.accepted" and ip:
        failures = await _recent(con, org_id, agent_id, "ssh.failed", ts, ip, service)
        if failures >= 5:
            await raise_ticket(con, org_id, agent_id, "ssh_success_after_failures", ip, "high", ts, failures,
                               {"src_ip": ip, "service": service, "failures": failures})
        return
    if kind == "service.up":
        for t in await rows(con, "SELECT id,number FROM tickets WHERE org_id=%s AND dedupe=%s AND stage='L2' AND verdict=''",
                            (org_id, f"service_down:{agent_id}:{service}")):
            await close(con, org_id, t["id"], t["number"], "rules", "recovered")
        return
    if kind not in THRESHOLD:
        return
    rule, needed, severity = THRESHOLD[kind]
    n = await _recent(con, org_id, agent_id, kind, ts, ip, service)
    if n < needed:
        return
    key = str(e["data"].get("port", "")) if kind == "port.new" else ip or service
    await raise_ticket(con, org_id, agent_id, rule, key, severity, ts, n, {"src_ip": ip, "service": service, **e["data"]})


async def close(con, org_id, ticket_id, number, who, verdict):
    """who: a user number, or the name of the part of Ontagio that closes it.
    A program never closes a ticket that a person marked as breach or risk; the caller looks, and the database refuses it (0014_decisions.sql)."""
    await con.execute("UPDATE tickets SET stage='closed',verdict=%s,closed_by=%s,closed_at=%s WHERE org_id=%s AND id=%s",
                      (verdict, who if isinstance(who, int) else None, now(), org_id, ticket_id))
    await audit(con, org_id, who, "ticket.close", f"ticket:{number}", verdict=verdict)
    mark(con)


async def tick(con, org_id, retention_days):
    """Runs every 30 s for each company: old events, silent agents, quiet L1 tickets. For a deactivated company only the first:
    events hold IP addresses, and nothing else of its records may change any more."""
    await lock_org(con, org_id)
    await con.execute("DELETE FROM events WHERE org_id=%s AND ts<%s", (org_id, ago(retention_days * 86400)))
    if not await one(con, "SELECT 1 FROM orgs WHERE id=%s AND deactivated_at IS NULL", (org_id,)):
        return
    for a in await rows(con, "SELECT * FROM agents WHERE org_id=%s AND revoked IS NULL AND last_seen IS NOT NULL", (org_id,)):
        opened = await one(con, "SELECT id,number,stage,verdict FROM tickets WHERE org_id=%s AND dedupe=%s AND stage<>'closed'", (org_id, f"agent_silent:{a['id']}:agent"))
        silent = a["last_seen"] < ago(SILENT_AFTER)
        if silent and not opened:
            await raise_ticket(con, org_id, a["id"], "agent_silent", "agent", "medium", a["last_seen"], 1, {"service": a["name"]})
        elif opened and not silent and opened["stage"] == "L2" and not opened["verdict"]:         # as with service.up: what a person marked or raised stays
            await close(con, org_id, opened["id"], opened["number"], "rules", "recovered")
    for t in await rows(con, "SELECT id,number FROM tickets WHERE org_id=%s AND stage='L1' AND verdict='' AND last_ts<%s", (org_id, ago(QUIET_CLOSE))):
        await close(con, org_id, t["id"], t["number"], "rules", "quiet")


def score(open_severities, silent, agents):
    return None if not agents else max(0, 100 - sum(PENALTY[s] for s in open_severities) - 10 * silent)
