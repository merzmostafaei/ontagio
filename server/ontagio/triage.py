"""Help from an AI (Claude, by Anthropic) with L1 tickets. Off until the installation has a key and the company says yes.

It gets a few facts from fixed lists, never text from outside. It answers with words from fixed lists. It can add a suggestion
and raise a ticket, nothing else; the database refuses the rest (ai_limits in 0005). Whatever goes wrong, the rules go on alone.
"""
import asyncio
import contextlib
import json
import logging
import os
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import aiohttp

from .db import ago, audit, lock_org, one, rows
from .errors import Refused
from .rules import SEVERITIES, THRESHOLD, mark
from .web_tools import USER, answer, body_of

log = logging.getLogger("ontagio")
KEY_VARIABLE = "ONTAGIO_AI_KEY"         # or triage.api_key in the settings file
DEFAULTS = {
    "enabled": False,
    "api_key": "",
    "url": "https://api.anthropic.com/v1/messages",
    "model": "claude-haiku-5-5",
    # Millionths of a US dollar per million tokens: 100000 is 0.10 USD. Change them together with the model.
    "input_price": 100_000,
    "output_price": 500_000,
    "price_checked": "2026-12-25",      # platform.claude.com/docs/en/about-claude/pricing
    # Millionths of a US dollar per calendar month (UTC).
    "month_cap": 5_000_000,
    "org_month_cap": 1_000_000,
    "timeout_seconds": 20,
    "at_once": 2,
}
API_VERSION = "2026-10-21"
MAX_TOKENS = 1024               # the model's thinking counts too
HIDDEN_INPUT = 2000             # tokens the API may add itself, to explain the answer format
MAX_ANSWER = 64 * 1024
AGAIN = 10                      # asked again when a ticket has this many times more events
FAILURES, PAUSE, LONGEST_PAUSE = 3, 60, 3600
PAUSE_NOW = ("http_401", "http_403", "http_429", "http_529")

RECOMMENDATIONS = ("keep", "raise_l2", "raise_l3", "looks_harmless")
CONFIDENCE = ("low", "medium", "high")
REASONS = ("few_events", "many_events", "short_burst", "long_lasting", "unusual_hour", "sensitive_service", "common_fault", "capacity_problem", "not_enough_facts")
RAISE = {"raise_l2": ("L2", ["L1"]), "raise_l3": ("L3", ["L1", "L2"])}

# The only words about a ticket that can leave.
RULES = tuple(r for r, _, _ in THRESHOLD.values())
SERVICES = {"ssh": "remote_access", "sshd": "remote_access", "asterisk": "telephony", "sip": "telephony", "nginx": "web", "apache2": "web", "caddy": "web",
            "postgres": "database", "postgresql": "database", "mysql": "database", "mariadb": "database", "redis": "database", "app": "application", "api": "application"}
HOURS = ("night", "morning", "afternoon", "evening")

SYSTEM = """You help a small security team sort tickets of the lowest level (L1). Fixed rules opened each ticket. You get a few facts about one ticket as JSON; a missing fact is unknown.
Rules: service_errors = a service logs errors again and again; disk_high = a disk is almost full; failed_starts = something does not start; service_down = a service is down; new_port = a new port is open; ssh_bruteforce, sip_bruteforce, signin_refused = many refused sign-ins.
Recommend one of: keep (stays at L1), raise_l2 (somebody should investigate), raise_l3 (a person must react now), looks_harmless (probably nothing).
You only suggest; a person decides. When you doubt between two levels, choose the higher one. When the facts are too few to say more, answer keep with the reason not_enough_facts."""
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["recommendation", "confidence", "reason"],
          "properties": {"recommendation": {"type": "string", "enum": list(RECOMMENDATIONS)}, "confidence": {"type": "string", "enum": list(CONFIDENCE)},
                         "reason": {"type": "string", "enum": list(REASONS)}}}


def facts(ticket, zone):
    """Only words from the lists above and whole numbers."""
    out = {}
    if ticket["rule"] in RULES:
        out["rule"] = ticket["rule"]
    if ticket["severity"] in SEVERITIES:
        out["severity"] = ticket["severity"]
    out["count"] = min(int(ticket["count"]), 1_000_000)
    out["minutes"] = max(0, min(int((ticket["last_ts"] - ticket["first_ts"]).total_seconds() // 60), 1_000_000))
    if ticket["service"]:
        out["service"] = SERVICES.get(ticket["service"].lower(), "other")
    out["hours"] = HOURS[ticket["last_ts"].astimezone(zone).hour // 6]
    return out


def request_text(model, given):
    return json.dumps({"model": model, "max_tokens": MAX_TOKENS, "system": SYSTEM, "messages": [{"role": "user", "content": json.dumps(given)}],
                       "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}}})


def whole(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


class Failed(Exception):
    """code: a fixed word for the record. cost: 0 when nothing can have been charged, None when nobody knows."""
    def __init__(self, code, cost=None):
        super().__init__(code)
        self.code, self.cost = code, cost


def read_answer(message):
    """Exactly the agreed answer, or Failed."""
    if message.get("stop_reason") != "end_turn":
        raise Failed("refused" if message.get("stop_reason") == "refusal" else "bad_answer")
    try:
        text = [b["text"] for b in message["content"] if b["type"] == "text"][-1]
        given = json.loads(text)
        allowed = {"recommendation": RECOMMENDATIONS, "confidence": CONFIDENCE, "reason": REASONS}
        if not isinstance(given, dict) or set(given) != set(allowed) or any(given[k] not in v for k, v in allowed.items()):
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError, RecursionError):
        raise Failed("bad_answer") from None
    return given


class Triage:
    def __init__(self, ctx):
        c = ctx.cfg["triage"]
        self.db, self.demo, self.zone = ctx.db, ctx.demo, ZoneInfo(ctx.cfg["timezone"])
        self.key = "" if ctx.demo else (os.environ.get(KEY_VARIABLE) or c["api_key"]).strip()
        self.on = ctx.demo or bool(c["enabled"] is True and self.key)
        self.url, self.timeout = c["url"], c["timeout_seconds"]
        self.model = "simulated" if ctx.demo else c["model"]
        self.prices, self.caps = (c["input_price"], c["output_price"]), (c["month_cap"], c["org_month_cap"])
        if self.on and not ctx.demo:
            self._check(c)
        # The most one question can cost: a token is at least one byte of the request.
        longest = {"rule": max(RULES, key=len), "severity": "critical", "count": 10**6, "minutes": 10**6, "service": "remote_access", "hours": "afternoon"}
        self.worst = self.price(len(request_text(self.model, longest).encode()) + HIDDEN_INPUT, MAX_TOKENS) if self.on and not ctx.demo else 0
        self.slots, self.tasks, self.failures, self.paused_until, self.closing = asyncio.Semaphore(c["at_once"] if self.on else 1), {}, 0, 0, False

    def _check(self, c):
        u = urlsplit(self.url)
        if u.scheme != "https" and not (u.scheme == "http" and u.hostname == "127.0.0.1"):
            raise SystemExit("config: triage.url must begin with https://")
        if not (self.key.isascii() and self.key.isprintable()):
            raise SystemExit("config: the key for triage holds characters that no key has")
        if not all(whole(v) for v in (*self.prices, *self.caps, c["at_once"])) or not all((*self.prices, c["at_once"])):
            raise SystemExit("config: the prices, limits and at_once of triage must be whole numbers, and prices and at_once more than 0")
        if isinstance(self.timeout, bool) or not isinstance(self.timeout, (int, float)) or not 0 < self.timeout <= 120:
            raise SystemExit("config: triage.timeout_seconds must be between 1 and 120")

    def price(self, tokens_in, tokens_out):
        return -(-(tokens_in * self.prices[0] + tokens_out * self.prices[1]) // 1_000_000)

    # --- when to ask
    def start(self, org):
        """At most two at work or waiting for one company: each goes on until there is nothing left to ask."""
        if not self.closing and list(self.tasks.values()).count(org) < 2:
            task = asyncio.create_task(self.sweep(org))
            self.tasks[task] = org
            task.add_done_callback(self.tasks.pop)

    async def on_ticket(self, org):
        self.start(org)
        mine = [t for t, o in self.tasks.items() if o == org]
        if mine:
            await asyncio.wait(mine)

    async def sweep(self, org):
        try:
            while True:
                async with self.slots:
                    job = None if time.monotonic() < self.paused_until else await self.reserve(org)
                    if not job:
                        return
                    await self.finish(org, job, *await self.ask(job))
        except Exception:
            log.exception("AI triage: the work for a company stopped")

    async def close(self):
        """A question cut off here keeps its reservation: nobody knows what it cost."""
        self.closing = True
        tasks = list(self.tasks)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # --- the three steps: reserve, ask, finish
    @contextlib.asynccontextmanager
    async def transaction(self, org):
        async with self.db.tenant(org) as con:
            await con.execute("SELECT set_config('app.part', 'ai', true)")
            yield con

    async def spending(self, con, org):
        """(this company this month, which limit leaves no room for one more question: 'org', 'all' or '')"""
        r = await one(con, "WITH m AS (SELECT date_trunc('month', now() AT TIME ZONE 'UTC')::date AS m) "
                      "SELECT m, (SELECT COALESCE(sum(COALESCE(cost,reserved)),0)::bigint FROM ai_calls WHERE org_id=%s AND month=m) AS org, ai_spent_by_all(m) AS total FROM m", (org,))
        return r, "org" if r["org"] + self.worst > self.caps[1] else "all" if r["total"] + self.worst > self.caps[0] else ""

    async def reserve(self, org):
        """Chooses a ticket and books the highest possible cost, for one question at a time in the whole installation."""
        async with self.transaction(org) as con:
            await con.execute("SELECT pg_advisory_xact_lock(7005)")
            if not await one(con, "SELECT 1 FROM ai_settings WHERE org_id=%s AND enabled", (org,)):
                return None
            t = await one(con, "SELECT t.id,t.rule,t.severity,t.count,t.first_ts,t.last_ts,t.data->>'service' AS service FROM tickets t "
                          "WHERE t.org_id=%s AND t.stage='L1' AND t.verdict='' AND t.count >= "
                          "COALESCE((SELECT max(c.ticket_count)*%s FROM ai_calls c WHERE c.org_id=t.org_id AND c.ticket_id=t.id),0) ORDER BY t.last_ts DESC,t.id LIMIT 1", (org, AGAIN))
            if not t:
                return None
            spent, full = await self.spending(con, org)
            if full:
                return None
            text = request_text(self.model, facts(t, self.zone))
            new = await one(con, "INSERT INTO ai_calls(org_id,ticket_id,ticket_count,month,model,simulated,sent,reserved) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                            (org, t["id"], t["count"], spent["m"], self.model, self.demo, text, self.worst))
            return {"id": new["id"], "ticket": t["id"], "text": text, "rule": t["rule"]}

    async def ask(self, job):
        """(answer or None, error, cost or None). Nothing from the other side, and never the key, goes to the log."""
        if self.demo:
            high = job["rule"] == "disk_high"
            return {"recommendation": "raise_l2" if high else "keep", "confidence": "medium", "reason": "capacity_problem" if high else "common_fault"}, "", 0
        cost = None
        try:
            message = await self.call(job["text"])
            u = message.get("usage")
            if isinstance(u, dict):
                parts = [u.get("input_tokens"), u.get("cache_creation_input_tokens") or 0, u.get("cache_read_input_tokens") or 0]
                if all(whole(v) and v < 10**9 for v in (*parts, u.get("output_tokens"))):
                    cost = self.price(sum(parts), u["output_tokens"])
            given = read_answer(message)
        except Failed as exc:
            code, cost = exc.code, exc.cost if cost is None else cost
            self.failures += 1
            n = max(self.failures, FAILURES) if code in PAUSE_NOW else self.failures
            if n >= FAILURES:
                self.failures = n
                self.paused_until = time.monotonic() + min(PAUSE * 2 ** min(n - FAILURES, 10), LONGEST_PAUSE)
            log.warning("AI triage: no suggestion (%s)", code)
            return None, code, cost
        self.failures = 0
        return given, "", cost

    async def call(self, text):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.timeout), cookie_jar=aiohttp.DummyCookieJar()) as http:
                async with http.post(self.url, data=text.encode(), allow_redirects=False,
                                     headers={"x-api-key": self.key, "anthropic-version": API_VERSION, "Content-Type": "application/json"}) as r:
                    if r.status != 200:
                        raise Failed(f"http_{r.status}", 0 if 400 <= r.status < 500 else None)
                    raw = b""
                    async for piece in r.content.iter_chunked(8192):
                        raw += piece
                        if len(raw) > MAX_ANSWER:
                            raise Failed("bad_answer")
            message = json.loads(raw)
            if not isinstance(message, dict):
                raise Failed("bad_answer")
            return message
        except Failed:
            raise
        except aiohttp.ClientConnectorError:
            raise Failed("no_connection", 0) from None
        except TimeoutError:
            raise Failed("timeout") from None
        except (ValueError, RecursionError):
            raise Failed("bad_answer") from None
        except Exception:
            raise Failed("no_connection") from None

    async def finish(self, org, job, given, error, cost):
        async with self.transaction(org) as con:
            await lock_org(con, org)
            if given and not await one(con, "SELECT 1 FROM ai_settings WHERE org_id=%s AND enabled", (org,)):
                given, error = None, "switched_off"
            g = given or {}
            await con.execute("UPDATE ai_calls SET status=%s,finished_at=now(),error=%s,cost=%s,recommendation=%s,confidence=%s,reason=%s WHERE org_id=%s AND id=%s",
                              ("answered" if given else "failed", error, cost, g.get("recommendation"), g.get("confidence"), g.get("reason"), org, job["id"]))
            if g.get("recommendation") in RAISE:
                stage, below = RAISE[g["recommendation"]]
                t = await one(con, "UPDATE tickets SET stage=%s WHERE org_id=%s AND id=%s AND verdict='' AND stage=ANY(%s) RETURNING number", (stage, org, job["ticket"], below))
                if t:
                    await audit(con, org, "ai", "ticket.escalate", f"ticket:{t['number']}", stage=stage, simulated=self.demo)
                    mark(con)


def setup(app, ctx):
    ai = ctx.triage = Triage(ctx)
    if ai.on:
        ctx.db.on_ticket.append(ai.on_ticket)

        async def life(app):
            yield
            await ai.close()
        app.cleanup_ctx.append(life)

    async def switch(request):
        b, u = await body_of(request), request[USER]
        if u["role"] != "customer":
            raise Refused("not_allowed", 403)       # only the company itself can agree that its data leave
        enabled = b.get("enabled")
        if not isinstance(enabled, bool):
            raise Refused("bad_body")
        if enabled and not ai.on:
            raise Refused("ai_unavailable")
        async with ctx.db.acting(u, ("customer",)) as con:
            changed = await one(con, "INSERT INTO ai_settings AS s(org_id,enabled,changed_by) VALUES(%s,%s,%s) ON CONFLICT (org_id) DO UPDATE "
                                "SET enabled=EXCLUDED.enabled,changed_by=EXCLUDED.changed_by,changed_at=now() WHERE s.enabled<>EXCLUDED.enabled RETURNING enabled",
                                (u["org_id"], enabled, u["id"]))
            if changed:
                await audit(con, u["org_id"], u["id"], "ai.on" if enabled else "ai.off", "org", model=ai.model)
        if enabled:
            ai.start(u["org_id"])
        return answer({})

    async def sent(request):
        """The whole message about a ticket, letter for letter."""
        org = request[USER]["org_id"]
        async with ctx.db.tenant(org) as con:
            r = await one(con, "SELECT c.sent FROM ai_calls c JOIN tickets t ON t.org_id=c.org_id AND t.id=c.ticket_id WHERE c.org_id=%s AND t.number=%s ORDER BY c.id DESC LIMIT 1",
                          (org, int(request.match_info["n"])))
        if not r:
            raise LookupError
        return answer(r)

    app.router.add_post("/api/triage", switch)
    app.router.add_get("/api/triage/sent/{n:[0-9]{1,9}}", sent)


async def tick(ctx):
    """Tickets that grew, and those that waited for a pause or a new month to end."""
    ai = ctx.triage
    if ai.on:
        async with ctx.db.door() as con:
            orgs = [r["id"] for r in await rows(con, "SELECT id FROM orgs WHERE deactivated_at IS NULL")]
        for org in orgs:
            if org not in ai.tasks.values():
                ai.start(org)


async def state(ctx, con, user):
    ai, org = ctx.triage, user["org_id"]
    s = await one(con, "SELECT enabled FROM ai_settings WHERE org_id=%s", (org,))
    spent, full = await ai.spending(con, org)
    calls = await rows(con, "SELECT DISTINCT ON (c.ticket_id) t.number,c.status,c.error,c.asked_at,c.model,c.simulated,c.recommendation,c.confidence,c.reason,"
                       "c.sent::jsonb->'messages'->0->>'content' AS facts FROM ai_calls c JOIN tickets t ON t.org_id=c.org_id AND t.id=c.ticket_id "
                       "WHERE c.org_id=%s AND t.id IN (SELECT id FROM tickets WHERE org_id=%s ORDER BY stage='closed',last_ts DESC LIMIT 200) ORDER BY c.ticket_id,c.id DESC", (org, org))
    for c in calls:
        c["facts"] = json.loads(c["facts"])
        if c["status"] == "asked" and c["asked_at"] < ago(300):
            c["status"], c["error"] = "failed", "unknown"           # Ontagio stopped while it was waiting
    return {"available": ai.on, "enabled": bool(ai.on and s and s["enabled"]), "can_change": user["role"] == "customer", "simulated": ai.demo, "model": ai.model,
            "spent": spent["org"], "cap": ai.caps[1], "full": full if ai.on else "", "paused": time.monotonic() < ai.paused_until, "calls": {c.pop("number"): c for c in calls}}
