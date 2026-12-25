"""Append-only record of sign-ins, second factors, devices and resets. The database refuses changes, and each line is
chained to the one before with the server's key, so an edit made outside Ontagio is found by `check-log`.
A person appears only by number."""
import json
from datetime import timezone

from psycopg.types.json import Jsonb

from .db import ago, now, one, rows


def line(ts, org_id, user_id, action, ip, details):
    return json.dumps([ts.astimezone(timezone.utc).isoformat(timespec="microseconds"), org_id, user_id, action, ip, details], sort_keys=True)


async def write(con, keys, user, action, ip="", **details):
    """user: a row with id and org_id, or None for an unknown person."""
    await con.execute("SELECT pg_advisory_xact_lock(7003)")            # one line at a time, or the chain would fork
    last = await one(con, "SELECT chain FROM auth_log ORDER BY id DESC LIMIT 1")
    row = (now(), user["org_id"] if user else None, user["id"] if user else None, action, ip or "", details)
    await con.execute("INSERT INTO auth_log(ts,org_id,user_id,action,ip,details,chain) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                      (*row[:5], Jsonb(details), keys.chain(last["chain"] if last else "", line(*row))))


async def failures(con, user_id, seconds):
    """Wrong second factors. The local reset command starts the count again."""
    return (await one(con, "SELECT COUNT(*) AS n FROM auth_log WHERE user_id=%(u)s AND action='second.failed' AND ts>%(t)s AND id>"
                      "COALESCE((SELECT MAX(id) FROM auth_log WHERE user_id=%(u)s AND action='reset.local'),0)", {"u": user_id, "t": ago(seconds)}))["n"]


async def mails(con, user_id, resets):
    """Messages of the last hour: those of a password reset, or all the others."""
    return (await one(con, "SELECT COUNT(*) AS n FROM auth_log WHERE user_id=%s AND action='mail.sent' AND ts>%s AND (details->>'kind'='reset')=%s",
                      (user_id, ago(3600), resets)))["n"]


async def check(con, keys):
    """(lines, id of the first wrong line or None). Lines cut from the end cannot be noticed: compare with a backup."""
    before, n = "", 0
    for r in await rows(con, "SELECT * FROM auth_log ORDER BY id"):
        if keys.chain(before, line(r["ts"], r["org_id"], r["user_id"], r["action"], r["ip"], r["details"])) != r["chain"]:
            return n, r["id"]
        before, n = r["chain"], n + 1
    return n, None
