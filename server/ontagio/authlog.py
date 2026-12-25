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
    """Wrong second factors since the count last started again: a local command, or a password change that says `restart`."""
    return (await one(con, "SELECT COUNT(*) AS n FROM auth_log WHERE user_id=%(u)s AND action='second.failed' AND ts>%(t)s AND id>"
                      "COALESCE((SELECT MAX(id) FROM auth_log WHERE user_id=%(u)s AND (action IN ('reset.local','password.local') OR details->>'restart'='true')),0)", {"u": user_id, "t": ago(seconds)}))["n"]


async def restarted(con, user_id, seconds):
    return bool(await one(con, "SELECT 1 FROM auth_log WHERE user_id=%s AND details->>'restart'='true' AND ts>%s LIMIT 1", (user_id, ago(seconds))))


async def mails(con, user_id, resets):
    """Messages of the last hour: those of a password reset, or all the others."""
    return (await one(con, "SELECT COUNT(*) AS n FROM auth_log WHERE user_id=%s AND action='mail.sent' AND ts>%s AND (details->>'kind'='reset')=%s",
                      (user_id, ago(3600), resets)))["n"]


# The chain begins with the first line, or with the last `key.new`: what is older was written with a key that is lost.
_BEGIN = "(SELECT COALESCE(MAX(id),0) FROM auth_log WHERE action='key.new')"


def fits(con, keys):
    """Stops if server.key is not the one this data was written with. con: a plain (not async) superuser's connection.
    A secret that opens is proof enough; without any, the line that begins the log decides."""
    proof = False
    for user, *sealed in con.execute("SELECT id,totp,totp_new FROM users WHERE totp<>'' OR totp_new<>''"):
        if not all(keys.opens(s, user) for s in sealed if s):
            raise SystemExit(WRONG_KEY)
        proof = True
    first = con.execute(f"SELECT id,ts,org_id,user_id,action,ip,details,chain FROM auth_log WHERE id>={_BEGIN} ORDER BY id LIMIT 1").fetchone()
    if proof or not first:
        return
    before = con.execute("SELECT chain FROM auth_log WHERE id<%s ORDER BY id DESC LIMIT 1", (first[0],)).fetchone()
    if keys.chain(before[0] if before else "", line(*first[1:7])) != first[7]:
        raise SystemExit(WRONG_KEY)


WRONG_KEY = ("server.key does not fit this data. Nothing was changed. Put the right server.key back; it is kept apart from the backups. "
             "Only if it is lost for good, see \"new-key\" in README.md.")


async def check(con, keys):
    """(lines, id of the first wrong line or None). Lines cut from the end cannot be noticed: compare with a backup."""
    last = await one(con, f"SELECT chain FROM auth_log WHERE id<{_BEGIN} ORDER BY id DESC LIMIT 1")
    before, n = last["chain"] if last else "", 0
    for r in await rows(con, f"SELECT * FROM auth_log WHERE id>={_BEGIN} ORDER BY id"):
        if keys.chain(before, line(r["ts"], r["org_id"], r["user_id"], r["action"], r["ip"], r["details"])) != r["chain"]:
            return n, r["id"]
        before, n = r["chain"], n + 1
    return n, None
