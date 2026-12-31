"""Alerts by e-mail and Telegram.

What will be sent is first written to the tables `alerts` and `alert_sends` (migration 0004): look() finds what deserves an alert,
deliver() sends what is due. A ticket change starts look() at once, and tick() repeats it every 30 seconds, so nothing depends on a
message in memory. A message is taken for five minutes, sent outside any transaction, and then marked. If the program ends between
sending and marking, it is sent again: at least once, seldom twice, never forgotten until it is given up after TRIES.

message() is the only place that makes the text, from fixed words and numbers. Nothing that an agent or a person wrote gets in.
"""
import asyncio
import logging
import re
import secrets
import sys
import time
from datetime import timedelta
from urllib.parse import urlsplit

import aiohttp
from cryptography.exceptions import InvalidTag

from . import config, mail, texts, totp
from .auth import Throttle
from .cases import AEPD_SECONDS
from .db import ago, audit, now, one, rows
from .errors import Refused
from .rules import SEVERITIES
from .web_tools import USER, answer, body_of

CHANGERS = ("customer",)            # who may change the alerts of a company

log = logging.getLogger("ontagio")
DEFAULTS = {
    "telegram_token": "",           # one bot for the whole installation; empty: no Telegram
    "operator_email": "",           # who runs this installation: hears when a backup fails
}
API = "https://api.telegram.org"
CHANNELS = ("email", "telegram")
PER_HOUR = 20                       # alerts per company in any hour ...
FOR_CASES = 5                       # ... of which these are kept free for the 72 h clock, and one for "N more"
TESTS_PER_HOUR = 3
MARKS = (0, 1, 6, 24, 48)           # hours left on the 72 h clock; 0: it is over
GAPS = (60, 300, 900, 3600, 4 * 3600, 12 * 3600)        # seconds after each failed try; then it is given up
TRIES = len(GAPS) + 1
TAKEN = 300                         # seconds that a message belongs to who took it; longer than any try
CODE_SECONDS = 600
CODE = re.compile(r"(?:/start(?:@\w{1,40})?\s+)?([1-9][0-9]{0,17}-[A-Z0-9]{16})")

# --- the words
SEVERITY = {"es": {"low": "baja", "medium": "media", "high": "alta", "critical": "crítica"},
            "en": {"low": "low", "medium": "medium", "high": "high", "critical": "critical"}}
_ENTRY = ("Muchos intentos de entrada fallidos", "Many failed sign-in attempts")
# rule: a title that names no product, service or machine. A rule that is not here gets OTHER.
TITLES = {
    "ssh_bruteforce": _ENTRY, "sip_bruteforce": _ENTRY, "signin_refused": _ENTRY,
    "ssh_success_after_failures": ("Entrada después de varios fallos", "Sign-in after several failures"),
    "service_errors": ("Errores repetidos", "Repeated errors"), "failed_starts": ("Fallos al arrancar", "Failures to start"),
    "service_down": ("Algo ha dejado de funcionar", "Something stopped working"), "new_port": ("Un puerto nuevo abierto", "A new open port"),
    "disk_high": ("Falta espacio", "Low on space"), "file_changed": ("Ha cambiado un archivo del sistema", "A file of the system changed"),
    "malware_suspected": ("Posible programa malicioso", "Possible malicious program"), "agent_silent": ("Falta la señal de un servidor", "The signal of a server is missing"), "backup_missing": ("Falta la copia de seguridad", "The backup is missing"),
    "bad_address": ("Entrada desde una dirección sospechosa", "Sign-in from a suspicious address"),
    "second_factor_guessing": ("Alguien prueba códigos de acceso", "Somebody is trying access codes"), "signin_denied": ("Un inicio de sesión no reconocido", "A sign-in that was not recognised"),
}
OTHER = ("Aviso de seguridad", "Security alert")
OPERATOR = {
    "backup_failed": ("ha fallado una copia de seguridad. Mira: journalctl -u ontagio-backup", "a backup failed. Look at: journalctl -u ontagio-backup"),
    "console_restarted": ("la consola no respondía y se ha reiniciado. Mira: journalctl -u ontagio", "the console did not answer and was restarted. Look at: journalctl -u ontagio"),
}


def console(base):
    """The address of the console and nothing else that a settings file might have in it."""
    u = urlsplit(base)
    return f"{'https' if u.scheme == 'https' else 'http'}://{u.netloc.rpartition('@')[2]}/"


def message(kind, lang, link, *, number=0, severity="", rule="", left=0, count=0):
    """(subject, text). Words come from the lists above; everything else is a whole number."""
    lang = "en" if lang == "en" else "es"
    en = lang == "en"
    if kind == "test":
        lines = ["Test message. Alerts arrive here." if en else "Mensaje de prueba. Los avisos llegan aquí."]
    elif kind == "linked":
        lines = ["This chat is linked. Ontagio's alerts will arrive here." if en else "Este chat está vinculado. Aquí llegarán los avisos de Ontagio."]
    elif kind == "more":
        lines = [f"{int(count)} more alerts. See them in the console." if en else f"{int(count)} avisos más. Míralos en la consola."]
    else:
        lines = [f"Ticket #{int(number)}", f"{'Severity' if en else 'Gravedad'}: {SEVERITY[lang].get(severity, '?')}"]
        if kind == "case":
            h, m = divmod(int(abs(left)) // 60, 60)
            lines += ["Open breach case" if en else "Caso de brecha abierto"]
            if left > 0:
                lines += [f"{h} h {m} min left of the 72 hours" if en else f"Quedan {h} h {m} min de las 72 horas"]
            else:
                lines += [f"The 72 hours ended {h} h {m} min ago" if en else f"Las 72 horas terminaron hace {h} h {m} min"]
        else:
            lines += [TITLES.get(rule, OTHER)[en]] + ([("A person must look at it (L3)" if en else "Debe mirarlo una persona (L3)")] if kind == "l3" else [])
    return "Ontagio: " + " · ".join(lines[:2] if kind in ("ticket", "l3", "case") else lines[:1]), "\n".join(lines) + f"\n\n{link}"


# --- what deserves an alert. All of this runs inside one transaction of the company.
async def settings(con, org_id, change=False):
    """With change=True this company's settings and queue are ours until the transaction ends."""
    if change:
        await con.execute("SELECT pg_advisory_xact_lock(7044, %s)", (org_id,))
        await con.execute("INSERT INTO alert_settings(org_id) VALUES(%s) ON CONFLICT DO NOTHING", (org_id,))
    return await one(con, "SELECT s.* FROM alert_settings s JOIN orgs o ON o.id=s.org_id WHERE s.org_id=%s AND o.deactivated_at IS NULL", (org_id,))


def is_on(s):
    return bool(s and (s["email_on"] or s["chat"]))


async def found(con, org_id, s):
    """[(kind, number, mark)] that have no row in `alerts` yet; the most urgent first."""
    wanted = list(SEVERITIES[SEVERITIES.index(s["min_severity"]):])
    out = []
    for c in await rows(con, "SELECT number,aware_at FROM incidents WHERE org_id=%s AND status IN ('open','approved') ORDER BY aware_at", (org_id,)):
        mark = mark_of(c["aware_at"])
        if mark is not None and not await one(con, "SELECT 1 FROM alerts WHERE org_id=%s AND kind='case' AND number=%s AND mark=%s", (org_id, c["number"], mark)):
            out.append(("case", c["number"], mark))
    for t in await rows(con, "SELECT kind,number FROM (SELECT 'ticket' AS kind,number,severity FROM tickets WHERE org_id=%s AND severity=ANY(%s) "
                             "UNION ALL SELECT 'l3',number,severity FROM tickets WHERE org_id=%s AND stage='L3' AND severity IN ('low','medium')) t "
                             "WHERE NOT EXISTS(SELECT 1 FROM alerts a WHERE a.org_id=%s AND a.kind=t.kind AND a.number=t.number AND a.mark=-1) "
                             "ORDER BY array_position(ARRAY['critical','high','medium','low'],severity),number", (org_id, wanted, org_id, org_id)):
        out.append((t["kind"], t["number"], -1))
    return out


def seconds_left(aware_at):
    return (aware_at + timedelta(seconds=AEPD_SECONDS) - now()).total_seconds()


def mark_of(aware_at):
    """The reminder that is due now: only the latest one, so that a late start does not send three at once."""
    left = seconds_left(aware_at)
    return next((m for m in MARKS if left <= m * 3600), None)


async def new_alert(con, org_id, kind, number=0, mark=-1, state="out"):
    return (await one(con, "INSERT INTO alerts(org_id,kind,number,mark,state) VALUES(%s,%s,%s,%s,%s) RETURNING id", (org_id, kind, number, mark, state)))["id"]


async def address_to(con, org_id, s, alert, only=None):
    """One line per receiver. Mail goes to the active people of this company, and to no other address."""
    if s["email_on"]:
        await con.execute("INSERT INTO alert_sends(org_id,alert_id,channel,user_id) SELECT org_id,%s,'email',id FROM users "
                          "WHERE org_id=%s AND deactivated_at IS NULL AND joined_at IS NOT NULL AND role IN ('customer','analyst','viewer') AND (%s::bigint IS NULL OR id=%s)", (alert, org_id, only, only))
    if s["chat"]:
        await con.execute("INSERT INTO alert_sends(org_id,alert_id,channel) VALUES(%s,%s,'telegram')", (org_id, alert))


async def queue(con, org_id, s):
    if not is_on(s):
        return
    used = (await one(con, "SELECT count(*) AS n FROM alerts WHERE org_id=%s AND state='out' AND kind IN ('ticket','l3','case') AND created>%s", (org_id, ago(3600))))["n"]
    for kind, number, mark in await found(con, org_id, s):
        fits = used < PER_HOUR - 1 - (0 if kind == "case" else FOR_CASES)
        alert = await new_alert(con, org_id, kind, number, mark, "out" if fits else "held")
        if fits:
            used += 1
            await address_to(con, org_id, s, alert)
    if not await one(con, "SELECT 1 FROM alerts WHERE org_id=%s AND kind='more' AND created>%s", (org_id, ago(3600))):
        n = (await con.execute("UPDATE alerts SET state='combined' WHERE org_id=%s AND state='held'", (org_id,))).rowcount
        if n:
            await address_to(con, org_id, s, await new_alert(con, org_id, "more", n))


async def start_from_here(con, org_id, s):
    """What is already there when alerts are switched on, or when lower severities are chosen, is no news."""
    for kind, number, mark in await found(con, org_id, s):
        await new_alert(con, org_id, kind, number, mark, "skipped")


async def stop(con, org_id, channel):
    await con.execute("UPDATE alert_sends SET state='skipped',done=now() WHERE org_id=%s AND channel=%s AND state='waiting'", (org_id, channel))


# --- sending
async def take(con, org_id, channel, keys, link):
    """The next message that is due: (row, receiver, subject, text), or None. What is no longer true or wanted is skipped."""
    while True:
        r = await one(con, "UPDATE alert_sends SET tries=tries+1,next_try=%s WHERE org_id=%s AND id=(SELECT id FROM alert_sends WHERE org_id=%s AND channel=%s "
                           "AND state='waiting' AND next_try<=now() ORDER BY next_try,id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id,alert_id,user_id,tries",
                      (ago(-TAKEN), org_id, org_id, channel))
        if not r:
            return None
        if r["tries"] > TRIES:              # taken for the last time, and then the program ended
            await note(con, org_id, r["id"], "failed", "gave_up")
            continue
        s, a = await settings(con, org_id), await one(con, "SELECT * FROM alerts WHERE org_id=%s AND id=%s", (org_id, r["alert_id"]))
        to, more = None, {}
        if s and channel == "telegram" and s["chat"]:
            try:
                to = keys.open(s["chat"], f"telegram:{org_id}")
            except (InvalidTag, ValueError):        # server.key was lost and there is a new one: the chat must be linked again
                await con.execute("UPDATE alert_settings SET chat='',linked_at=NULL WHERE org_id=%s", (org_id,))
                await audit(con, org_id, "local", "alerts.telegram_off", "alerts", reason="new_key")
        elif s and channel == "email" and s["email_on"]:
            u = await one(con, "SELECT email FROM users WHERE org_id=%s AND id=%s AND deactivated_at IS NULL", (org_id, r["user_id"]))
            to = u and u["email"]
        if a["kind"] == "case":
            c = await one(con, "SELECT i.status,i.aware_at,t.number,t.severity FROM incidents i JOIN tickets t ON t.org_id=i.org_id AND t.id=i.ticket_id "
                               "WHERE i.org_id=%s AND i.number=%s", (org_id, a["number"]))
            if c["status"] not in ("open", "approved") or mark_of(c["aware_at"]) != a["mark"]:
                to = None                   # finished, or the next reminder has taken its place
            more = {"number": c["number"], "severity": c["severity"], "left": seconds_left(c["aware_at"])}
        elif a["kind"] in ("ticket", "l3"):
            more = await one(con, "SELECT number,severity,rule FROM tickets WHERE org_id=%s AND number=%s", (org_id, a["number"]))
        elif a["kind"] == "more":
            more = {"count": a["number"]}
        if not to:
            await note(con, org_id, r["id"], "skipped")
            continue
        subject, text = message(a["kind"], s["lang"], link, **more)
        return r, to, subject, text + (texts.FOOT[s["lang"]] if channel == "email" else "")


async def note(con, org_id, send_id, state, error="", again=None):
    await con.execute("UPDATE alert_sends SET state=%s,error=%s,next_try=COALESCE(%s,next_try),done=CASE WHEN %s='waiting' THEN NULL ELSE now() END "
                      "WHERE org_id=%s AND id=%s AND state='waiting'", (state, error, again, state, org_id, send_id))


class Alerts:
    def __init__(self, ctx):
        self.ctx, self.token = ctx, "" if ctx.demo else ctx.cfg["alerts"]["telegram_token"]
        self.link = console(ctx.door.base)
        self.tasks, self.again, self.closing = {}, set(), False
        self.looking, self.turn = asyncio.Semaphore(2), {c: asyncio.Semaphore(4) for c in CHANNELS}
        self.http, self.bot, self.offset = None, "", 0
        # Messages to the bot are only read while somebody may be linking a chat: for a while after the start (a code
        # from before could still be good) and after each new code.
        self.listen_until = time.monotonic() + CODE_SECONDS
        self.wrong, self.codes = Throttle(limit=5, window=600), Throttle(limit=5, window=3600)

    # --- background work: one of each kind at a time, and at most one more waiting
    def start(self, key, f, *args):
        if self.closing:
            return
        if key in self.tasks:
            self.again.add(key)
            return

        async def go():
            try:
                while True:
                    self.again.discard(key)
                    await f(*args)
                    if key not in self.again:
                        return
            except Exception as exc:        # never its text: it may hold an address or the token of the bot
                at = exc.__traceback__
                while at.tb_next:
                    at = at.tb_next
                log.error("alerts: %s failed: %s (%s:%s)", key[0], type(exc).__name__, at.tb_frame.f_code.co_name, at.tb_lineno)
            finally:
                del self.tasks[key]
                self.again.discard(key)
        self.tasks[key] = asyncio.create_task(go())

    async def settle(self):
        while self.tasks:
            await asyncio.gather(*self.tasks.values())

    async def close(self):
        self.closing = True
        if self.tasks:
            _, late = await asyncio.wait(self.tasks.values(), timeout=5)
            for t in late:
                t.cancel()
            await asyncio.gather(*late, return_exceptions=True)
        if self.http:
            await self.http.close()

    async def changed(self, org_id):
        self.start(("look", org_id), self.look, org_id)

    async def look(self, org_id):
        async with self.looking:
            async with self.ctx.db.tenant(org_id) as con:
                if not is_on(await settings(con, org_id)):
                    return
                await queue(con, org_id, await settings(con, org_id, change=True))
                due = await rows(con, "SELECT DISTINCT channel FROM alert_sends WHERE org_id=%s AND state='waiting' AND next_try<=now()", (org_id,))
        for r in due:
            self.start((r["channel"], org_id), self.deliver, org_id, r["channel"])

    async def deliver(self, org_id, channel):
        db = self.ctx.db
        async with self.turn[channel]:
            while not self.closing:
                async with db.tenant(org_id) as con:
                    job = await take(con, org_id, channel, self.ctx.keys, self.link)
                if not job:
                    return
                r, to, subject, text = job
                try:
                    await self.send(channel, to, subject, text)
                    done = ("sent",)
                except mail.Failed as exc:
                    over = exc.final or r["tries"] >= TRIES
                    done = ("failed", exc.word) if over else ("waiting", exc.word, ago(-max(GAPS[r["tries"] - 1], min(exc.wait, 86400))))
                async with db.tenant(org_id) as con:
                    await note(con, org_id, r["id"], *done)
                if done[0] == "waiting":
                    return                  # the others wait for the next round, not for this trouble

    def ready(self, channel):
        return bool(self.token) if channel == "telegram" else self.ctx.demo or self.ctx.mailer.real

    async def send(self, channel, to, subject, text):
        if not self.ready(channel):
            raise mail.Failed("no_account")
        if channel == "telegram":
            # No preview, or Telegram would open the console's address itself.
            await self.telegram("sendMessage", chat_id=int(to), text=text, link_preview_options={"is_disabled": True})
            return
        try:
            await mail.aside(self.ctx.mailer.once, to, subject, text, seconds=60)
        except asyncio.TimeoutError:
            raise mail.Failed("connection") from None

    # --- Telegram
    async def telegram(self, method, **body):
        """The address holds the token, so no error from below may leave here."""
        self.http = self.http or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15), trust_env=False)
        status, data = 0, None
        try:
            async with self.http.post(f"{API}/bot{self.token}/{method}", json=body, allow_redirects=False) as r:
                status, data = r.status, await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            if not status:
                raise mail.Failed("connection") from None
        if status == 200 and isinstance(data, dict) and data.get("ok") is True:
            return data.get("result")
        if status in (401, 404):
            raise mail.Failed("login")
        if status in (400, 403):
            raise mail.Failed("address", final=True)
        wait = data.get("parameters") if isinstance(data, dict) else None
        wait = wait.get("retry_after") if isinstance(wait, dict) else 0
        raise mail.Failed("busy", wait=wait if type(wait) is int and wait > 0 else 0)

    async def poll(self):
        """Reads what people wrote to the bot, looking for a code from the settings page. Everything else is dropped unread."""
        try:
            if not self.bot:
                name = (await self.telegram("getMe") or {}).get("username")
                self.bot = name if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_]{4,40}", name) else ""
            for _ in range(20):
                updates = await self.telegram("getUpdates", offset=self.offset, limit=100, timeout=0, allowed_updates=["message"])
                if not updates:
                    return
                for u in updates:
                    self.offset = max(self.offset, u["update_id"] + 1)
                    await self.heard(u.get("message"))
        except mail.Failed as exc:
            log.error("alerts: Telegram does not answer as expected: %s", exc.word)

    async def heard(self, m):
        chat, text = (m.get("chat"), m.get("text")) if isinstance(m, dict) else (None, None)
        if not isinstance(chat, dict) or chat.get("type") != "private" or type(chat.get("id")) is not int or not isinstance(text, str):
            return
        code = CODE.fullmatch(text[:100].strip())
        if not code or self.wrong.blocked(chat["id"]):
            return
        t = self.wrong.attempt(chat["id"])
        code, org_id = code.group(1), int(code.group(1).partition("-")[0])
        async with self.ctx.db.tenant(org_id) as con:
            if not await settings(con, org_id):                 # a company that is not there gets no row
                return
            s = await settings(con, org_id, change=True)
            by = await one(con, "SELECT 1 FROM users WHERE org_id=%s AND id=%s AND role='customer' AND deactivated_at IS NULL", (org_id, s["code_by"]))
            if not by or not s["code_until"] or s["code_until"] < now() or not self.ctx.keys.same("telegram", code, s["code"]):
                return
            await queue(con, org_id, s)
            await con.execute("UPDATE alert_settings SET chat=%s,linked_at=now(),code='',code_until=NULL WHERE org_id=%s",
                              (self.ctx.keys.seal(str(chat["id"]), f"telegram:{org_id}"), org_id))
            await start_from_here(con, org_id, s)
            await audit(con, org_id, s["code_by"], "alerts.telegram_on", "alerts")
        self.wrong.forgive(chat["id"], t)
        await self.telegram("sendMessage", chat_id=chat["id"], text=message("linked", s["lang"], self.link)[1], link_preview_options={"is_disabled": True})

    # --- the page
    async def save(self, u, b):
        email, severity, lang = b.get("email_on"), b.get("min_severity"), b.get("lang")
        if not isinstance(email, bool) or severity not in SEVERITIES or lang not in ("es", "en"):
            raise Refused("bad_settings")
        if email and not self.ready("email"):
            raise Refused("no_mail_account")
        org = u["org_id"]
        async with self.ctx.db.acting(u, CHANGERS) as con:
            await queue(con, org, await settings(con, org, change=True))        # what happened before belongs to the old settings
            await con.execute("UPDATE alert_settings SET email_on=%s,min_severity=%s,lang=%s WHERE org_id=%s", (email, severity, lang, org))
            s = await settings(con, org)
            if is_on(s):
                await start_from_here(con, org, s)
            if not email:
                await stop(con, org, "email")
            await audit(con, org, u["id"], "alerts.save", "alerts", email=email, min_severity=severity, lang=lang)
        await self.changed(org)
        return {}

    async def test(self, u, b):
        org = u["org_id"]
        async with self.ctx.db.acting(u, CHANGERS) as con:
            s = await settings(con, org, change=True)
            if not is_on(s):
                raise Refused("nothing_on")
            if (await one(con, "SELECT count(*) AS n FROM alerts WHERE org_id=%s AND kind='test' AND created>%s", (org, ago(3600))))["n"] >= TESTS_PER_HOUR:
                raise Refused("too_many_tests", 429)
            await address_to(con, org, s, await new_alert(con, org, "test"), only=u["id"])
            await audit(con, org, u["id"], "alerts.test", "alerts")
        await self.changed(org)
        return {}

    async def link_code(self, u, b):
        org = u["org_id"]
        if not self.ready("telegram"):
            raise Refused("no_bot")
        if self.codes.blocked(org):
            raise Refused("too_many_codes", 429)
        code = f"{org}-{totp.random_code(16)}"
        async with self.ctx.db.acting(u, CHANGERS) as con:
            if (await settings(con, org, change=True))["chat"]:
                raise Refused("already_linked")
            await con.execute("UPDATE alert_settings SET code=%s,code_until=%s,code_by=%s WHERE org_id=%s",
                              (self.ctx.keys.mac("telegram", code), ago(-CODE_SECONDS), u["id"], org))
            await audit(con, org, u["id"], "alerts.telegram_code", "alerts")
        self.codes.attempt(org)
        self.listen_until = time.monotonic() + CODE_SECONDS + 60
        return {"code": code, "until": now() + timedelta(seconds=CODE_SECONDS)}

    async def unlink(self, u, b):
        org = u["org_id"]
        async with self.ctx.db.acting(u, CHANGERS) as con:
            await settings(con, org, change=True)
            await con.execute("UPDATE alert_settings SET chat='',linked_at=NULL,code='',code_until=NULL WHERE org_id=%s", (org,))
            await stop(con, org, "telegram")
            await audit(con, org, u["id"], "alerts.telegram_off", "alerts")
        return {}

# --- the module, as features.py expects it
def setup(app, ctx):
    c = ctx.cfg["alerts"]
    if not ctx.demo:
        check(c, ctx.cfg["mail"])
    me = ctx.alerts = Alerts(ctx)
    ctx.db.on_ticket.append(me.changed)
    jobs = {"settings": me.save, "test": me.test, "telegram-link": me.link_code, "telegram-unlink": me.unlink}

    async def change(request):
        u, job = request[USER], jobs.get(request.match_info["job"])
        if not job:
            raise LookupError
        if u["role"] not in CHANGERS:
            raise Refused("not_allowed", 403)
        return answer(await job(u, await body_of(request)))
    app.router.add_post("/api/alerts/{job:[a-z-]{1,20}}", change)

    async def life(app):
        yield
        ctx.db.on_ticket.remove(me.changed)
        await me.close()
    app.cleanup_ctx.append(life)


async def tick(ctx):
    me = ctx.alerts
    async with ctx.db.door() as con:
        orgs = [r["id"] for r in await rows(con, "SELECT id FROM orgs WHERE deactivated_at IS NULL")]
    for org in orgs:
        await me.changed(org)
    if me.token and time.monotonic() < me.listen_until:
        me.start(("poll",), me.poll)


async def state(ctx, con, user):
    me, org = ctx.alerts, user["org_id"]
    s = await settings(con, org) or {"email_on": False, "min_severity": "high", "lang": "es", "chat": "", "linked_at": None, "code_until": None}
    people = (await one(con, "SELECT count(*) AS n FROM users WHERE org_id=%s AND deactivated_at IS NULL AND joined_at IS NOT NULL AND role IN ('customer','analyst','viewer')", (org,)))["n"]
    last = await rows(con, "SELECT a.kind,a.mark,COALESCE(t.number,a.number) AS number,s.channel,s.state,s.error,s.tries,a.created,s.done FROM alert_sends s "
                           "JOIN alerts a ON a.org_id=s.org_id AND a.id=s.alert_id "
                           "LEFT JOIN incidents i ON a.kind='case' AND i.org_id=a.org_id AND i.number=a.number LEFT JOIN tickets t ON t.org_id=i.org_id AND t.id=i.ticket_id "
                           "WHERE s.org_id=%s ORDER BY s.id DESC LIMIT 12", (org,))
    held = (await one(con, "SELECT count(*) AS n FROM alerts WHERE org_id=%s AND state='held'", (org,)))["n"]
    return {"mine": user["role"] == "customer", "email_ready": me.ready("email"), "telegram_ready": me.ready("telegram"), "bot": me.bot, "email_on": s["email_on"],
            "people": people, "min_severity": s["min_severity"], "lang": s["lang"], "linked_at": s["linked_at"] if s["chat"] else None, "held": held, "last": last}


def check(c, mail_settings):
    """Stops the start if a setting cannot be right."""
    if not isinstance(c["telegram_token"], str) or c["telegram_token"] and not re.fullmatch(r"[0-9]{3,20}:[A-Za-z0-9_-]{20,100}", c["telegram_token"]):
        raise SystemExit("config: alerts.telegram_token is not the token of a Telegram bot")        # never the value
    if c["operator_email"]:
        if not mail.valid(c["operator_email"]):
            raise SystemExit("config: alerts.operator_email is not an e-mail address")
        if not mail_settings["host"]:
            raise SystemExit("config: alerts.operator_email needs a mail account (the group mail)")


# --- the person who runs this installation
def tell_operator(word, folder):
    """`alert-operator WORD`. Uses only the settings file, so it also works when the database is down."""
    if word not in OPERATOR:
        sys.exit("alert-operator needs one of: " + ", ".join(OPERATOR))
    cfg = config.load()
    there = mail.check(cfg["mail"])
    check(cfg["alerts"], cfg["mail"])
    if not cfg["alerts"]["operator_email"] or not there:
        return print("operator alerts: off (alerts.operator_email is empty)")
    stamp = folder / f"operator-{word}.sent"
    try:
        if 0 <= time.time() - stamp.stat().st_mtime < 3600:
            return print("not sent: the same alert went out less than an hour ago")
    except OSError:
        pass
    es, en = OPERATOR[word]
    link = f"\n\n{console(cfg['base_url'])}" if cfg["base_url"] else ""
    sender, error = mail.SmtpMailer(cfg["mail"]), ""
    for gap in (0, 10, 60, 300):
        time.sleep(gap)
        try:
            sender.once(cfg["alerts"]["operator_email"], f"Ontagio: {es.partition('.')[0]}", f"Ontagio: {es}\n\nOntagio: {en}{link}\n")
            break
        except mail.Failed as exc:
            error = exc.word
            if exc.final:
                sys.exit(f"operator alert not sent: {error}")
    else:
        sys.exit(f"operator alert not sent: {error}")
    try:
        stamp.touch(mode=0o600)
    except OSError:
        pass                    # a full disk may be the very reason for this alert
    print("operator alert sent")
