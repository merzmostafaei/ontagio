"""Plans and payment with the mock provider: who may, what counts, and every way to cheat that we could think of."""
import asyncio
import collections
import copy
import itertools
import json
import logging
import random
import re
import socket
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest
from aiohttp.test_utils import TestServer

from ontagio import billing, config, pg, totp
from ontagio.__main__ import add_user
from ontagio.app import make_app
from ontagio.db import rows
from ontagio.web_tools import Ctx
from test_signin import PW, World

ROOT = Path(billing.__file__).resolve().parents[2]


class Shop(World):
    """Company One: a customer, another one and a viewer. Company Two: a customer. billing.mode is test."""
    def __init__(self, db, root):
        super().__init__(db, root)
        self.use(mode="test")

    def use(self, demo=False, **settings):
        cfg = config.defaults()
        cfg["billing"] = copy.deepcopy(cfg["billing"]) | settings
        self.ctx = Ctx(self.db, self.keys, cfg, self.mailer, self.door, demo)
        self.server = TestServer(make_app(self.ctx, background=False))
        self.shop = self.ctx.billing

    async def ready(self):
        self.id = {}
        for org, mail, role in (("One", "a@one.test", "customer"), ("One", "a2@one.test", "customer"), ("One", "v@one.test", "viewer"), ("Two", "b@two.test", "customer")):
            u = await add_user(self.db, org, mail, mail, PW, role)
            self.id[mail] = (u["org_id"], u["id"])
        self.one, self.two = self.id["a@one.test"][0], self.id["b@two.test"][0]
        return self

    async def person(self, mail="a@one.test"):
        return await self.enter(await self.browser(), mail)

    async def buy(self, c, plan="aepd", **more):
        status, r = await self.post(c, "billing/checkout", **({"plan": plan, "password": PW} | more))
        assert status == 200, r
        return r["url"].partition("#")[2]

    async def choose(self, c, ref, result="paid", n=0):
        return await self.post(c, f"billing/test/{ref}", result=result, n=n)

    def event(self, ref, kind="payment.succeeded", ago=0, id=None, **change):
        """What a provider would send for this checkout, changed as the test likes."""
        org, plan, amount, currency = self.con.execute("SELECT org_id,plan,amount,currency FROM billing_checkouts WHERE ref=%s", (ref,)).fetchone() or (self.one, "aepd", 14900, "EUR")
        o = {"checkout": ref, "org": org, "plan": plan, "amount": amount, "currency": currency, "period_end": time.time() + 30 * 86400}
        return {"id": id or f"evt_{time.time_ns()}", "type": kind, "created": time.time() - ago, "data": {"object": o | change}}

    async def hook(self, m, header=None, raw=None, c=None, **sign):
        raw = json.dumps(m).encode() if raw is None else raw
        headers = {} if header == "" else {billing.HEADER: header or billing.sign(self.shop.provider.secret, raw, **sign)}
        r = await (c or await self.browser()).post("/billing/webhook", data=raw, headers=headers)
        return r.status

    def account(self, org=None):
        """(plan of the company, state, cancelled?)"""
        return self.con.execute("SELECT o.plan,COALESCE(a.state,'none'),a.cancel_at IS NOT NULL FROM orgs o LEFT JOIN billing_accounts a ON a.org_id=o.id WHERE o.id=%s", (org or self.one,)).fetchone()

    def results(self):
        return [r[0] for r in self.con.execute("SELECT result FROM billing_events ORDER BY id")]

    def audits(self):
        return [r[0] for r in self.con.execute("SELECT action FROM audit WHERE action LIKE 'billing.%' ORDER BY id")]

    def everything(self):
        return [self.con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in ("orgs", "billing_checkouts", "billing_events", "billing_cancellations", "billing_accounts", "audit")]

    async def view(self, c):
        return (await (await c.get("/api/state")).json())["billing"]


@pytest.fixture
async def w(db, root):
    shop = await Shop(db, root).ready()
    yield shop
    for c in shop.clients:
        await c.close()
    await shop.door.drain()


# --- the way it should go

async def test_buy_renew_fail_cancel(w):
    c = await w.person()
    s = await w.view(c)
    assert s["plan"] == "basico" and s["account"] == {"state": "none"} and s["history"] == [] and s["may"] and s["test_ref"] is None
    ref = await w.buy(c)
    assert w.account() == ("basico", "waiting", False)                          # starting changes no plan
    seen = await (await c.get(f"/api/billing/test/{ref}")).json()
    assert (seen["plan"], seen["amount"], seen["currency"], seen["page"], seen["n"]) == ("aepd", 14900, "EUR", "open", 0)
    assert await w.choose(c, ref) == (200, {"result": "applied"})
    assert w.account() == ("aepd", "active", False)
    s = await w.view(c)
    assert 27 * 86400 < s["account"]["period_end"] - time.time() < 32 * 86400 and [h["type"] for h in s["history"]] == ["payment.succeeded", "checkout"]
    first = s["account"]["period_end"]
    assert await w.choose(c, ref, "failed", 1) == (200, {"result": "applied"})
    assert w.account() == ("aepd", "past_due", False)                           # nothing is switched off
    assert await w.choose(c, ref, "paid", 2) == (200, {"result": "applied"})
    assert w.account() == ("aepd", "active", False) and (await w.view(c))["account"]["period_end"] > first + 27 * 86400
    assert await w.post(c, "billing/cancel", password=PW) == (200, {})
    assert w.account() == ("aepd", "active", True)                              # until the paid period is over
    assert await w.choose(c, ref, "paid", 3) == (400, {"error": "checkout_closed"}) and (await w.view(c))["test_ref"] is None       # nobody takes another payment
    await billing.tick(w.ctx)
    assert w.account() == ("aepd", "active", True)
    w.con.execute("UPDATE billing_accounts SET period_end=now()-interval '1 minute'")
    await billing.tick(w.ctx)
    assert w.account() == ("basico", "cancelled", True)
    assert w.audits() == ["billing.checkout", "billing.paid", "billing.payment_failed", "billing.paid", "billing.cancel", "billing.ended"]
    again = await w.buy(c, "dora")                                              # and a new one is possible
    assert again != ref and (await w.choose(c, again))[0] == 200 and w.account() == ("dora", "active", False)


async def test_a_failed_first_payment(w):
    c = await w.person()
    ref = await w.buy(c)
    assert await w.choose(c, ref, "failed") == (200, {"result": "applied"})
    assert w.account() == ("basico", "none", False) and await w.choose(c, ref, "paid", 1) == (400, {"error": "checkout_closed"})
    assert await w.buy(c) != ref


async def test_time_renews_what_was_not_cancelled(w):
    c = await w.person()
    ref = await w.buy(c)
    await w.choose(c, ref)
    w.con.execute("UPDATE billing_accounts SET period_end=now()-interval '1 minute'")
    await asyncio.gather(billing.tick(w.ctx), billing.tick(w.ctx))
    assert w.results() == ["applied"] * 2 and w.account() == ("aepd", "active", False)
    await billing.tick(w.ctx)
    assert len(w.results()) == 2
    # an unpaid one is left alone, for as long as it takes
    await w.choose(c, ref, "failed", 2)
    w.con.execute("UPDATE billing_accounts SET period_end=now()-interval '90 days'")
    await billing.tick(w.ctx)
    assert w.account() == ("aepd", "past_due", False)
    await w.post(c, "billing/cancel", password=PW)
    await billing.tick(w.ctx)
    assert w.account() == ("basico", "cancelled", True)


# --- who may

async def test_viewer_staff_and_strangers(w):
    a, v, b, nobody = await w.person(), await w.person("v@one.test"), await w.person("b@two.test"), await w.browser()
    ref = await w.buy(a)
    no = (403, {"error": "not_allowed"})
    assert await w.post(v, "billing/checkout", plan="aepd", password=PW) == no and await w.post(v, "billing/cancel", password=PW) == no and await w.choose(v, ref) == no
    s = await w.view(v)
    assert s["may"] is False and s["test_ref"] is None and s["account"]["state"] == "waiting" and ref not in json.dumps(s)
    assert (await w.post(nobody, "billing/checkout", plan="aepd", password=PW))[0] == 401 and (await w.choose(nobody, ref))[0] == 401 and (await w.post(nobody, "billing/cancel"))[0] == 401
    assert (await nobody.get(f"/api/billing/test/{ref}")).status == 401
    # another company's checkout does not exist
    assert await w.choose(b, ref) == (404, {"error": "not_found"}) and (await b.get(f"/api/billing/test/{ref}")).status == 404
    assert (await w.view(b))["history"] == [] and await w.post(b, "billing/cancel", password=PW) == (400, {"error": "nothing_to_cancel"})
    assert (await a.post("/api/billing/checkout", json={"plan": "aepd", "password": PW})).status == 403       # another site cannot send it
    assert w.account() == ("basico", "waiting", False) and w.results() == []
    w.con.execute("UPDATE users SET role='admin' WHERE email='a2@one.test'")
    staff = {"id": w.id["a2@one.test"][1], "org_id": w.one, "role": "admin"}
    for job in (w.shop.checkout(staff, {"plan": "aepd", "password": PW}, ""), w.shop.cancel(staff, {"password": PW}, "")):
        with pytest.raises(billing.Refused, match="not_allowed"):
            await job


async def test_the_right_is_looked_up_at_the_last_moment(w, monkeypatch):
    c = await w.person()
    real_confirmed = billing.Billing.confirmed

    async def demoted(self, u, body, ip):
        pw = await real_confirmed(self, u, body, ip)
        w.con.execute("UPDATE users SET role='viewer' WHERE email='a@one.test'")
        return pw
    monkeypatch.setattr(billing.Billing, "confirmed", demoted)
    assert await w.post(c, "billing/checkout", plan="aepd", password=PW) == (403, {"error": "not_allowed"}) and w.account()[1] == "none"


async def test_password_and_app_code(w):
    c = await w.person()
    for wrong in ({}, {"password": "wrong"}, {"password": None}):
        assert await w.post(c, "billing/checkout", plan="aepd", **wrong) == (400, {"error": "bad_password"})
    assert w.con.execute("SELECT count(*) FROM billing_checkouts").fetchone()[0] == 0
    ref = await w.buy(c)
    await w.choose(c, ref)
    secret, me = totp.new_secret(), w.id["a@one.test"][1]
    w.con.execute("UPDATE users SET totp=%s WHERE id=%s", (w.keys.seal(secret, me), me))
    assert await w.post(c, "billing/cancel", password="wrong") == (400, {"error": "bad_password"})
    assert await w.post(c, "billing/cancel", password=PW) == (400, {"error": "wrong_code"}) and w.account()[2] is False
    code = totp.code_at(secret, int(time.time() // totp.STEP))
    assert await w.post(c, "billing/cancel", password=PW, code=code) == (200, {}) and w.account()[2] is True
    assert await w.post(c, "billing/cancel", password=PW, code=totp.code_at(secret, int(time.time() // totp.STEP) + 1)) == (400, {"error": "already_cancelled"})


# --- the browser cannot choose the price

async def test_the_server_decides_the_price(w):
    c = await w.person()
    ref = await w.buy(c, "dora", amount=1, cents=1, currency="USD", org=w.two, org_id=w.two)
    assert w.con.execute("SELECT org_id,plan,amount,currency FROM billing_checkouts").fetchall() == [(w.one, "dora", 39000, "EUR")]
    await w.post(c, f"billing/test/{ref}", result="paid", n=0, plan="aepd", amount=1, org=w.two)
    assert w.account() == ("dora", "active", False) and w.account(w.two) == ("basico", "none", False)
    for plan in ("gratis", "", None, 1, ["aepd"], {"id": "aepd"}, "AEPD"):
        assert await w.post(c, "billing/checkout", plan=plan, password=PW) == (400, {"error": "unknown_plan"})
    assert await w.post(c, "billing/checkout", plan="aepd", password=PW) == (400, {"error": "already_paying"})
    for bad in ({"result": "applied", "n": 0}, {"result": "paid"}, {"result": "paid", "n": True}, {"result": "paid", "n": 2}, {"result": "paid", "n": -1}):
        assert await w.post(c, f"billing/test/{ref}", **bad) == (400, {"error": "unknown_action"})
    assert len(w.results()) == 1


async def test_double_clicks(w):
    c = await w.person()
    refs = set(await asyncio.gather(*(w.buy(c) for _ in range(5))))
    assert len(refs) == 1 and w.audits() == ["billing.checkout"]
    ref = refs.pop()
    got = await asyncio.gather(*(w.choose(c, ref, r) for r in ("paid", "paid", "failed", "paid", "failed")))
    assert sorted(r["result"] for _, r in got) == ["applied"] + ["repeated"] * 4 and len(w.results()) == 1
    end = w.con.execute("SELECT period_end FROM billing_accounts").fetchone()
    await w.choose(c, ref)                                                      # the same page once more, later
    assert w.con.execute("SELECT period_end FROM billing_accounts").fetchone() == end


async def test_double_cancel(w):
    c = await w.person()
    await w.choose(c, await w.buy(c))
    got = await asyncio.gather(*(w.post(c, "billing/cancel", password=PW) for _ in range(4)))
    assert sorted(s for s, _ in got) == [200, 400, 400, 400] and w.audits().count("billing.cancel") == 1


async def test_a_checkout_ends_and_there_is_a_limit(w):
    c = await w.person()
    ref = await w.buy(c)
    w.con.execute("SET session_replication_role=replica")
    w.con.execute("UPDATE billing_checkouts SET expires=now()-interval '1 second'")
    w.con.execute("SET session_replication_role=origin")
    assert await w.choose(c, ref) == (400, {"error": "checkout_closed"}) and (await w.view(c))["account"]["state"] == "none"
    assert await w.buy(c) != ref
    for i in range(billing.CHECKOUTS_PER_HOUR - 2):
        await w.buy(c, ("basico", "dora")[i % 2])
    assert await w.post(c, "billing/checkout", plan="aepd", password=PW) == (429, {"error": "too_many_checkouts"})


# --- the messages of the provider

async def test_forged_messages_change_nothing(w):
    ref, secret = await w.buy(await w.person()), w.shop.provider.secret
    before, m = w.everything(), w.event(ref)
    raw, t = json.dumps(m).encode(), int(time.time())
    good = billing.sign(secret, raw).partition("v1=")[2]
    for header in ("", "x", f"t={t}", f"v1={good}", f"t={t},v1=", f"t={t},v0={good}", f"t={t},v1={good[:-1]}", f"t={t},v1={'0' * 64}", f"t={t},v1=é", f"t={t + 1},v1={good}",
                   f"t={t},t={t},v1={good}", f"t=٣,v1={good}", f"t=-1,v1={good}", f"t={'9' * 400},v1={good}", billing.sign("x" * 32, raw), billing.sign("", raw)):
        assert await w.hook(m, header) == 400, header
    changed = json.dumps(m | {"type": "subscription.ended"}).encode()
    assert await w.hook(None, billing.sign(secret, raw), changed) == 400 and await w.hook(None, billing.sign(secret, raw), raw + b" ") == 400
    assert w.everything() == before
    # with more than one signature, one good one is enough: that is how a secret is changed without a gap
    assert await w.hook(m, f"t={t},v1={'0' * 64},v0=x,v1={billing.sign(secret, raw, t).partition('v1=')[2]},destination=y") == 200
    assert w.account() == ("aepd", "active", False)
    with pytest.raises(billing.BadMessage):
        billing.verify("", raw, billing.sign("", raw))                          # without a secret nothing is good


def test_the_signature_is_the_documented_one():
    """The value was computed with openssl: printf '1700000000.{"a":1}' | openssl dgst -sha256 -hmac test_secret"""
    out = subprocess.run(["openssl", "dgst", "-sha256", "-hmac", "test_secret"], input=b'1700000000.{"a":1}', capture_output=True, timeout=10).stdout.decode().split()[-1]
    assert billing.sign("test_secret", b'{"a":1}', 1700000000) == f"t=1700000000,v1={out}"


async def test_old_and_future_messages(w):
    ref = await w.buy(await w.person())
    m, before = w.event(ref), w.everything()
    for t in (time.time() - 310, time.time() + 310, 0):
        assert await w.hook(m, t=t) == 400
    assert await w.hook(w.event(ref, ago=-4000)) == 400                         # signed now, but it claims to be from the future
    assert w.everything() == before
    assert await w.hook(m, t=time.time() - 280) == 200 and w.account()[1] == "active"


async def test_broken_and_oversized_messages(w):
    ref = await w.buy(await w.person())
    before, m = w.everything(), w.event(ref)
    for raw in (b"", b"x", b"[]", b"null", b"\xff\xfe", b"[" * 60000, b'{"type":1}', b'{"type":"payment.succeeded"}', b'{"type":"payment.succeeded","data":{"object":[]}}'):
        assert await w.hook(None, raw=raw) == 400, raw[:40]
    for change in ({"amount": "14900"}, {"amount": 14900.0}, {"amount": True}, {"amount": -1}, {"org": "1"}, {"org": None}, {"currency": "eur"}, {"currency": None}, {"plan": "a\0"}, {"plan": 1},
                   {"checkout": "../x"}, {"checkout": None}, {"period_end": None}, {"period_end": float("nan")}, {"period_end": 1e300}, {"period_end": time.time() - 9999}):
        assert await w.hook(w.event(ref, **change)) == 400, change
    for change in ({"id": None}, {"id": "x" * 121}, {"id": "a b"}, {"created": "now"}, {"created": float("inf")}, {"data": None}):
        assert await w.hook(m | change) == 400, change
    assert await w.hook(m | {"more": "x" * billing.MAX_BODY}) == 413
    c = await w.browser()

    async def pieces():                                                         # no length given beforehand
        for _ in range(20):
            yield b" " * 8192
    assert (await c.post("/billing/webhook", data=pieces())).status == 413
    assert (await c.get("/billing/webhook")).status == 405
    assert w.everything() == before


async def test_unknown_kinds_are_accepted_and_ignored(w):
    ref = await w.buy(await w.person())
    before = w.everything()
    for kind in ("invoice.created", "customer.deleted", "payment.succeeded "):
        assert await w.hook(w.event(ref, kind)) == 200
    assert await w.hook(None, raw=b'{"type":"something.new"}') == 200
    assert w.everything() == before


async def test_replays_do_nothing(w):
    c = await w.person()
    ref = await w.buy(c)
    m = w.event(ref)
    raw = json.dumps(m).encode()
    header = billing.sign(w.shop.provider.secret, raw)
    assert await w.hook(None, header, raw) == 200
    before = w.everything()
    for _ in range(3):
        assert await w.hook(None, header, raw) == 200                           # caught on the way and sent again
    assert await w.hook(m, t=time.time() - 5) == 200                            # sent again by the provider, with a new signature
    assert await w.hook(w.event(ref, "subscription.ended", id=m["id"])) == 200  # another text under a used number
    assert w.everything() == before


async def test_simultaneous_messages(w):
    ref = await w.buy(await w.person())
    c, m = await w.browser(), w.event(ref)
    assert await asyncio.gather(*(w.hook(m, c=c) for _ in range(8))) == [200] * 8
    assert w.results() == ["applied"] and w.audits().count("billing.paid") == 1
    # different ones, in any order: the newest wins
    many = [w.event(ref, "payment.failed" if i % 2 else "payment.succeeded", ago=100 - i, id=f"evt_x{i}") for i in range(12)] + [w.event(ref, "payment.failed", id="evt_last")]
    assert await asyncio.gather(*(w.hook(x, c=c) for x in reversed(many))) == [200] * 13
    assert w.account() == ("aepd", "past_due", False)


async def test_wrong_order(w):
    a, b = await w.person(), await w.person("b@two.test")
    ref = await w.buy(a)
    await w.hook(w.event(ref, ago=10))
    await w.hook(w.event(ref, "payment.failed", ago=20))
    assert w.account() == ("aepd", "active", False) and w.results() == ["applied", "old"]
    await w.hook(w.event(ref, "subscription.ended", ago=5))
    await w.hook(w.event(ref, ago=7))                                           # an earlier payment that comes after the end
    await w.hook(w.event(ref, ago=1))                                           # and one that says it is newer: an ended one stays ended
    assert w.account() == ("basico", "cancelled", False) and w.results()[2:] == ["applied", "old", "ended"]
    # the same second: the order of arrival does not matter
    for org, c, order in ((w.one, a, (0, 1)), (w.two, b, (1, 0))):
        ref, at = await w.buy(c), time.time()
        two = [w.event(ref, k, id=f"evt_{org}_{k[8:]}") | {"created": at} for k in ("payment.failed", "payment.succeeded")]
        for i in order:
            await w.hook(two[i])
        assert w.account(org) == ("aepd", "active", False)


STORIES = {                                 # in the right order; A and B are two checkouts, A was started first
    "pay": ("aepd", "active"), "fail": ("basico", "none"), "end": ("basico", "cancelled"), "fail pay": ("aepd", "active"), "pay fail": ("aepd", "past_due"), "pay end": ("basico", "cancelled"),
    "pay fail end": ("basico", "cancelled"), "pay fail pay": ("aepd", "active"), "pay pay end": ("basico", "cancelled"), "fail pay fail": ("aepd", "past_due"),
    "A:pay B:pay": ("aepd", "active"), "B:pay A:pay": ("dora", "active"), "A:pay B:fail": ("aepd", "active"), "A:fail B:pay": ("dora", "active"),
    "A:pay B:pay B:end": ("aepd", "active"), "A:pay A:end B:pay": ("dora", "active"), "A:pay B:pay B:end A:end": ("basico", "cancelled"), "A:pay B:pay A:end": ("basico", "none"),
    "A:pay A:fail B:pay": ("aepd", "past_due"), "B:pay A:pay B:end A:end": ("basico", "cancelled"), "A:pay A:end": ("basico", "waiting"),
}


@pytest.mark.parametrize("story", STORIES)
async def test_every_order_of_arrival_ends_the_same(w, story):
    c = await w.browser()
    kinds, steps = {"pay": "payment.succeeded", "fail": "payment.failed", "end": "subscription.ended"}, story.split()
    start, body = time.time() - 100, {"password": PW}
    seen, orders = set(), list(itertools.permutations(range(len(steps))))
    for i, order in enumerate(orders):
        u = await add_user(w.db, f"Company {i}", f"p{i}@story.test", "P", PW)
        refs = {"A": (await w.shop.checkout(u, body | {"plan": "aepd"}, ""))["url"].partition("#")[2]}
        if ":" in story:
            refs["B"] = (await w.shop.checkout(u, body | {"plan": "dora"}, ""))["url"].partition("#")[2]
        messages = [w.event(refs[s.partition(":")[0] if ":" in s else "A"], kinds[s.rpartition(":")[2]], id=f"evt_{i}_{n}") | {"created": start + n} for n, s in enumerate(steps)]
        for n, m in enumerate(messages):
            if "period_end" in m["data"]["object"]:
                m["data"]["object"]["period_end"] = start + (n + 1) * 86400
        for n in order:
            assert await w.hook(messages[n], c=c) == 200
        end = w.con.execute("SELECT period_end FROM billing_accounts WHERE org_id=%s", (u["org_id"],)).fetchone()[0]
        seen.add((*w.account(u["org_id"])[:2], end))
    assert len(seen) == 1 and next(iter(seen))[:2] == STORIES[story]


async def test_a_second_payment_that_shows_late_is_written_down(w):
    c = await w.person()
    a, b = await w.buy(c), await w.buy(c, "dora")
    await w.hook(w.event(b, ago=5))
    assert w.account() == ("dora", "active", False)
    await w.hook(w.event(a, ago=9))
    assert w.account() == ("aepd", "active", False)
    assert w.con.execute("SELECT target,details->>'reason' FROM audit WHERE action='billing.message_refused'").fetchall() == [("checkout:2", "second_payment")]


async def test_a_cancellation_survives_late_messages_of_another_checkout(w):
    c = await w.person()
    a, b = await w.buy(c), await w.buy(c, "dora")
    await w.hook(w.event(b, ago=10))
    await w.post(c, "billing/cancel", password=PW)
    await w.hook(w.event(a, ago=30))                                            # A was paid first: now it is the current one, and nobody cancelled it
    assert w.account() == ("aepd", "active", False)
    await w.hook(w.event(a, "subscription.ended", ago=20))
    assert w.account() == ("dora", "active", True)
    w.con.execute("UPDATE billing_accounts SET period_end=now()-interval '1 minute'")
    await billing.tick(w.ctx)
    assert w.account() == ("basico", "cancelled", True) and w.con.execute("SELECT count(*) FROM billing_events WHERE type='payment.succeeded'").fetchone()[0] == 2


async def test_the_history_shows_what_counts_today(w):
    c = await w.person()
    a, b = await w.buy(c), await w.buy(c, "dora")
    await w.hook(w.event(a, ago=30))
    await w.hook(w.event(b, ago=10))

    async def shown():
        return [(h["type"], h["plan"], h["result"]) for h in (await w.view(c))["history"] if h["type"] != "checkout"]
    assert await shown() == [("payment.succeeded", "dora", "second_payment"), ("payment.succeeded", "aepd", "applied")]
    await w.hook(w.event(a, "subscription.ended", ago=20))
    assert w.account() == ("dora", "active", False)
    assert await shown() == [("payment.succeeded", "dora", "applied"), ("subscription.ended", "aepd", "applied"), ("payment.succeeded", "aepd", "applied")]
    lines = w.con.execute("SELECT action,target FROM audit WHERE action IN ('billing.paid','billing.message_refused') ORDER BY id").fetchall()
    assert lines == [("billing.paid", "checkout:1"), ("billing.message_refused", "checkout:2"), ("billing.paid", "checkout:2")]


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
async def test_a_plan_set_by_hand_ends_with_any_payment(w, order):
    ref = await w.buy(await w.person())
    w.con.execute("UPDATE orgs SET plan='dora' WHERE id=%s", (w.one,))
    two = [w.event(ref, "subscription.ended", ago=20), w.event(ref, ago=10)]    # the payment is newer than the end
    for i in order:
        await w.hook(two[i])
    assert w.account() == ("basico", "cancelled", False)


async def test_one_broken_company_does_not_stop_the_others(w, monkeypatch, caplog):
    a, b = await w.person(), await w.person("b@two.test")
    refs = [await w.buy(a), await w.buy(b)]
    await w.choose(a, refs[0])
    await w.choose(b, refs[1])
    w.con.execute("UPDATE billing_accounts SET period_end=now()-interval '1 minute'")
    real = billing.apply

    async def broken(con, e):
        if e["org"] == min(w.one, w.two):
            raise RuntimeError("something about " + e["ref"])
        return await real(con, e)
    monkeypatch.setattr(billing, "apply", broken)
    await billing.tick(w.ctx)
    assert dict(w.con.execute("SELECT org_id,period_end>now() FROM billing_accounts")) == {w.one: False, w.two: True}
    ours = "\n".join(r.getMessage() + str(r.exc_info) for r in caplog.records if r.name == "ontagio")
    assert "could not be closed: RuntimeError" in ours and refs[0] not in ours


async def test_the_pretend_page_has_a_limit_of_messages(w, monkeypatch):
    monkeypatch.setattr(billing, "MESSAGES", 4)
    c = await w.person()
    ref = await w.buy(c)
    for n, kind in enumerate(("paid", "failed", "failed", "failed")):
        assert (await w.choose(c, ref, kind, n))[0] == 200
    for kind in ("failed", "paid"):
        assert await w.choose(c, ref, kind, 4) == (400, {"error": "checkout_closed"})
    assert await w.choose(c, ref, "failed", 3) == (200, {"result": "repeated"})
    assert len(w.results()) == 4


def model(events, newest):
    """What should be, worked out in another way than settle(): from the stretches of time in which one checkout runs.
    events: (at, rank, id, checkout, period). Returns (running checkout, state, period, {id: result})."""
    line = sorted(events)
    end = {c: min([i for i, e in enumerate(line) if e[3] == c and e[1] == 2], default=10**9) for c in {e[3] for e in line}}
    stretches, at = [], -1
    while True:
        begin = next((i for i, e in enumerate(line) if i > at and e[1] == 1 and i < end[e[3]]), None)
        if begin is None:
            break
        owner = line[begin][3]
        at = end[owner]
        stretches.append((begin, at, owner))
    said = {}
    for i, (_, rank, name, c, _) in enumerate(line):
        owner = next((o for a, b, o in stretches if a <= i <= b), None)
        said[name] = "ended" if i > end[c] else "applied" if owner == c or owner is None and (rank == 1 or c == newest) else "second_payment" if rank == 1 else "not_current"
    if stretches and stretches[-1][1] == 10**9:
        owner = stretches[-1][2]
        mine = [e for e in line[stretches[-1][0]:] if e[3] == owner]
        return owner, ("past_due", "active")[mine[-1][1]], [e[4] for e in mine if e[1] == 1][-1], said
    known = [e for e in line if e[3] == newest]
    state = "waiting" if not known else "cancelled" if end[newest] < 10**9 or newest in {o for _, _, o in stretches} else "none"
    return None, state, None, said


def test_settle_and_the_model_agree():
    """Many more stories than the database could play in a test."""
    rnd, start = random.Random(12), datetime(2027, 1, 1, tzinfo=timezone.utc)
    for _ in range(5000):
        newest = rnd.randint(1, 3)
        line = [(start + timedelta(seconds=rnd.randrange(8)), rnd.choice((0, 0, 1, 1, 1, 2)), f"evt_{i}", rnd.randint(1, newest), i) for i in range(rnd.randrange(12))]
        events = [{"at": at, "type": billing.TYPES[rank], "event": name, "checkout_id": c, "period_end": period} for at, rank, name, c, period in line]
        rnd.shuffle(events)
        got, said = billing.settle(events, newest)
        running, state, period, expected = model(line, newest)
        assert (got["state"], got["checkout_id"], got["period_end"], said) == (state, running or newest, period, expected), line
        assert got["plan_of"] == (running or (0 if any(e[1] == 1 for e in line) else None)), line


async def test_a_payment_that_counted_is_not_shown_as_late(w):
    """Payments of t3 and t1 and the end of t2 arrive as t3, t1, t2. The one of t1 paid for the subscription; nobody should give it back."""
    c = await w.person()
    ref = await w.buy(c)
    for kind, ago in (("payment.succeeded", 10), ("payment.succeeded", 30)):
        await w.hook(w.event(ref, kind, ago=ago))

    async def shown():
        history = (await (await c.get("/api/state")).json())["billing"]["history"]
        return [(h["type"], h["result"]) for h in history if h["type"] != "checkout"]          # the newest first
    assert await shown() == [("payment.succeeded", "applied"), ("payment.succeeded", "old")]
    await w.hook(w.event(ref, "subscription.ended", ago=20))
    assert await shown() == [("payment.succeeded", "ended"), ("subscription.ended", "applied"), ("payment.succeeded", "applied")]
    assert w.account() == ("basico", "cancelled", False) and w.results() == ["applied", "old", "applied"]          # what is stored stays


async def test_random_stories(w):
    """After every single message, in every order: state, plan, period, cancellation and the history shown are those of the model."""
    rnd, base, company = random.Random(11), datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=1), 0
    seen = collections.Counter()

    async def play(steps, checkouts):
        nonlocal company
        company += 1
        u = await add_user(w.db, f"Story {company}", f"r{company}@story.test", "R", PW)
        org = u["org_id"]
        w.con.execute("UPDATE orgs SET plan='dora' WHERE id=%s", (org,))        # by hand
        ids = [w.con.execute("INSERT INTO billing_checkouts(org_id,user_id,ref,plan,amount,currency,expires) VALUES(%s,%s,%s,%s,%s,'EUR',now()+interval '1 hour') RETURNING id",
                             (org, u["id"], f"chk_{company}_{i}", billing.LEVEL[i], 1000 + i)).fetchone()[0] for i in range(checkouts)]
        w.con.execute("INSERT INTO billing_accounts(org_id,state,checkout_id) VALUES(%s,'waiting',%s)", (org, ids[-1]))
        arrived, cancelled, wrong, late = [], set(), [], set()

        def stands(events):
            running, state, period, said = model(events, ids[-1])
            return (running, state, period, running or any(e[1] == 1 for e in events)), said
        for number, (kind, i, second) in steps:
            at, name = base + timedelta(seconds=second), f"evt_{company}_{number}"
            running = model(arrived, ids[-1])[0]
            if kind == "cancel":
                try:
                    await w.shop.cancel(u, {"password": PW}, "")
                    assert running and running not in cancelled
                    cancelled.add(running)
                except billing.Refused:
                    assert not running or running in cancelled
            else:
                kind, bad = ("payment.succeeded", 1) if kind == "wrong" else (kind, 0)
                period = at + timedelta(days=number + 1) if kind == "payment.succeeded" else None
                async with w.db.door() as con:
                    await billing.apply(con, {"event": name, "type": kind, "at": at, "ref": f"chk_{company}_{i}", "org": org, "plan": billing.LEVEL[i], "amount": 1000 + i + bad, "currency": "EUR", "period_end": period})
                shown = (kind, at, billing.LEVEL[i], 1000 + i + bad)
                if bad:
                    wrong.append((*shown, "mismatch"))
                else:
                    before, _ = stands(arrived)
                    arrived.append((at, billing.TYPES.index(kind), name, ids[i], period))
                    after, now_said = stands(arrived)
                    if now_said[name] == "applied" and after == before and any(e[3] == ids[i] and e[0] > at for e in arrived):
                        late.add(name)
            running, state, period, said = model(arrived, ids[-1])
            current = running or ids[-1]
            plan = billing.LEVEL[ids.index(running)] if running else "basico" if any(e[1] == 1 for e in arrived) else "dora"
            assert w.con.execute("SELECT o.plan,a.state,a.checkout_id,a.period_end,a.cancel_at IS NOT NULL,a.cancel_by FROM orgs o JOIN billing_accounts a ON a.org_id=o.id WHERE o.id=%s", (org,)
                                 ).fetchone() == (plan, state, current, period, current in cancelled, u["id"] if current in cancelled else None), steps
            async with w.db.tenant(org) as con:
                page = await billing.state(w.ctx, con, u)
            history = [(h["type"], h["at"], h["plan"], h["amount"], h["result"]) for h in page["history"] if h["type"] != "checkout"]
            for e in arrived:               # "came late": only while a newer one of its kind, or a newer payment, counts
                if e[2] in late and said[e[2]] == "applied" and any(o[3] == e[3] and o[0] > e[0] and o[1] in (1, e[1]) and said[o[2]] in ("applied", "old") for o in arrived):
                    said[e[2]] = "old"
            expected = [(billing.TYPES[e[1]], e[0], billing.LEVEL[ids.index(e[3])], 1000 + ids.index(e[3]), said[e[2]]) for e in arrived] + wrong
            assert sorted(history) == sorted(expected) and page["account"]["state"] == state and page["plan"] == plan, steps
            seen.update([state, *said.values()])
            seen["cancelled while running"] += bool(running and current in cancelled)

    kinds = ["payment.succeeded"] * 4 + ["payment.failed"] * 2 + ["subscription.ended"] * 2 + ["cancel", "wrong"]
    for size, stories, orders in ((3, 7, None), (4, 1, None), (9, 7, 2)):
        for _ in range(stories):
            checkouts = rnd.randint(1, 3)
            story = [(rnd.choice(kinds), rnd.randrange(checkouts), rnd.randrange(size)) for _ in range(size)]          # equal times happen
            steps = list(enumerate(story))
            for order in itertools.permutations(steps) if orders is None else [rnd.sample(steps, size) for _ in range(orders)]:
                await play(order, checkouts)
    assert all(seen[k] > 2 for k in ("none", "waiting", "active", "past_due", "cancelled", "applied", "old", "ended", "second_payment", "not_current", "cancelled while running")), seen


async def test_a_plan_that_was_never_paid_is_left_alone(w):
    """The demo company has the plan AEPD without a payment."""
    w.con.execute("UPDATE orgs SET plan='aepd' WHERE id=%s", (w.one,))
    c = await w.person()
    await w.choose(c, await w.buy(c, "dora"), "failed")
    assert w.account() == ("aepd", "none", False)


async def test_a_cancellation_just_before_the_end_of_the_month(w, monkeypatch):
    """It comes after the tick has seen who is due, and before it sends."""
    c = await w.person()
    ref = await w.buy(c)
    await w.choose(c, ref)
    w.con.execute("UPDATE billing_accounts SET period_end=now()-interval '1 minute'")
    real, me = billing._lock, w.id["a@one.test"][1]

    async def lock(con, org):
        w.con.execute("INSERT INTO billing_cancellations(checkout_id,org_id,user_id) SELECT checkout_id,org_id,%s FROM billing_accounts ON CONFLICT DO NOTHING", (me,))
        w.con.execute("UPDATE billing_accounts SET cancel_at=now(),cancel_by=%s", (me,))
        await real(con, org)
    monkeypatch.setattr(billing, "_lock", lock)
    await billing.tick(w.ctx)
    assert w.account() == ("basico", "cancelled", True)
    # and the same on the pretend page
    monkeypatch.setattr(billing, "_lock", real)
    ref = await w.buy(c)
    await w.choose(c, ref)
    monkeypatch.setattr(billing, "_lock", lock)
    assert await w.choose(c, ref, "paid", 1) == (400, {"error": "checkout_closed"})


def test_the_day_of_the_month_does_not_drift():
    def ends(*first):
        first = end = datetime(*first, 9, 30, tzinfo=timezone.utc)
        out = []
        for _ in range(14):
            end = billing.next_end(first, end)
            out.append(f"{end:%m-%d}")
            assert (end.hour, end.minute) == (9, 30)
        return out
    assert ends(2027, 1, 31) == ["02-28", "03-31", "04-30", "05-31", "06-30", "07-31", "08-31", "09-30", "10-31", "11-30", "12-31", "01-31", "02-29", "03-31"]       # 2028 is a leap year
    assert ends(2028, 2, 29)[:13] == ["03-29", "04-29", "05-29", "06-29", "07-29", "08-29", "09-29", "10-29", "11-29", "12-29", "01-29", "02-28", "03-29"]
    assert ends(2027, 12, 15)[:2] == ["01-15", "02-15"]
    first = datetime(2027, 1, 31, tzinfo=timezone.utc)
    assert billing.next_end(first, datetime(2027, 6, 10, tzinfo=timezone.utc)) == datetime(2027, 6, 30, tzinfo=timezone.utc)           # paid after a long pause


async def test_the_mock_counts_from_the_first_payment(w):
    c = await w.person()
    ref, at = await w.buy(c), datetime(2027, 1, 31, 12, tzinfo=timezone.utc)
    w.con.execute("INSERT INTO billing_events(org_id,checkout_id,event,type,at,period_end,plan,amount,currency,result) SELECT org_id,id,'evt_first','payment.succeeded',%s,%s,plan,amount,currency,'applied' "
                  "FROM billing_checkouts", (at, datetime(2027, 2, 28, 12, tzinfo=timezone.utc)))
    w.con.execute("UPDATE billing_accounts SET state='active',period_end='2027-02-28 12:00+00'")
    async with w.db.tenant(w.one) as con:
        assert (await w.shop.test_checkout(con, w.one, ref))["next"] == datetime(2027, 3, 31, 12, tzinfo=timezone.utc)


async def test_paying_ahead_has_a_limit(w):
    c = await w.person()
    ref = await w.buy(c)
    got = [await w.choose(c, ref, "paid", n) for n in range(12)]
    assert got == [(200, {"result": "applied"})] * 12
    for _ in range(3):
        assert await w.choose(c, ref, "paid", 12) == (400, {"error": "checkout_closed"})
    assert (await w.choose(c, ref, "failed", 12))[0] == 200 and w.account() == ("aepd", "past_due", False)


async def test_a_message_must_match_our_checkout(w):
    a, b = await w.person(), await w.person("b@two.test")
    ref, other = await w.buy(a), await w.buy(b, "basico")
    for change in ({"org": w.two}, {"plan": "dora"}, {"plan": "basico"}, {"amount": 1}, {"amount": 14901}, {"amount": 0}, {"currency": "USD"}, {"plan": "dora", "amount": 39000}):
        for kind in ("payment.succeeded", "payment.failed", "subscription.ended"):
            assert await w.hook(w.event(ref, kind, **change)) == 200
    assert set(w.results()) == {"mismatch"} and len(w.results()) == 24
    assert w.account() == ("basico", "waiting", False) and w.account(w.two) == ("basico", "waiting", False)
    org, details = w.con.execute("SELECT org_id,details FROM audit WHERE action='billing.message_refused' ORDER BY id LIMIT 1").fetchone()
    assert org == w.one and details == {"reason": "mismatch", "different": ["org"]}
    assert (await w.view(a))["history"][0]["result"] == "mismatch" and len((await w.view(b))["history"]) == 1
    # one that we never started
    assert await w.hook(w.event("chk_never_started")) == 200 and w.results()[-1] == "unknown_checkout"
    assert w.account() == ("basico", "waiting", False)
    assert await w.hook(w.event(other)) == 200 and w.account(w.two) == ("basico", "active", False) and w.account() == ("basico", "waiting", False)


async def test_two_open_checkouts(w):
    c = await w.person()
    first = await w.buy(c)
    second = await w.buy(c, "dora")
    assert await w.choose(c, first) == (400, {"error": "checkout_closed"})
    await w.hook(w.event(first, "payment.failed"))
    assert w.account() == ("basico", "waiting", False) and w.results() == ["not_current"]
    await w.hook(w.event(first))                                                # a real provider may still take the money: then it counts
    assert w.account() == ("aepd", "active", False)
    await w.hook(w.event(second))
    assert w.account() == ("aepd", "active", False) and w.results()[-1] == "second_payment"
    await w.hook(w.event(second, "subscription.ended"))                         # the end of the other one does not end this one
    assert w.account() == ("aepd", "active", False) and w.results()[-1] == "not_current"


async def test_a_late_payment_after_the_end_is_not_cancelled(w):
    c = await w.person()
    left_open = await w.buy(c, "dora")
    await w.choose(c, await w.buy(c))
    await w.post(c, "billing/cancel", password=PW)
    w.con.execute("UPDATE billing_accounts SET period_end=now()-interval '1 minute'")
    await billing.tick(w.ctx)
    await w.hook(w.event(left_open))
    assert w.account() == ("dora", "active", False)


async def test_a_price_change_leaves_running_ones_alone(w):
    c = await w.person()
    ref = await w.buy(c)
    await w.choose(c, ref)
    w.shop.prices["aepd"] = 19900
    assert await w.choose(c, ref, "paid", 1) == (200, {"result": "applied"})
    assert (await w.view(c))["account"]["amount"] == 14900


# --- off, test, live, and the settings

async def test_off_is_the_default(w):
    assert config.defaults()["billing"]["mode"] == "off" and config.defaults()["billing"]["webhook_secret"] == ""
    w.use()
    c = await w.person()
    s = await w.view(c)
    assert set(s) == {"mode", "currency", "tax", "plans"} and s["mode"] == "off" and [(p["id"], p["cents"]) for p in s["plans"]] == [("basico", 500), ("aepd", 14900), ("dora", 39000)]
    no = (404, {"error": "not_available"})
    assert await w.post(c, "billing/checkout", plan="aepd", password=PW) == no and await w.post(c, "billing/cancel", password=PW) == no and await w.choose(c, "chk_x") == no
    for method, path in (("GET", "/api/billing/test/chk_x"), ("GET", "/billing/test"), ("POST", "/billing/webhook")):
        r = await c.request(method, path, headers={"X-Ontagio": "1"})
        assert (r.status, await r.json()) == no
    await billing.tick(w.ctx)
    assert w.shop.provider is None and w.con.execute("SELECT count(*) FROM billing_checkouts").fetchone()[0] == 0


async def test_demo_is_always_a_test(w):
    w.use(demo=True)
    assert w.shop.mode == "test" and (await (await w.browser()).get("/billing/test")).status == 200


def test_live_is_refused():
    cfg = config.defaults()["billing"]
    with pytest.raises(SystemExit, match="not built"):
        billing.check(cfg | {"mode": "live"})


async def test_live_stops_the_server(w):
    for demo in (False, True):
        with pytest.raises(SystemExit, match="not built"):
            w.use(demo=demo, mode="live")


@pytest.mark.parametrize("change", [
    {"mode": ""}, {"mode": True}, {"mode": ["test"]}, {"webhook_secret": "short"}, {"webhook_secret": None}, {"currency": "eur"}, {"currency": "JPY"}, {"currency": None},
    {"tax": {"es": "", "en": "x"}}, {"tax": {"es": "x", "en": 1}}, {"plans": []}, {"plans": None}, {"plans": [{"id": "aepd", "cents": 14900}] * 3},
    *({"plans": [{"id": "basico", "cents": x}, {"id": "aepd", "cents": 14900}, {"id": "dora", "cents": 39000}]} for x in (0, -500, 5.0, "500", True, None, 99, 10**8)),
    {"plans": [{"id": "basico", "cents": 500, "free": True}, {"id": "aepd", "cents": 14900}, {"id": "dora", "cents": 39000}]}])
def test_wrong_settings_stop_the_start(change):
    with pytest.raises(SystemExit, match="config: billing"):
        billing.check(config.defaults()["billing"] | change)


async def test_prices_and_order_come_from_the_settings(w):
    w.use(mode="test", currency="USD", plans=[{"id": "dora", "cents": 12345}, {"id": "aepd", "cents": 200}, {"id": "basico", "cents": 100}])
    c = await w.person()
    assert [p["id"] for p in (await w.view(c))["plans"]] == ["dora", "aepd", "basico"]
    ref = await w.buy(c, "dora")
    assert (await (await c.get(f"/api/billing/test/{ref}")).json())["amount"] == 12345


def test_what_a_plan_includes():
    assert billing.includes("basico", "monitoring") and billing.includes("dora", "cases") and not billing.includes("basico", "cases")
    assert not billing.includes("dora", "dora_deadlines")                       # planned, so nobody has it
    assert not billing.includes("unknown", "monitoring")
    # no other part of the program locks anything behind a plan
    for f in Path(billing.__file__).parent.glob("*.py"):
        assert f.name == "billing.py" or "billing.includes" not in f.read_text()


# --- the database, the records, the secret and the network

async def test_rights_in_the_database(w):
    a, b = await w.person(), await w.person("b@two.test")
    await w.choose(a, await w.buy(a))
    await w.post(a, "billing/cancel", password=PW)
    await w.buy(b)
    await w.hook(w.event("chk_never_started"))
    tables, denied = ("billing_checkouts", "billing_events", "billing_cancellations", "billing_accounts"), psycopg.errors.InsufficientPrivilege
    async with w.db.tenant(w.one) as con:
        for t in tables:
            assert {r["org_id"] for r in await rows(con, f"SELECT org_id FROM {t}")} == {w.one}
    async with w.db.app.connection() as con:
        for t in tables:
            assert await rows(con, f"SELECT * FROM {t}") == []
    for t in tables:
        for sql in (f"INSERT INTO {t}(org_id) VALUES({w.one})", f"UPDATE {t} SET org_id=org_id", f"DELETE FROM {t}", f"TRUNCATE {t}"):
            with pytest.raises(denied):
                async with w.db.tenant(w.one) as con:
                    await con.execute(sql)
        for right in ("DELETE", "TRUNCATE"):
            assert not w.con.execute("SELECT has_table_privilege('ontagio_login',%s,%s)", (t, right)).fetchone()[0]
    for t in tables[:3]:
        assert not w.con.execute("SELECT has_any_column_privilege('ontagio_login',%s,'UPDATE')", (t,)).fetchone()[0]
        for sql in (f"UPDATE {t} SET org_id=org_id", f"DELETE FROM {t}"):
            with pytest.raises(psycopg.Error, match="append only"):
                w.con.execute(sql)


async def test_no_personal_data_no_secret_no_outside(w, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    asked, real = [], socket.socket.connect

    def connect(self, address):
        asked.append(address)
        return real(self, address)
    monkeypatch.setattr(socket.socket, "connect", connect)
    c = await w.person()
    ref = await w.buy(c)
    await w.choose(c, ref)
    await w.hook(w.event(ref), "t=1,v1=0")
    await w.hook(w.event(ref, amount=5))
    await w.post(c, "billing/cancel", password=PW)
    await billing.tick(w.ctx)
    page = await (await c.get("/api/state")).text()
    secret = w.shop.provider.secret
    stored = str([w.con.execute(f"SELECT * FROM {t}").fetchall() for t in ("billing_checkouts", "billing_events", "billing_cancellations", "billing_accounts")]) + str(
        w.con.execute("SELECT actor,action,target,details FROM audit WHERE action LIKE 'billing.%'").fetchall())
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name == "ontagio")          # the server switches the other log (each request) off
    assert len(secret) >= 43 and secret not in caplog.text and secret not in stored and secret not in page and secret not in repr(w.shop.provider)
    assert "wrong signature" in ours and ref not in ours and "@" not in stored and PW not in stored
    assert all(not isinstance(a, tuple) or a[0] in ("127.0.0.1", "::1", "localhost") for a in asked)
    assert not re.search(r"ClientSession|urllib|http\.client|requests|import socket|https://", Path(billing.__file__).read_text())
    w.use(mode="test")
    assert w.shop.provider.secret != secret                                     # a new one at every start


async def test_the_pages_say_test_and_ask_for_no_card(w):
    c = await w.browser()
    text = await (await c.get("/billing/test")).text() + await (await c.get("/static/billing-test.js")).text()
    assert "PRUEBA · TEST" in text and "<input" not in text and "nothing is charged" in text and "no se cobra nada" in text
    assert "PRUEBA" in (ROOT / "web/parts/plans.js").read_text()


def test_the_proxy_lets_the_paths_through():
    line = next(x for x in (ROOT / "deploy/server/Caddyfile").read_text().splitlines() if "path / /link" in x)
    assert "/billing/webhook" in line.split() and "/billing/test" in line.split()



# --- the owner's own account
def switch(w, database_, cluster_, mail, on):
    with cluster_.connect(database_, pg.SUPER) as con:
        billing.set_internal(con, mail, on)


@pytest.mark.parametrize("mode", ["off", "test"])
async def test_internal_account(w, cluster, database, mode):
    w.use(mode=mode)
    a, b = await w.person(), await w.person("b@two.test")
    switch(w, database, cluster, "a@one.test", True)
    s = (await (await a.get("/api/state")).json())["billing"]
    assert set(s) == {"mode", "features"} and s["mode"] == "internal"                    # no price at all
    assert {f["id"]: f["ready"] for f in s["features"]} == {f: exists for f, (_, exists) in billing.FEATURES.items()}         # everything that exists
    assert all(billing.includes("basico", f, internal=True) == exists for f, (_, exists) in billing.FEATURES.items())
    if mode == "test":
        assert (await w.post(a, "billing/checkout", plan="aepd", password=PW))[1] == {"error": "internal_account"}
    # everybody else as before
    assert (await (await b.get("/api/state")).json())["billing"]["mode"] == mode
    if mode == "test":
        await w.buy(b)
    switch(w, database, cluster, "a@one.test", False)
    assert (await (await a.get("/api/state")).json())["billing"]["mode"] == mode
    assert w.con.execute("SELECT actor,action FROM audit WHERE action LIKE 'billing.internal%' ORDER BY id").fetchall() == [("local", "billing.internal_on"), ("local", "billing.internal_off")]


async def test_only_one_and_only_a_customer(w, cluster, database):
    switch(w, database, cluster, "a@one.test", True)
    for mail, on, why in (("a@one.test", True, "already"), ("b@two.test", True, "another"), ("b@two.test", False, "not the internal"), ("v@one.test", True, "no active customer"), ("x@x.test", True, "no active")):
        with pytest.raises(ValueError, match=why):
            switch(w, database, cluster, mail, on)
    assert w.con.execute("SELECT count(*) FROM internal_account").fetchone()[0] == 1


async def test_with_a_subscription_it_must_be_cancelled_first(w, cluster, database):
    c = await w.person()
    await w.choose(c, await w.buy(c))
    with pytest.raises(ValueError, match="subscription"):
        switch(w, database, cluster, "a@one.test", True)


async def test_the_web_app_cannot_make_itself_internal(w, cluster, database):
    """Not a missing route but a missing right: none of the roles that programs use may write there."""
    switch(w, database, cluster, "a@one.test", True)
    tries = ("INSERT INTO internal_account(org_id,user_id) VALUES(1,1)", "UPDATE internal_account SET ended_at=now()", "DELETE FROM internal_account")
    for role in (pg.APP, pg.LOGIN, pg.STAFF, pg.OWNER):
        for sql_ in tries:
            with cluster.connect(database, pg.SUPER) as con, con.transaction(force_rollback=True):
                con.execute(f"SET LOCAL ROLE {role}")
                if role == pg.OWNER:                    # it made the table; the row rules leave it nothing to do
                    con.execute("SELECT set_config('app.org','2',true)")
                try:
                    with con.transaction():
                        assert con.execute(sql_).rowcount == 0, (role, sql_)
                except psycopg.errors.InsufficientPrivilege:
                    pass
    found = w.con.execute("SELECT grantee,privilege_type FROM information_schema.table_privileges WHERE table_name='internal_account' AND grantee LIKE 'ontagio_%%' AND grantee<>'ontagio_owner'").fetchall()
    assert set(found) == {(pg.APP, "SELECT"), (pg.LOGIN, "SELECT")}
    b = await w.person("b@two.test")
    async with w.db.tenant(w.two) as con:
        assert await rows(con, "SELECT * FROM internal_account") == []
    for path, body in (("billing/internal", {"on": True}), ("settings", {"org": "x", "internal": True, "plan": "dora"}), ("billing/checkout", {"plan": "internal", "password": PW})):
        assert (await b.post("/api/" + path, json=body, headers={"X-Ontagio": "1"})).status in (200, 400, 404)
    assert (await (await b.get("/api/state")).json())["billing"]["mode"] == "test" and w.con.execute("SELECT count(*) FROM internal_account").fetchone()[0] == 1
