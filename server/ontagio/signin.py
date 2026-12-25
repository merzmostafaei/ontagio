"""Sign-in in two steps.

Staff accounts (staff, operator, admin): authenticator app, always; never e-mail and never a remembered device.
Customers: "Is this you?" by e-mail, or a 6-digit code by e-mail, or an authenticator app once they switch it on; from then
on e-mail no longer signs them in. An approved browser is remembered for 30 days.

Each of the two apps, the customer's console and the staff app, has its own SignIn. An account of the other app is treated as if it did
not exist, and a session or a sign-in in progress counts only in the app that began it.

A sign-in in progress is a row in `challenges`, tied to one browser by a cookie. Answering the e-mail only marks the row;
the session is given to the browser that holds the cookie, and to no other.
"""
import asyncio
import contextlib
import logging
import re
import secrets
from zoneinfo import ZoneInfo

from . import auth, authlog, rules, texts, totp
from .db import ago, audit, lock_org, now, one, rows
from .errors import Refused

log = logging.getLogger("ontagio")
STAFF = auth.STAFF
LIVE = 600                      # seconds that a link, a code or a sign-in in progress is good for
WRONG_NUMBERS = 1               # one mistake is allowed; the second ends the sign-in
WRONG_CODES = 5                 # the fifth mistake ends it
SENDS = 4                       # messages per sign-in: the first and three more
SEND_GAP = 30                   # seconds between two of them
MAILS_PER_HOUR = 10             # per account
RESETS_PER_HOUR = 3             # anybody can ask for these, so they do not use up the messages above
FAILS = 10                      # wrong second factors per account in ten minutes, over all sign-ins
FAILS_PER_DAY = 30              # and in a day; reaching it opens a ticket. Both need the right password first
NET_LIMIT = 24                  # wrong passwords from one IPv6 /48 in ten minutes; one customer line often has a whole one
ACCOUNT_LIMIT = 100             # wrong passwords per account in ten minutes, from all addresses together
DEVICE_SECONDS = 30 * 86400
SETUP_SECONDS = 24 * 3600
INVITE_SECONDS = 24 * 3600
TICKET_GAPS = (0, 5, 15, 30, 60, 120, 120)         # seconds before each try to open a ticket in a busy company
OPEN_SECONDS = 7 * 86400        # so long an invited person can still join with "I forgot my password"; then the invitation ends (people.tick)
_EMAIL = re.compile(r"[^@\s,;<>\"]{1,64}@[^@\s,;<>\"]{1,190}")


def describe(ua):
    """Browser and device in fixed words. The browser's own text never reaches an e-mail."""
    ua = (ua or "")[:500]
    browser = next((n for k, n in (("Edg", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari")) if k in ua), "?")
    device = next((n for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Mac OS", "Mac"), ("CrOS", "ChromeOS"),
                                  ("Linux", "Linux")) if k in ua), "?")
    return browser, device


def valid_email(text):
    text = str(text).strip().lower()
    if not _EMAIL.fullmatch(text):
        raise Refused("bad_email")
    return text


async def setup_code(con, keys, user):
    """Printed by the local commands. A staff account needs it to register its authenticator app."""
    code = totp.random_code()
    await con.execute("UPDATE users SET setup=%s,setup_until=%s WHERE id=%s", (keys.mac("setup", code), ago(-SETUP_SECONDS), user["id"]))
    return totp.show(code)


async def forget(con, user_id, keep=None):
    """All remembered devices and all sessions except `keep`, and every sign-in in progress."""
    await con.execute("DELETE FROM sessions WHERE user_id=%s AND token<>%s", (user_id, keep or ""))
    await con.execute("UPDATE sessions SET device_id=NULL WHERE user_id=%s", (user_id,))
    await con.execute("DELETE FROM devices WHERE user_id=%s", (user_id,))
    await con.execute("UPDATE challenges SET status='dead' WHERE user_id=%s AND status IN ('waiting','approved')", (user_id,))
    await con.execute("UPDATE mail_links SET used=now() WHERE user_id=%s AND used IS NULL", (user_id,))
    await con.execute("UPDATE mcp_tokens SET revoked=now() WHERE user_id=%s AND revoked IS NULL", (user_id,))      # the keys of their AI


async def reset_second_factor(con, keys, user):
    await con.execute("UPDATE users SET totp='',totp_new='',totp_step=0,setup='',setup_until=NULL WHERE id=%s", (user["id"],))
    await con.execute("DELETE FROM recovery_codes WHERE user_id=%s", (user["id"],))
    await forget(con, user["id"])
    await authlog.write(con, keys, user, "reset.local")
    await audit(con, user["org_id"], "local", "second_factor.reset", f"user:{user['id']}")


# An account that may be used. Its lock: everything about one person's sign-in happens one after the other. It must be
# FOR NO KEY UPDATE: every log line refers to the person (KEY SHARE), and FOR UPDATE would make the two wait for each other.
ACTIVE = "SELECT u.* FROM users u JOIN orgs o ON o.id=u.org_id WHERE u.deactivated_at IS NULL AND o.deactivated_at IS NULL AND "


async def user_by_email(con, email):
    return await one(con, ACTIVE + "u.email=%s", (email,))


async def locked_user(con, user_id):
    return await one(con, ACTIVE + "u.id=%s FOR NO KEY UPDATE OF u", (user_id,))


async def still_open(con, org):
    """Takes the company's lock. It may have been deactivated meanwhile, and then it gets no new tickets."""
    await lock_org(con, org)
    return await one(con, "SELECT 1 FROM orgs WHERE id=%s AND deactivated_at IS NULL", (org,))


class SignIn:
    """Order of the locks, always: the person's row, then sign-ins in progress, links and devices, then 7004, then the log
    (7003). After the log nothing else is locked; the references to a person and a company share their locks.
    The company's lock (7002) is never asked for while holding any of these. people.py takes it before all of them."""
    def __init__(self, db, keys, mailer, base_url, timezone="Europe/Madrid", app="console"):
        self.app = app
        self.db, self.keys, self.mailer = db, keys, mailer
        self.base, self.zone = base_url.rstrip("/"), ZoneInfo(timezone)
        self.throttle = auth.Throttle()
        self.links = auth.Throttle(limit=30)
        self.sending, self.tickets, self.closing = set(), set(), asyncio.Event()

    def ours(self, user):
        return (user["role"] in STAFF) == (self.app == "staff")

    # --- helpers
    @contextlib.asynccontextmanager
    async def work(self, company=None, ending=False, who=None):
        """One transaction. Messages leave only after it is saved. company: also takes the lock of that company (db.company_door; there also ending, who)."""
        letters, guessed = [], []
        try:
            async with self.db.company_door(company, ending, who) if company else self.db.door() as con:
                con.outbox, con.guessed = letters, guessed
                yield con
        except Refused as exc:
            if exc.keep:                    # the counted failure is saved, and with it the reason for a ticket
                for user in guessed:
                    self.tickets.add(self.background(self._guessing(user)))
            raise
        for to, subject, text in letters:
            self.background(self.send(to, subject, text))

    def background(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.sending.add(task)
        task.add_done_callback(self.sending.discard)
        task.add_done_callback(self.tickets.discard)
        return task

    async def drain(self):
        while self.sending:
            await asyncio.gather(*self.sending, return_exceptions=True)

    async def close(self, seconds=10):
        """The end of the program. A ticket that waits for a busy company gets one more try now; what is not opened by then is named in the log."""
        self.closing.set()
        if self.tickets:
            _, late = await asyncio.wait(self.tickets, timeout=seconds)
            for t in late:
                t.cancel()
        await self.drain()

    async def send(self, to, subject, text):
        try:
            await asyncio.to_thread(self.mailer.send, to, subject, text)
        except Exception as exc:
            log.error("e-mail not sent: %s", type(exc).__name__)

    async def note(self, con, user, action, ip="", **details):
        await authlog.write(con, self.keys, user, action, ip, **details)

    def clock(self, ts=None):
        return (ts or now()).astimezone(self.zone).strftime("%d/%m/%Y %H:%M (%Z)")

    async def post(self, con, user, to, kind, lang, **values):
        subject, text = texts.mail(kind, lang, **values)
        await self.note(con, user, "mail.sent", kind=kind)
        con.outbox.append((to, subject, text))

    async def mails_left(self, con, user):
        return await authlog.mails(con, user["id"], False) < MAILS_PER_HOUR

    async def check_fails(self, con, user):
        if await authlog.failures(con, user["id"], 600) >= FAILS or await authlog.failures(con, user["id"], 86400) >= FAILS_PER_DAY:
            raise Refused("too_many", 429)

    async def failed(self, con, user, ip, method):
        """Writes down a wrong second factor. The caller refuses with keep=True."""
        await self.note(con, user, "second.failed", ip, method=method)
        if await authlog.failures(con, user["id"], 86400) >= FAILS_PER_DAY:
            con.guessed.append(user)

    async def _guessing(self, user):
        """One ticket per person and day: somebody has the password and is trying codes."""
        await self.ticket(user, "second_factor_guessing", f"{user['id']}:{now():%Y-%m-%d}", FAILS_PER_DAY, once=True)

    async def ticket(self, user, rule, key, count, once=False):
        """In the background: whoever caused it already has an answer, and the sign-in log its line. A busy company is asked again for some minutes."""
        org, error = user["org_id"], "stopped"
        try:
            for gap in TICKET_GAPS:
                try:
                    await asyncio.wait_for(self.closing.wait(), gap)
                except TimeoutError:
                    pass
                last = self.closing.is_set()
                try:
                    async with self.db.tenant(org) as con:
                        if await still_open(con, org) and not (once and await one(con, "SELECT 1 FROM tickets WHERE org_id=%s AND dedupe=%s", (org, f"{rule}:0:{key}"))):
                            await rules.raise_ticket(con, org, None, rule, key, "high", now(), count, {"service": "ontagio", "user_id": user["id"]})
                    error = None
                    return
                except Exception as exc:
                    error = type(exc).__name__
                    if last:
                        return
        finally:
            if error:           # never the person: the sign-in log knows who it was
                log.error("company %s: the ticket %s was not opened (%s); the sign-in log has the line", org, rule, error)

    async def password_ok(self, user, password, limits):
        """For a signed-in user who confirms with the password, and for the first step. limits: {counter: most failures}"""
        if any(self.throttle.blocked(k, most) for k, most in limits.items()):
            raise Refused("too_many", 429)
        tries = [(k, self.throttle.attempt(k)) for k in limits]
        if not await asyncio.to_thread(auth.check_password, str(password)[:500], user["pw"] if user else None):
            return False
        for t in tries:
            self.throttle.forgive(*t)
        return True

    # --- step one: the password
    async def login(self, body, ip, ua, device_token):
        email, lang = str(body.get("email", "")).strip().lower()[:254], "en" if body.get("lang") == "en" else "es"
        async with self.work() as con:
            found = await user_by_email(con, email)
            seen = found if found and self.ours(found) else None            # the same work, limits and answer as for an unknown address
            known = device_token and await one(con, "SELECT d.id FROM devices d JOIN users u ON u.id=d.user_id WHERE d.token=%s AND d.expires>now() AND u.email=%s AND u.deactivated_at IS NULL",
                                               (auth.token_hash(device_token), email))
        # A stranger's wrong tries must not lock out the owner: they count for the stranger's address, and only in great
        # numbers for the account. A browser that this account already approved has a counter of its own.
        limits = {f"device:{known['id']}": 8} if known else {f"ip:{auth.network(ip)}": 8, f"net:{auth.network(ip, 48)}": NET_LIMIT, f"account:{email}": ACCOUNT_LIMIT}
        if not await self.password_ok(seen, body.get("password", ""), limits):
            self.background(self._login_failed(found, ip))           # afterwards, so that the time tells nothing
            raise Refused("bad_login", 401)
        browser, device = describe(ua)
        async with self.work() as con:
            u = await locked_user(con, seen["id"])
            if not u or u["pw"] != seen["pw"] or not self.ours(u):              # changed while the password was being checked
                raise Refused("bad_login", 401)
            staff = u["role"] in STAFF
            if not staff and device_token:
                d = await one(con, "UPDATE devices SET last_used=now() WHERE user_id=%s AND token=%s AND expires>now() RETURNING id",
                              (u["id"], auth.token_hash(device_token)))
                if d:
                    return {"session": await self.session(con, u, ip, "device", d["id"])}
            await self.check_fails(con, u)                  # not for a remembered device: it has no code to guess
            method = "totp" if u["totp"] else "setup" if staff else "email"
            number, token = f"{secrets.randbelow(90) + 10}", secrets.token_urlsafe(32)
            if method == "email" and not await self.mails_left(con, u):
                raise Refused("too_many_mails", 429)
            await con.execute("UPDATE users SET lang=%s WHERE id=%s", (lang, u["id"]))
            await con.execute("DELETE FROM challenges WHERE user_id=%s AND expires<%s", (u["id"], ago(86400)))
            c = await one(con, "INSERT INTO challenges(org_id,browser_token,user_id,method,status,expires,number,browser,device,lang,app) "
                          "VALUES(%s,%s,%s,%s,'waiting',%s,%s,%s,%s,%s,%s) RETURNING *",
                          (u["org_id"], auth.token_hash(token), u["id"], method, ago(-LIVE), self.keys.mac("number", number) if method == "email" else "",
                           browser, device, lang, self.app))
            await self.note(con, u, "password.ok", ip, method=method)
            out = {"pending": token, "step": method}
            if method == "email":
                await self.send_link(con, c, u)
                out["number"] = number
            return out

    async def _login_failed(self, user, ip):
        try:
            async with self.work() as con:
                await self.note(con, user, "login.failed", ip, **({"app": self.app} if user and not self.ours(user) else {}))
                if user:
                    await audit(con, user["org_id"], user["id"], "login.failed", "session")
        except Exception:
            log.exception("a failed sign-in was not written down")

    async def session(self, con, u, ip, how, device_id=None):
        token = await auth.new_session(con, u, device_id, self.app)
        await self.note(con, u, "login.ok", ip, how=how)
        await audit(con, u["org_id"], u["id"], "login", "session")
        return token

    # --- step two, in the browser that started
    async def challenge(self, con, pending):
        """The sign-in of this browser and its person, both locked."""
        h = auth.token_hash(pending or "")
        found = pending and await one(con, "SELECT user_id FROM challenges WHERE browser_token=%s AND app=%s", (h, self.app))
        u = found and await locked_user(con, found["user_id"])
        c = u and await one(con, "SELECT * FROM challenges WHERE browser_token=%s FOR UPDATE", (h,))
        if not c or c["status"] in ("dead", "done") or c["expires"] < now() or not self.ours(u):
            raise Refused("signin_expired", 401)
        if c["status"] == "denied":
            raise Refused("signin_denied", 401)
        return c, u

    async def finish(self, con, c, u, ip, how):
        """Once per sign-in: gives the session, and remembers a customer's browser."""
        if not (await con.execute("UPDATE challenges SET status='done',link=NULL,code='',secret='' WHERE id=%s AND status IN ('waiting','approved')", (c["id"],))).rowcount:
            raise Refused("signin_expired", 401)
        out, device_id = {}, None
        if u["role"] not in STAFF:
            out["device"] = secrets.token_urlsafe(32)
            device_id = (await one(con, "INSERT INTO devices(org_id,user_id,token,browser,device,expires) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id",
                                   (u["org_id"], u["id"], auth.token_hash(out["device"]), c["browser"], c["device"], ago(-DEVICE_SECONDS))))["id"]
        out["session"] = await self.session(con, u, ip, how, device_id)
        return out

    async def status(self, pending, ip):
        async with self.work() as con:
            c, u = await self.challenge(con, pending)
            if c["status"] != "approved":
                return {"waiting": True, "step": c["method"]}
            return await self.finish(con, c, u, ip, "email")

    async def send_link(self, con, c, u):
        """A new link each time; the one before stops working."""
        token = secrets.token_urlsafe(32)
        await con.execute("UPDATE challenges SET method='email',link=%s,code='',sends=sends+1,last_send=now() WHERE id=%s", (auth.token_hash(token), c["id"]))
        await self.post(con, u, u["email"], "approve", c["lang"], browser=c["browser"], device=c["device"], time=self.clock(c["created"]), link=f"{self.base}/link#a.{token}")

    async def resend(self, pending, kind):
        async with self.work() as con:
            c, u = await self.challenge(con, pending)
            if c["method"] not in ("email", "code") or c["status"] != "waiting" or u["role"] in STAFF or u["totp"]:
                raise Refused("wrong_step")
            if c["sends"] >= SENDS or not await self.mails_left(con, u):
                raise Refused("too_many_mails", 429)
            if c["last_send"] and c["last_send"] > ago(SEND_GAP):
                raise Refused("wait_a_little", 429)
            if kind == "code":
                code = f"{secrets.randbelow(1000000):06d}"
                # `wrong` starts again only when the method changes, and never for a new code: five tries in all.
                await con.execute("UPDATE challenges SET wrong=CASE method WHEN 'code' THEN wrong ELSE 0 END,method='code',link=NULL,code=%s,sends=sends+1,last_send=now() WHERE id=%s",
                                  (self.keys.mac("code", code), c["id"]))
                await self.post(con, u, u["email"], "code", c["lang"], code=code, browser=c["browser"], device=c["device"], time=self.clock(c["created"]))
            elif c["method"] == "email":
                await self.send_link(con, c, u)
            else:
                raise Refused("wrong_step")
            return {"step": kind}

    async def wrong(self, con, c, u, ip, limit):
        """Counts it. The count is saved although the answer is no."""
        n = c["wrong"] + 1
        await con.execute("UPDATE challenges SET wrong=%s,status=%s WHERE id=%s", (n, "dead" if n >= limit else c["status"], c["id"]))
        await self.failed(con, u, ip, c["method"])
        raise Refused("signin_expired" if n >= limit else "wrong_code", 401, keep=True)

    async def verify(self, pending, body, ip):
        """The code from the e-mail, the app or the recovery list."""
        code = re.sub(r"\s", "", str(body.get("code", "")))[:40]
        async with self.work() as con:
            c, u = await self.challenge(con, pending)
            await self.check_fails(con, u)
            if c["method"] == "code":
                if not self.keys.same("code", code, c["code"]):
                    await self.wrong(con, c, u, ip, WRONG_CODES)
                return await self.finish(con, c, u, ip, "code")
            if c["method"] == "totp":
                how = await self.use_code(con, u, code)
                if not how:
                    await self.wrong(con, c, u, ip, WRONG_CODES)
                return await self.finish(con, c, u, ip, how)
            if c["method"] == "enroll":
                if u["totp"] or not u["setup"]:             # another browser used this setup code first
                    raise Refused("signin_expired", 401)
                step = totp.match(self.keys.open(c["secret"], u["id"]), code, 0)
                if step is None:
                    await self.wrong(con, c, u, ip, WRONG_CODES)
                await con.execute("UPDATE users SET totp=%s,totp_step=%s,setup='',setup_until=NULL WHERE id=%s", (c["secret"], step, u["id"]))
                await con.execute("UPDATE challenges SET status='dead' WHERE user_id=%s AND id<>%s AND status IN ('waiting','approved')", (u["id"], c["id"]))
                await self.note(con, u, "totp.on", ip)
                return await self.finish(con, c, u, ip, "totp") | {"recovery": await self.new_recovery(con, u)}
            raise Refused("wrong_step")

    async def setup(self, pending, body, ip):
        async with self.work() as con:
            c, u = await self.challenge(con, pending)
            await self.check_fails(con, u)
            if c["method"] != "setup":
                raise Refused("wrong_step")
            if not u["setup_until"] or u["setup_until"] < now() or not self.keys.same("setup", totp.clean(body.get("code", "")), u["setup"]):
                await self.wrong(con, c, u, ip, WRONG_CODES)
            secret = totp.new_secret()
            await con.execute("UPDATE challenges SET method='enroll',secret=%s,wrong=0 WHERE id=%s", (self.keys.seal(secret, u["id"]), c["id"]))
            return {"step": "enroll", "secret": secret, "picture": totp.picture(secret, u["email"])}

    # --- authenticator and recovery codes
    async def use_code(self, con, u, code):
        """'totp', 'recovery' or None. A code from either list works once."""
        if not u["totp"]:
            return None
        if re.fullmatch(r"[0-9]{6}", code):
            step = totp.match(self.keys.open(u["totp"], u["id"]), code, u["totp_step"])
            if step is None:
                return None
            done = (await con.execute("UPDATE users SET totp_step=%s WHERE id=%s AND totp_step<%s", (step, u["id"], step))).rowcount
            return "totp" if done else None
        done = (await con.execute("UPDATE recovery_codes SET used=now() WHERE user_id=%s AND code=%s AND used IS NULL",
                                  (u["id"], self.keys.mac("recovery", totp.clean(code))))).rowcount
        if done:
            await self.note(con, u, "recovery.used")
        return "recovery" if done else None

    async def new_recovery(self, con, u):
        codes = [totp.random_code() for _ in range(10)]
        await con.execute("DELETE FROM recovery_codes WHERE user_id=%s", (u["id"],))
        for c in codes:
            await con.execute("INSERT INTO recovery_codes(org_id,user_id,code) VALUES(%s,%s,%s)", (u["org_id"], u["id"], self.keys.mac("recovery", c)))
        return [totp.show(c) for c in codes]

    # --- links from e-mails. Looking changes nothing; only a sent form does.
    async def find_link(self, con, token, ip):
        """(kind, row, person). The person's row is locked first, then the link's."""
        ip = auth.network(ip)
        if self.links.blocked(ip):
            raise Refused("too_many", 429)
        kind, _, secret = str(token)[:200].partition(".")
        find = {"a": "SELECT * FROM challenges WHERE link=%s AND method='email' AND status='waiting' AND expires>now()"}
        find |= {k: f"SELECT * FROM mail_links WHERE token=%s AND kind='{k}' AND used IS NULL AND expires>now()" for k in "rei"}
        h = auth.token_hash(secret)
        row = await one(con, find[kind], (h,)) if kind in find else None
        u = row and await locked_user(con, row["user_id"])
        row = u and await one(con, find[kind] + " FOR UPDATE", (h,))
        if not row or not self.ours(u):
            self.links.attempt(ip)
            raise Refused("link_dead")
        return kind, row, u

    async def view_link(self, token, ip):
        async with self.work() as con:
            kind, row, u = await self.find_link(con, token, ip)
            org = await one(con, "SELECT name FROM orgs WHERE id=%s", (u["org_id"],))
        if kind == "a":
            return {"kind": kind, "browser": row["browser"], "device": row["device"], "created": row["created"]}
        return {"kind": kind} | ({"email": row["data"]} if kind == "e" else {"email": u["email"], "org": org["name"]} if kind == "i" else {})

    async def answer_link(self, body, ip):
        token = body.get("token", "")
        if str(token).startswith(("r.", "i.")):
            async with self.work() as con:                  # a dead link gets its answer before any costly work
                await self.find_link(con, token, ip)
            pw = await asyncio.to_thread(new_hash, body.get("password", ""))
        async with self.work() as con:
            kind, row, u = await self.find_link(con, token, ip)
            if kind == "a":
                out = await self.answer_approval(con, row, u, body, ip)
            elif kind == "e":
                out = await self.confirm_email(con, row, u, ip)
            else:
                await self.use_mail_link(con, row)
                await self.set_password(con, u, pw, ip, "password.reset" if kind == "r" else "account.joined")
                out = {"done": "password" if kind == "r" else "joined"}
        if out == {"done": "no"}:
            self.tickets.add(self.background(self.ticket(u, "signin_denied", str(u["id"]), 1)))          # the denial is saved: that is the answer
        return out

    async def answer_approval(self, con, c, u, body, ip):
        if body.get("answer") == "no":
            await con.execute("UPDATE challenges SET status='denied',link=NULL WHERE id=%s", (c["id"],))
            await con.execute("UPDATE challenges SET status='dead' WHERE user_id=%s AND status IN ('waiting','approved')", (u["id"],))
            await self.note(con, u, "login.denied", ip, browser=c["browser"], device=c["device"])
            await audit(con, u["org_id"], u["id"], "login.denied", "session")
            return {"done": "no"}
        if body.get("answer") != "yes":
            raise Refused("answer_needed")
        await self.check_fails(con, u)
        if not self.keys.same("number", str(body.get("number", "")).strip()[:10], c["number"]):
            await self.wrong(con, c, u, ip, WRONG_NUMBERS + 1)
        await con.execute("UPDATE challenges SET status='approved',link=NULL,number='' WHERE id=%s", (c["id"],))
        await self.note(con, u, "login.approved", ip)
        return {"done": "yes"}

    async def use_mail_link(self, con, row):
        if not (await con.execute("UPDATE mail_links SET used=now() WHERE id=%s AND used IS NULL", (row["id"],))).rowcount:
            raise Refused("link_dead")

    async def mail_link(self, con, kind, u, to, mail, lang, data="", seconds=LIVE):
        token = secrets.token_urlsafe(32)
        await con.execute("DELETE FROM mail_links WHERE user_id=%s AND expires<%s", (u["id"], ago(86400)))
        await con.execute("UPDATE mail_links SET used=now() WHERE user_id=%s AND kind=%s AND used IS NULL", (u["id"], kind))
        await con.execute("INSERT INTO mail_links(org_id,kind,token,user_id,data,expires) VALUES(%s,%s,%s,%s,%s,%s)",
                          (u["org_id"], kind, auth.token_hash(token), u["id"], data, ago(-seconds)))
        await self.post(con, u, to, mail, lang, link=f"{self.base}/link#{kind}.{token}")

    # --- password and e-mail
    async def forgot(self, body, ip):
        """Always the same answer at the same speed: the work happens afterwards. Staff accounts have no reset by e-mail:
        that is a local command."""
        key = f"forgot:{auth.network(ip)}"
        if self.throttle.blocked(key):
            raise Refused("too_many", 429)
        self.throttle.attempt(key)
        self.background(self._forgot(str(body.get("email", "")).strip().lower()[:254], "en" if body.get("lang") == "en" else "es", ip))
        return {}

    async def _forgot(self, email, lang, ip):
        try:
            async with self.work() as con:
                found = await user_by_email(con, email)
                u = found and await locked_user(con, found["id"])
                if u and u["role"] not in STAFF and (u["joined_at"] or u["created"] > ago(OPEN_SECONDS)) and await authlog.mails(con, u["id"], True) < RESETS_PER_HOUR:
                    await self.note(con, u, "password.reset_asked", ip)
                    await self.mail_link(con, "r", u, u["email"], "reset", lang)
        except Exception:
            log.exception("password reset failed")

    async def set_password(self, con, u, pw, ip, action, keep=None):
        await con.execute("UPDATE users SET pw=%s,joined_at=COALESCE(joined_at,now()) WHERE id=%s", (pw, u["id"]))
        await forget(con, u["id"], keep)
        # Wrong codes of whoever knew the old password no longer count. With an app not after a reset by e-mail, and only once a
        # day after a change: a thief with the mailbox, or with an open session and the password, would get new guesses each time.
        restart = not u["totp"] or action == "password.changed" and not await authlog.restarted(con, u["id"], 86400)
        await self.note(con, u, action, ip, restart=restart)
        await audit(con, u["org_id"], u["id"], action, "account")
        if action != "account.joined":
            await self.post(con, u, u["email"], "password_changed", u["lang"], time=self.clock())

    async def confirm(self, me, body, ip):
        """Checks the password of a signed-in person; the hash is what must still be there when the change is made."""
        async with self.work() as con:
            u = await one(con, ACTIVE + "u.id=%s", (me["id"],))
        if not await self.password_ok(u, body.get("password", ""), {f"confirm:{me['id']}": 8}):
            async with self.work() as con:
                await self.note(con, me, "confirm.failed", ip)
            raise Refused("bad_password")
        return u["pw"]

    async def still(self, con, me, pw):
        u = await locked_user(con, me["id"])
        if not u or u["pw"] != pw:
            raise Refused("bad_password")
        return u

    async def confirm_code(self, con, u, body, ip):
        await self.check_fails(con, u)
        if not await self.use_code(con, u, re.sub(r"\s", "", str(body.get("code", "")))[:40]):
            await self.failed(con, u, ip, "confirm")
            raise Refused("wrong_code", keep=True)

    async def confirm_email(self, con, row, u, ip):
        await con.execute("SELECT pg_advisory_xact_lock(7004)")
        if await one(con, "SELECT 1 FROM users WHERE email=%s AND deactivated_at IS NULL", (row["data"],)):
            raise Refused("email_taken")
        await self.use_mail_link(con, row)
        await con.execute("UPDATE users SET email=%s WHERE id=%s", (row["data"], u["id"]))
        await forget(con, u["id"])
        await self.note(con, u, "email.changed", ip)
        await audit(con, u["org_id"], u["id"], "email.changed", "account")
        await self.post(con, u, u["email"], "email_changed", u["lang"], time=self.clock())
        return {"done": "email"}

    # --- the signed-in user's own page
    async def account(self, me, action, body, ip, keep):
        if action not in ("password", "email", "totp-start", "totp-confirm", "totp-off", "recovery"):
            raise LookupError
        pw = await self.confirm(me, body, ip)
        if action == "password":
            new = await asyncio.to_thread(new_hash, body.get("new", ""))
        if action == "email":
            address = valid_email(body.get("email", ""))
        async with self.work() as con:
            u = await self.still(con, me, pw)
            if action == "password":
                await self.set_password(con, u, new, ip, "password.changed", keep)
                return {}
            if action == "email":
                if u["totp"]:
                    await self.confirm_code(con, u, body, ip)
                if not await self.mails_left(con, u):
                    raise Refused("too_many_mails", 429)
                await self.mail_link(con, "e", u, address, "new_email", u["lang"], address)
                return {}
            if action == "totp-start":
                if u["totp"]:
                    raise Refused("totp_is_on")
                secret = totp.new_secret()
                await con.execute("UPDATE users SET totp_new=%s WHERE id=%s", (self.keys.seal(secret, u["id"]), u["id"]))
                return {"secret": secret, "picture": totp.picture(secret, u["email"])}
            if action == "totp-confirm":
                if not u["totp_new"]:
                    raise Refused("wrong_step")
                await self.check_fails(con, u)
                step = totp.match(self.keys.open(u["totp_new"], u["id"]), re.sub(r"\s", "", str(body.get("code", ""))), 0)
                if step is None:
                    await self.failed(con, u, ip, "enroll")
                    raise Refused("wrong_code", keep=True)
                await con.execute("UPDATE users SET totp=totp_new,totp_new='',totp_step=%s WHERE id=%s", (step, u["id"]))
                await forget(con, u["id"], keep)            # those devices were approved with a weaker factor
                await self.note(con, u, "totp.on", ip)
                await audit(con, u["org_id"], u["id"], "totp.on", "account")
                return {"recovery": await self.new_recovery(con, u)}
            if action == "totp-off":
                if u["role"] in STAFF:
                    raise Refused("totp_required")
                await self.confirm_code(con, u, body, ip)
                await con.execute("UPDATE users SET totp='',totp_step=0 WHERE id=%s", (u["id"],))
                await con.execute("DELETE FROM recovery_codes WHERE user_id=%s", (u["id"],))
                await forget(con, u["id"], keep)
                await self.note(con, u, "totp.off", ip)
                await audit(con, u["org_id"], u["id"], "totp.off", "account")
                return {}
            await self.confirm_code(con, u, body, ip)
            await self.note(con, u, "recovery.new", ip)
            return {"recovery": await self.new_recovery(con, u)}

    async def devices(self, me, session_hash):
        async with self.db.door() as con:
            return await rows(con, "SELECT d.id,d.browser,d.device,d.created,d.last_used,d.expires,EXISTS(SELECT 1 FROM sessions s WHERE s.token=%s AND s.device_id=d.id) AS here "
                              "FROM devices d WHERE d.user_id=%s AND d.expires>now() ORDER BY d.last_used DESC,d.id DESC", (session_hash, me["id"]))

    async def remove_device(self, me, device_id, ip):
        """Also signs that browser out."""
        async with self.work() as con:
            await locked_user(con, me["id"])
            await con.execute("DELETE FROM sessions WHERE device_id=%s AND user_id=%s", (device_id, me["id"]))
            if not (await con.execute("DELETE FROM devices WHERE id=%s AND user_id=%s", (device_id, me["id"]))).rowcount:
                raise LookupError
            await self.note(con, me, "device.removed", ip)
        return {}


def new_hash(password):
    try:
        return auth.hash_password(str(password)[:500])
    except ValueError:
        raise Refused("password_short") from None
