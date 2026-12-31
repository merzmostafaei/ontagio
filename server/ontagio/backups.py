"""The daily backup of this computer: a card in the settings, and an alert if it failed or did not come. No AI is involved.

Ontagio makes no backup and has no right to. It writes down the time and the wish for one now; deploy/laptop/backups.py, which runs as root,
checks both, does it, and writes down what happened. A backup cannot be deleted, moved or put back from the page.

A backup holds every company of this installation, so only the owner's company sees this: the internal account (owner.py), or the only company there is."""
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from . import rules
from .db import ago, audit, lock_org, now, one, rows
from .errors import Refused
from .web_tools import USER, answer, body_of

log = logging.getLogger("ontagio")
DEFAULTS = {"state": "", "wanted": "/run/ontagio/backup.json"}          # empty state: this computer has no such backup
TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
USUAL = "03:30"
LATE = 48 * 3600                # seconds without a good backup
PATIENCE = 1800                 # it must be late for so long while we run: a laptop that was off makes its backup first
AGAIN = 60                      # seconds between two presses
RUNNING = 2 * 3600              # as long as systemd lets one run
RULE, KEY = "backup_missing", "backup"
WHY = ("no_disk", "failed")


def read(path):
    """What the root service wrote, or None. Only whole numbers, known words and the folder."""
    try:
        s = json.loads(Path(path).read_text(encoding="utf-8"))
        n = {k: s.get(k) or 0 for k in ("since", "ok", "tried", "running", "size")}
        if any(type(v) is not int or not 0 <= v < 2**53 for v in n.values()):
            raise ValueError
        return n | {"why": s["why"] if s.get("why") in WHY else "", "folder": str(s.get("folder", ""))[:300], "same_disk": s["same_disk"] if isinstance(s.get("same_disk"), bool) else None}
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
        return None


def trouble(s):
    """"" (good), "none" (none yet, but it is new), "failed", "no_disk" or "late"."""
    if s["why"]:
        return s["why"]
    if time.time() - (s["ok"] or s["since"]) > LATE:
        return "late"
    return "" if s["ok"] else "none"


class Backups:
    def __init__(self, ctx):
        self.db, self.cfg, self.demo, self.owner, self.late_since = ctx.db, ctx.cfg["backups"], ctx.demo, None, None

    @property
    def on(self):
        return bool(self.cfg["state"]) or self.demo

    def read(self):
        if self.demo:
            t = int(time.time())
            return {"since": t - 9 * 86400, "ok": t - 5 * 3600, "tried": t - 5 * 3600, "running": 0, "size": 48_300_000, "why": "", "folder": "/var/backups/ontagio", "same_disk": True}
        return read(self.cfg["state"])

    def about(self, org):
        """For the manager of the desk: words from a fixed list and numbers, no folder."""
        s = self.read() if self.on and org == self.owner else None
        return s and {"state": trouble(s) or "good", "hours_since_last_good": round((time.time() - s["ok"]) / 3600, 1) if s["ok"] else None, "on_the_same_disk_as_the_data": s["same_disk"]}

    async def find_owner(self):
        async with self.db.door() as con:
            i = await rows(con, "SELECT i.org_id AS id FROM internal_account i JOIN orgs o ON o.id=i.org_id WHERE i.ended_at IS NULL AND o.deactivated_at IS NULL")
            i = i or await rows(con, "SELECT DISTINCT o.id FROM orgs o JOIN users u ON u.org_id=o.id AND u.role='customer' WHERE o.deactivated_at IS NULL LIMIT 2")
        self.owner = i[0]["id"] if len(i) == 1 else None

    async def tell(self):
        """Writes down what is wanted, for the root service."""
        if not self.cfg["state"] or not self.owner:
            return
        async with self.db.tenant(self.owner) as con:
            w = await one(con, "SELECT at,asked_at FROM backup_wishes WHERE org_id=%s", (self.owner,))
        text = json.dumps({"time": w["at"] if w else USUAL, "ask": int(w["asked_at"].timestamp()) if w and w["asked_at"] else 0})
        path = Path(self.cfg["wanted"])
        try:
            if path.exists() and path.read_text(encoding="utf-8") == text:
                return
            part = path.with_name(path.name + ".part")
            part.write_text(text, encoding="utf-8")
            part.chmod(0o644)
            os.replace(part, path)
        except OSError as exc:
            log.error("the wish for a backup cannot be written: %s", exc.strerror)

    async def watch(self):
        """Opens or continues the alert. One that a person closed comes back only after the next failure, or a day later."""
        s = self.read() if self.cfg["state"] and self.owner else None
        if not s:
            return
        bad = trouble(s)
        if bad == "late":
            self.late_since = self.late_since or time.monotonic()
            if time.monotonic() - self.late_since < PATIENCE:
                return
        else:
            self.late_since = None
        org, dedupe = self.owner, f"{RULE}:0:{KEY}"
        async with self.db.tenant(org) as con:
            await lock_org(con, org)
            if not await one(con, "SELECT 1 FROM orgs WHERE id=%s AND deactivated_at IS NULL", (org,)):
                return
            if bad in ("", "none"):
                return await rules.recovered(con, org, dedupe)
            ts, known = (now(), ago(86400)) if bad == "late" else (datetime.fromtimestamp(s["tried"], timezone.utc),) * 2
            if not await one(con, "SELECT 1 FROM tickets WHERE org_id=%s AND dedupe=%s AND last_ts>=%s", (org, dedupe, known)):
                await rules.raise_ticket(con, org, None, RULE, KEY, "medium", ts, 1, {"service": KEY})


def setup(app, ctx):
    b = ctx.backups = Backups(ctx)
    ctx.runner.about_backup = b.about

    async def change(request):
        x, me = await body_of(request), request[USER]
        action, at = x.get("action"), x.get("at")
        if action not in ("time", "now") or action == "time" and not (isinstance(at, str) and TIME.fullmatch(at)):
            raise Refused("bad_time")
        async with b.db.acting(me) as con:
            org = me["org_id"]
            if not b.on or org != b.owner:
                raise Refused("not_available", 404)
            if action == "time":
                await con.execute("INSERT INTO backup_wishes(org_id,at) VALUES(%s,%s) ON CONFLICT(org_id) DO UPDATE SET at=EXCLUDED.at", (org, at))
                await audit(con, org, me["id"], "backup.time", "computer", at=at)
            else:
                s = b.read()
                if s and s["running"] > time.time() - RUNNING or await one(con, "SELECT 1 FROM backup_wishes WHERE org_id=%s AND asked_at>%s", (org, ago(AGAIN))):
                    raise Refused("wait_a_little")
                await con.execute("INSERT INTO backup_wishes(org_id,asked_at) VALUES(%s,now()) ON CONFLICT(org_id) DO UPDATE SET asked_at=now()", (org,))
                await audit(con, org, me["id"], "backup.now", "computer")
        await b.tell()
        return answer({})
    app.router.add_post("/api/backups", change)


async def tick(ctx):
    b = ctx.backups
    if b.on:
        await b.find_owner()
        await b.tell()
        await b.watch()


async def state(ctx, con, user):
    """None: not for this company, or this computer has no such backup."""
    b, org = ctx.backups, user["org_id"]
    if not b.on or org != b.owner:
        return None
    w, s = await one(con, "SELECT at,asked_at FROM backup_wishes WHERE org_id=%s", (org,)) or {"at": USUAL, "asked_at": None}, b.read()
    out = {"at": w["at"], "mine": user["role"] == "customer", "known": bool(s)}
    if s:
        asked = w["asked_at"].timestamp() if w["asked_at"] and not b.demo else 0
        out |= {k: s[k] for k in ("ok", "tried", "size", "folder", "same_disk")} | {"state": trouble(s), "running": s["running"] > time.time() - RUNNING or asked > max(time.time() - 60, s["tried"])}
    return out
