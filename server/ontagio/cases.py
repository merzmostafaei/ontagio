"""Tickets and breach cases (GDPR Art. 33). Every decision here is made by a signed-in person."""
import json
import time

from .db import audit, next_number
from .rules import close

AEPD_SECONDS = 72 * 3600
FIELDS = ("nature", "data_types", "subjects", "records", "consequences", "measures")


class Refused(ValueError):
    pass


def ticket_action(con, user, number, body):
    org, who = user["org_id"], user["email"]
    t = con.execute("SELECT * FROM tickets WHERE org_id=? AND number=?", (org, number)).fetchone()
    if not t:
        raise LookupError
    if t["stage"] == "closed":
        raise Refused("ticket_closed")
    action = body.get("action")
    if action == "escalate":
        if t["stage"] == "L3":
            raise Refused("already_l3")
        con.execute("UPDATE tickets SET stage='L3' WHERE id=?", (t["id"],))
        audit(con, org, who, "ticket.escalate", f"ticket:{number}")
    elif action == "risk":
        con.execute("UPDATE tickets SET verdict='risk' WHERE id=? AND verdict=''", (t["id"],))
        audit(con, org, who, "ticket.risk", f"ticket:{number}")
    elif action in ("resolved", "false_positive"):
        if con.execute("SELECT 1 FROM incidents WHERE ticket_id=? AND status IN ('open','approved')", (t["id"],)).fetchone():
            raise Refused("open_incident")
        close(con, org, t["id"], number, who, "breach" if t["verdict"] == "breach" else action)
    elif action == "breach":
        if con.execute("SELECT 1 FROM incidents WHERE ticket_id=?", (t["id"],)).fetchone():
            raise Refused("already_breach")
        aware, now = body.get("aware_at"), time.time()
        if isinstance(aware, bool) or not isinstance(aware, (int, float)) or not now - 366 * 86400 <= aware <= now + 60:
            raise Refused("bad_aware_at")
        n = next_number(con, "incidents", org)
        con.execute("UPDATE tickets SET stage='L3',verdict='breach' WHERE id=?", (t["id"],))
        con.execute("INSERT INTO incidents(org_id,ticket_id,number,status,aware_at,created) VALUES(?,?,?,'open',?,?)",
                    (org, t["id"], n, float(aware), now))
        audit(con, org, who, "incident.open", f"incident:{n}", ticket=number, aware_at=aware)
        return {"incident": n}
    else:
        raise Refused("unknown_action")
    return {}


def incident_action(con, user, number, body):
    org, who, now = user["org_id"], user["email"], time.time()
    i = con.execute("SELECT * FROM incidents WHERE org_id=? AND number=?", (org, number)).fetchone()
    if not i:
        raise LookupError
    action = body.get("action")
    if i["status"] not in ("open", "approved"):
        raise Refused("incident_finished")
    if action == "save":
        given = body.get("fields")
        if not isinstance(given, dict):
            raise Refused("bad_fields")
        fields = {k: str(given.get(k, "")).strip()[:4000] for k in FIELDS}
        # A changed draft must be approved again.
        con.execute("UPDATE incidents SET fields=?,status='open',approved_by='',approved_at=NULL WHERE id=?",
                    (json.dumps(fields, ensure_ascii=False), i["id"]))
    elif action == "approve":
        if i["status"] == "approved":
            raise Refused("already_approved")
        con.execute("UPDATE incidents SET status='approved',approved_by=?,approved_at=? WHERE id=?", (who, now, i["id"]))
    elif action == "notified":
        if i["status"] != "approved":
            raise Refused("not_approved")
        con.execute("UPDATE incidents SET status='notified',notified_at=? WHERE id=?", (now, i["id"]))
    elif action == "dismiss":
        reason = str(body.get("reason", "")).strip()[:4000]
        if len(reason) < 10:
            raise Refused("reason_needed")      # Art. 33(5): the decision not to notify must be documented
        con.execute("UPDATE incidents SET status='dismissed',dismiss_reason=? WHERE id=?", (reason, i["id"]))
        con.execute("UPDATE tickets SET verdict='risk' WHERE id=?", (i["ticket_id"],))
    else:
        raise Refused("unknown_action")
    audit(con, org, who, f"incident.{action}", f"incident:{number}")
    return {}


def incident_view(row, dpo):
    fields = {k: "" for k in FIELDS} | json.loads(row["fields"])
    return {k: row[k] for k in ("number", "status", "aware_at", "created", "approved_by", "approved_at", "notified_at",
                                "dismiss_reason", "rule", "ticket")} | {
        "fields": fields, "deadline": row["aware_at"] + AEPD_SECONDS, "data": json.loads(row["data"]),
        "missing": [k for k in FIELDS if not fields[k]] + ([] if dpo else ["dpo"])}
