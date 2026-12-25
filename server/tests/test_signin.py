"""Every rule of the two-step sign-in, tested through HTTP."""
import asyncio
import re
import time
from datetime import timedelta

import pytest
from aiohttp.test_utils import TestClient, TestServer

from ontagio import auth, authlog, config, keys, mail, signin, totp
from ontagio.__main__ import add_user
from ontagio.app import make_app
from ontagio.web_tools import Ctx

PW = "a long password 1"
H = {"X-Ontagio": "1", "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/140.0 Safari/537.36"}


class World:
    """One server, its mailbox, and as many browsers as a test needs."""
    def __init__(self, db, root):
        self.db, self.con, self.keys, self.mailer = db, root, keys.Keys(b"k" * 32), mail.MemoryMailer()
        self.door = signin.SignIn(db, self.keys, self.mailer, "http://ontagio.test")
        self.ctx = Ctx(db, self.keys, config.defaults(), self.mailer, self.door)
        self.server, self.clients = TestServer(make_app(self.ctx, background=False)), []

    async def people(self):
        await add_user(self.db, "One", "a@one.test", "A", PW)
        await add_user(self.db, "Two", "b@two.test", "B", PW)
        await add_user(self.db, "Ontagio", "s@staff.test", "S", PW, "admin")
        return self

    async def staff(self):
        async with self.db.door() as con:
            return await signin.user_by_email(con, "s@staff.test")

    async def setup_code(self):
        u = await self.staff()
        async with self.db.door() as con:
            return await signin.setup_code(con, self.keys, u)

    async def check_log(self):
        async with self.db.door() as con:
            return await authlog.check(con, self.keys)

    async def browser(self):
        c = TestClient(self.server)
        await c.start_server()
        self.clients.append(c)
        return c

    async def post(self, c, path, **body):
        r = await c.post("/api/" + path, json=body, headers=H)
        return r.status, await r.json()

    async def mails(self):
        await self.door.drain()
        return self.mailer.box

    async def token(self):
        return re.search(r"/link#(\S+)", (await self.mails())[-1]["text"]).group(1)

    async def code(self):
        return re.search(r"^(\d{6})$", (await self.mails())[-1]["text"], re.M).group(1)

    async def start(self, c, email="a@one.test", password=PW, **more):
        return await self.post(c, "login", email=email, password=password, **more)

    async def inside(self, c):
        return (await c.get("/api/state")).status == 200

    async def enter(self, c, email="a@one.test", password=PW):
        _, r = await self.start(c, email, password)
        if "signed_in" not in r:
            await self.post(c, "link/answer", token=await self.token(), answer="yes", number=r["number"])
            assert (await self.post(c, "login/status"))[1] == {"signed_in": True}
        assert await self.inside(c)
        return c

    def later(self, seconds):
        """Moves everything that is stored into the past."""
        by = timedelta(seconds=seconds)
        self.con.execute("UPDATE challenges SET expires=expires-%s,last_send=last_send-%s", (by, by))
        self.con.execute("UPDATE mail_links SET expires=expires-%s", (by,))
        self.con.execute("UPDATE devices SET expires=expires-%s", (by,))

    def dump(self):
        return "\n".join(str(r) for t in ("challenges", "mail_links", "devices", "sessions", "users", "recovery_codes", "auth_log", "audit")
                         for r in self.con.execute(f"SELECT * FROM {t}"))

    def actions(self):
        return [r[0] for r in self.con.execute("SELECT action FROM auth_log ORDER BY id")]


@pytest.fixture
async def w(db, root):
    world = await World(db, root).people()
    yield world
    for c in world.clients:
        await c.close()
    await world.door.drain()


def other(number):
    return "10" if number != "10" else "11"


# --- "Is this you?" by e-mail

async def test_the_mail_says_who_and_when_but_not_the_number(w):
    c = await w.browser()
    _, r = await w.start(c)
    assert re.fullmatch(r"[1-9]\d", r["number"]) and set(r) == {"step", "number"}
    m = (await w.mails())[-1]
    assert "¿Eres tú?" in m["text"] and "Chrome" in m["text"] and "Linux" in m["text"] and time.strftime("%Y") in m["text"]
    without_link = re.sub(r"http\S+", "", m["text"])
    assert not re.search(rf"\b{r['number']}\b", re.sub(r"\d+[/:]\d+[/:\d]*|10 minutos", "", without_link)) and "código" not in m["subject"]
    assert m["to"] == "a@one.test"
    _, r = await w.start(await w.browser(), lang="en")
    assert "Is this you?" in (await w.mails())[-1]["text"]


async def test_no_mail_without_the_right_password(w):
    c = await w.browser()
    assert (await w.start(c, password="wrong"))[0] == 401
    assert (await w.start(c, email="nobody@one.test"))[0] == 401
    assert (await w.post(c, "login/code"))[0] == 401 and (await w.post(c, "login/link"))[0] == 401
    assert await w.mails() == []


async def test_opening_the_link_approves_nothing(w):
    c = await w.browser()
    await w.start(c)
    token = await w.token()
    for scanner in (await w.browser(), c):
        for path in ("/link", f"/link?{token}", f"/link#{token}"):
            assert (await scanner.get(path)).status == 200
        status, v = await w.post(scanner, "link/view", token=token)
        assert status == 200 and v["browser"] == "Chrome" and "number" not in v
    assert (await c.get("/api/link/answer")).status == 405
    assert await w.post(c, "login/status") == (200, {"waiting": True, "step": "email"})
    assert (await w.post(c, "link/answer", token=token))[1] == {"error": "answer_needed"}
    assert not await w.inside(c)
    # without our header (a form on another site) it is refused as well
    assert (await c.post("/api/link/answer", json={"token": token, "answer": "no"})).status == 403


async def test_yes_needs_the_number(w):
    c, phone = await w.browser(), await w.browser()
    _, r = await w.start(c)
    token = await w.token()
    assert await w.post(phone, "link/answer", token=token, answer="yes") == (401, {"error": "wrong_code"})
    assert not await w.inside(c)
    assert await w.post(phone, "link/answer", token=token, answer="yes", number=r["number"]) == (200, {"done": "yes"})      # one mistake is allowed
    assert (await w.post(c, "login/status"))[1] == {"signed_in": True}


async def test_two_wrong_numbers_end_it(w):
    c = await w.browser()
    _, r = await w.start(c)
    token = await w.token()
    await w.post(c, "link/answer", token=token, answer="yes", number=other(r["number"]))
    assert await w.post(c, "link/answer", token=token, answer="yes", number=other(r["number"])) == (401, {"error": "signin_expired"})
    assert (await w.post(c, "link/answer", token=token, answer="yes", number=r["number"]))[1] == {"error": "link_dead"}
    assert (await w.post(c, "login/status"))[0] == 401 and not await w.inside(c)


async def test_only_the_browser_that_started_gets_in(w):
    c, phone = await w.browser(), await w.browser()
    _, r = await w.start(c)
    await w.start(phone, email="b@two.test")                    # the phone has a sign-in of its own, for another account
    token = re.search(r"/link#(\S+)", next(m for m in await w.mails() if m["to"] == "a@one.test")["text"]).group(1)
    assert (await w.post(phone, "link/answer", token=token, answer="yes", number=r["number"]))[1] == {"done": "yes"}
    assert (await w.post(phone, "login/status"))[1] == {"waiting": True, "step": "email"} and not await w.inside(phone)
    nobody = await w.browser()
    assert (await w.post(nobody, "login/status"))[0] == 401 and not await w.inside(nobody)
    assert (await w.post(c, "login/status"))[1] == {"signed_in": True} and await w.inside(c)
    assert (await w.post(c, "login/status"))[0] == 401          # and only once


async def test_a_link_works_once(w):
    c = await w.browser()
    _, r = await w.start(c)
    token = await w.token()
    assert (await w.post(c, "link/answer", token=token, answer="yes", number=r["number"]))[0] == 200
    for answer in ("yes", "no"):
        assert await w.post(c, "link/answer", token=token, answer=answer, number=r["number"]) == (400, {"error": "link_dead"})
    assert (await w.post(c, "link/view", token=token))[0] == 400


async def test_a_link_and_an_approval_expire_after_ten_minutes(w):
    c = await w.browser()
    _, r = await w.start(c)
    token = await w.token()
    w.later(595)
    assert (await w.post(c, "link/view", token=token))[0] == 200
    w.later(10)
    assert await w.post(c, "link/answer", token=token, answer="yes", number=r["number"]) == (400, {"error": "link_dead"})
    assert (await w.post(c, "login/status"))[0] == 401
    _, r = await w.start(c)                                     # approved in time, collected too late
    await w.post(c, "link/answer", token=await w.token(), answer="yes", number=r["number"])
    w.later(601)
    assert (await w.post(c, "login/status"))[0] == 401 and not await w.inside(c)


async def test_no_blocks_logs_and_makes_a_ticket(w):
    owner = await w.enter(await w.browser())
    thief = await w.browser()
    _, r = await w.start(thief)
    token = await w.token()
    assert (await w.post(owner, "link/answer", token=token, answer="no"))[1] == {"done": "no"}
    assert await w.post(thief, "login/status") == (401, {"error": "signin_denied"})
    assert (await w.post(thief, "link/answer", token=token, answer="yes", number=r["number"]))[0] == 400
    assert (await w.post(thief, "login/code"))[0] == 401 and not await w.inside(thief)
    s = await (await owner.get("/api/state")).json()
    assert [(t["rule"], t["stage"], t["severity"], t["agent"]) for t in s["tickets"]] == [("signin_denied", "L3", "high", "Ontagio")]
    assert "login.denied" in w.actions() and "login.denied" in [a["action"] for a in s["audit"]]
    page = await (await owner.get("/static/link.js")).text()
    assert "Cambia tu contraseña ahora" in page and "Change your password now" in page


# --- six-digit code

async def test_code_by_mail(w):
    c = await w.browser()
    await w.start(c)
    link = await w.token()
    w.later(31)
    assert await w.post(c, "login/code") == (200, {"step": "code"})
    code = await w.code()
    assert (await w.post(c, "link/view", token=link))[0] == 400                 # the link stops working
    assert (await w.post(await w.browser(), "login/verify", code=code))[0] == 401        # wrong browser
    assert (await w.post(c, "login/verify", code=f"{code[:3]} {code[3:]}"))[1] == {"signed_in": True}
    assert (await w.post(c, "login/verify", code=code))[0] == 401               # reused


async def test_five_wrong_codes_and_expiry(w):
    c = await w.browser()
    await w.start(c)
    w.later(31)
    await w.post(c, "login/code")
    code = await w.code()
    bad = "000000" if code != "000000" else "111111"
    answers = [(await w.post(c, "login/verify", code=bad))[1]["error"] for _ in range(5)]
    assert answers == ["wrong_code"] * 4 + ["signin_expired"]
    assert (await w.post(c, "login/verify", code=code))[0] == 401 and not await w.inside(c)
    await w.start(c)
    w.later(31)
    await w.post(c, "login/code")
    code = await w.code()
    w.later(570)
    assert (await w.post(c, "login/verify", code=code))[0] == 401


async def test_a_new_code_does_not_give_new_tries(w):
    c = await w.browser()
    await w.start(c)
    w.later(31)
    await w.post(c, "login/code")
    for _ in range(4):
        await w.post(c, "login/verify", code="x")
    w.later(31)
    assert (await w.post(c, "login/code"))[0] == 200
    assert (await w.post(c, "login/verify", code="x"))[1] == {"error": "signin_expired"}


async def test_resends_are_limited_and_replace_the_old_link(w):
    c = await w.browser()
    _, r = await w.start(c)
    first = await w.token()
    assert await w.post(c, "login/link") == (429, {"error": "wait_a_little"})
    for _ in range(3):
        w.later(31)
        assert (await w.post(c, "login/link"))[0] == 200
    w.later(31)
    assert await w.post(c, "login/link") == (429, {"error": "too_many_mails"})
    assert len(await w.mails()) == 4
    assert (await w.post(c, "link/view", token=first))[0] == 400
    assert (await w.post(c, "link/answer", token=await w.token(), answer="yes", number=r["number"]))[0] == 200


async def test_mails_per_hour_and_wrong_codes_over_many_sign_ins(w):
    c = await w.browser()
    answers = [(await w.start(c))[0] for _ in range(signin.MAILS_PER_HOUR + 1)]
    assert answers == [200] * signin.MAILS_PER_HOUR + [429]
    b = await w.browser()
    for _ in range(signin.FAILS // 2):
        _, r = await w.start(b, email="b@two.test")
        for _ in range(2):
            await w.post(b, "link/answer", token=await w.token(), answer="yes", number="x")
    assert await w.start(b, email="b@two.test") == (429, {"error": "too_many"})


async def test_guessing_links_is_limited(w):
    c = await w.browser()
    answers = {(await w.post(c, "link/view", token=f"a.{n}"))[0] for n in range(30)}
    assert answers == {400} and (await w.post(c, "link/view", token="a.x"))[0] == 429


async def test_nothing_secret_is_stored_readable(w):
    c = await w.browser()
    _, r = await w.start(c)
    token = await w.token()
    w.later(31)
    await w.post(c, "login/code")
    code = await w.code()
    await w.post(c, "forgot", email="a@one.test")
    reset = await w.token()
    await w.post(c, "login/verify", code=code)
    cookies = [k.value for k in c.session.cookie_jar]
    assert len(cookies) == 2
    text = w.dump()
    for secret in (token[2:], reset[2:], code, *cookies):
        assert secret not in text
    assert auth.token_hash(r["number"]) not in text             # two digits need more than a plain hash


# --- authenticator app

def app_code(secret, ahead=0):
    return totp.code_at(secret, int(time.time() // 30) + ahead)


async def register_staff(w, c):
    setup = await w.setup_code()
    assert (await w.start(c, "s@staff.test"))[1] == {"step": "setup"}
    assert await w.post(c, "login/setup", code="wrong") == (401, {"error": "wrong_code"})
    _, r = await w.post(c, "login/setup", code=setup.lower())
    assert r["step"] == "enroll" and r["picture"].startswith("data:image/svg+xml")
    assert (await w.post(c, "login/verify", code="x"))[0] == 401
    _, done = await w.post(c, "login/verify", code=app_code(r["secret"], -1))
    assert done["signed_in"] and len(done["recovery"]) == 10
    return r["secret"], done["recovery"]


def test_totp_against_the_standard():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"                 # RFC 6238, appendix B
    for t, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (20000000000, "353130")):
        assert totp.match(secret, code, 0, t) == t // 30
        assert totp.match(secret, code, t // 30, t) is None and totp.match(secret, code, 0, t + 90) is None


async def test_staff_must_use_the_app_and_never_mail(w):
    c = await w.browser()
    secret, _ = await register_staff(w, c)
    assert await w.inside(c) and [k.key for k in c.session.cookie_jar] == ["ontagio_session"]          # no remembered device
    assert (await w.start(c, "s@staff.test"))[1] == {"step": "totp"}
    for step in ("link", "code"):
        assert await w.post(c, "login/" + step) == (400, {"error": "wrong_step"})
    await w.post(c, "forgot", email="s@staff.test")
    assert await w.mails() == []
    assert (await w.post(c, "account/totp-off", password=PW, code=app_code(secret)))[1] == {"error": "totp_required"}


async def test_app_code_works_once(w):
    c = await w.browser()
    secret, _ = await register_staff(w, c)
    await w.start(c, "s@staff.test")
    code = app_code(secret)
    assert (await w.post(c, "login/verify", code=code))[1] == {"signed_in": True}
    await w.start(c, "s@staff.test")
    assert await w.post(c, "login/verify", code=code) == (401, {"error": "wrong_code"})
    assert [(await w.post(c, "login/verify", code="000"))[1]["error"] for _ in range(4)] == ["wrong_code"] * 3 + ["signin_expired"]


async def test_recovery_codes_work_once_and_are_hashed(w):
    c = await w.browser()
    _, codes = await register_staff(w, c)
    assert not any(x in w.dump() or x.replace("-", "") in w.dump() for x in codes)
    await w.start(c, "s@staff.test")
    assert (await w.post(c, "login/verify", code=codes[0].lower()))[1] == {"signed_in": True}
    await w.start(c, "s@staff.test")
    assert (await w.post(c, "login/verify", code=codes[0]))[0] == 401
    assert (await w.post(c, "login/verify", code=codes[1]))[0] == 200 and "recovery.used" in w.actions()


async def test_setup_code_is_needed_and_expires(w):
    c = await w.browser()
    code = await w.setup_code()
    w.con.execute("UPDATE users SET setup_until=setup_until-%s", (timedelta(seconds=signin.SETUP_SECONDS + 1),))
    await w.start(c, "s@staff.test")
    assert (await w.post(c, "login/verify", code=code))[1] == {"error": "wrong_step"}
    assert (await w.post(c, "login/setup", code=code))[0] == 401


async def test_customer_can_switch_the_app_on_and_mail_stops_working(w):
    c = await w.enter(await w.browser())
    _, r = await w.post(c, "account/totp-start", password=PW)
    assert await w.post(c, "account/totp-confirm", password=PW, code="1") == (400, {"error": "wrong_code"})
    _, done = await w.post(c, "account/totp-confirm", password=PW, code=app_code(r["secret"], -1))
    assert len(done["recovery"]) == 10 and r["secret"] not in w.dump()
    d = await w.browser()
    sent = len(await w.mails())
    assert (await w.start(d))[1] == {"step": "totp"} and (await w.post(d, "login/code"))[0] == 400
    assert len(await w.mails()) == sent
    assert (await w.post(d, "login/verify", code=app_code(r["secret"])))[1] == {"signed_in": True}
    assert (await w.post(c, "account/totp-off", password=PW, code="123"))[0] == 400
    assert (await w.post(c, "account/totp-off", password=PW, code=done["recovery"][0]))[0] == 200
    assert not await w.inside(d) and (await w.start(d))[1]["step"] == "email"


# --- devices, password, e-mail

async def test_devices_are_remembered_for_30_days_and_can_be_removed(w):
    c = await w.enter(await w.browser())
    await w.post(c, "logout")
    sent = len(await w.mails())
    assert (await w.start(c))[1] == {"signed_in": True} and len(await w.mails()) == sent
    assert "step" in (await w.start(await w.browser()))[1]                      # another browser is asked
    assert "step" in (await w.start(c, "b@two.test"))[1]                        # and so is another account
    assert (await w.start(c, password="wrong"))[0] == 401                       # the password is always needed
    d = await w.enter(await w.browser())
    list_ = await (await d.get("/api/devices")).json()
    assert [x["here"] for x in list_].count(True) == 1 and len(list_) == 2 and list_[0]["browser"] == "Chrome"
    far = next(x["id"] for x in list_ if not x["here"])
    b = await w.enter(await w.browser(), "b@two.test")
    assert (await w.post(b, f"devices/{far}/remove"))[0] == 404                 # not somebody else's
    assert (await w.post(d, f"devices/{far}/remove"))[0] == 200
    assert not await w.inside(c) and "step" in (await w.start(c))[1]
    await w.post(d, "logout")
    w.later(30 * 86400 + 5)
    assert "step" in (await w.start(d))[1]


async def test_device_cookie_flags(w):
    c = await w.browser()
    _, r = await w.start(c)
    await w.post(c, "link/answer", token=await w.token(), answer="yes", number=r["number"])
    r = await c.post("/api/login/status", json={}, headers=H)
    cookie = next(v for v in r.headers.getall("Set-Cookie") if v.startswith("ontagio_device="))
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Max-Age=2592000" in cookie
    w.con.execute("DELETE FROM sessions")
    w.con.execute("DELETE FROM devices")
    safe = TestClient(TestServer(make_app(w.ctx, secure_cookie=True, background=False)))
    await safe.start_server()
    w.clients.append(safe)
    r = await safe.post("/api/login", json={"email": "a@one.test", "password": PW}, headers=H)
    assert all("Secure" in v for v in r.headers.getall("Set-Cookie"))


async def test_changing_the_password_forgets_devices(w):
    c, d = await w.enter(await w.browser()), await w.enter(await w.browser())
    assert await w.post(c, "account/password", password="wrong", new="another long one") == (400, {"error": "bad_password"})
    assert await w.post(c, "account/password", password=PW, new="short") == (400, {"error": "password_short"})
    assert (await w.post(c, "account/password", password=PW, new="another long one"))[0] == 200
    assert await w.inside(c) and not await w.inside(d) and await (await c.get("/api/devices")).json() == []
    assert (await w.start(d))[0] == 401 and "step" in (await w.start(d, password="another long one"))[1]
    assert "ha cambiado" in [m for m in await w.mails() if "contraseña" in m["subject"]][-1]["subject"]


async def test_changing_the_email_needs_the_new_mailbox_and_forgets_devices(w):
    c = await w.enter(await w.browser())
    assert (await w.post(c, "account/email", password=PW, email="x"))[1] == {"error": "bad_email"}
    assert (await w.post(c, "account/email", password="no", email="new@one.test"))[0] == 400
    await w.post(c, "account/email", password=PW, email="new@one.test")
    token = await w.token()
    assert (await w.mails())[-1]["to"] == "new@one.test"
    assert (await w.post(c, "link/view", token=token))[1] == {"kind": "e", "email": "new@one.test"} and await w.inside(c)
    assert (await w.post(c, "link/answer", token=token))[1] == {"done": "email"}
    assert (await w.mails())[-1]["to"] == "a@one.test"                          # the old address is told
    assert not await w.inside(c) and (await w.start(c))[0] == 401
    assert "step" in (await w.start(c, "new@one.test"))[1] and (await w.post(c, "link/answer", token=token))[0] == 400


async def test_password_reset_keeps_the_second_step(w):
    c = await w.enter(await w.browser())
    x = await w.browser()
    before = len(await w.mails())
    assert await w.post(x, "forgot", email="nobody@one.test") == await w.post(x, "forgot", email="a@one.test") == (200, {})
    assert len(await w.mails()) == before + 1
    token = await w.token()
    assert await w.post(x, "link/view", token=token) == (200, {"kind": "r"})
    assert await w.post(x, "link/answer", token=token, password="short") == (400, {"error": "password_short"})
    status, r = await w.post(x, "link/answer", token=token, password="a brand new one")
    assert (status, r) == (200, {"done": "password"}) and not await w.inside(x)
    assert not await w.inside(c)                                                # sessions and devices are gone
    assert (await w.start(c, password="a brand new one"))[1]["step"] == "email" and (await w.start(x, password="a brand new one"))[1]["step"] == "email"
    assert (await w.post(x, "link/answer", token=token, password="yet another one"))[0] == 400     # once
    await w.post(x, "forgot", email="a@one.test")
    token = await w.token()
    w.later(601)
    assert (await w.post(x, "link/answer", token=token, password="yet another one"))[0] == 400


async def test_reset_does_not_remove_the_app(w):
    c = await w.enter(await w.browser())
    _, r = await w.post(c, "account/totp-start", password=PW)
    await w.post(c, "account/totp-confirm", password=PW, code=app_code(r["secret"]))
    await w.post(c, "forgot", email="a@one.test")
    await w.post(c, "link/answer", token=await w.token(), password="a brand new one")
    assert (await w.start(c, password="a brand new one"))[1] == {"step": "totp"}


# --- local reset and the log

async def test_local_reset(w):
    c = await w.browser()
    secret, codes = await register_staff(w, c)
    u = await w.staff()
    async with w.db.door() as con:
        await signin.reset_second_factor(con, w.keys, u)
    assert not await w.inside(c) and (await w.start(c, "s@staff.test"))[1] == {"step": "setup"}
    assert (await w.post(c, "login/verify", code=codes[0]))[0] == 400
    assert w.actions().count("reset.local") == 1


async def test_the_log_cannot_be_changed(w):
    await w.enter(await w.browser())
    assert {"password.ok", "mail.sent", "login.approved", "login.ok"} <= set(w.actions())
    for table in ("auth_log", "audit"):
        for sql in (f"UPDATE {table} SET action='x'", f"DELETE FROM {table}"):
            with pytest.raises(Exception, match="append only"):
                w.con.execute(sql)
    n, bad = await w.check_log()
    assert n == len(w.actions()) and bad is None
    w.con.execute("SET session_replication_role=replica")       # somebody with the superuser's password
    w.con.execute("UPDATE auth_log SET ip='1.2.3.4' WHERE id=2")
    assert (await w.check_log())[1] == 2


async def test_address_behind_the_proxy(w):
    app = make_app(w.ctx, secure_cookie=True, background=False)
    c = TestClient(TestServer(app))
    await c.start_server()
    w.clients.append(c)
    await c.post("/api/login", json={"email": "a@one.test", "password": "x"}, headers=H | {"X-Forwarded-For": "6.6.6.6, 203.0.113.7"})
    assert w.con.execute("SELECT ip FROM auth_log ORDER BY id DESC LIMIT 1").fetchone()[0] == "203.0.113.7"
    plain = await w.browser()
    await plain.post("/api/login", json={"email": "a@one.test", "password": "x"}, headers=H | {"X-Forwarded-For": "6.6.6.6"})
    assert w.con.execute("SELECT ip FROM auth_log ORDER BY id DESC LIMIT 1").fetchone()[0] == "127.0.0.1"


# --- many at once: the limits hold when requests arrive together

async def test_parallel_wrong_numbers(w):
    c = await w.browser()
    _, r = await w.start(c)
    token = await w.token()
    rs = await asyncio.gather(*(w.post(c, "link/answer", token=token, answer="yes", number=other(r["number"])) for _ in range(8)))
    assert sorted(x[1]["error"] for x in rs) == ["link_dead"] * 6 + ["signin_expired", "wrong_code"]
    assert w.actions().count("second.failed") == 2


async def test_parallel_wrong_codes(w):
    c = await w.browser()
    await w.start(c)
    w.later(31)
    await w.post(c, "login/code")
    rs = await asyncio.gather(*(w.post(c, "login/verify", code="x") for _ in range(12)))
    assert sorted(x[1]["error"] for x in rs) == ["signin_expired"] * 8 + ["wrong_code"] * 4 and w.actions().count("second.failed") == 5


async def test_parallel_wrong_passwords(w):
    c = await w.browser()
    rs = await asyncio.gather(*(w.start(c, password="wrong") for _ in range(20)))
    assert sorted(x[0] for x in rs) == [401] * 8 + [429] * 12


async def test_one_link_in_parallel_works_once(w):
    c, x = await w.browser(), await w.browser()
    _, r = await w.start(c)
    token = await w.token()
    rs = await asyncio.gather(*(w.post(x, "link/answer", token=token, answer="yes", number=r["number"]) for _ in range(6)))
    assert sorted(s for s, _ in rs) == [200] + [400] * 5
    rs = await asyncio.gather(*(w.post(c, "login/status") for _ in range(6)))
    assert sorted(s for s, _ in rs) == [200] + [401] * 5 and w.con.execute("SELECT count(*) FROM sessions").fetchone()[0] == 1
    await w.post(x, "forgot", email="a@one.test")
    token = await w.token()
    rs = await asyncio.gather(*(w.post(x, "link/answer", token=token, password=f"a brand new one {n}") for n in range(5)))
    assert sorted(s for s, _ in rs) == [200] + [400] * 4


async def test_one_app_code_in_parallel_works_once(w):
    c = await w.browser()
    secret, codes = await register_staff(w, c)
    for code in (app_code(secret), codes[0]):
        browsers = [await w.browser() for _ in range(4)]
        for b in browsers:
            await w.start(b, "s@staff.test")
        rs = await asyncio.gather(*(w.post(b, "login/verify", code=code) for b in browsers))
        assert sorted(s for s, _ in rs) == [200] + [401] * 3
    assert (await w.check_log())[1] is None                     # the chain did not fork


async def test_nobody_enters_a_deactivated_account_or_company(w):
    c = await w.enter(await w.browser())
    for sql in ("UPDATE users SET deactivated_at={} WHERE email='a@one.test'", "UPDATE orgs SET deactivated_at={} WHERE slug='one'"):
        _, r = await w.start(await w.browser())
        d = w.clients[-1]
        token = await w.token()
        w.con.execute(sql.format("now()"))
        assert not await w.inside(c)
        assert (await w.start(c))[1] == {"error": "bad_login"}
        assert (await w.post(d, "login/status"))[0] == 401
        assert (await w.post(d, "link/answer", token=token, answer="yes", number=r["number"]))[1] == {"error": "link_dead"}
        sent = len(await w.mails())
        await w.post(c, "forgot", email="a@one.test")
        assert len(await w.mails()) == sent
        w.con.execute(sql.format("NULL"))
        assert await w.inside(c)


async def test_no_mail_when_the_transaction_fails(w):
    with pytest.raises(ZeroDivisionError):
        async with w.door.work() as con:
            await w.door.post(con, await w.staff(), "x@y.test", "code", "es", code="1", browser="", device="", time="")
            raise ZeroDivisionError
    assert await w.mails() == [] and "mail.sent" not in w.actions()
