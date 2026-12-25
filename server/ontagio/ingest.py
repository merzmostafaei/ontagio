"""What an agent sends: a heartbeat, a snapshot of its server, and recognised events. Everything is checked."""
import ipaddress
import json
import re
import time

from . import rules

MAX_BODY = 512 * 1024
MAX_EVENTS = 500
_UID = re.compile(r"[A-Za-z0-9_.:-]{8,80}")


class Bad(ValueError):
    pass


def _text(v, limit):
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(v))[:limit]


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
    ts = float(_num(e.get("ts"), now - 7 * 86400, now + 300))
    return {"uid": str(e["uid"]), "ts": min(ts, now), "kind": e["kind"], "service": _text(e.get("service", ""), 60),
            "src_ip": ip, "data": data}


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


def handle(con, agent, body):
    now = time.time()
    try:
        msg = json.loads(body)
        if not isinstance(msg, dict):
            raise Bad("object expected")
        events = msg.get("events", [])
        if not isinstance(events, list) or len(events) > MAX_EVENTS:
            raise Bad("too many events")
        snap = clean_snapshot(msg["snapshot"]) if "snapshot" in msg else None
    except (KeyError, TypeError, AttributeError, RecursionError, ValueError) as exc:
        raise Bad(str(exc) or "bad message") from None
    good, refused = [], 0
    for e in events:
        try:
            good.append(clean_event(e, now))
        except (ValueError, TypeError):
            refused += 1
    good.sort(key=lambda e: e["ts"])
    stored = 0
    con.execute("UPDATE agents SET last_seen=?,version=? WHERE id=?", (now, _text(msg.get("version", ""), 20), agent["id"]))
    if snap is not None:
        con.execute("UPDATE agents SET snapshot=? WHERE id=?", (json.dumps(snap, ensure_ascii=False), agent["id"]))
    for e in good:
        cur = con.execute("INSERT OR IGNORE INTO events(org_id,agent_id,uid,ts,kind,service,src_ip,suspicious,data) VALUES(?,?,?,?,?,?,?,?,?)",
                          (agent["org_id"], agent["id"], e["uid"], e["ts"], e["kind"], e["service"], e["src_ip"],
                           rules.KINDS[e["kind"]], json.dumps(e["data"], ensure_ascii=False)))
        if cur.rowcount:
            stored += 1
            rules.on_event(con, agent["org_id"], agent["id"], e)
    return {"stored": stored, "duplicates": len(good) - stored, "refused": refused}
