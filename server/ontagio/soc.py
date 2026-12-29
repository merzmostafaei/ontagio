"""Who works on the alerts: a person for each level (L1, L2, L3), handing an alert over, and confirming what the programs suggest.

An alert belongs to whoever took it or was given it (ticket_work), otherwise to the person of its level, and that is always somebody
who is still there (soc_person() in 0018). Nothing here closes an alert without the click of a person."""
from . import ingest
from .db import WORK, audit, lock_org, one, rows
from .errors import Refused
from .rules import QUIET, STAGE, close, mark
from .web_tools import USER, answer, body_of

DEFAULTS = {}
LEVELS = ("L1", "L2", "L3")
REASON = 500
AT_ONCE = 100           # alerts closed with one click
WORKERS = "role IN ('customer','analyst') AND deactivated_at IS NULL AND joined_at IS NOT NULL"
# What somebody may confirm with one click, and with what word the alert is then closed. Never a serious one, one of L3, one that a person
# marked, or one that may be a data leak.
SUGGESTED = ("CASE WHEN t.stage NOT IN ('L1','L2') OR t.severity NOT IN ('low','medium') OR t.verdict<>'' OR COALESCE(t.data->>'review','') NOT IN ('','false') THEN NULL "
             "WHEN t.hint<>'' THEN t.hint WHEN (SELECT r.result='false_alarm' AND r.confidence<>'low' FROM agent_runs r WHERE r.org_id=t.org_id AND r.ticket_id=t.id AND r.level=t.stage AND r.state='answered' "
             "AND r.ticket_count=t.count ORDER BY r.id DESC LIMIT 1) THEN 'false_positive' WHEN t.stage='L1' AND t.last_ts<now()-make_interval(secs=>%(quiet)s) THEN 'quiet' END")


def reason_of(body, needed=False):
    text = ingest._text(body.get("reason", ""), REASON).strip()
    if needed and len(text) < 3:
        raise Refused("why_needed")
    return text


async def worker(con, org, user_id):
    if isinstance(user_id, bool) or not isinstance(user_id, int) or not await one(con, f"SELECT 1 FROM users WHERE org_id=%s AND id=%s AND {WORKERS}", (org, user_id)):
        raise Refused("not_a_worker")
    return user_id


async def hand_over(con, org, ticket, who, to_level, to_user, reason, person_only=True, run=None):
    """The caller holds lock_org. who: the number of a person, or the name of a program. to_user None: the person of that level.
    person_only: no agent works on it while it stays on this level. run: of an agent that passes it up: its number, agent, model and what it said."""
    person = who if isinstance(who, int) else None
    if to_level != ticket["stage"]:
        await con.execute("UPDATE tickets SET stage=%s WHERE org_id=%s AND id=%s", (to_level, org, ticket["id"]))
    await con.execute("INSERT INTO ticket_work(org_id,ticket_id,level,user_id,reason,person_only) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (org_id,ticket_id) DO UPDATE "
                      "SET level=EXCLUDED.level,user_id=EXCLUDED.user_id,reason=EXCLUDED.reason,person_only=EXCLUDED.person_only,since=now()", (org, ticket["id"], to_level, to_user, reason, person_only))
    await con.execute("INSERT INTO handovers(org_id,ticket_id,actor,by_user,from_level,to_level,to_user,reason,run_id,agent,model,said) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                      (org, ticket["id"], "user" if person else who, person, ticket["stage"], to_level, to_user, reason, *(run or (None, "", "", ""))))
    mark(con)


# From which level an open alert was passed up to where it is now.
CAME = "(SELECT h.from_level FROM handovers h WHERE h.org_id=t.org_id AND h.ticket_id=t.id AND h.to_level=t.stage AND h.from_level<t.stage ORDER BY h.id DESC LIMIT 1)"


def way_back(t):
    """The level to which a person may send this alert back, or None: only where it came from, and never below the level of its severity."""
    return t["came"] if t["came"] and not t["verdict"] and STAGE[t["severity"]] <= t["came"] else None


async def ticket_action(con, user, t, body):
    """'pass' (to the next level), 'back' (to where it came from) and 'assign' (to somebody on the same level); the rest is in cases.py."""
    org, n = user["org_id"], t["number"]
    if body["action"] == "pass":
        if t["stage"] == "L3":
            raise Refused("already_l3")
        to = LEVELS[LEVELS.index(t["stage"]) + 1]
        await hand_over(con, org, t, user["id"], to, None, reason_of(body, needed=True), person_only=False)
        await audit(con, org, user["id"], "ticket.escalate", f"ticket:{n}", stage=to)
    elif body["action"] == "back":
        to = way_back(await one(con, f"SELECT t.*,{CAME} AS came FROM tickets t WHERE t.org_id=%s AND t.id=%s", (org, t["id"])))
        if not to:
            raise Refused("not_passed")
        await hand_over(con, org, t, user["id"], to, None, reason_of(body, needed=True))          # person_only: no agent touches it again there
        await audit(con, org, user["id"], "ticket.back", f"ticket:{n}", stage=to)
    else:
        person = await worker(con, org, body.get("user"))
        await hand_over(con, org, t, user["id"], t["stage"], person, reason_of(body))
        await audit(con, org, user["id"], "ticket.assign", f"ticket:{n}", user=person)
    return {}


async def confirm(con, user, numbers):
    """Closes all of these alerts as suggested, or none."""
    org = user["org_id"]
    if not isinstance(numbers, list) or not 0 < len(numbers) <= AT_ONCE or not all(isinstance(n, int) and not isinstance(n, bool) for n in numbers):
        raise Refused("bad_numbers")
    await lock_org(con, org)
    found = await rows(con, f"SELECT t.id,t.number,{SUGGESTED} AS suggested FROM tickets t WHERE t.org_id=%(org)s AND t.number=ANY(%(n)s) AND t.stage<>'closed' ORDER BY t.number",
                       {"quiet": QUIET, "org": org, "n": numbers})
    if len(found) != len(set(numbers)) or not all(t["suggested"] for t in found):
        raise Refused("not_suggested", 409)
    for t in found:
        await close(con, org, t["id"], t["number"], user["id"], t["suggested"])
    return {"closed": len(found)}


async def set_person(con, user, level, person):
    """That person does this level by hand: an agent that had it stops. (Its route is in catalog.py, together with the agent of a level.)"""
    org, person = user["org_id"], await worker(con, user["org_id"], person)
    await con.execute("INSERT INTO soc_levels(org_id,level,user_id,changed_by) VALUES(%s,%s,%s,%s) ON CONFLICT (org_id,level) DO UPDATE "
                      "SET user_id=EXCLUDED.user_id,install_id=NULL,changed_by=EXCLUDED.changed_by,changed_at=now()", (org, level, person, user["id"]))
    await audit(con, org, user["id"], "soc.level", level, user=person)


def setup(app, ctx):
    async def several(request):
        b, u = await body_of(request), request[USER]
        async with ctx.db.acting(u, WORK) as con:
            return answer(await confirm(con, u, b.get("numbers")))

    app.router.add_post("/api/tickets/close", several)


async def state(ctx, con, user):
    org = user["org_id"]
    people = {p["id"]: p for p in await rows(con, f"SELECT id,name,email,role FROM users WHERE org_id=%s AND {WORKERS} ORDER BY id", (org,))}
    levels = {r["level"]: r | {"open": 0} for r in await rows(con, "SELECT l AS level,soc_person(%s,l) AS person FROM unnest(%s::text[]) l", (org, list(LEVELS)))}
    tickets, suggested = {}, {}
    for t in await rows(con, f"SELECT t.number,t.stage,t.severity,t.verdict,{CAME} AS came,w.user_id,w.reason,{SUGGESTED} AS suggested FROM tickets t LEFT JOIN ticket_work w ON w.org_id=t.org_id AND w.ticket_id=t.id "
                        "AND w.level=t.stage WHERE t.org_id=%(org)s AND t.stage<>'closed'", {"quiet": QUIET, "org": org}):
        levels[t["stage"]]["open"] += 1
        taken = t["user_id"] in people
        tickets[t["number"]] = {"person": t["user_id"] if taken else levels[t["stage"]]["person"], "taken": taken, "reason": t["reason"] or "", "back": way_back(t)}
        if t["suggested"]:
            suggested[t["number"]] = t["suggested"]
    history = {}
    for h in await rows(con, "SELECT * FROM (SELECT t.number,h.id,h.ts,h.actor,h.by_user,h.from_level,h.to_level,h.to_user,h.reason,h.run_id,h.agent,h.model,h.said FROM handovers h JOIN tickets t ON t.org_id=h.org_id AND t.id=h.ticket_id "
                        "WHERE h.org_id=%s ORDER BY h.id DESC LIMIT 500) x ORDER BY id", (org,)):
        history.setdefault(h.pop("number"), []).append(h)
    names = {r["id"]: r["email"] for r in await rows(con, "SELECT id,email FROM users WHERE org_id=%s", (org,))} if history else {}
    for steps in history.values():
        for h in steps:
            h["by"], h["to"] = names.get(h.pop("by_user"), "Ontagio") if h["actor"] == "user" else h["actor"], names.get(h.pop("to_user"), "")
    return {"mine": user["role"] == "customer", "works": user["role"] in WORK, "people": list(people.values()), "levels": list(levels.values()),
            "tickets": tickets, "suggested": suggested, "handovers": history}
