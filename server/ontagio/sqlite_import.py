"""Copies the data of the first versions, which used SQLite. The old file is only read; a copy of it is made first.

People become numbers in the logs: names and e-mail addresses are not carried into them. Sessions, sign-ins in progress and
e-mail links are not copied: everybody signs in again. The sign-in log gets a new chain, because its lines are written
differently; before that the old chain is checked, or an old change would look genuine afterwards."""
import contextlib
import json
import sqlite3
from datetime import datetime, timezone

from psycopg import sql
from psycopg.types.json import Jsonb

from . import authlog, pg
from .db import now

COPIED = ("orgs", "users", "devices", "recovery_codes", "agents", "events", "tickets", "incidents", "audit", "auth_log")


def when(v):
    return datetime.fromtimestamp(v, timezone.utc) if v else None


def _open(file):
    """Only for reading. `immutable` keeps SQLite from putting -shm and -wal files beside it; it would also hide what is
    still in such a file, so not if there is one."""
    file = file.resolve()
    whole = not any(file.with_name(file.name + end).exists() for end in ("-wal", "-journal"))
    con = sqlite3.connect(f"{file.as_uri()}?mode=ro{'&immutable=1' if whole else ''}", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _read(con):
    there = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return {t: [dict(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY rowid")] if t in there else [] for t in COPIED}


def _sealed(data):
    return [(u["id"], u[k]) for u in data["users"] for k in ("totp", "totp_new") if u.get(k)]


def needs_key(file):
    """Whether something in the old file was written with server.key."""
    with contextlib.closing(_open(file)) as old:
        data = _read(old)
    return bool(data["auth_log"] or data["recovery_codes"] or _sealed(data))


def _first_wrong(data, keys):
    """The first line of the old log that does not fit, or None. This is how the first versions wrote a line."""
    before = ""
    for r in sorted(data["auth_log"], key=lambda r: r["id"]):
        if keys.chain(before, json.dumps([r["ts"], r["user_id"], r["action"], r["ip"], r["details"]])) != r["chain"]:
            return r["id"]
        before = r["chain"]


def run(cluster, database, file, backups, keys, stamp, accept_broken_log=False, say=print):
    backups.mkdir(parents=True, exist_ok=True, mode=0o700)
    names = (backups / f"sqlite-{stamp}{end}.db" for end in ("", *(f"-{n}" for n in range(2, 100))))
    copy = next(f for f in names if not f.exists())         # two imports in one second
    copy.touch(mode=0o600, exist_ok=False)                  # ours from here on, so it may be removed again
    try:
        with contextlib.closing(_open(file)) as source, contextlib.closing(sqlite3.connect(copy)) as target:
            source.backup(target)
        data = _import(cluster, database, copy, keys, accept_broken_log, say)
    except BaseException:
        for end in ("", "-wal", "-shm", "-journal"):
            copy.with_name(copy.name + end).unlink(missing_ok=True)
        raise
    say(f"Copy of the old file: {copy}")
    return data


def _import(cluster, database, copy, keys, accept_broken_log, say):
    with contextlib.closing(_open(copy)) as old:
        data = _read(old)
    for user, secret in _sealed(data):
        if not keys.opens(secret, user):
            raise SystemExit(f"server.key does not fit this file: the authenticator app of user {user} cannot be read. Put the server.key of the old data back. Nothing was changed.")
    wrong_line = _first_wrong(data, keys)
    if wrong_line and not accept_broken_log:
        raise SystemExit(f"The old sign-in log does not fit from line {wrong_line} on: it was changed, or server.key is not the one of this data. "
                         "Nothing was changed. If you know why and want it all the same, add --accept-broken-log; the new log will say so.")
    with cluster.connect(database, pg.SUPER) as con, con.transaction():
        for t in COPIED:
            if con.execute(sql.SQL("SELECT EXISTS(SELECT 1 FROM {})").format(sql.Identifier(t))).fetchone()[0]:
                raise SystemExit("The new database already has data. Nothing was changed.")
        lost = _copy(con, data, keys)
        wrong = {t: (len(data[t]), n) for t in COPIED if (n := con.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(t))).fetchone()[0]) != len(data[t])}
        if wrong:
            raise SystemExit(f"The row counts differ {wrong}. Nothing was changed.")
        _note(con, keys, {"lines": len(data["auth_log"]), "old_log": "changed" if wrong_line else "intact", **({"first_wrong": wrong_line} if wrong_line else {})})
    say("Copied, and the counts are equal: " + ", ".join(f"{t} {len(data[t])}" for t in COPIED))
    if wrong_line:
        say(f"THE OLD SIGN-IN LOG WAS CHANGED from line {wrong_line} on. It was copied as it is, and the new log says so.")
    if lost:
        say(f"{lost} log lines were by an address that no longer belongs to a user; they are marked as 'unknown'. The old file still has them.")
    return data


def _note(con, keys, details):
    """One more line in the new log: from here on it is written by this version."""
    last = con.execute("SELECT chain FROM auth_log ORDER BY id DESC LIMIT 1").fetchone()
    row = (now(), None, None, "import.sqlite", "", details)
    con.execute("INSERT INTO auth_log(ts,org_id,user_id,action,ip,details,chain) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (*row[:5], Jsonb(details), keys.chain(last[0] if last else "", authlog.line(*row))))


def _copy(con, data, keys):
    def put(table, row):
        con.execute(sql.SQL("INSERT INTO {} ({}) OVERRIDING SYSTEM VALUE VALUES ({})").format(
            sql.Identifier(table), sql.SQL(",").join(map(sql.Identifier, row)), sql.SQL(",").join(sql.Placeholder() * len(row))), list(row.values()))
    people, org_of, lost = {u["email"]: u["id"] for u in data["users"]}, {u["id"]: u["org_id"] for u in data["users"]}, 0
    for r in data["orgs"]:
        put("orgs", r | {"created": when(r["created"]) or datetime.fromtimestamp(0, timezone.utc)})
    for r in data["users"]:
        put("users", r | {"created": when(r["created"]) or datetime.fromtimestamp(0, timezone.utc), "layout": Jsonb(json.loads(r["layout"])) if r["layout"] else None,
                          "setup_until": when(r.get("setup_until"))})
    for r in data["devices"]:
        put("devices", r | {k: when(r[k]) for k in ("created", "last_used", "expires")} | {"org_id": org_of[r["user_id"]]})
    for n, r in enumerate(data["recovery_codes"], 1):
        put("recovery_codes", r | {"id": n, "org_id": org_of[r["user_id"]], "used": when(r["used"])})
    for r in data["agents"]:
        put("agents", r | {"created": when(r["created"]), "last_seen": when(r["last_seen"]), "revoked": when(r["revoked"]), "snapshot": Jsonb(json.loads(r["snapshot"]))})
    for r in data["events"]:
        put("events", r | {"ts": when(r["ts"]), "suspicious": bool(r["suspicious"]), "data": Jsonb(json.loads(r["data"]))})
    for r in data["tickets"]:
        d = json.loads(r["data"])
        if "account" in d:
            d["user_id"] = people.get(d.pop("account"))
        put("tickets", r | {"agent_id": r["agent_id"] or None, "data": Jsonb(d), "closed_by": people.get(r["closed_by"]),
                            **{k: when(r[k]) for k in ("first_ts", "last_ts", "closed_at")}})
    for r in data["incidents"]:
        new = r | {k: when(r[k]) for k in ("aware_at", "created", "approved_at", "notified_at")} | {"approved_by": people.get(r["approved_by"]), "fields": Jsonb(json.loads(r["fields"]))}
        put("incidents", new)
        con.execute("INSERT INTO incident_history(org_id,incident_id,user_id,action,status,fields,note) VALUES(%s,%s,NULL,'imported',%s,%s,%s)",
                    (r["org_id"], r["id"], r["status"], new["fields"], r["dismiss_reason"]))
    for r in data["audit"]:
        person = people.get(r["actor"])
        actor = "user" if person else {"rules": "rules", "local command": "local"}.get(r["actor"], "unknown")
        lost += actor == "unknown"
        target = r["target"] if "@" not in r["target"] else f"user:{people.get(r['target'], 'unknown')}"
        details = {k: v for k, v in json.loads(r["details"]).items() if "@" not in str(v)}
        put("audit", {"id": r["id"], "org_id": r["org_id"], "ts": when(r["ts"]), "actor": actor, "user_id": person, "action": r["action"], "target": target, "details": Jsonb(details)})
    before = ""
    for r in data["auth_log"]:
        row = (when(r["ts"]), org_of.get(r["user_id"]), r["user_id"], r["action"], r["ip"], {k: v for k, v in json.loads(r["details"]).items() if "@" not in str(v)})
        before = keys.chain(before, authlog.line(*row))
        put("auth_log", {"id": r["id"], "ts": row[0], "org_id": row[1], "user_id": row[2], "action": row[3], "ip": row[4], "details": Jsonb(row[5]), "chain": before})
    for t in (*COPIED, "incident_history"):
        con.execute(sql.SQL("SELECT setval(pg_get_serial_sequence({}, 'id'), COALESCE(MAX(id),1), MAX(id) IS NOT NULL) FROM {}").format(sql.Literal(t), sql.Identifier(t)))
    return lost
