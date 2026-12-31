"""The desktop of a person: panels (name, order, widgets, shortcuts), the bin for deleted ones, pinned apps and the language.

Everything here belongs to one person: every statement asks for their number, on top of the company's row security. Nothing of it
gives access to data: a widget shows what /api/state shows to that person, and every action has its own checks."""
import json
import math

from psycopg.types.json import Jsonb

from .db import EVERYBODY, one, rows
from .errors import Refused
from .web_tools import USER, answer, body_of

DEFAULTS = {}
APPS = ("team", "alerts", "tickets", "incidents", "hosts", "wazuh", "mine", "vpn", "guide", "console", "settings", "people", "devices", "account")
WIDGETS = ("squad", "feed", "net", "stats", "threat", "analytics", "detect", "tk", "tree", "find", "logs", "note", "crit", "aepd", "queue", "bulk", "ai", "vpn", "badip", "comply", "lead")
PANELS, NAME, NOTE, DAYS = 20, 24, 1000, 30
OLD_NAMES = {"map": "net", "ai": "detect"}          # widgets of the earlier dashboard that are called differently now
# The first panel: fractions of the desktop. The strip on the left is for the shortcuts.
READY_W = (("squad", .08, 0, .58, .6), ("feed", .66, 0, .34, .57), ("net", .08, .6, .33, .4), ("tk", .41, .6, .25, .4), ("crit", .66, .57, .34, .43))
READY_IC = (("team", 0, 0), ("alerts", 0, 1), ("hosts", 0, 2))


def _number(v, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not low <= v <= high:
        raise Refused("bad_layout")
    return round(float(v), 5)


def _rect(v, keys):
    return {k: _number(v.get(k), 0, 1) for k in keys}


def widgets(given):
    """Only known widgets and numbers are kept."""
    if not isinstance(given, list) or len(given) > len(WIDGETS):
        raise Refused("bad_layout")
    out = []
    for w in given:
        if not isinstance(w, dict) or w.get("id") not in WIDGETS or any(x["id"] == w["id"] for x in out):
            raise Refused("bad_layout")
        item = {"id": w["id"]} | _rect(w, "xywh") | {"z": int(_number(w.get("z", 0), 0, 1_000_000))}
        if isinstance(w.get("prev"), dict):
            item["prev"] = _rect(w["prev"], "wh")
        if w["id"] == "note":
            text = w.get("text", "")
            if not isinstance(text, str) or len(text) > NOTE:
                raise Refused("bad_layout")
            item["text"] = text.replace("\x00", "")
        out.append(item)
    return out


def shortcuts(given):
    if not isinstance(given, list) or len(given) > len(APPS):
        raise Refused("bad_layout")
    out = []
    for i in given:
        if not isinstance(i, dict) or i.get("k") not in APPS or any(x["k"] == i["k"] for x in out):
            raise Refused("bad_layout")
        out.append({"k": i["k"], "c": int(_number(i.get("c"), 0, 60)), "r": int(_number(i.get("r"), 0, 60))})
    return out


def clean_name(given):
    name = "".join(c for c in str(given or "") if c.isprintable()).strip()
    if len(name) > NAME:
        raise Refused("name_long")
    return name


def ready():
    return [{"id": i, "x": x, "y": y, "w": w, "h": h, "z": n} for n, (i, x, y, w, h) in enumerate(READY_W)], [{"k": k, "c": c, "r": r} for k, c, r in READY_IC]


def converted(layout):
    """The saved layout of the earlier dashboard ({"items": {widget: [column, row, width, height]}}, 12 columns) as widgets of a panel.
    None: there is nothing usable, the person gets the ready panel."""
    items = layout.get("items") if isinstance(layout, dict) else None
    if not isinstance(items, dict):
        return None
    good = {}
    for k, v in items.items():
        name = OLD_NAMES.get(k, k)
        if name in WIDGETS and isinstance(v, list) and len(v) == 4 and all(isinstance(n, int) and not isinstance(n, bool) and 0 <= n < 1000 for n in v) and v[2] and v[3]:
            good[name] = v
    if not good:
        return None
    rows_high = max(max(y + h for _, y, _, h in good.values()), 1)
    out = []
    for n, (k, (x, y, w, h)) in enumerate(sorted(good.items(), key=lambda i: (i[1][1], i[1][0]))):
        left = min(x, 11) / 12
        out.append({"id": k, "x": round(left, 5), "y": round(y / rows_high, 5), "w": round(min(w / 12, 1 - left), 5), "h": round(h / rows_high, 5), "z": n})
    return out


def _view(p):
    return {"id": p["id"], "name": p["name"], "ready": p["ready"], "open": p["open"], "w": p["w"], "ic": [i for i in p["ic"] if i["k"] in APPS],
            "deleted": p["deleted_at"].timestamp() if p["deleted_at"] else None}


async def read(con, user):
    org, me = user["org_id"], user["id"]
    all_ = [_view(p) for p in await rows(con, "SELECT * FROM panels WHERE org_id=%s AND user_id=%s ORDER BY pos,id", (org, me))]
    u = await one(con, "SELECT desk,lang FROM users WHERE org_id=%s AND id=%s", (org, me))
    prefs = u["desk"] or {}
    return {"panels": [p for p in all_ if p["deleted"] is None], "bin": [p for p in all_ if p["deleted"] is not None],
            "pins": [k for k in prefs.get("pins", []) if k in APPS], "hinted": bool(prefs.get("hinted")), "lang": u["lang"]}


async def _add(con, user, name, w, ic, is_ready=False, open_=True):
    org, me = user["org_id"], user["id"]
    return (await one(con, "INSERT INTO panels(org_id,user_id,name,ready,pos,open,w,ic) VALUES(%s,%s,%s,%s,"
                           "(SELECT COALESCE(max(pos),0)+1 FROM panels WHERE org_id=%s AND user_id=%s),%s,%s,%s) RETURNING id",
                      (org, me, name, is_ready, org, me, open_, Jsonb(w), Jsonb(ic))))["id"]


async def change(con, user, body):
    """One change of the own desktop. The caller holds the company's lock. Returns the desktop, and the number of a new panel."""
    org, me, action, new = user["org_id"], user["id"], body.get("action"), None
    mine = await rows(con, "SELECT * FROM panels WHERE org_id=%s AND user_id=%s ORDER BY pos,id", (org, me))
    live = [p for p in mine if p["deleted_at"] is None]

    def panel(deleted=False):
        for p in mine:
            if p["id"] == body.get("id") and not isinstance(body.get("id"), bool) and (p["deleted_at"] is not None) == deleted:
                return p
        raise LookupError

    def room():
        if len(live) >= PANELS:
            raise Refused("too_many_panels")

    async def set_(p, column, value):
        await con.execute(f"UPDATE panels SET {column}=%s WHERE org_id=%s AND user_id=%s AND id=%s", (value, org, me, p["id"]))

    if action == "start":           # the first time: the dashboard that was saved becomes "Panel"
        if not mine:
            u = await one(con, "SELECT layout FROM users WHERE org_id=%s AND id=%s", (org, me))
            w, ic = ready()
            await _add(con, user, "", converted(u["layout"]) or w, ic, is_ready=True)
    elif action == "new":
        room()
        new = await _add(con, user, clean_name(body.get("name")), [], [])
    elif action == "duplicate":
        p = panel()
        room()
        new = await _add(con, user, clean_name(body.get("name")), p["w"], p["ic"], open_=bool(body.get("open", True)))
    elif action == "rename":
        await set_(panel(), "name", clean_name(body.get("name")))
    elif action == "layout":
        p = panel()
        if "w" in body:
            await set_(p, "w", Jsonb(widgets(body["w"])))
        if "ic" in body:
            await set_(p, "ic", Jsonb(shortcuts(body["ic"])))
    elif action in ("open", "close"):
        p = panel()
        if action == "close" and p["open"] and sum(x["open"] for x in live) <= 1:
            raise Refused("last_open_panel")
        await set_(p, "open", action == "open")
    elif action == "delete":
        p = panel()
        if len(live) <= 1:
            raise Refused("last_panel")
        await con.execute("UPDATE panels SET deleted_at=now() WHERE org_id=%s AND user_id=%s AND id=%s", (org, me, p["id"]))
        if not any(x["open"] for x in live if x["id"] != p["id"]):          # one panel is always open
            await set_(next(x for x in live if x["id"] != p["id"]), "open", True)
    elif action == "restore":
        p = panel(deleted=True)
        room()
        await con.execute("UPDATE panels SET deleted_at=NULL,open=true WHERE org_id=%s AND user_id=%s AND id=%s", (org, me, p["id"]))
    elif action == "purge":
        if body.get("id") == "all":
            await con.execute("DELETE FROM panels WHERE org_id=%s AND user_id=%s AND deleted_at IS NOT NULL", (org, me))
        else:
            await con.execute("DELETE FROM panels WHERE org_id=%s AND user_id=%s AND id=%s", (org, me, panel(deleted=True)["id"]))
    elif action == "reset":
        p = panel()
        if not p["ready"]:
            raise Refused("not_ready_panel")
        w, ic = ready()
        await con.execute("UPDATE panels SET w=%s,ic=%s WHERE org_id=%s AND user_id=%s AND id=%s", (Jsonb(w), Jsonb(ic), org, me, p["id"]))
    elif action == "prefs":
        u = await one(con, "SELECT desk FROM users WHERE org_id=%s AND id=%s", (org, me))
        prefs = u["desk"] or {}
        if "pins" in body:
            pins = body["pins"]
            if not isinstance(pins, list) or len(pins) > len(APPS) or any(k not in APPS for k in pins) or len(set(pins)) != len(pins):
                raise Refused("bad_layout")
            prefs["pins"] = pins
        if "hinted" in body:
            prefs["hinted"] = bool(body["hinted"])
        await con.execute("UPDATE users SET desk=%s WHERE org_id=%s AND id=%s", (Jsonb(prefs), org, me))
    elif action == "lang":
        if body.get("lang") not in ("es", "en"):
            raise Refused("bad_layout")
        await con.execute("UPDATE users SET lang=%s WHERE org_id=%s AND id=%s", (body["lang"], org, me))
    else:
        raise Refused("unknown_action")
    return await read(con, user) | ({"new": new} if new else {})


def setup(app, ctx):
    async def desk(request):
        b, u = await body_of(request), request[USER]
        if not isinstance(b, dict) or len(json.dumps(b)) > 20000:
            raise Refused("too_big")
        async with ctx.db.acting(u, EVERYBODY) as con:
            return answer(await change(con, u, b))

    app.router.add_post("/api/desk", desk)


async def state(ctx, con, user):
    return await read(con, user)


async def tick(ctx):
    """A panel that has been in the bin for 30 days is removed."""
    async with ctx.db.door() as con:
        orgs = [r["id"] for r in await rows(con, "SELECT id FROM orgs")]
    for org in orgs:
        async with ctx.db.tenant(org) as con:
            await con.execute("DELETE FROM panels WHERE org_id=%s AND deleted_at < now() - make_interval(days => %s)", (org, DAYS))
