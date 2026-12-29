"""Tickets and breach cases (GDPR Art. 33). Every decision here is made by a signed-in person."""
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from . import soc
from .db import ago, audit, lock_org, next_number, now, one
from .errors import Refused
from .rules import close, mark

AEPD_SECONDS = 72 * 3600
FIELDS = ("nature", "data_types", "subjects", "records", "consequences", "measures")
DORA = ("description", "services", "clients", "impact", "cause", "measures")


async def ticket_action(con, user, number, body):
    org, who = user["org_id"], user["id"]
    await lock_org(con, org)
    t = await one(con, "SELECT * FROM tickets WHERE org_id=%s AND number=%s", (org, number))
    if not t:
        raise LookupError
    action, closed = body.get("action"), t["stage"] == "closed"
    # Closing is no decision about personal data: whoever closed it, the company can still say that it was a breach.
    if closed and action != "breach":
        raise Refused("ticket_closed")
    if t["verdict"] == "breach" or action == "breach":
        if getattr(con, "role", user["role"]) != "customer":              # an analyst works on alerts; what is a breach is decided by somebody else
            raise Refused("not_allowed", 403)
    if action in ("pass", "back", "assign"):
        return await soc.ticket_action(con, user, t, body)
    if action == "escalate":
        if t["stage"] == "L3":
            raise Refused("already_l3")
        await con.execute("UPDATE tickets SET stage='L3' WHERE id=%s", (t["id"],))
        await audit(con, org, who, "ticket.escalate", f"ticket:{number}")
    elif action == "risk":
        await con.execute("UPDATE tickets SET verdict='risk' WHERE id=%s AND verdict=''", (t["id"],))
        await audit(con, org, who, "ticket.risk", f"ticket:{number}")
    elif action in ("resolved", "false_positive"):
        if await one(con, "SELECT 1 FROM incidents WHERE org_id=%s AND ticket_id=%s AND status IN ('open','approved')", (org, t["id"])):
            raise Refused("open_incident")
        await close(con, org, t["id"], number, who, "breach" if t["verdict"] == "breach" else action)
    elif action == "breach":
        if await one(con, "SELECT 1 FROM incidents WHERE org_id=%s AND ticket_id=%s", (org, t["id"])):
            raise Refused("already_breach")
        aware = _moment(body.get("aware_at"))
        n = await next_number(con, "incidents", org)
        await con.execute("UPDATE tickets SET stage=%s,verdict='breach' WHERE id=%s", ("closed" if closed else "L3", t["id"]))        # a newer ticket of the same kind may be open
        i = await one(con, "INSERT INTO incidents(org_id,ticket_id,number,status,aware_at) VALUES(%s,%s,%s,'open',%s) RETURNING *", (org, t["id"], n, aware))
        await _history(con, i, who, "open")
        await audit(con, org, who, "incident.open", f"incident:{n}", ticket=number, aware_at=aware.isoformat(), **({"closed_as": t["verdict"]} if closed else {}))
        mark(con)
        return {"incident": n}
    else:
        raise Refused("unknown_action")
    mark(con)
    return {}


async def propose(con, org, ticket_id, run_id, draft):
    """Texts of an agent for a report. They stand beside the fields; a person takes each one over, or not."""
    for field, text in draft.items():
        await con.execute("INSERT INTO case_proposals(org_id,ticket_id,run_id,field,text) VALUES(%s,%s,%s,%s,%s)", (org, ticket_id, run_id, field, text))


async def dora_save(con, user, number, body):
    """The draft for DORA: a note for the person who reports. It starts no clock, has no deadline and goes nowhere."""
    org = user["org_id"]
    i = await one(con, "SELECT id FROM incidents WHERE org_id=%s AND number=%s AND status IN ('open','approved')", (org, number))
    if not i:
        raise LookupError
    given = body.get("fields")
    if not isinstance(given, dict):
        raise Refused("bad_fields")
    await con.execute("INSERT INTO case_dora(org_id,incident_id,user_id,fields) VALUES(%s,%s,%s,%s)", (org, i["id"], user["id"], Jsonb({k: str(given.get(k, "")).strip()[:4000] for k in DORA})))
    await audit(con, org, user["id"], "incident.dora_save", f"incident:{number}")
    return {}


def _moment(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise Refused("bad_aware_at")
    try:
        t = datetime.fromtimestamp(v, timezone.utc)
    except (ValueError, OverflowError, OSError):
        raise Refused("bad_aware_at") from None
    if not ago(366 * 86400) <= t <= ago(-60):
        raise Refused("bad_aware_at")
    return t


async def _history(con, incident, who, action, note=""):
    """Every step of a case is kept word for word; the database refuses to change it later."""
    await con.execute("INSERT INTO incident_history(org_id,incident_id,ts,user_id,action,status,fields,note) VALUES(%s,%s,clock_timestamp(),%s,%s,%s,%s,%s)",
                      (incident["org_id"], incident["id"], who, action, incident["status"], Jsonb(incident["fields"]), note))


async def incident_action(con, user, number, body):
    org, who = user["org_id"], user["id"]
    await lock_org(con, org)
    i = await one(con, "SELECT * FROM incidents WHERE org_id=%s AND number=%s", (org, number))
    if not i:
        raise LookupError
    action, note = body.get("action"), ""
    if action == "reopen" and i["status"] in ("open", "approved"):
        raise Refused("not_dismissed")
    if i["status"] not in ("open", "approved") and (action, i["status"]) != ("reopen", "dismissed"):
        raise Refused("incident_finished")
    if action in ("dismiss", "reopen"):
        note = str(body.get("reason", "")).strip()[:4000]
        if len(note) < 10:
            raise Refused("reason_needed")      # Art. 33(5): the decision not to notify must be documented, and so must a change of mind
    if action == "save":
        given = body.get("fields")
        if not isinstance(given, dict):
            raise Refused("bad_fields")
        fields = {k: str(given.get(k, "")).strip()[:4000] for k in FIELDS}
        # A changed draft must be approved again.
        change, args = "fields=%s,status='open',approved_by=NULL,approved_at=NULL", (Jsonb(fields),)
    elif action == "approve":
        if i["status"] == "approved":
            raise Refused("already_approved")
        change, args = "status='approved',approved_by=%s,approved_at=%s", (who, now())
    elif action == "notified":
        if i["status"] != "approved":
            raise Refused("not_approved")
        change, args = "status='notified',notified_at=%s", (now(),)
    elif action == "dismiss":
        change, args = "status='dismissed',dismiss_reason=%s", (note,)
        await con.execute("UPDATE tickets SET verdict='risk' WHERE org_id=%s AND id=%s", (org, i["ticket_id"]))
    elif action == "reopen":
        # Dismissed by mistake. aware_at stays: the 72 hours never stopped. The earlier reason is in the history.
        change, args = "status='open',approved_by=NULL,approved_at=NULL,dismiss_reason=''", ()
        await con.execute("UPDATE tickets SET stage=CASE stage WHEN 'closed' THEN 'closed' ELSE 'L3' END,verdict='breach' WHERE org_id=%s AND id=%s", (org, i["ticket_id"]))
        # A reminder that was dropped because the case was finished may go out after all; alerts.take() drops it again unless it is the one due now.
        await con.execute("UPDATE alert_sends SET state='waiting',tries=0,next_try=now(),done=NULL WHERE org_id=%s AND state='skipped' "
                          "AND alert_id IN (SELECT id FROM alerts WHERE org_id=%s AND kind='case' AND number=%s)", (org, org, number))
    else:
        raise Refused("unknown_action")
    i = await one(con, f"UPDATE incidents SET {change} WHERE org_id=%s AND id=%s RETURNING *", (*args, org, i["id"]))
    await _history(con, i, who, action, note)
    await audit(con, org, who, f"incident.{action}", f"incident:{number}")
    mark(con)
    return {}


def incident_view(row, dpo, history):
    fields = {k: "" for k in FIELDS} | row["fields"]
    return {k: row[k] for k in ("number", "status", "aware_at", "created", "approved_by", "approved_at", "notified_at",
                                "dismiss_reason", "rule", "ticket", "data")} | {
        "fields": fields, "deadline": row["aware_at"] + timedelta(seconds=AEPD_SECONDS), "history": history,
        "missing": [k for k in FIELDS if not fields[k]] + ([] if dpo else ["dpo"])}
