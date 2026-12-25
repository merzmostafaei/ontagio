"""Sign-in in two steps.

Staff accounts (staff, operator, admin): authenticator app, always; never e-mail and never a remembered device.
Customers: "Is this you?" by e-mail, or a 6-digit code by e-mail, or an authenticator app once they switch it on; from then
on e-mail no longer signs them in. An approved browser is remembered for 30 days.

A sign-in in progress is a row in `challenges`, tied to one browser by a cookie. Answering the e-mail only marks the row;
the session is given to the browser that holds the cookie, and to no other.
"""
import asyncio
import logging
import re
import secrets
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import auth, authlog, rules, texts, totp
from .db import audit, transaction
from .errors import Refused

log = logging.getLogger("ontagio")
STAFF = ("staff", "operator", "admin")
LIVE = 600                      # seconds that a link, a code or a sign-in in progress is good for
WRONG_NUMBERS = 1               # one mistake is allowed; the second ends the sign-in
WRONG_CODES = 5                 # the fifth mistake ends it
SENDS = 4                       # messages per sign-in: the first and three more
SEND_GAP = 30                   # seconds between two of them
MAILS_PER_HOUR = 10             # per account
FAILS = 10                      # wrong second factors per account in ten minutes, over all sign-ins
DEVICE_SECONDS = 30 * 86400
SETUP_SECONDS = 24 * 3600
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


def setup_code(con, keys, user_id):
    """Printed by the local commands. A staff account needs it to register its authenticator app."""
    code = totp.random_code()
    con.execute("UPDATE users SET setup=?,setup_until=? WHERE id=?", (keys.mac("setup", code), time.time() + SETUP_SECONDS, user_id))
    return totp.show(code)


def forget(con, user_id, keep=None):
    """All remembered devices and all sessions except `keep`, and every sign-in in progress."""
    con.execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (user_id, keep or ""))
    con.execute("UPDATE sessions SET device_id=NULL WHERE user_id=?", (user_id,))
    con.execute("DELETE FROM devices WHERE user_id=?", (user_id,))
    con.execute("UPDATE challenges SET status='dead' WHERE user_id=? AND status IN ('waiting','approved')", (user_id,))
    con.execute("UPDATE mail_links SET used=? WHERE user_id=? AND used IS NULL", (time.time(), user_id))


def reset_second_factor(con, keys, user):
    con.execute("UPDATE users SET totp='',totp_new='',totp_step=0,setup='',setup_until=0 WHERE id=?", (user["id"],))
    con.execute("DELETE FROM recovery_codes WHERE user_id=?", (user["id"],))
    forget(con, user["id"])
    authlog.write(con, keys, user["id"], "reset.local")
    audit(con, user["org_id"], "local command", "second_factor.reset", user["email"])


class SignIn:
    def __init__(self, con, keys, mailer, base_url, timezone="Europe/Madrid"):
        self.con, self.keys, self.mailer = con, keys, mailer
        self.base, self.zone = base_url.rstrip("/"), ZoneInfo(timezone)
        self.throttle = auth.Throttle()
        self.links = auth.Throttle(limit=30)
        self.sending = set()

    # --- helpers
    def note(self, user_id, action, ip="", **details):
        authlog.write(self.con, self.keys, user_id, action, ip, **details)

    def clock(self, ts=None):
        return datetime.fromtimestamp(ts or time.time(), self.zone).strftime("%d/%m/%Y %H:%M (%Z)")

    def user(self, user_id):
        return self.con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()

    def post(self, user_id, to, kind, lang, **values):
        """Sends in the background: how long it takes must not show whether an account exists."""
        subject, text = texts.mail(kind, lang, **values)
        self.note(user_id, "mail.sent", kind=kind)

        async def go():
            try:
                await asyncio.to_thread(self.mailer.send, to, subject, text)
            except Exception as exc:
                log.error("e-mail not sent: %s", type(exc).__name__)
        task = asyncio.create_task(go())
        self.sending.add(task)
        task.add_done_callback(self.sending.discard)

    def mails_left(self, user_id):
        return authlog.recent(self.con, user_id, ("mail.sent",), 3600) < MAILS_PER_HOUR

    def check_fails(self, user_id):
        if authlog.recent(self.con, user_id, ("second.failed",), 600) >= FAILS:
            raise Refused("too_many", 429)

    async def password_ok(self, user, password, keys):
        """For a signed-in user who confirms with the password, and for the first step."""
        if any(self.throttle.blocked(k) for k in keys):
            raise Refused("too_many", 429)
        if await asyncio.to_thread(auth.check_password, str(password)[:500], user["pw"] if user else None):
            return True
        for k in keys:
            self.throttle.fail(k)
        return False

    # --- step one: the password
    async def login(self, body, ip, ua, device_token):
        email, lang = str(body.get("email", "")).strip().lower()[:254], "en" if body.get("lang") == "en" else "es"
        u = self.con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if not await self.password_ok(u, body.get("password", ""), (f"mail:{email}", f"ip:{ip}")):
            self.note(u["id"] if u else None, "login.failed", ip)
            if u:
                audit(self.con, u["org_id"], email, "login.failed", "session")
            raise Refused("bad_login", 401)
        self.check_fails(u["id"])
        browser, device = describe(ua)
        staff = u["role"] in STAFF
        if not staff:
            d = self.device(u["id"], device_token)
            if d:
                self.con.execute("UPDATE devices SET last_used=? WHERE id=?", (time.time(), d["id"]))
                return {"session": self.session(u, ip, "device", d["id"])}
        method = "totp" if u["totp"] else "setup" if staff else "email"
        now, number, token = time.time(), f"{secrets.randbelow(90) + 10}", secrets.token_urlsafe(32)
        if method == "email" and not self.mails_left(u["id"]):
            raise Refused("too_many_mails", 429)
        with transaction(self.con):
            self.con.execute("UPDATE users SET lang=? WHERE id=?", (lang, u["id"]))
            self.con.execute("DELETE FROM challenges WHERE expires<?", (now - 86400,))
            cid = self.con.execute(
                "INSERT INTO challenges(browser_token,user_id,method,status,created,expires,number,browser,device,lang) VALUES(?,?,?,'waiting',?,?,?,?,?,?)",
                (auth.token_hash(token), u["id"], method, now, now + LIVE, self.keys.mac("number", number) if method == "email" else "",
                 browser, device, lang)).lastrowid
            self.note(u["id"], "password.ok", ip, method=method)
        out = {"pending": token, "step": method}
        if method == "email":
            self.send_link(cid, u)
            out["number"] = number
        return out

    def device(self, user_id, token):
        return token and self.con.execute("SELECT * FROM devices WHERE user_id=? AND token=? AND expires>?",
                                          (user_id, auth.token_hash(token), time.time())).fetchone()

    def session(self, u, ip, how, device_id=None):
        token = auth.new_session(self.con, u["id"], device_id)
        self.note(u["id"], "login.ok", ip, how=how)
        audit(self.con, u["org_id"], u["email"], "login", "session")
        return token

    # --- step two, in the browser that started
    def challenge(self, pending):
        c = pending and self.con.execute("SELECT * FROM challenges WHERE browser_token=?", (auth.token_hash(pending),)).fetchone()
        if not c or c["status"] in ("dead", "done") or c["expires"] < time.time():
            raise Refused("signin_expired", 401)
        if c["status"] == "denied":
            raise Refused("signin_denied", 401)
        return c

    def finish(self, c, u, ip, how):
        """Once per sign-in: gives the session, and remembers a customer's browser."""
        if not self.con.execute("UPDATE challenges SET status='done',link=NULL,code='',secret='' WHERE id=? AND status IN ('waiting','approved')", (c["id"],)).rowcount:
            raise Refused("signin_expired", 401)
        out, device_id = {}, None
        if u["role"] not in STAFF:
            out["device"], now = secrets.token_urlsafe(32), time.time()
            self.con.execute("DELETE FROM devices WHERE expires<?", (now,))
            device_id = self.con.execute("INSERT INTO devices(user_id,token,browser,device,created,last_used,expires) VALUES(?,?,?,?,?,?,?)",
                                         (u["id"], auth.token_hash(out["device"]), c["browser"], c["device"], now, now, now + DEVICE_SECONDS)).lastrowid
        out["session"] = self.session(u, ip, how, device_id)
        return out

    def status(self, pending, ip):
        c = self.challenge(pending)
        if c["status"] != "approved":
            return {"waiting": True, "step": c["method"]}
        with transaction(self.con):
            return self.finish(c, self.user(c["user_id"]), ip, "email")

    def _send_ready(self, c, u):
        if c["method"] not in ("email", "code") or c["status"] != "waiting" or u["role"] in STAFF or u["totp"]:
            raise Refused("wrong_step")
        if c["sends"] >= SENDS or not self.mails_left(u["id"]):
            raise Refused("too_many_mails", 429)
        if time.time() - c["last_send"] < SEND_GAP:
            raise Refused("wait_a_little", 429)

    def send_link(self, cid, u):
        """A new link each time; the one before stops working."""
        token = secrets.token_urlsafe(32)
        self.con.execute("UPDATE challenges SET method='email',link=?,code='',sends=sends+1,last_send=? WHERE id=?", (auth.token_hash(token), time.time(), cid))
        c = self.con.execute("SELECT * FROM challenges WHERE id=?", (cid,)).fetchone()
        self.post(u["id"], u["email"], "approve", c["lang"], browser=c["browser"], device=c["device"], time=self.clock(c["created"]), link=f"{self.base}/link#a.{token}")

    def resend(self, pending, kind):
        c = self.challenge(pending)
        u = self.user(c["user_id"])
        self._send_ready(c, u)
        if kind == "code":
            code = f"{secrets.randbelow(1000000):06d}"
            # `wrong` starts again only when the method changes, and never for a new code: five tries in all.
            self.con.execute("UPDATE challenges SET wrong=CASE method WHEN 'code' THEN wrong ELSE 0 END,method='code',link=NULL,code=?,sends=sends+1,last_send=? WHERE id=?",
                             (self.keys.mac("code", code), time.time(), c["id"]))
            self.post(u["id"], u["email"], "code", c["lang"], code=code, browser=c["browser"], device=c["device"], time=self.clock(c["created"]))
        elif c["method"] == "email":
            self.send_link(c["id"], u)
        else:
            raise Refused("wrong_step")
        return {"step": kind}

    def wrong(self, c, ip, limit):
        n = c["wrong"] + 1
        self.con.execute("UPDATE challenges SET wrong=?,status=? WHERE id=?", (n, "dead" if n >= limit else c["status"], c["id"]))
        self.note(c["user_id"], "second.failed", ip, method=c["method"])
        raise Refused("signin_expired" if n >= limit else "wrong_code", 401)

    def verify(self, pending, body, ip):
        """The code from the e-mail, the app or the recovery list."""
        c = self.challenge(pending)
        u, code = self.user(c["user_id"]), re.sub(r"\s", "", str(body.get("code", "")))[:40]
        self.check_fails(u["id"])
        if c["method"] == "code":
            if not self.keys.same("code", code, c["code"]):
                self.wrong(c, ip, WRONG_CODES)
            with transaction(self.con):
                return self.finish(c, u, ip, "code")
        if c["method"] == "totp":
            how = self.use_code(u, code)
            if not how:
                self.wrong(c, ip, WRONG_CODES)
            with transaction(self.con):
                return self.finish(c, u, ip, how)
        if c["method"] == "enroll":
            step = totp.match(self.keys.open(c["secret"], u["id"]), code, 0)
            if step is None:
                self.wrong(c, ip, WRONG_CODES)
            with transaction(self.con):
                self.con.execute("UPDATE users SET totp=?,totp_step=?,setup='',setup_until=0 WHERE id=?", (c["secret"], step, u["id"]))
                self.note(u["id"], "totp.on", ip)
                return self.finish(c, u, ip, "totp") | {"recovery": self.new_recovery(u["id"])}
        raise Refused("wrong_step")

    def setup(self, pending, body, ip):
        c = self.challenge(pending)
        u = self.user(c["user_id"])
        self.check_fails(u["id"])
        if c["method"] != "setup":
            raise Refused("wrong_step")
        if u["setup_until"] < time.time() or not self.keys.same("setup", totp.clean(body.get("code", "")), u["setup"]):
            self.wrong(c, ip, WRONG_CODES)
        secret = totp.new_secret()
        self.con.execute("UPDATE challenges SET method='enroll',secret=?,wrong=0 WHERE id=?", (self.keys.seal(secret, u["id"]), c["id"]))
        return {"step": "enroll", "secret": secret, "picture": totp.picture(secret, u["email"])}

    # --- authenticator and recovery codes
    def use_code(self, u, code):
        """'totp', 'recovery' or None. A code from either list works once."""
        if not u["totp"]:
            return None
        if re.fullmatch(r"\d{6}", code):
            step = totp.match(self.keys.open(u["totp"], u["id"]), code, u["totp_step"])
            if step is None:
                return None
            return "totp" if self.con.execute("UPDATE users SET totp_step=? WHERE id=? AND totp_step<?", (step, u["id"], step)).rowcount else None
        done = self.con.execute("UPDATE recovery_codes SET used=? WHERE user_id=? AND code=? AND used IS NULL",
                                (time.time(), u["id"], self.keys.mac("recovery", totp.clean(code)))).rowcount
        if done:
            self.note(u["id"], "recovery.used")
        return "recovery" if done else None

    def new_recovery(self, user_id):
        codes = [totp.random_code() for _ in range(10)]
        self.con.execute("DELETE FROM recovery_codes WHERE user_id=?", (user_id,))
        self.con.executemany("INSERT INTO recovery_codes(user_id,code) VALUES(?,?)", [(user_id, self.keys.mac("recovery", c)) for c in codes])
        return [totp.show(c) for c in codes]

    # --- links from e-mails. Looking changes nothing; only a sent form does.
    def find_link(self, token, ip):
        if self.links.blocked(ip):
            raise Refused("too_many", 429)
        kind, _, secret = str(token)[:200].partition(".")
        h, now, row = auth.token_hash(secret), time.time(), None
        if kind == "a":
            row = self.con.execute("SELECT * FROM challenges WHERE link=? AND method='email' AND status='waiting' AND expires>?", (h, now)).fetchone()
        elif kind in ("r", "e"):
            row = self.con.execute("SELECT * FROM mail_links WHERE token=? AND kind=? AND used IS NULL AND expires>?", (h, kind, now)).fetchone()
        if not row:
            self.links.fail(ip)
            raise Refused("link_dead")
        return kind, row

    def view_link(self, token, ip):
        kind, row = self.find_link(token, ip)
        if kind == "a":
            return {"kind": kind, "browser": row["browser"], "device": row["device"], "created": row["created"]}
        return {"kind": kind, "email": row["data"]} if kind == "e" else {"kind": kind}

    async def answer_link(self, body, ip):
        kind, row = self.find_link(body.get("token", ""), ip)
        u = self.user(row["user_id"])
        if kind == "a":
            return self.answer_approval(row, u, body, ip)
        if kind == "e":
            return self.confirm_email(row, u, ip)
        pw = await asyncio.to_thread(new_hash, body.get("password", ""))
        with transaction(self.con):
            self.use_mail_link(row)
            self.set_password(u, pw, ip, "password.reset")
        return {"done": "password"}

    def answer_approval(self, c, u, body, ip):
        if body.get("answer") == "no":
            with transaction(self.con):
                self.con.execute("UPDATE challenges SET status='denied',link=NULL WHERE id=?", (c["id"],))
                self.con.execute("UPDATE challenges SET status='dead' WHERE user_id=? AND status IN ('waiting','approved')", (u["id"],))
                self.note(u["id"], "login.denied", ip, browser=c["browser"], device=c["device"])
                audit(self.con, u["org_id"], u["email"], "login.denied", "session")
                rules.raise_ticket(self.con, u["org_id"], 0, "signin_denied", str(u["id"]), "high", time.time(), 1, {"service": "ontagio", "account": u["email"]})
            return {"done": "no"}
        if body.get("answer") != "yes":
            raise Refused("answer_needed")
        self.check_fails(u["id"])
        if not self.keys.same("number", str(body.get("number", "")).strip()[:10], c["number"]):
            self.wrong(c, ip, WRONG_NUMBERS + 1)
        self.con.execute("UPDATE challenges SET status='approved',link=NULL,number='' WHERE id=?", (c["id"],))
        self.note(u["id"], "login.approved", ip)
        return {"done": "yes"}

    def use_mail_link(self, row):
        if not self.con.execute("UPDATE mail_links SET used=? WHERE id=? AND used IS NULL", (time.time(), row["id"])).rowcount:
            raise Refused("link_dead")

    def mail_link(self, kind, u, to, mail, lang, data=""):
        token = secrets.token_urlsafe(32)
        self.con.execute("DELETE FROM mail_links WHERE expires<?", (time.time() - 86400,))
        self.con.execute("UPDATE mail_links SET used=? WHERE user_id=? AND kind=? AND used IS NULL", (time.time(), u["id"], kind))
        self.con.execute("INSERT INTO mail_links(kind,token,user_id,data,expires) VALUES(?,?,?,?,?)", (kind, auth.token_hash(token), u["id"], data, time.time() + LIVE))
        self.post(u["id"], to, mail, lang, link=f"{self.base}/link#{kind}.{token}")

    # --- password and e-mail
    def forgot(self, body, ip):
        """Always the same answer. Staff accounts have no reset by e-mail: that is a local command."""
        email = str(body.get("email", "")).strip().lower()[:254]
        if self.throttle.blocked(f"forgot:{ip}"):
            raise Refused("too_many", 429)
        self.throttle.fail(f"forgot:{ip}")
        u = self.con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if u and u["role"] not in STAFF and self.mails_left(u["id"]):
            self.note(u["id"], "password.reset_asked", ip)
            self.mail_link("r", u, u["email"], "reset", "en" if body.get("lang") == "en" else "es")
        return {}

    def set_password(self, u, pw, ip, action, keep=None):
        self.con.execute("UPDATE users SET pw=? WHERE id=?", (pw, u["id"]))
        forget(self.con, u["id"], keep)
        self.note(u["id"], action, ip)
        audit(self.con, u["org_id"], u["email"], action, "account")
        self.post(u["id"], u["email"], "password_changed", u["lang"], time=self.clock())

    async def confirm(self, me, body, ip):
        u = self.user(me["id"])
        if not await self.password_ok(u, body.get("password", ""), (f"confirm:{u['id']}",)):
            self.note(u["id"], "confirm.failed", ip)
            raise Refused("bad_password")
        return u

    def confirm_code(self, u, body, ip):
        self.check_fails(u["id"])
        if not self.use_code(u, re.sub(r"\s", "", str(body.get("code", "")))[:40]):
            self.note(u["id"], "second.failed", ip, method="confirm")
            raise Refused("wrong_code")

    async def change_password(self, me, body, ip, keep):
        u = await self.confirm(me, body, ip)
        pw = await asyncio.to_thread(new_hash, body.get("new", ""))
        with transaction(self.con):
            self.set_password(u, pw, ip, "password.changed", keep)
        return {}

    async def change_email(self, me, body, ip):
        u, new = await self.confirm(me, body, ip), valid_email(body.get("email", ""))
        if u["totp"]:
            self.confirm_code(u, body, ip)
        if not self.mails_left(u["id"]):
            raise Refused("too_many_mails", 429)
        self.mail_link("e", u, new, "new_email", u["lang"], new)
        return {}

    def confirm_email(self, row, u, ip):
        if self.con.execute("SELECT 1 FROM users WHERE email=?", (row["data"],)).fetchone():
            raise Refused("email_taken")
        with transaction(self.con):
            self.use_mail_link(row)
            self.con.execute("UPDATE users SET email=? WHERE id=?", (row["data"], u["id"]))
            forget(self.con, u["id"])
            self.note(u["id"], "email.changed", ip)
            audit(self.con, u["org_id"], u["email"], "email.changed", "account")
            self.post(u["id"], u["email"], "email_changed", u["lang"], time=self.clock())
        return {"done": "email"}

    # --- the signed-in user's own page
    async def account(self, me, action, body, ip, keep):
        if action == "password":
            return await self.change_password(me, body, ip, keep)
        if action == "email":
            return await self.change_email(me, body, ip)
        u = await self.confirm(me, body, ip)
        if action == "totp-start":
            if u["totp"]:
                raise Refused("totp_is_on")
            secret = totp.new_secret()
            self.con.execute("UPDATE users SET totp_new=? WHERE id=?", (self.keys.seal(secret, u["id"]), u["id"]))
            return {"secret": secret, "picture": totp.picture(secret, u["email"])}
        if action == "totp-confirm":
            if not u["totp_new"]:
                raise Refused("wrong_step")
            self.check_fails(u["id"])
            step = totp.match(self.keys.open(u["totp_new"], u["id"]), re.sub(r"\s", "", str(body.get("code", ""))), 0)
            if step is None:
                self.note(u["id"], "second.failed", ip, method="enroll")
                raise Refused("wrong_code")
            with transaction(self.con):
                self.con.execute("UPDATE users SET totp=totp_new,totp_new='',totp_step=? WHERE id=?", (step, u["id"]))
                forget(self.con, u["id"], keep)             # those devices were approved with a weaker factor
                self.note(u["id"], "totp.on", ip)
                audit(self.con, u["org_id"], u["email"], "totp.on", "account")
                return {"recovery": self.new_recovery(u["id"])}
        if action == "totp-off":
            if u["role"] in STAFF:
                raise Refused("totp_required")
            self.confirm_code(u, body, ip)
            with transaction(self.con):
                self.con.execute("UPDATE users SET totp='',totp_step=0 WHERE id=?", (u["id"],))
                self.con.execute("DELETE FROM recovery_codes WHERE user_id=?", (u["id"],))
                forget(self.con, u["id"], keep)
                self.note(u["id"], "totp.off", ip)
                audit(self.con, u["org_id"], u["email"], "totp.off", "account")
            return {}
        if action == "recovery":
            self.confirm_code(u, body, ip)
            with transaction(self.con):
                self.note(u["id"], "recovery.new", ip)
                return {"recovery": self.new_recovery(u["id"])}
        raise LookupError

    def devices(self, me, session_hash):
        here = self.con.execute("SELECT device_id FROM sessions WHERE token=?", (session_hash,)).fetchone()
        return [dict(d) | {"here": bool(here) and d["id"] == here["device_id"]} for d in self.con.execute(
            "SELECT id,browser,device,created,last_used,expires FROM devices WHERE user_id=? AND expires>? ORDER BY last_used DESC", (me["id"], time.time()))]

    def remove_device(self, me, device_id, ip):
        """Also signs that browser out."""
        with transaction(self.con):
            if not self.con.execute("DELETE FROM devices WHERE id=? AND user_id=?", (device_id, me["id"])).rowcount:
                raise LookupError
            self.con.execute("DELETE FROM sessions WHERE device_id=? AND user_id=?", (device_id, me["id"]))
            self.note(me["id"], "device.removed", ip)
        return {}


def new_hash(password):
    try:
        return auth.hash_password(str(password)[:500])
    except ValueError:
        raise Refused("password_short") from None
