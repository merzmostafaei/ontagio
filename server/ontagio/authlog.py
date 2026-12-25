"""Append-only record of sign-ins, second factors, devices and resets. The database refuses changes, and each line is
chained to the one before with the server's key, so an edit made outside Ontagio is found by `check-log`."""
import json
import time


def _line(ts, user_id, action, ip, details):
    return json.dumps([ts, user_id, action, ip, details])


def write(con, keys, user_id, action, ip="", **details):
    last = con.execute("SELECT chain FROM auth_log ORDER BY id DESC LIMIT 1").fetchone()
    row = (time.time(), user_id, action, ip or "", json.dumps(details, ensure_ascii=False))
    con.execute("INSERT INTO auth_log(ts,user_id,action,ip,details,chain) VALUES(?,?,?,?,?,?)",
                (*row, keys.chain(last["chain"] if last else "", _line(*row))))


def recent(con, user_id, actions, seconds):
    marks = ",".join("?" * len(actions))
    return con.execute(f"SELECT COUNT(*) FROM auth_log WHERE user_id=? AND action IN ({marks}) AND ts>?",
                       (user_id, *actions, time.time() - seconds)).fetchone()[0]


def check(con, keys):
    """(lines, id of the first wrong line or None). Lines cut from the end cannot be noticed: compare with a backup."""
    before, n = "", 0
    for r in con.execute("SELECT * FROM auth_log ORDER BY id"):
        if keys.chain(before, _line(r["ts"], r["user_id"], r["action"], r["ip"], r["details"])) != r["chain"]:
            return n, r["id"]
        before, n = r["chain"], n + 1
    return n, None
