"""Plans and payment. ONLY A TEST EXISTS: no provider, no account, no card, no money.

A person starts a checkout; the provider takes the payment on its own page and tells us with a signed message (webhook). The
plan of a company changes only through such a message, and only if it matches a checkout that we started ourselves.
The one provider here is `Mock`: its page is inside Ontagio and its messages go through the same door as real ones would.
How a real one would be connected: docs/payments.md.
"""
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from calendar import monthrange
from datetime import datetime, timedelta, timezone

from aiohttp import web

from .db import ago, audit, now, one, rows
from .errors import Refused
from .signin import locked_user
from .web_tools import IP, USER, answer, body_of

log = logging.getLogger("ontagio")
# mode: off (nothing can be bought), test (the mock provider: anybody with a customer account can switch plans WITHOUT paying), or
# live (not built: the server does not start). Demo mode is always "test". plans: in the order of the page, whole cents a month.
# webhook_secret: empty means a random one at every start, which is right for the mock.
DEFAULTS = {
    "mode": "off", "webhook_secret": "", "currency": "EUR",
    "tax": {"es": "Impuestos (IVA) no incluidos", "en": "Taxes (VAT) not included"},
    "plans": [{"id": "basico", "cents": 500}, {"id": "aepd", "cents": 14900}, {"id": "dora", "cents": 39000}],
}
LEVEL = ("basico", "aepd", "dora")          # each plan has everything of the ones before it
FREE = LEVEL[0]                             # what orgs.plan says when nobody pays
# feature: (the first plan that has it, does it exist yet)
FEATURES = {"monitoring": ("basico", True), "board": ("basico", True), "cases": ("aepd", True), "draft": ("aepd", True), "dora_deadlines": ("dora", False)}
CURRENCIES = ("EUR", "USD", "GBP", "CHF")   # with two decimals
MAY = ("customer",)                         # who may start and cancel
TYPES = ("payment.failed", "payment.succeeded", "subscription.ended")       # in this order when they have the very same time
HEADER = "Ontagio-Signature"
TOLERANCE = 300                             # seconds between signing and receiving
MAX_BODY = 64 * 1024
CHECKOUT_MINUTES = 60
CHECKOUTS_PER_HOUR = 20                     # per company
MESSAGES = 200                              # per checkout, on the pretend page: each one reads all the others


def includes(plan, feature, internal=False):
    """Does this plan have this feature? The only place that knows. Today nothing is locked with it, on purpose (decision 11.6).
    internal: the owner's own account has everything that exists."""
    first, exists = FEATURES[feature]
    return exists and (internal or plan in LEVEL and LEVEL.index(plan) >= LEVEL.index(first))


async def is_internal(con, org):
    """Is this the company of the owner's own account? Only a local command writes that table (0015_internal_account.sql)."""
    return bool(await one(con, "SELECT 1 FROM internal_account WHERE org_id=%s AND ended_at IS NULL", (org,)))


def set_internal(con, email, on):
    """For the local command, as the superuser of our cluster: the web app has no right to do this. con: a psycopg connection."""
    with con.transaction():
        con.execute("LOCK TABLE internal_account IN EXCLUSIVE MODE")
        u = con.execute("SELECT id,org_id,role FROM users WHERE email=%s AND deactivated_at IS NULL", (email,)).fetchone()
        now_ = con.execute("SELECT id,org_id,user_id FROM internal_account WHERE ended_at IS NULL").fetchone()
        if not u or u[2] != "customer":
            raise ValueError("there is no active customer account with this e-mail")
        if on and con.execute("SELECT 1 FROM billing_accounts WHERE org_id=%s AND state IN ('active','past_due')", (u[1],)).fetchone():
            raise ValueError("this company has a subscription. Cancel it first")
        if on and now_:
            raise ValueError("it is this account already" if now_[2] == u[0] else "another account is the internal one. Switch that off first")
        if not on and (not now_ or now_[2] != u[0]):
            raise ValueError("this is not the internal account")
        if on:
            con.execute("INSERT INTO internal_account(org_id,user_id) VALUES(%s,%s)", (u[1], u[0]))
        else:
            con.execute("UPDATE internal_account SET ended_at=now() WHERE id=%s", (now_[0],))
        con.execute("INSERT INTO audit(org_id,actor,action,target) VALUES(%s,'local',%s,%s)", (u[1], "billing.internal_on" if on else "billing.internal_off", f"user:{u[0]}"))


def check(cfg, demo=False):
    """The settings, or no start. Returns {plan: cents}."""
    def bad(what):
        raise SystemExit("config: billing." + what)
    if cfg["mode"] == "live":
        bad("mode: real payments are not built. Use off or test. See docs/payments.md")
    if cfg["mode"] not in ("off", "test"):
        bad("mode must be off or test")
    if not isinstance(cfg["webhook_secret"], str) or 0 < len(cfg["webhook_secret"]) < 32:
        bad("webhook_secret must be empty or have 32 characters or more")
    if cfg["currency"] not in CURRENCIES:
        bad("currency must be one of " + ", ".join(CURRENCIES))
    if not all(isinstance(cfg["tax"][k], str) and 0 < len(cfg["tax"][k].strip()) <= 200 for k in ("es", "en")):
        bad("tax must have a text in es and en")
    plans = cfg["plans"]
    if not isinstance(plans, list) or not all(isinstance(p, dict) and set(p) == {"id", "cents"} and isinstance(p["id"], str) for p in plans) or sorted(p["id"] for p in plans) != sorted(LEVEL):
        bad("plans must have id and cents for each of " + ", ".join(LEVEL) + ", once")
    if not all(type(p["cents"]) is int and 100 <= p["cents"] <= 10_000_000 for p in plans):
        bad("plans: cents must be a whole number from 100 to 10000000")
    return {p["id"]: p["cents"] for p in plans}


# --- signed messages, in the way that Stripe documents for its own (docs.stripe.com/webhooks, "verify manually", read on
# 2026-12-25): header "t=<seconds>,v1=<hex>", HMAC-SHA256 with the endpoint's secret over "<t>.<raw body>". There may be several
# v1 (while a secret is being changed); every other entry is ignored.
class BadMessage(Exception):
    pass


def sign(secret, raw, t=None):
    t = int(time.time() if t is None else t)
    return f"t={t},v1={hmac.new(secret.encode(), f'{t}.'.encode() + raw, hashlib.sha256).hexdigest()}"


def verify(secret, raw, header):
    entries = [p.strip().partition("=") for p in (header or "")[:2000].split(",")]
    times = [v for k, _, v in entries if k == "t"]
    if not secret or len(times) != 1 or not re.fullmatch(r"[0-9]{1,12}", times[0]):
        raise BadMessage
    good = hmac.new(secret.encode(), f"{times[0]}.".encode() + raw, hashlib.sha256).hexdigest().encode()
    if not any([hmac.compare_digest(good, v.encode("utf-8", "replace")) for k, _, v in entries if k == "v1"]):
        raise BadMessage
    if abs(time.time() - int(times[0])) > TOLERANCE:
        raise BadMessage


def _moment(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1.6e9 <= v <= 4.1e9:
        raise BadMessage
    return datetime.fromtimestamp(v, timezone.utc)


def _word(v, pattern):
    if not isinstance(v, str) or not re.fullmatch(pattern, v):
        raise BadMessage
    return v


def _whole(v):
    if type(v) is not int or not 0 <= v <= 10**12:
        raise BadMessage
    return v


def next_end(first, after):
    """The end of the month that follows `after`, counted from the first payment: 31 January, 28 February, 31 March."""
    n = 1
    while True:
        year, month = divmod(first.month - 1 + n, 12)
        year, month = first.year + year, month + 1
        end = first.replace(year=year, month=month, day=min(first.day, monthrange(year, month)[1]))
        if end > after + timedelta(days=1):         # a moment more or less must not make a month of a second
            return end
        n += 1


class Mock:
    """The provider for tests. A real one has the same three methods."""
    def __init__(self, secret, base):
        self.secret, self.base = secret or secrets.token_urlsafe(32), base

    async def start(self, checkout):
        """Prepares the payment at the provider; returns the address of the page where the person pays."""
        return f"{self.base}/billing/test#{checkout['ref']}"

    async def cancel(self, checkout):
        """No more payments after the paid period. The provider says when that is over: subscription.ended."""

    def read(self, raw, header):
        """A checked message in our own words, None for a kind that we do not use, or BadMessage."""
        verify(self.secret, raw, header)
        try:
            m = json.loads(raw)
        except (ValueError, RecursionError):
            raise BadMessage from None
        if not isinstance(m, dict) or not isinstance(m.get("type"), str):
            raise BadMessage
        if m["type"] not in TYPES:
            return None
        o = m.get("data", {}).get("object") if isinstance(m.get("data"), dict) else None
        if not isinstance(o, dict):
            raise BadMessage
        e = {"event": _word(m.get("id"), r"[A-Za-z0-9_-]{1,120}"), "type": m["type"], "at": _moment(m.get("created")), "ref": _word(o.get("checkout"), r"[A-Za-z0-9_-]{1,80}"),
             "org": _whole(o.get("org")), "plan": _word(o.get("plan"), r"[a-z0-9_-]{1,40}"), "amount": _whole(o.get("amount")), "currency": _word(o.get("currency"), r"[A-Z]{3}"),
             "period_end": _moment(o.get("period_end")) if m["type"] == "payment.succeeded" else None}
        # A message from the future would make all later ones look old.
        if e["at"] > ago(-TOLERANCE) or e["period_end"] and e["period_end"] <= e["at"]:
            raise BadMessage
        return e

    def message(self, n, checkout, kind, period_end=None):
        """n: how many messages this checkout has had. The same choice sent twice is the same message."""
        body = {"id": f"evt_test_{checkout['ref']}_{n}", "type": kind, "created": time.time(), "data": {"object": {
            "checkout": checkout["ref"], "org": checkout["org_id"], "plan": checkout["plan"], "amount": checkout["amount"], "currency": checkout["currency"],
            **({"period_end": period_end.timestamp()} if period_end else {})}}}
        raw = json.dumps(body).encode()
        return raw, sign(self.secret, raw)


async def _lock(con, org):
    """Everything about the payments of one company, one after the other. Taken after a person's row, never before it."""
    await con.execute("SELECT pg_advisory_xact_lock(7011,%s)", (org,))


def settle(events, newest):
    """What the messages of one company say together, read in the order of their own times. So it does not matter in which order
    they arrived. newest: the number of its latest checkout. Returns (account, {message: what became of it})."""
    running, past_due, period_end, said, paid, over = None, False, None, {}, set(), set()
    for e in sorted(events, key=lambda e: (e["at"], TYPES.index(e["type"]), e["event"])):
        c, kind, mine = e["checkout_id"], e["type"], "applied"
        if c in over:
            mine = "ended"                  # an ended subscription never comes back
        elif kind == "payment.succeeded":
            if running in (None, c):
                running, past_due, period_end = c, False, e["period_end"]
                paid.add(c)
            else:
                mine = "second_payment"
        else:
            if running == c:                # a failed payment ends nothing: a security console must not go blind because of a card
                past_due, running = True, None if kind == "subscription.ended" else c
            elif running or c != newest:
                mine = "not_current"
            if kind == "subscription.ended":
                over.add(c)
        said[e["event"]] = mine
    if running:
        state = "past_due" if past_due else "active"
    elif not any(e["checkout_id"] == newest for e in events):
        state = "waiting"
    else:
        state = "cancelled" if newest in paid | over else "none"
    # plan_of: whose plan the company has. 0: nobody's any more. None: it never paid, so its plan is not our business.
    return {"state": state, "checkout_id": running or newest, "period_end": period_end if running else None, "plan_of": running or (0 if any(e["type"] == "payment.succeeded" for e in events) else None)}, said


async def apply(con, e):
    """One verified message, once. Returns what became of it."""
    values = [e["event"], e["type"], e["at"], e["period_end"], e["plan"], e["amount"], e["currency"]]
    keep = ("INSERT INTO billing_events(event,type,at,period_end,plan,amount,currency,org_id,checkout_id,result) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (event) DO NOTHING RETURNING id")
    c = await one(con, "SELECT * FROM billing_checkouts WHERE ref=%s", (e["ref"],))
    if not c:
        new = await one(con, keep, (*values, None, None, "unknown_checkout"))
        return "unknown_checkout" if new else "repeated"
    org = c["org_id"]
    await _lock(con, org)
    different = [k for k, ours in (("org", org), ("plan", c["plan"]), ("amount", c["amount"]), ("currency", c["currency"])) if e[k] != ours]
    earlier = await rows(con, "SELECT event,type,at,period_end,checkout_id FROM billing_events WHERE org_id=%s AND result<>'mismatch'", (org,))
    plans = {r["id"]: r["plan"] for r in await rows(con, "SELECT id,plan FROM billing_checkouts WHERE org_id=%s", (org,))}
    (before, said), (after, says) = settle(earlier, max(plans)), settle([*earlier, e | {"checkout_id": c["id"]}], max(plans))
    result = "mismatch" if different else says[e["event"]]
    if result == "applied" and after == before and any(r["checkout_id"] == c["id"] and r["at"] > e["at"] for r in earlier):
        result = "old"
    if not await one(con, keep, (*values, org, c["id"], result)):
        return "repeated"
    if result in ("applied", "old"):
        action = {"payment.succeeded": "billing.paid", "payment.failed": "billing.payment_failed", "subscription.ended": "billing.ended"}[e["type"]]
        await audit(con, org, "billing", action, f"checkout:{c['id']}", plan=c["plan"], **({"late": True} if result == "old" else {}))
    else:
        await audit(con, org, "billing", "billing.message_refused", f"checkout:{c['id']}", reason=result, **({"different": different} if different else {}))
    if different:
        return result
    for r in earlier:                       # a late message can change what an earlier payment counts for
        mine = says[r["event"]]
        if r["type"] == "payment.succeeded" and mine != said[r["event"]]:
            how = {"plan": plans[r["checkout_id"]]} if mine == "applied" else {"reason": mine}
            await audit(con, org, "billing", "billing.paid" if mine == "applied" else "billing.message_refused", f"checkout:{r['checkout_id']}", **how)
    await con.execute("UPDATE billing_accounts SET state=%s,checkout_id=%s,period_end=%s,(cancel_at,cancel_by)=(SELECT at,user_id FROM billing_cancellations WHERE checkout_id=%s) WHERE org_id=%s",
                      (after["state"], after["checkout_id"], after["period_end"], after["checkout_id"], org))
    if after["plan_of"] != before["plan_of"]:
        await con.execute("UPDATE orgs SET plan=%s WHERE id=%s", (plans.get(after["plan_of"], FREE), org))
    return result


class Billing:
    def __init__(self, ctx):
        cfg = ctx.cfg["billing"]
        self.db, self.door, self.cfg, self.prices = ctx.db, ctx.door, cfg, check(cfg)
        self.mode = "test" if ctx.demo else cfg["mode"]
        self.provider = Mock(cfg["webhook_secret"], ctx.door.base) if self.mode == "test" else None

    async def receive(self, raw, header):
        """The door for every message, from outside or from the mock. BadMessage: nothing was touched."""
        e = self.provider.read(raw, header)
        if not e:
            return "ignored"
        async with self.db.door() as con:
            return await apply(con, e)

    @staticmethod
    def allowed(user):
        if user["role"] not in MAY:
            raise Refused("not_allowed", 403)

    async def confirmed(self, u, body, ip):
        """Password and, if it is on, the app code. The code is used up in a transaction of its own (as in response.py)."""
        pw = await self.door.confirm(u, body, ip)
        async with self.door.work() as con:
            person = await self.door.still(con, u, pw)
            if person["totp"]:
                await self.door.confirm_code(con, person, body, ip)
        return pw

    async def person(self, con, u, pw):
        """Again at the moment that counts: still active, same password, still allowed. Then the lock."""
        self.allowed(await self.door.still(con, u, pw))
        await _lock(con, u["org_id"])
        return await one(con, "SELECT a.*,c.ref,c.plan,c.amount,c.currency,c.expires,(SELECT count(*) FROM billing_events e WHERE e.checkout_id=c.id) AS messages "
                         "FROM billing_accounts a JOIN billing_checkouts c ON c.id=a.checkout_id WHERE a.org_id=%s", (u["org_id"],))

    async def checkout(self, u, body, ip):
        self.allowed(u)
        plan, org = body.get("plan"), u["org_id"]
        if not isinstance(plan, str) or plan not in self.prices:
            raise Refused("unknown_plan")
        pw = await self.confirmed(u, body, ip)
        price = {"plan": plan, "amount": self.prices[plan], "currency": self.cfg["currency"]}       # never from the browser
        async with self.door.work() as con:
            a = await self.person(con, u, pw)
            if await is_internal(con, org):
                raise Refused("internal_account")
            if a and a["state"] in ("active", "past_due"):
                raise Refused("already_paying")
            if a and a["state"] == "waiting" and not a["messages"] and a["expires"] > now() and price == {k: a[k] for k in price}:
                c = {"ref": a["ref"], "org_id": org} | price                    # a double click, or back again
            else:
                if (await one(con, "SELECT count(*) AS n FROM billing_checkouts WHERE org_id=%s AND created>%s", (org, ago(3600))))["n"] >= CHECKOUTS_PER_HOUR:
                    raise Refused("too_many_checkouts", 429)
                c = await one(con, "INSERT INTO billing_checkouts(org_id,user_id,ref,plan,amount,currency,expires) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                              (org, u["id"], "chk_" + secrets.token_urlsafe(24), plan, price["amount"], price["currency"], ago(-60 * CHECKOUT_MINUTES)))
                await con.execute("INSERT INTO billing_accounts(org_id,state,checkout_id) VALUES(%s,'waiting',%s) ON CONFLICT (org_id) DO UPDATE "
                                  "SET state='waiting',checkout_id=excluded.checkout_id,period_end=NULL,cancel_at=NULL,cancel_by=NULL", (org, c["id"]))
                await audit(con, org, u["id"], "billing.checkout", f"checkout:{c['id']}", plan=plan, amount=price["amount"], currency=price["currency"])
        return {"url": await self.provider.start(c)}

    async def cancel(self, u, body, ip):
        self.allowed(u)
        pw = await self.confirmed(u, body, ip)
        async with self.door.work() as con:
            a = await self.person(con, u, pw)
            if not a or a["state"] not in ("active", "past_due"):
                raise Refused("nothing_to_cancel")
            if a["cancel_at"]:
                raise Refused("already_cancelled")
            await self.provider.cancel(a)
            await con.execute("INSERT INTO billing_cancellations(checkout_id,org_id,user_id) VALUES(%s,%s,%s)", (a["checkout_id"], u["org_id"], u["id"]))
            await con.execute("UPDATE billing_accounts SET cancel_at=now(),cancel_by=%s WHERE org_id=%s", (u["id"], u["org_id"]))
            await audit(con, u["org_id"], u["id"], "billing.cancel", f"checkout:{a['checkout_id']}", plan=a["plan"])
        return {}

    # --- what only the mock needs: its page, and the passing of time
    async def test_checkout(self, con, org, ref):
        c = await one(con, "SELECT c.*,a.state,a.period_end,a.cancel_at,a.checkout_id=c.id AS current,(SELECT count(*) FROM billing_events e WHERE e.checkout_id=c.id) AS n,"
                      "(SELECT min(e.at) FROM billing_events e WHERE e.checkout_id=c.id AND e.type='payment.succeeded' AND e.result<>'mismatch') AS first "
                      "FROM billing_checkouts c JOIN billing_accounts a ON a.org_id=c.org_id WHERE c.org_id=%s AND c.ref=%s", (org, ref))
        if not c:
            raise LookupError
        running = c["current"] and c["state"] in ("active", "past_due")
        c["page"] = "closed" if c["n"] >= MESSAGES else "running" if running and not c["cancel_at"] else "open" if c["current"] and c["state"] == "waiting" and c["expires"] > now() else "closed"
        c["next"] = next_end(c["first"] or now(), max(c["period_end"] if running else now(), now()))
        return c

    async def test_view(self, u, ref):
        self.allowed(u)
        async with self.db.tenant(u["org_id"]) as con:
            return await self.test_checkout(con, u["org_id"], ref)

    async def test_choose(self, u, ref, body):
        self.allowed(u)
        paid, n = body.get("result") == "paid", body.get("n")
        async with self.db.door() as con:               # one transaction: a cancellation cannot come between looking and sending
            if not await locked_user(con, u["id"]):         # deactivated since the session was checked
                raise Refused("signed_out", 401)
            await _lock(con, u["org_id"])
            c = await self.test_checkout(con, u["org_id"], ref)
            if body.get("result") not in ("paid", "failed") or type(n) is not int or not 0 <= n <= c["n"]:
                raise Refused("unknown_action")
            # With a smaller n this choice was already made: the same message goes out again.
            if n == c["n"] and (c["page"] == "closed" or paid and c["next"] > ago(-366 * 86400)):
                raise Refused("checkout_closed")
            return {"result": await apply(con, self.provider.read(*self.provider.message(n, c, "payment.succeeded" if paid else "payment.failed", c["next"] if paid else None)))}

    async def test_time(self):
        """At the end of a month a real provider takes the next payment, or ends what was cancelled."""
        due = ("SELECT a.org_id,c.ref FROM billing_accounts a JOIN billing_checkouts c ON c.id=a.checkout_id JOIN orgs o ON o.id=a.org_id "
               "WHERE a.period_end<=now() AND o.deactivated_at IS NULL AND (a.state='active' OR a.state='past_due' AND a.cancel_at IS NOT NULL)")
        async with self.db.door() as con:
            found = await rows(con, due)
        for f in found:
            try:
                async with self.db.door() as con:
                    await _lock(con, f["org_id"])
                    if not await one(con, due + " AND c.ref=%s", (f["ref"],)):      # paid, failed or ended in the meantime
                        continue
                    c = await self.test_checkout(con, f["org_id"], f["ref"])
                    ends = bool(c["cancel_at"])
                    await apply(con, self.provider.read(*self.provider.message(c["n"], c, "subscription.ended" if ends else "payment.succeeded", None if ends else c["next"])))
            except Exception as exc:        # the others still get theirs; the text of the error could hold the reference
                log.error("billing: the month of company %s could not be closed: %s", f["org_id"], type(exc).__name__)


async def state(ctx, con, user):
    b, org, may = ctx.billing, user["org_id"], user["role"] in MAY
    if await is_internal(con, org):             # no prices and no payment, whatever the mode is
        return {"mode": "internal", "features": [{"id": f, "ready": includes(user["plan"], f, internal=True)} for f in FEATURES]}
    out = {"mode": b.mode, "currency": b.cfg["currency"], "tax": b.cfg["tax"],
           "plans": [{"id": p, "cents": cents, "features": [{"id": f, "ready": ready} for f, (first, ready) in FEATURES.items() if first == p]} for p, cents in b.prices.items()]}
    if b.mode == "off":
        return out
    a = await one(con, "SELECT CASE WHEN a.state='waiting' AND c.expires<=now() THEN 'none' ELSE a.state END AS state,a.period_end,a.cancel_at,c.plan,c.amount,c.currency,c.ref "
                  "FROM billing_accounts a JOIN billing_checkouts c ON c.org_id=a.org_id AND c.id=a.checkout_id WHERE a.org_id=%s", (org,))
    a = a or {"state": "none"}
    ref = a.pop("ref", None)
    started = await rows(con, "SELECT id,'checkout' AS type,created AS at,plan,amount,currency,'applied' AS result FROM billing_checkouts WHERE org_id=%s", (org,))
    events = await rows(con, "SELECT event,checkout_id,type,at,period_end,plan,amount,currency,result FROM billing_events WHERE org_id=%s", (org,))
    _, said = settle([e for e in events if e["result"] != "mismatch"], max((c["id"] for c in started), default=0))
    last = {}                               # (checkout, type): the time of the newest message that counts
    for e in events:
        if said.get(e["event"]) == "applied":
            k = e["checkout_id"], e["type"]
            last[k] = max(e["at"], last.get(k, e["at"]))
    for e in events:                        # what it means today, not on the day it came
        mine = said.get(e["event"], "mismatch")
        if mine == "applied" and e["result"] == "old" and any(last.get((e["checkout_id"], t), e["at"]) > e["at"] for t in ("payment.succeeded", e["type"])):
            mine = "old"                    # only as long as what made it old still counts itself
        e["result"] = mine
    history = [{k: h[k] for k in ("type", "at", "plan", "amount", "currency", "result")} for h in sorted(started + events, key=lambda h: h["at"], reverse=True)[:50]]
    return out | {"may": may, "plan": (await one(con, "SELECT plan FROM orgs WHERE id=%s", (org,)))["plan"], "account": a, "history": history,
                  "test_ref": ref if may and a["state"] in ("waiting", "active", "past_due") and not a["cancel_at"] else None}


async def tick(ctx):
    if ctx.billing.mode == "test":
        await ctx.billing.test_time()


def setup(app, ctx):
    b = ctx.billing = Billing(ctx)
    if b.mode == "test" and not ctx.demo:
        log.warning("billing.mode is TEST: customers can switch plans without paying. Never use this with real customers.")

    def on():
        if b.mode == "off":
            raise Refused("not_available", 404)

    async def webhook(request):
        on()
        try:
            raw = await request.clone(client_max_size=MAX_BODY).read()
        except web.HTTPRequestEntityTooLarge:
            return answer({"error": "too_big"}, status=413)
        try:
            await b.receive(raw, request.headers.get(HEADER))
        except BadMessage:
            log.warning("billing: a message with a wrong signature or form was refused")
            return answer({"error": "bad_message"}, status=400)
        return answer({})                   # what became of it is ours to know

    def job(f):
        async def handler(request):
            on()
            return answer(await f(request))
        return handler

    async def checkout(r):
        return await b.checkout(r[USER], await body_of(r), r[IP])

    async def cancel(r):
        return await b.cancel(r[USER], await body_of(r), r[IP])

    async def look(r):
        c = await b.test_view(r[USER], r.match_info["ref"])
        return {k: c[k] for k in ("plan", "amount", "currency", "page", "state", "period_end", "n")}

    async def choose(r):
        return await b.test_choose(r[USER], r.match_info["ref"], await body_of(r))

    async def page(request):
        on()
        from .app import WEB                # here, because app.py needs this module first
        return web.FileResponse(WEB / "billing-test.html")

    app.router.add_post("/billing/webhook", webhook)
    app.router.add_get("/billing/test", page)
    app.router.add_post("/api/billing/checkout", job(checkout))
    app.router.add_post("/api/billing/cancel", job(cancel))
    app.router.add_get("/api/billing/test/{ref:[A-Za-z0-9_-]{1,80}}", job(look))
    app.router.add_post("/api/billing/test/{ref:[A-Za-z0-9_-]{1,80}}", job(choose))
