"""People of a company: inviting, deactivating, erasing personal data; and deactivating a whole company.

Nothing is ever deleted that a record refers to. Deactivating ends everything a person could still use and keeps the number, so
tickets, cases, approvals and logs stay as they were. Erasing then empties the name and the address.

For the staff app and the local commands: deactivate_user, erase_user and deactivate_org. Each needs
- a transaction of the sign-in role in which nothing but the company has been locked yet. In a server that is `db.company_door(org)`
  or `door.work(company=org)`, for a deactivation with ending=True, and with who=, never plain `door()`; both may answer Refused("busy", 503). org_of() gives the company of a user
  number, in a short transaction of its own before. A local command has its own connections and may wait longer: `db.door()`;
- `who`: "local" for a command on the server, or the number of the person who does it. They check themselves what that person may
  do; the caller has already asked for password and app code, in a transaction of its own that has ended (confirmed()).

Order of the locks: the company (7002) FIRST, then the person or, by number, the people; then their sessions and the rest, 7004 or
7044, and the sign-in log (7003) last. So an invitation, a ticket, a response and a deactivation in one company wait for each other,
and nobody holds a person while waiting for a company.
"""
import asyncio
import re

from . import authlog, ingest, mail, signin
from .db import ago, audit, lock_org, one, rows
from .errors import Refused
from .web_tools import IP, USER, answer, body_of

DEFAULTS = {"invitations_per_day": 20}         # per company, also those that were refused
STAFF_ORG = "_ontagio"              # Ontagio's own; no company can get this short name
ROLES = ("customer", "analyst", "viewer")
LAST = {"admin": "last_admin", "customer": "last_customer"}         # roles of which one person must stay
ACTIVE = "deactivated_at IS NULL AND joined_at IS NOT NULL"


async def _may(con, who, org_id=None, hold=False):
    """org_id: a customer of this company may do it too. For them other companies' numbers do not exist.
    hold: nobody can deactivate this person until our transaction ends. An admin of Ontagio is not covered by the company's lock."""
    if who in ("local", "rules"):
        return
    a = await one(con, signin.ACTIVE + "u.id=%s" + (" FOR SHARE OF u" if hold else ""), (who,))
    if a and a["role"] == "admin":
        return
    if not a or a["role"] != "customer" or org_id is None:
        raise Refused("not_allowed", 403)
    if a["org_id"] != org_id:
        raise LookupError


async def org_of(con, user_id):
    u = await one(con, "SELECT org_id FROM users WHERE id=%s", (user_id,))
    if not u:
        raise LookupError
    return u["org_id"]


async def _clear(con, ids):
    """Everything these people could still sign in with. The rows are gone, not only marked."""
    for table in ("sessions", "devices", "challenges", "mail_links", "recovery_codes"):
        await con.execute(f"DELETE FROM {table} WHERE user_id=ANY(%s)", (ids,))
    await con.execute("UPDATE mcp_tokens SET revoked=now() WHERE user_id=ANY(%s) AND revoked IS NULL", (ids,))


async def _end(con, keys, org_id, people, who, whole=False):
    """The caller holds the company's lock and all these people."""
    ids, me = [u["id"] for u in people], who if isinstance(who, int) else None
    await con.execute("UPDATE users SET deactivated_at=now(),totp='',totp_new='',totp_step=0,setup='',setup_until=NULL WHERE id=ANY(%s)", (ids,))
    await _clear(con, ids)
    stopped = await rows(con, "SELECT * FROM stop_waiting(%s,%s::bigint[],%s)", (org_id, None if whole else ids, me))
    # Of somebody of the staff in every company; of a company that closes, everybody's. Before the log lines, like all that is locked.
    ended = await rows(con, "UPDATE staff_assignments SET ended_at=now(),ended_by=%s WHERE ended_at IS NULL AND (user_id=ANY(%s) OR org_id=%s) RETURNING org_id,user_id",
                       (me, ids, org_id if whole else None))
    for u in people:
        await authlog.write(con, keys, u, "user.deactivated", by=who)
        await audit(con, org_id, who, "user.deactivate", f"user:{u['id']}")
    for e in ended:
        await audit(con, e["org_id"], who, "staff.unassign", f"user:{e['user_id']}", reason="deactivated")
    for s in stopped:
        if s["what"] == "telegram":
            await audit(con, org_id, who, "alerts.telegram_off", "alerts", reason="deactivated")
        else:
            await audit(con, org_id, who, "response.withdraw", f"response:{s['response']}", kind=s["kind"], dry_run=True)


async def deactivate_user(con, keys, user_id, who):
    """By Ontagio's admin, a local command, or a customer for the own company. There is no way back; the address can register again."""
    org_id = await org_of(con, user_id)
    await _may(con, who, org_id)
    await lock_org(con, org_id)
    await _may(con, who, org_id, hold=True)     # again: while we waited, that person may have been deactivated
    u = await one(con, "SELECT * FROM users WHERE id=%s FOR NO KEY UPDATE", (user_id,))
    if u["deactivated_at"]:
        raise Refused("already_deactivated")
    # All staff is in one company, so the company's lock is enough for two last admins at the same moment too.
    if u["role"] in LAST and not await one(con, f"SELECT 1 FROM users WHERE org_id=%s AND role=%s AND id<>%s AND {ACTIVE} LIMIT 1", (org_id, u["role"], user_id)):
        raise Refused(LAST[u["role"]])
    await _end(con, keys, org_id, [u], who)


def end_sentence(user_id):
    return f"deactivate user {user_id}"


def erase_sentence(user_id):
    return f"erase user {user_id}"


async def erase_user(con, keys, user_id, who, typed):
    """Only Ontagio's admin or a local command, only after deactivation. It cannot be undone, so the person must have typed
    erase_sentence(user_id). What stays and why: docs/decisions.md, S2."""
    await _may(con, who)
    if typed != erase_sentence(user_id):
        raise Refused("confirmation_needed")
    org_id = await org_of(con, user_id)
    await lock_org(con, org_id)
    await _may(con, who, hold=True)
    u = await one(con, "SELECT * FROM users WHERE id=%s FOR NO KEY UPDATE", (user_id,))
    if not u["deactivated_at"]:
        raise Refused("still_active")
    if u["erased_at"]:
        raise Refused("already_erased")
    await con.execute("UPDATE users SET name='Deleted user',email='deleted-'||id,pw='',layout=NULL,desk=NULL,lang='es',totp='',totp_new='',totp_step=0,setup='',setup_until=NULL,"
                      "erased_at=now() WHERE id=%s", (user_id,))
    await con.execute("DELETE FROM panels WHERE user_id=%s", (user_id,))          # their names are the person's own words
    await _clear(con, [user_id])
    await con.execute("UPDATE mcp_tokens SET name='—' WHERE user_id=%s", (user_id,))
    dpo = (await one(con, "SELECT dpo FROM orgs WHERE id=%s", (org_id,)))["dpo"]
    # Not if the same address works here again: then the contact is the new account's.
    gone = _names(dpo, u) and not await one(con, "SELECT 1 FROM users WHERE org_id=%s AND email=%s AND deactivated_at IS NULL", (org_id, u["email"]))
    if gone:
        await con.execute("UPDATE orgs SET dpo='' WHERE id=%s", (org_id,))
    await authlog.write(con, keys, u, "user.erased", by=who)
    await audit(con, org_id, who, "user.erase", f"user:{user_id}", dpo_contact_removed=gone)


async def drop_letters(db, folder, email):
    """After erasing: the messages that were only saved, not sent, to this address. How many. Not if it belongs to somebody again."""
    async with db.door() as con:
        again = await one(con, "SELECT 1 FROM users WHERE email=%s AND erased_at IS NULL", (email,))
    return 0 if again else await asyncio.to_thread(mail.forget, folder, email)


def _names(text, u):
    """The address, or the full name. A first name alone could be somebody else's, and so is maria.ana@one.test or ana@one.test.mx."""
    name = u["name"].strip()
    return bool(re.search(rf"(?<![\w.+-]){re.escape(u['email'])}(?![\w-]|\.\w)", text, re.I) or " " in name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I))


async def cases_left(con, org_id):
    """Breach cases that nobody will be reminded of any more: {"n": open or approved but not finished, "aware_at": of the oldest, or None}."""
    return await one(con, "SELECT n,aware_at FROM cases_left(%s)", (org_id,))


def deactivate_sentence(slug):
    return f"deactivate company {slug}"


async def deactivate_org(con, keys, org_id, who, typed):
    """Only Ontagio's admin or a local command, who must have typed deactivate_sentence(slug). Show that person cases_left() before.
    Returns how many people and agents it ended and how many breach cases were not finished."""
    await _may(con, who)
    o = await one(con, "SELECT slug FROM orgs WHERE id=%s", (org_id,))
    if not o:
        raise LookupError
    if o["slug"] == STAFF_ORG:
        raise Refused("staff_company")
    if typed != deactivate_sentence(o["slug"]):
        raise Refused("confirmation_needed")
    await lock_org(con, org_id)
    await _may(con, who, hold=True)
    people = await rows(con, "SELECT * FROM users WHERE org_id=%s AND deactivated_at IS NULL ORDER BY id FOR NO KEY UPDATE", (org_id,))
    if not (await con.execute("UPDATE orgs SET deactivated_at=now() WHERE id=%s AND deactivated_at IS NULL", (org_id,))).rowcount:
        raise Refused("already_deactivated")
    agents = await rows(con, "UPDATE agents SET revoked=now() WHERE org_id=%s AND revoked IS NULL RETURNING id", (org_id,))
    await _end(con, keys, org_id, people, who, whole=True)
    for a in agents:
        await audit(con, org_id, who, "agent.revoke", f"agent:{a['id']}")
    await audit(con, org_id, who, "org.deactivate", "org")
    return {"people": len(people), "agents": len(agents), "cases": (await cases_left(con, org_id))["n"]}


async def assign(con, org_id, user_id, who):
    """Lets somebody of the staff look into this company. Only Ontagio's admin (the number of one), inside db.company_door(org_id)."""
    await _may(con, who, hold=True)
    if not await one(con, "SELECT 1 FROM orgs WHERE id=%s AND deactivated_at IS NULL", (org_id,)):
        raise LookupError
    p = await one(con, signin.ACTIVE + "u.id=%s FOR SHARE OF u", (user_id,))            # not while that person is being deactivated
    if not p or p["role"] not in signin.STAFF:
        raise Refused("not_staff")
    if p["role"] == "operator":
        raise Refused("sees_all")
    if not await one(con, "INSERT INTO staff_assignments(org_id,user_id,assigned_by) VALUES(%s,%s,%s) ON CONFLICT (org_id,user_id) WHERE ended_at IS NULL DO NOTHING RETURNING id",
                     (org_id, user_id, who)):
        raise Refused("already_assigned")
    await audit(con, org_id, who, "staff.assign", f"user:{user_id}")


async def unassign(con, org_id, user_id, who):
    await _may(con, who, hold=True)
    if not (await con.execute("UPDATE staff_assignments SET ended_at=now(),ended_by=%s WHERE org_id=%s AND user_id=%s AND ended_at IS NULL", (who, org_id, user_id))).rowcount:
        raise LookupError
    await audit(con, org_id, who, "staff.unassign", f"user:{user_id}")


async def end_invitations(con, keys, org_id):
    """Nobody accepted them in time. An open invitation holds its address, for every company, so it must not stay for ever."""
    await lock_org(con, org_id)
    people = await rows(con, "SELECT * FROM users WHERE org_id=%s AND joined_at IS NULL AND deactivated_at IS NULL AND created<%s ORDER BY id FOR NO KEY UPDATE",
                        (org_id, ago(signin.OPEN_SECONDS)))
    if people:
        await _end(con, keys, org_id, people, "rules")


async def tick(ctx):
    async with ctx.db.door() as con:
        orgs = [r["org_id"] for r in await rows(con, "SELECT DISTINCT org_id FROM users WHERE joined_at IS NULL AND deactivated_at IS NULL AND created<%s", (ago(signin.OPEN_SECONDS),))]
    for org in orgs:
        try:
            async with ctx.door.work(company=org) as con:
                await end_invitations(con, ctx.door.keys, org)
        except Refused:                     # busy: the next round comes in 30 seconds
            pass


# --- the customer's own page
async def confirmed(door, me, body, ip, company, ending=False):
    """Password, and app code if it is on; for the staff it must be on. A transaction of its own: a wrong code is written to the log, and after the log nothing may be locked.
    company, ending: what door.work() will be asked for next. A code works only once, so first a look whether that company is busy just now."""
    pw = await door.confirm(me, body, ip)
    if me.get("has_totp") or me["role"] in signin.STAFF:
        async with door.db.company_door(company, ending, me["id"]) as con:
            if not await one(con, signin.ACTIVE + "u.id=%s", (me["id"],)):          # deactivated while we waited
                raise Refused("not_allowed", 403)
    async with door.work() as con:
        u = await door.still(con, me, pw)
        if u["totp"] or u["role"] in signin.STAFF:
            await door.confirm_code(con, u, body, ip)


async def invite(door, me, body, ip, per_day):
    """The new person gets a link for 24 hours and chooses the password; nobody else ever knows it."""
    name, email, role = ingest._text(body.get("name", ""), 60).strip(), signin.valid_email(body.get("email", "")), body.get("role")
    if not name:
        raise Refused("name_needed")
    if role not in ROLES:
        raise Refused("bad_role")
    org, lang = me["org_id"], "en" if body.get("lang") == "en" else "es"
    await confirmed(door, me, body, ip, org)
    async with door.work(company=org, who=me["id"]) as con:
        await _may(con, me["id"], org)
        if (await one(con, "SELECT count(*) AS n FROM auth_log WHERE org_id=%s AND action IN ('user.invited','user.invite_refused') AND ts>%s", (org, ago(86400))))["n"] >= per_day:
            raise Refused("too_many_invitations", 429)
        await con.execute("SELECT pg_advisory_xact_lock(7004)")
        if await one(con, "SELECT 1 FROM users WHERE email=%s AND deactivated_at IS NULL", (email,)):
            await door.note(con, me, "user.invite_refused", ip)
            raise Refused("email_taken", keep=True)         # it counts: nobody should find out address by address who uses Ontagio
        u = await one(con, "INSERT INTO users(org_id,email,name,pw,role,lang,joined_at) VALUES(%s,%s,%s,'',%s,%s,NULL) RETURNING *", (org, email, name, role, lang))
        await door.note(con, me, "user.invited", ip, person=u["id"], role=role)
        await door.mail_link(con, "i", u, email, "invite", lang, seconds=signin.INVITE_SECONDS)
        await audit(con, org, me["id"], "user.invite", f"user:{u['id']}", role=role)
    return {"id": u["id"]}


def setup(app, ctx):
    door, per_day = ctx.door, ctx.cfg["people"]["invitations_per_day"]
    if isinstance(per_day, bool) or not isinstance(per_day, int) or per_day < 0:
        raise SystemExit("config: people.invitations_per_day must be a whole number")

    def customer(request):
        if request[USER]["role"] != "customer":         # Ontagio's staff does not act for a company from the customer's console
            raise Refused("not_allowed", 403)
        return request[USER]

    async def add(request):
        me = customer(request)
        return answer(await invite(door, me, await body_of(request), request[IP], per_day))

    async def deactivate(request):
        me, n = customer(request), int(request.match_info["n"])
        async with door.db.door() as con:           # only a look, so that nonsense never stands in line for the lock; deactivate_user() asks again
            u = await one(con, "SELECT deactivated_at FROM users WHERE id=%s AND org_id=%s", (n, me["org_id"]))
        if not u:
            raise LookupError
        if u["deactivated_at"]:
            raise Refused("already_deactivated")
        await confirmed(door, me, await body_of(request), request[IP], me["org_id"], ending=True)
        async with door.work(company=me["org_id"], ending=True, who=me["id"]) as con:
            await deactivate_user(con, door.keys, n, me["id"])
        return answer({})

    app.router.add_post("/api/people", add)
    app.router.add_post("/api/people/{n:[0-9]{1,9}}/deactivate", deactivate)


async def state(ctx, con, user):
    mine = user["role"] == "customer"
    return {"mine": mine, "list": await rows(con, "SELECT id,email,name,role,created,joined_at,deactivated_at FROM users WHERE org_id=%s "
                                             "ORDER BY deactivated_at IS NOT NULL,id LIMIT 200", (user["org_id"],)) if mine else []}
