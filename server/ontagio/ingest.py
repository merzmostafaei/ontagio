"""What an agent sends: a heartbeat, a snapshot of its server, and recognised events. Everything is checked."""
import ipaddress
import json
import re
import time
from datetime import datetime, timezone

from psycopg.types.json import Jsonb

from . import rules, watch
from .db import lock_org, now, one
from .errors import Refused

MAX_BODY = 512 * 1024
MAX_EVENTS = 500
BODY_SECONDS = 15       # for one body to arrive: a slow sender must not keep a place (db.bodies) for ever
PART = 100              # events in one transaction: nobody waits longer than that for the company's lock
WORDS = ("not_found", "no_permission", "no_container", "no_docker", "docker_driver", "unreadable")       # why a log cannot be read
_UID = re.compile(r"[A-Za-z0-9_.:-]{8,80}")


class Bad(ValueError):
    pass


def _text(v, limit):
    # control characters, and halves of characters that no database can store
    return re.sub(r"[\x00-\x1f\x7f\ud800-\udfff]", " ", str(v))[:limit]


def _num(v, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        raise Bad("number out of range")
    return v


def _list(v, limit):
    if not isinstance(v, list):
        raise Bad("list expected")
    return v[:limit]


def clean_event(e, now):
    if not isinstance(e, dict) or e.get("kind") not in rules.KINDS or not _UID.fullmatch(str(e.get("uid", ""))):
        raise Bad("unknown event")
    ip = str(e.get("src_ip") or "")
    if ip:
        try:
            ip = str(ipaddress.ip_address(ip))
        except ValueError:
            raise Bad("bad address") from None
    data = {}
    raw = e.get("data") or {}
    if not isinstance(raw, dict):
        raise Bad("bad data")
    if "port" in raw:
        data["port"] = int(_num(raw["port"], 1, 65535))
    if "percent" in raw:
        data["percent"] = _num(raw["percent"], 0, 100)
    for k in ("process", "reason"):
        if k in raw:
            data[k] = _text(raw[k], 80)
    kind = e["kind"]
    if kind == watch.OWN:               # the program reported it itself (docs/events.md of the agent)
        kind, data = own_event(raw)
    ts = float(_num(e.get("ts"), now - 7 * 86400, now + 300))
    return {"uid": str(e["uid"]), "ts": datetime.fromtimestamp(min(ts, now), timezone.utc), "kind": kind, "service": _text(e.get("service", ""), 60),
            "src_ip": ip, "data": data}


def own_event(raw):
    """(kind, facts). Only short words of code pass, never a sentence: a reason with a name, a number or a message in it is left out."""
    if raw.get("sends") is not None:            # which types this program reports: so the page knows that a rule can work before anything bad happens
        return watch.SENDS, {"sends": sorted({t for t in map(watch.slug, _list(raw["sends"], 40)) if t in watch.EVENTS})}
    name = watch.slug(raw.get("type"))
    if not name:
        raise Bad("no type")
    data = {"type": name}
    if raw.get("severity") in ("info", *watch.SEVERITIES):
        data["severity"] = raw["severity"]
    if watch.slug(raw.get("reason")):
        data["reason"] = watch.slug(raw["reason"])
    if "count" in raw:
        data["count"] = int(_num(raw["count"], 1, 10**9))
    return watch.kind_of(name) or watch.OWN, data


def clean_snapshot(s):
    if not isinstance(s, dict):
        raise Bad("bad snapshot")
    out = {"host": _text(s.get("host", ""), 80), "os": _text(s.get("os", ""), 80)}
    for k in ("cpu", "ram"):
        if s.get(k) is not None:
            out[k] = _num(s[k], 0, 100)
    out["disks"] = [{"mount": _text(d["mount"], 80), "percent": _num(d["percent"], 0, 100)} for d in _list(s.get("disks", []), 20)]
    out["ports"] = [{"port": int(_num(p["port"], 1, 65535)), "proto": "udp" if p.get("proto") == "udp" else "tcp",
                     "process": _text(p.get("process", ""), 40), "public": bool(p.get("public"))} for p in _list(s.get("ports", []), 100)]
    out["services"] = [{"name": _text(x["name"], 60), "up": None if x.get("up") is None else bool(x["up"])}
                       for x in _list(s.get("services", []), 30)]
    if s.get("location"):
        out["location"] = _place(s["location"])
    out["destinations"] = [_place(d) for d in _list(s.get("destinations", []), 40)]
    return out


def _place(p):
    return {"label": _text(p["label"], 40), "lat": _num(p["lat"], -90, 90), "lon": _num(p["lon"], -180, 180)}


async def take(db, agent, body):
    """One message at a time per company, stored in parts. Between two parts others get the company's lock, and each part looks again
    whether the agent may still send. If a message ends in the middle (revoked, or busy), the parts before stay: sent again, their events
    are known by their uid and count for no ticket a second time, and the rest is stored as if nothing had happened.
    It is parsed only when its turn has come: parsed, it can take 40 times the memory of its text."""
    org, stored = agent["org_id"], 0
    async with db.messages.take(org):
        version, good, refused, snap, lost, problems = read(body)
        test = any(e["kind"] == "test.event" for e in good)
        for i in range(0, len(good) or 1, PART):            # at least once: a message without events is a sign of life
            async with db.tenant(org) as con:
                await lock_org(con, org)
                if not await one(con, "UPDATE agents SET last_seen=%s,version=%s,snapshot=COALESCE(%s,snapshot),problems=COALESCE(%s,problems),"
                                 # The agent counts for ever. A smaller number is an agent that began again: what was lost before stays in ours.
                                 "lost_at=CASE WHEN %s::bigint>lost_events OR %s::bigint>lost_gaps THEN %s ELSE lost_at END,"
                                 "lost_events=GREATEST(lost_events,%s),lost_gaps=GREATEST(lost_gaps,%s) WHERE org_id=%s AND id=%s AND revoked IS NULL "
                                 "AND EXISTS(SELECT 1 FROM orgs WHERE id=%s AND deactivated_at IS NULL) RETURNING id",
                                 (now(), version, Jsonb(snap) if snap is not None and not i else None, Jsonb(problems) if snap is not None else None,
                                  *lost, now(), *lost, org, agent["id"], org)):
                    raise Refused("unknown_agent", 401)
                stored += await _store(con, agent, good[i:i + PART])
                await note(con, agent, good[i:i + PART], test)
    return {"stored": stored, "duplicates": len(good) - stored, "refused": refused}


async def note(con, agent, events, test=False):
    """When the last real event came, and which kinds have come at all: from that the page knows which rules can work."""
    real, today = [e for e in events if e["kind"] != "test.event"], datetime.now(timezone.utc).strftime("%Y-%m-%d")
    seen = {k: today for e in real for k in (map(watch.kind_of, e["data"]["sends"]) if e["data"].get("sends") else [e["kind"]])}
    if real or test:
        await con.execute("UPDATE agents SET last_event=GREATEST(last_event,%s),seen=CASE WHEN seen@>%s THEN seen ELSE seen||%s END,tested_at=CASE WHEN %s THEN now() ELSE tested_at END "
                          "WHERE org_id=%s AND id=%s", (max((e["ts"] for e in real), default=None), Jsonb(seen), Jsonb(seen), test, agent["org_id"], agent["id"]))


async def _store(con, agent, events):
    org, stored, unknown = agent["org_id"], 0, {}
    for e in events:
        cur = await con.execute("INSERT INTO events(org_id,agent_id,uid,ts,kind,service,src_ip,suspicious,data) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                                "ON CONFLICT (org_id,agent_id,uid) DO NOTHING",
                                (org, agent["id"], e["uid"], e["ts"], e["kind"], e["service"], e["src_ip"], rules.KINDS[e["kind"]], Jsonb(e["data"])))
        if cur.rowcount:
            stored += 1
            await rules.on_event(con, org, agent["id"], e)
            for field, word in watch.for_model(e["data"]).items():
                if word == watch.OTHER:
                    unknown[field] = unknown.get(field, 0) + 1
    for field, n in unknown.items():
        await con.execute("INSERT INTO unknown_words(org_id,agent_id,field,day,n) VALUES(%s,%s,%s,(now() AT TIME ZONE 'UTC')::date,%s) "
                          "ON CONFLICT (org_id,agent_id,field,day) DO UPDATE SET n=unknown_words.n+EXCLUDED.n", (org, agent["id"], field, n))
    return stored


def read(body):
    """(version of the agent, events in the order of their times, how many were refused, snapshot or None, (events lost, gaps), logs that cannot be
    read). Nothing else of the message is kept."""
    try:
        msg = json.loads(body)
        if not isinstance(msg, dict):
            raise Bad("object expected")
        events = msg.get("events", [])
        if not isinstance(events, list) or len(events) > MAX_EVENTS:
            raise Bad("too many events")
        snap = clean_snapshot(msg["snapshot"]) if "snapshot" in msg else None
        counted = msg.get("lost") or {}
        lost = tuple(int(_num(counted.get(k, 0), 0, 10**12)) for k in ("events", "gaps"))
        problems = [{"log": _text(p["log"], 80), "word": p["word"] if p.get("word") in WORDS else "unreadable"} for p in _list(msg.get("problems", []), 30)]
    except (KeyError, TypeError, AttributeError, RecursionError, ValueError) as exc:
        raise Bad(str(exc) or "bad message") from None
    good, refused = [], 0
    for e in events:
        try:
            good.append(clean_event(e, time.time()))
        except (ValueError, TypeError):
            refused += 1
    return _text(msg.get("version", ""), 20), sorted(good, key=lambda e: e["ts"]), refused, snap, lost, problems
