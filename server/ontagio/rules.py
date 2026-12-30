"""Detection rules: events in, tickets out. Fixed and readable; no AI is involved.

Stages: low = L1, medium = L2, high and critical = L3 (a person). Only a person can say that something is a breach.
"""
from datetime import timedelta

from psycopg.types.json import Jsonb

from . import badlist, watch
from .db import ago, audit, lock_org, next_number, now, one, rows
from .watch import SEVERITIES

STAGE = {"low": "L1", "medium": "L2", "high": "L3", "critical": "L3"}
PENALTY = {"low": 1, "medium": 5, "high": 15, "critical": 30}
SILENT_PENALTY = 10              # points of the score that a silent server costs
SILENT_AFTER = 300              # seconds without a signal from an agent
QUIET = 24 * 3600               # an L1 ticket without news for this long: the rules suggest closing it. A person does it (soc.py)
WINDOW = 600

# What an agent may send. Anything else is refused.  kind: suspicious?
KINDS = {
    "ssh.failed": True, "ssh.accepted": False, "sip.failed": True, "signin.refused": True,
    "session.start": False, "session.end": False, "service.error": False, "service.failed_start": False,
    "service.down": False, "service.up": False, "port.new": True, "disk.high": False,
    "file.changed": False, "malware.suspected": True, "test.event": False, watch.OWN: True, watch.SENDS: False,
    **{t: e["suspicious"] for t, e in watch.EVENTS.items() if "as" not in e},          # what a service may report itself
}
# kind: (rule, how many events from the same address or service in ten minutes, severity). The basic rules of web/watch.json: always on.
THRESHOLD = {r["kind"]: (r["id"], r["count"], r["severity"]) for r in watch.DATA["rules"] if r.get("basic") and not r.get("code") and not r.get("after")}


def mark(con):
    """Tells db.on_ticket, once this transaction is saved, that tickets of this company changed."""
    con.tickets_changed = True


async def raise_ticket(con, org_id, agent_id, rule, key, severity, ts, count, data):
    """agent_id None: Ontagio itself opens the ticket. The caller holds lock_org. While a ticket is open the same thing only counts up on it;
    if it is more serious this time, the ticket becomes so. It never becomes less serious by itself."""
    if badlist.is_known(data.get("src_ip")):           # on the public list: a remark, and never the lowest severity
        data, severity = data | {"known_bad": True}, max(severity, "medium", key=SEVERITIES.index)
    dedupe = f"{rule}:{agent_id or 0}:{key}"
    old = await one(con, "UPDATE tickets SET count=count+1,last_ts=GREATEST(last_ts,%s),hint='' WHERE org_id=%s AND dedupe=%s AND stage<>'closed' RETURNING id,number,severity,stage",
                    (ts, org_id, dedupe))
    if old:
        if SEVERITIES.index(severity) > SEVERITIES.index(old["severity"]):
            await con.execute("UPDATE tickets SET severity=%s,stage=%s,data=data||%s WHERE org_id=%s AND id=%s", (severity, max(STAGE[severity], old["stage"]), Jsonb(data), org_id, old["id"]))
            await audit(con, org_id, "rules", "ticket.raise", f"ticket:{old['number']}", severity=severity)
            mark(con)
        return old["id"]
    n = await next_number(con, "tickets", org_id)
    new = await one(con, "INSERT INTO tickets(org_id,agent_id,number,rule,dedupe,severity,stage,count,first_ts,last_ts,data) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                    (org_id, agent_id, n, rule, dedupe, severity, STAGE[severity], count, ts, ts, Jsonb(data)))
    await audit(con, org_id, "rules", "ticket.open", f"ticket:{n}", rule=rule, severity=severity)
    mark(con)
    return new["id"]


async def _has(con, org_id, agent_id):
    return (await one(con, "SELECT has FROM agents WHERE org_id=%s AND id=%s", (org_id, agent_id)) or {"has": []})["has"]


async def _optional(con, org_id, agent_id, e, has):
    """The rules that ticks switch on. An event can say count (300 messages): then that is what counts."""
    kind, ts, ip, service, data = e["kind"], e["ts"], e["src_ip"], e["service"], e["data"]
    wanted = watch.rules_for(kind, has)
    for r in wanted:
        n = data.get("count", 1)
        if r["count"] > 1:
            n = await _sum(con, org_id, agent_id, kind, ts - timedelta(seconds=WINDOW), ts)
            step = max(1, r["count"] // 10)
            if n < r["count"] or r.get("sudden") and n // step == (n - data.get("count", 1)) // step:      # a busy service: not all seven days again for each message
                continue
            if r.get("sudden"):         # much more than usual: the average of ten minutes in the seven days before
                usual = await _sum(con, org_id, agent_id, kind, ts - timedelta(days=7), ts - timedelta(seconds=WINDOW)) * WINDOW / (7 * 86400 - WINDOW)
                if n < usual * r["sudden"]:
                    continue
        severity, more = watch.weigh(r["id"], r["severity"], has, data.get("severity"))
        await raise_ticket(con, org_id, agent_id, r["id"], ip or service, severity, ts, 1, {"src_ip": ip, "service": service, **data, **more, **({"amount": n} if r["count"] > 1 else {})})
    if wanted or kind in THRESHOLD:
        return
    # Nothing ticked asks for it. A single event that is serious by itself is still shown, as the service's own warning.
    single = [r for r in watch.BY_KIND.get(kind, ()) if r["count"] == 1 and not r.get("basic")]
    if single or kind == watch.OWN and data.get("severity") != "info":
        said = data.get("severity")
        base = single[0]["severity"] if single else said if said in SEVERITIES else "medium"
        severity, more = watch.weigh(single[0]["id"] if single else "service_report", base, has, said)
        what = data.get("type") or kind
        await raise_ticket(con, org_id, agent_id, "service_report", f"{what}:{ip or service}", severity, ts, 1, {"src_ip": ip, "service": service, **data, **more, "type": what})


async def _sum(con, org_id, agent_id, kind, start, end):
    return (await one(con, "SELECT COALESCE(SUM(COALESCE((data->>'count')::bigint,1)),0)::float8 AS n FROM events WHERE org_id=%s AND agent_id=%s AND kind=%s AND ts>%s AND ts<=%s",
                      (org_id, agent_id, kind, start, end)))["n"]


async def _recent(con, org_id, agent_id, kind, ts, src_ip, service):
    field, value = ("src_ip", src_ip) if src_ip else ("service", service)
    return (await one(con, f"SELECT COUNT(*) AS n FROM events WHERE org_id=%s AND agent_id=%s AND kind=%s AND {field}=%s AND ts BETWEEN %s AND %s",
                      (org_id, agent_id, kind, value, ts - timedelta(seconds=WINDOW), ts)))["n"]


async def on_event(con, org_id, agent_id, e):
    """e: a stored event as a dict (kind, ts, service, src_ip, data)."""
    await _on_event(con, org_id, agent_id, e)
    ip, ts = e["src_ip"], e["ts"]
    if not badlist.is_known(ip) or e["kind"] == "test.event":
        return
    await badlist.note(con, org_id, agent_id, e)
    # Trying alone opens nothing: listed addresses knock on every server all day, and the other rules count that. Getting in does, unless a serious alert says so already.
    if e["kind"] in badlist.ENTERED and not await one(con, "SELECT 1 FROM tickets WHERE org_id=%s AND agent_id=%s AND rule<>'bad_address' AND data->>'src_ip'=%s AND stage<>'closed' AND severity IN ('high','critical') AND last_ts>=%s",
                                                      (org_id, agent_id, ip, ts)):
        severity, more = watch.weigh("bad_address", "high", await _has(con, org_id, agent_id))
        await raise_ticket(con, org_id, agent_id, "bad_address", ip, severity, ts, 1, {"src_ip": ip, "service": e["service"], **more})


async def _on_event(con, org_id, agent_id, e):
    kind, ts, ip, service = e["kind"], e["ts"], e["src_ip"], e["service"]
    if kind in watch.EVENTS or kind == watch.OWN:
        await _optional(con, org_id, agent_id, e, await _has(con, org_id, agent_id))
    for r in watch.BY_KIND.get(kind, ()):
        if r.get("after") and ip:
            failures = await _recent(con, org_id, agent_id, r["after"]["kind"], ts, ip, service)
            if failures >= r["after"]["count"]:
                severity, more = watch.weigh(r["id"], r["severity"], await _has(con, org_id, agent_id), e["data"].get("severity"))
                await raise_ticket(con, org_id, agent_id, r["id"], ip, severity, ts, failures, {"src_ip": ip, "service": service, "failures": failures, **more})
    if kind == "ssh.accepted" and ip:
        failures = await _recent(con, org_id, agent_id, "ssh.failed", ts, ip, service)
        if failures >= 5:
            severity, more = watch.weigh("ssh_success_after_failures", "high", await _has(con, org_id, agent_id))
            await raise_ticket(con, org_id, agent_id, "ssh_success_after_failures", ip, severity, ts, failures,
                               {"src_ip": ip, "service": service, "failures": failures, **more})
        return
    if kind == "service.up":
        await recovered(con, org_id, f"service_down:{agent_id}:{service}")
        return
    if kind not in THRESHOLD:
        return
    rule, needed, severity = THRESHOLD[kind]
    n = await _recent(con, org_id, agent_id, kind, ts, ip, service)
    if n < needed:
        return
    key = str(e["data"].get("port", "")) if kind == "port.new" else ip or service
    severity, more = watch.weigh(rule, severity, await _has(con, org_id, agent_id), e["data"].get("severity"))
    await raise_ticket(con, org_id, agent_id, rule, key, severity, ts, n, {"src_ip": ip, "service": service, **e["data"], **more})


async def recovered(con, org_id, dedupe):
    """The trouble is over. The alert stays open with this remark until a person confirms it."""
    await con.execute("UPDATE tickets SET hint='recovered' WHERE org_id=%s AND dedupe=%s AND stage<>'closed' AND verdict='' AND hint=''", (org_id, dedupe))


async def close(con, org_id, ticket_id, number, who, verdict):
    """who: a user number, or the name of the part of Ontagio that closes it.
    A program never closes a ticket that a person marked as breach or risk; the caller looks, and the database refuses it (0014_decisions.sql)."""
    await con.execute("UPDATE tickets SET stage='closed',verdict=%s,closed_by=%s,closed_at=%s WHERE org_id=%s AND id=%s",
                      (verdict, who if isinstance(who, int) else None, now(), org_id, ticket_id))
    await audit(con, org_id, who, "ticket.close", f"ticket:{number}", verdict=verdict)
    mark(con)


async def tick(con, org_id, retention_days):
    """Runs every 30 s for each company: old events, silent agents. It closes nothing. For a deactivated company only the first:
    events hold IP addresses, and nothing else of its records may change any more."""
    await lock_org(con, org_id)
    await con.execute("DELETE FROM events WHERE org_id=%s AND ts<%s", (org_id, ago(retention_days * 86400)))
    await con.execute("DELETE FROM bad_seen WHERE org_id=%s AND last_ts<%s", (org_id, ago(retention_days * 86400)))
    await con.execute("DELETE FROM wazuh_alerts WHERE org_id=%s AND ts<%s", (org_id, ago(retention_days * 86400)))
    if not await one(con, "SELECT 1 FROM orgs WHERE id=%s AND deactivated_at IS NULL", (org_id,)):
        return
    for a in await rows(con, "SELECT * FROM agents WHERE org_id=%s AND revoked IS NULL AND last_seen IS NOT NULL", (org_id,)):
        opened = await one(con, "SELECT hint FROM tickets WHERE org_id=%s AND dedupe=%s AND stage<>'closed'", (org_id, f"agent_silent:{a['id']}:agent"))
        silent = a["last_seen"] < ago(SILENT_AFTER)
        if silent and (not opened or opened["hint"]):          # for the first time, or again
            await raise_ticket(con, org_id, a["id"], "agent_silent", "agent", "medium", a["last_seen"], 1, {"service": a["name"]})
        elif opened and not silent and not opened["hint"]:
            await recovered(con, org_id, f"agent_silent:{a['id']}:agent")


def score(open_severities, silent, agents):
    return None if not agents else max(0, 100 - sum(PENALTY[s] for s in open_severities) - SILENT_PENALTY * silent)
