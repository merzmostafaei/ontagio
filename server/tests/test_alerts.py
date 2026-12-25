"""Alerts and the real SMTP sender. The mail server and Telegram are small stand-ins on 127.0.0.1; nothing leaves this machine."""
import asyncio
import json
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from email import message_from_bytes, policy

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from homes import SERVER, home       # noqa: F401
from ontagio import alerts, config, keys, mail, signin
from ontagio.__main__ import add_user
from ontagio.app import make_app, tick
from ontagio.web_tools import Ctx
from test_server import H, PW, sign_in

TOKEN = "123456:" + "fake-token-for-tests"
SECRET = "smtp password 77"


# --- stand-ins
def certificate(folder, name="localhost"):
    key = ec.generate_private_key(ec.SECP256R1())
    who, t = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)]), datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(t - timedelta(days=1)).not_valid_after(t + timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), False).add_extension(x509.BasicConstraints(True, None), True).sign(key, hashes.SHA256()))
    c, k = folder / f"{name}.crt", folder / f"{name}.priv"
    c.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    k.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return c, k


class Post:
    """An SMTP server that keeps what it hears. `say` changes single answers, for example {"RCPT": "550 no"}."""
    def __init__(self, cert, tls=False, starttls=True, name="localhost"):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(*cert)
        self.tls, self.starttls, self.say, self.got, self.lines, self.clear = tls, starttls, {}, [], [], []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                s, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.talk, args=(s,), daemon=True).start()

    def talk(self, s):
        s.settimeout(10)
        try:
            safe = self.tls
            if safe:
                s = self.context.wrap_socket(s, server_side=True)
            f = s.makefile("rwb", buffering=0)
            f.write(b"220 hello\r\n")
            to = ""
            while line := f.readline():
                word, space, rest = line.decode().rstrip().partition(" ")
                word = word.upper()
                line = word + space + rest
                self.lines.append(line)
                if not safe:
                    self.clear.append(line)
                if word in self.say:
                    f.write(self.say[word].encode() + b"\r\n")
                elif word == "EHLO":
                    f.write(b"250-hi\r\n" + (b"250-STARTTLS\r\n" if self.starttls and not safe else b"") + b"250 AUTH PLAIN\r\n")
                elif word == "STARTTLS":
                    f.write(b"220 go\r\n")
                    s = self.context.wrap_socket(s, server_side=True)
                    f, safe = s.makefile("rwb", buffering=0), True
                elif word == "AUTH":
                    f.write(b"235 ok\r\n")
                elif word == "RCPT":
                    to = re.search("<(.*)>", line).group(1)
                    f.write(b"250 ok\r\n")
                elif word == "DATA":
                    f.write(b"354 go\r\n")
                    data = b""
                    while not data.endswith(b"\r\n.\r\n"):
                        data += f.read(65536)
                    self.got.append((to, message_from_bytes(data[:-5], policy=policy.default), data))
                    f.write(b"250 taken\r\n")
                else:
                    f.write(b"250 ok\r\n")
        except (OSError, ValueError):
            pass
        finally:
            s.close()

    def settings(self, **more):
        return {"host": "localhost", "port": self.port, "security": "tls" if self.tls else "starttls", "user": "u@mail.test", "password": SECRET,
                "from": "Ontagio <avisos@mail.test>"} | more

    def mailer(self, cert, **more):
        return mail.SmtpMailer(self.settings(**more), ssl.create_default_context(cafile=str(cert[0])))


@pytest.fixture
def post(tmp_path):
    made, cert = [], certificate(tmp_path)

    def make(**kind):
        p = Post(kind.pop("cert", cert), **kind)
        made.append(p)
        return p
    make.cert, make.folder = cert, tmp_path
    yield make
    for p in made:
        p.sock.shutdown(socket.SHUT_RDWR)       # wakes its thread
        p.sock.close()


class Bot:
    """Telegram's side: what the bot was asked to do, and what people wrote to it."""
    def __init__(self):
        self.calls, self.updates, self.trouble = [], [], None

    async def answer(self, request):
        assert request.match_info["token"] == TOKEN
        method, body = request.match_info["method"], await request.json()
        self.calls.append((method, body))
        if self.trouble and method == "sendMessage":
            status, extra = self.trouble
            return web.json_response({"ok": False, "description": "no: " + TOKEN, **extra}, status=status)
        if method == "getMe":
            return web.json_response({"ok": True, "result": {"username": "ontagio_test_bot"}})
        if method == "getUpdates":
            self.updates = [u for u in self.updates if u["update_id"] >= body["offset"]]
            return web.json_response({"ok": True, "result": self.updates[:100]})
        return web.json_response({"ok": True, "result": {}})

    def write(self, text, chat=555, kind="private"):
        self.updates.append({"update_id": 1000 + len(self.calls) * 100 + len(self.updates), "message": {"chat": {"id": chat, "type": kind}, "text": text}})

    def sent(self, chat=None):
        return [b["text"] for m, b in self.calls if m == "sendMessage" and chat in (None, b["chat_id"])]


class Box(mail.MemoryMailer):
    """Counts as a real account. `trouble`: what happens instead of sending."""
    real, trouble = True, None

    def once(self, to, subject, text):
        if self.trouble:
            raise self.trouble
        self.send(to, subject, text)

    def to(self, address):
        return [m for m in self.box if m["to"] == address and "inicio de sesión" not in m["subject"].lower()]


class World:
    def __init__(self, db, con):
        self.db, self.con, self.clients = db, con, []
        con.execute("SET lock_timeout='5s'")            # a mistake in a test shall fail, not hang

    async def begin(self, *, mailer=None, telegram=True, demo=False):
        """Also used in the middle of a test: the program starts again on the same data."""
        self.box = mailer or getattr(self, "box", None) or Box()
        cfg = config.defaults()
        cfg["alerts"] = cfg["alerts"] | {"telegram_token": TOKEN if telegram else ""}
        k = keys.Keys(b"k" * 32)
        self.door = signin.SignIn(self.db, k, self.box, "https://user:hidden@console.test/x?token=hidden#hidden")
        self.ctx = Ctx(self.db, k, cfg, self.box, self.door, demo)
        self.server = TestServer(make_app(self.ctx, background=False))
        await self.server.start_server()
        return self

    async def client(self, email):
        c = TestClient(self.server)
        await sign_in(c, self.door, email)
        self.clients.append(c)
        return c

    async def end(self):
        for c in self.clients:
            await c.close()
        self.clients = []
        await self.server.close()

    async def work(self):
        """Everything that follows a change, and one round of the clock."""
        await self.db.settle()
        await self.ctx.alerts.settle()
        await alerts.tick(self.ctx)
        await self.ctx.alerts.settle()

    async def ticket(self, org=1, severity="high", rule="ssh_bruteforce", stage=None, **data):
        async with self.db.tenant(org) as con:
            from ontagio import db as d, rules
            await d.lock_org(con, org)
            t = await rules.raise_ticket(con, org, None, rule, str(time.time_ns()), severity, d.now(), 1, data)
            if stage:
                await con.execute("UPDATE tickets SET stage=%s WHERE id=%s", (stage, t))
        await self.work()
        return self.con.execute("SELECT number FROM tickets WHERE id=%s", (t,)).fetchone()[0]

    def sends(self, what="state", org=1):
        return [r[0] for r in self.con.execute(f"SELECT {what} FROM alert_sends WHERE org_id=%s ORDER BY id", (org,))]

    async def due_now(self):
        """The senders must be at rest: self.con would wait for their row, and they for this thread."""
        await self.db.settle()
        await self.ctx.alerts.settle()
        self.con.execute("UPDATE alert_sends SET next_try=now() WHERE state='waiting'")


async def do(c, job, ok=True, **body):
    r = await c.post("/api/alerts/" + job, json=body, headers=H)
    assert (r.status == 200) == ok, await r.text()
    return await r.json()


async def on(c, email_on=True, min_severity="high", lang="es"):
    return await do(c, "settings", email_on=email_on, min_severity=min_severity, lang=lang)


async def linked(w, c, chat=555):
    code = (await do(c, "telegram-link"))["code"]
    w.bot.write("/start " + code, chat)
    await w.work()
    return code


@pytest.fixture
async def w(db, root, monkeypatch):
    world = World(db, root)
    world.bot = Bot()
    app = web.Application()
    app.router.add_post("/bot{token}/{method}", world.bot.answer)
    fake = TestServer(app)
    await fake.start_server()
    monkeypatch.setattr(alerts, "API", str(fake.make_url("")).rstrip("/"))
    await add_user(db, "one", "a@one.test", "Ana Secreta", PW)
    await add_user(db, "two", "b@two.test", "Bob Secreto", PW)
    await world.begin()
    yield world
    await world.end()
    await fake.close()


# --- the SMTP sender
def test_smtp_starttls_and_tls(post):
    for tls in (False, True):
        p = post(tls=tls)
        p.mailer(post.cert).once("ana@one.test", "¿Eres tú?\r\nBcc: x@evil.test", "Sí, señal ñ €\nhttps://console.test/link#a." + "x" * 120)
        (to, m, raw), = p.got
        assert to == "ana@one.test" and m["To"] == "ana@one.test" and m["Bcc"] is None and m["Subject"] == "¿Eres tú? Bcc: x@evil.test"
        assert m.get_content().replace("\r\n", "\n").startswith("Sí, señal ñ €\nhttps://console.test/link#a." + "x" * 120) and m.get_content_charset() == "utf-8" and raw.isascii()
        assert re.fullmatch(r"<[0-9a-f]{32}@mail\.test>", m["Message-ID"]) and "EHLO mail.test" in p.lines
        assert socket.gethostname() == "localhost" or socket.gethostname() not in "\n".join(p.lines) + raw.decode()
        assert set(p.clear) <= {"EHLO mail.test", "STARTTLS"}


def test_never_in_clear_text(post):
    for kind, say, word in (({"starttls": False}, {}, "no_tls"), ({}, {"STARTTLS": "454 not now"}, "no_tls"), ({}, {"STARTTLS": "220 go"}, "connection")):
        p = post(**kind)
        p.say = say
        with pytest.raises(mail.Failed, match=word):
            p.mailer(post.cert).once("ana@one.test", "s", "secret text")
        assert p.got == [] and not any(x.startswith(("AUTH", "MAIL", "DATA")) for x in p.lines)


def test_wrong_certificate(post):
    other = certificate(post.folder, "other.test")
    for tls in (False, True):
        unknown, wrong_name = post(tls=tls), post(tls=tls, cert=other)
        for p, trusted in ((unknown, other), (wrong_name, other)):
            with pytest.raises(mail.Failed, match="certificate"):
                p.mailer(trusted).once("ana@one.test", "s", "t")
            assert p.got == [] and not any(x.startswith("AUTH") for x in p.lines)
    with pytest.raises(mail.Failed, match="certificate"):
        mail.SmtpMailer(post().settings()).once("ana@one.test", "s", "t")           # the way the program really makes it


def test_no_injection_through_the_address(post):
    p = post()
    for bad in ("a@one.test\r\nBcc: x@evil.test", "a@one.test, x@evil.test", "a@one.test>\r\nDATA", "a b@one.test", "", "a", "<a@one.test>", "g:a@one.test;", None):
        with pytest.raises(mail.Failed) as e:
            p.mailer(post.cert).once(bad, "s", "t")
        assert e.value.final
    assert p.lines == []


def test_errors_have_fixed_words(post):
    for say, word, final in (({"AUTH": f"535 no {SECRET}"}, "login", False), ({"RCPT": "550 ana@one.test unknown"}, "address", True), ({"RCPT": "451 later"}, "busy", False),
                             ({"MAIL": "550 no"}, "refused", False), ({"DATA": "451 no"}, "busy", False)):
        p = post()
        p.say = say
        with pytest.raises(mail.Failed) as e:
            p.mailer(post.cert).once("ana@one.test", "s", "t")
        assert (e.value.word, e.value.final, str(e.value)) == (word, final, word) and p.got == []
    with pytest.raises(mail.Failed, match="connection"):
        post().mailer(post.cert, port=1).once("ana@one.test", "s", "t")


def test_sign_in_messages_are_tried_again_but_not_for_ever(post, monkeypatch, caplog):
    def wait(m):
        for t in list(m.going):
            t.join(10)
            assert not t.is_alive()
    p = post()
    m = p.mailer(post.cert)
    monkeypatch.setattr(mail, "GAPS", (0, .05, .05, .05))
    p.say = {"RCPT": "451 later"}
    m.send("ana@one.test", "s", "t")
    time.sleep(.03)
    p.say = {}
    wait(m)
    assert len(p.got) == 1
    p.say = {"AUTH": f"535 {SECRET} ana@one.test"}
    m.send("ana@one.test", "s", "t")
    wait(m)
    assert sum(x.startswith("AUTH") for x in p.lines) >= 5 and len(p.got) == 1         # 1 good, 4 refused
    p.say, n = {}, len(p.lines)
    monkeypatch.setattr(mail, "USEFUL", -1)             # its link is over
    m.send("ana@one.test", "s", "t")
    wait(m)
    assert len(p.lines) == n
    assert sum(mail.GAPS) < 600 and "e-mail not sent: login" in caplog.text and SECRET not in caplog.text and "ana@" not in caplog.text


def test_real_gaps_fit_the_life_of_a_link():
    assert mail.USEFUL < signin.LIVE and sum(mail.GAPS) < mail.USEFUL


def test_ending_does_not_wait_for_tries(post):
    p = post()
    p.say = {"AUTH": "454 later"}
    m = p.mailer(post.cert)
    m.send("ana@one.test", "s", "t")
    time.sleep(.3)                                      # now it waits 5 seconds for its second try
    t = time.time()
    m.close()
    assert time.time() - t < 2 and not m.going


def test_mail_settings():
    good = {"host": "smtp.mail.test", "port": 587, "security": "starttls", "user": "u", "password": "p", "from": "Ontagio <a@mail.test>"}
    assert mail.check(good) and mail.check(good | {"port": 465, "security": "tls"}) and not mail.check(config.defaults()["mail"])
    for bad in ({"host": ""}, {"host": "a b"}, {"host": 5}, {"port": "587"}, {"port": 0}, {"port": True}, {"security": "none"}, {"security": ""}, {"port": 465}, {"user": ""},
                {"password": ""}, {"password": "ñ"}, {"password": "a\nb"}, {"from": ""}, {"from": "nobody"}, {"from": "a@mail.test\r\nBcc: b@evil.test"}):
        with pytest.raises(SystemExit) as e:
            mail.check(good | bad)
        assert str(e.value).startswith("config: mail: ")


def test_alert_settings():
    there, none = {"host": "smtp.mail.test"}, {"host": ""}
    alerts.check({"telegram_token": TOKEN, "operator_email": "o@mail.test"}, there)
    for bad, m in (({"telegram_token": "secret-value"}, there), ({"operator_email": "o"}, there), ({"operator_email": "o@mail.test"}, none)):
        with pytest.raises(SystemExit) as e:
            alerts.check(config.defaults()["alerts"] | bad, m)
        assert "secret-value" not in str(e.value)


def test_secrets_from_the_environment(monkeypatch, tmp_path):
    file = tmp_path / "x.local.json"
    monkeypatch.setenv("ONTAGIO_CONFIG", str(file))
    monkeypatch.setenv("ONTAGIO_MAIL_PASSWORD", SECRET)
    monkeypatch.setenv("ONTAGIO_TELEGRAM_TOKEN", TOKEN)
    cfg = config.load()
    assert cfg["mail"]["password"] == SECRET and cfg["alerts"]["telegram_token"] == TOKEN and config.defaults()["mail"]["password"] == ""
    config.save_group("database", cfg["database"])
    assert SECRET not in file.read_text() and TOKEN not in file.read_text()


async def test_sign_in_goes_through_smtp(db, root, post):
    """The whole way: password, message from the mail server, link."""
    await add_user(db, "one", "a@one.test", "one", PW)
    p, w = post(), World(db, root)
    await w.begin(mailer=p.mailer(post.cert), telegram=False)
    c = TestClient(w.server)
    try:
        r = await (await c.post("/api/login", json={"email": "a@one.test", "password": PW}, headers=H)).json()
        for _ in range(100):
            if p.got:
                break
            await asyncio.sleep(.05)
        to, m, _ = p.got[0]
        token = re.search(r"/link\S*#(\S+)", m.get_content()).group(1)
        assert to == "a@one.test" and r["number"] not in m.get_content().replace(token, "")[:80]
        await c.post("/api/link/answer", json={"token": token, "answer": "yes", "number": r["number"]}, headers=H)
        assert await (await c.post("/api/login/status", json={}, headers=H)).json() == {"signed_in": True}
        await on(c)
        await w.ticket()
        assert [m["Subject"] for _, m, _ in p.got[1:]] == ["Ontagio: Ticket #1 · Gravedad: alta"] and w.sends() == ["sent"]
    finally:
        await c.close()
        await w.end()


# --- what a message contains
EVIL = "EVIL 203.0.113.9 web01 <b>x</b>\r\nBcc: x@evil.test"


async def test_only_the_listed_facts(w):
    c = await w.client("a@one.test")
    await on(c, min_severity="low")
    await linked(w, c)
    before = len(w.bot.sent())
    w.con.execute("UPDATE orgs SET name=%s,dpo=%s WHERE id=1", (EVIL, EVIL))
    w.con.execute("UPDATE users SET name=%s WHERE org_id=1", (EVIL,))
    a = w.con.execute("INSERT INTO agents(org_id,name,platform,token) VALUES(1,%s,%s,'t') RETURNING id", (EVIL, EVIL)).fetchone()[0]
    n = await w.ticket(rule=EVIL, src_ip=EVIL, service=EVIL, process=EVIL)
    w.con.execute("UPDATE tickets SET agent_id=%s,dedupe=%s,verdict=%s", (a, EVIL, EVIL))
    await c.post(f"/api/tickets/{n}", json={"action": "breach", "aware_at": time.time() - 30 * 3600 - 30}, headers=H)
    fields = {k: EVIL for k in ("nature", "data_types", "subjects", "records", "consequences", "measures")}
    await c.post("/api/incidents/1", json={"action": "save", "fields": fields}, headers=H)
    await w.ticket(rule="sip_bruteforce", severity="low", stage="L3", service="asterisk")
    foot, link = "\n\nOntagio. Nadie de Ontagio te pedirá nunca un código ni tu contraseña.\n", "\n\nhttps://console.test/"
    texts = ["Ticket #1\nGravedad: alta\nAviso de seguridad", "Ticket #1\nGravedad: alta\nCaso de brecha abierto\nQuedan 41 h 59 min de las 72 horas",
             "Ticket #2\nGravedad: baja\nMuchos intentos de entrada fallidos", "Ticket #2\nGravedad: baja\nMuchos intentos de entrada fallidos\nDebe mirarlo una persona (L3)"]
    assert sorted(w.bot.sent()[before:]) == sorted(t + link for t in texts)
    got = w.box.to("a@one.test")
    assert sorted(m["text"] for m in got) == sorted(t + link + foot for t in texts)
    assert {m["subject"] for m in got} == {"Ontagio: Ticket #1 · Gravedad: alta", "Ontagio: Ticket #2 · Gravedad: baja"}
    for method, body in w.bot.calls:
        assert "hidden" not in json.dumps(body) and (method != "sendMessage" or body["link_preview_options"] == {"is_disabled": True} and "parse_mode" not in body)


def test_the_text_itself():
    link = alerts.console("https://u:p@console.test:8443/a?b#c")
    assert link == "https://console.test:8443/" and alerts.console("http://localhost:8090") == "http://localhost:8090/"
    assert "EVIL" not in "".join(alerts.message("l3", EVIL, link, number=5, severity=EVIL, rule=EVIL))
    for field in ("number", "count", "left"):
        with pytest.raises((ValueError, TypeError)):
            alerts.message("case" if field != "count" else "more", "en", link, **{field: EVIL})
    assert "The 72 hours ended 2 h 5 min ago" in alerts.message("case", "en", link, number=1, severity="high", left=-7500)[1]
    from ontagio import rules
    for rule in [r for r, *_ in rules.THRESHOLD.values()] + ["ssh_success_after_failures", "agent_silent", "signin_denied", "second_factor_guessing"]:
        assert rule in alerts.TITLES and not re.search("ssh|sip|asterisk|lab|wazuh", " ".join(alerts.TITLES[rule]), re.I)


# --- when
async def test_off_until_switched_on_and_no_old_news(w):
    await w.ticket()
    c = await w.client("a@one.test")
    s = (await (await c.get("/api/state")).json())["alerts"]
    assert not s["email_on"] and s["linked_at"] is None and s["min_severity"] == "high" and s["email_ready"] and s["telegram_ready"]
    assert w.sends() == [] and "nothing_on" in str(await do(c, "test", ok=False))
    await on(c)
    await w.work()
    assert w.sends() == []                              # the ticket from before is no news
    for severity in ("low", "medium"):
        await w.ticket(severity=severity)
    assert w.sends() == []
    await w.ticket(severity="critical")
    assert w.sends() == ["sent"] and "crítica" in w.box.to("a@one.test")[-1]["text"]
    await on(c, min_severity="low", lang="en")
    await w.work()
    assert w.sends() == ["sent"]                        # lower severities count from now on
    await w.ticket(severity="low")
    assert "Severity: low" in w.box.to("a@one.test")[-1]["text"]
    await on(c, email_on=False)
    await w.ticket()
    assert len(w.sends()) == 2


async def test_raised_to_l3_once(w):
    c = await w.client("a@one.test")
    await on(c)
    n = await w.ticket(severity="medium")
    assert w.sends() == []
    await c.post(f"/api/tickets/{n}", json={"action": "escalate"}, headers=H)
    for _ in range(3):
        await w.work()
    assert w.sends() == ["sent"] and "(L3)" in w.box.to("a@one.test")[-1]["text"]


async def test_the_ticket_change_alone_is_enough(w):
    """Without waiting for the clock."""
    c = await w.client("a@one.test")
    await on(c)
    w.work, real = (lambda: asyncio.sleep(0)), w.work
    await w.ticket()
    await w.db.settle()
    await w.ctx.alerts.settle()
    assert w.sends() == ["sent"]
    w.work = real


@pytest.mark.parametrize("closed", [False, True])           # a closed ticket can have a breach case too
async def test_reminders_with_moved_time(w, closed):
    c = await w.client("a@one.test")
    await on(c)
    n = await w.ticket()
    if closed:
        await c.post(f"/api/tickets/{n}", json={"action": "resolved"}, headers=H)
    await c.post(f"/api/tickets/{n}", json={"action": "breach", "aware_at": time.time() - 60}, headers=H)
    await w.work()
    count = len(w.sends())

    async def at(hours_left):
        w.con.execute("UPDATE incidents SET aware_at=now()-interval '72 hours'+%s", (timedelta(hours=hours_left, seconds=30),))
        for _ in range(3):
            await w.work()
        nonlocal count
        new, count = len(w.sends()) - count, len(w.sends())
        return new, w.box.to("a@one.test")[-1]["text"]
    assert (await at(48.1))[0] == 0
    for left, words in ((47.9, "Quedan 47 h 54 min"), (24, None), (23.9, "Quedan 23 h 54 min"), (5.9, "Quedan 5 h 54 min"), (0.9, "Quedan 0 h 54 min"), (-0.1, "terminaron hace 0 h 5 min")):
        new, text = await at(left)
        assert (new, words is None or words in text) == (words is not None, True), left
    assert (await at(-50))[0] == 0                      # each only once


async def test_reminders_stop_and_do_not_pile_up(w):
    c = await w.client("a@one.test")
    await on(c)
    for _ in range(2):
        await c.post(f"/api/tickets/{await w.ticket()}", json={"action": "breach", "aware_at": time.time() - 60}, headers=H)
    await c.post("/api/incidents/1", json={"action": "approve"}, headers=H)
    before = len(w.sends())
    # approved is not notified: reminders go on. Ontagio was off for days: one message, not three
    w.con.execute("UPDATE incidents SET aware_at=now()-interval '67 hours'")
    await w.work()
    assert len(w.sends()) == before + 2 and w.con.execute("SELECT count(*) FROM alerts WHERE kind='case' AND mark=6").fetchone()[0] == 2
    # a reminder that could not leave is dropped when the case is finished, or when the next one takes its place
    w.box.trouble = mail.Failed("connection")
    w.con.execute("UPDATE incidents SET aware_at=now()-interval '71 hours 30 minutes'")
    await w.work()
    await c.post("/api/incidents/1", json={"action": "notified"}, headers=H)
    await c.post("/api/incidents/2", json={"action": "dismiss", "reason": "no personal data"}, headers=H)
    w.box.trouble, mails = None, len(w.box.box)
    w.con.execute("UPDATE incidents SET aware_at=now()-interval '73 hours'")
    await w.due_now()
    await w.work()
    assert w.sends()[-2:] == ["skipped", "skipped"] and len(w.box.box) == mails


async def test_reminders_of_a_reopened_case(w):
    """They go on where the clock is now. What was sent is not sent again; what was dropped with the dismissal goes out if it is the one due now."""
    c = await w.client("a@one.test")
    await on(c)
    await c.post(f"/api/tickets/{await w.ticket()}", json={"action": "breach", "aware_at": time.time() - 60}, headers=H)

    async def at(hours_left):
        w.con.execute("UPDATE incidents SET aware_at=now()-interval '72 hours'+%s", (timedelta(hours=hours_left, seconds=30),))
        await w.due_now()
        await w.work()

    async def case(action):
        assert (await c.post("/api/incidents/1", json={"action": action, "reason": "that was a mistake"}, headers=H)).status == 200
        await w.work()
    await at(47)
    count = len(w.box.box)
    await case("dismiss")
    await case("reopen")
    await at(46)
    assert len(w.box.box) == count          # the one of 48 hours had been sent
    w.box.trouble = mail.Failed("connection")
    await at(23)                            # this one could not leave
    w.box.trouble = None
    await c.post("/api/incidents/1", json={"action": "dismiss", "reason": "that was a mistake"}, headers=H)
    await w.due_now()
    await w.work()
    assert len(w.box.box) == count and w.sends()[-1] == "skipped"
    await case("reopen")
    assert len(w.box.box) == count + 1 and "Quedan 23 h" in w.box.box[-1]["text"] and w.sends()[-1] == "sent"
    await case("dismiss")
    await at(3)                             # finished: silent
    assert len(w.box.box) == count + 1
    await at(-5)
    await case("reopen")                    # reopened when the time is already over: said once
    assert len(w.box.box) == count + 2 and "terminaron hace" in w.box.box[-1]["text"]
    await at(-6)
    assert len(w.box.box) == count + 2


# --- outbox
async def test_restart_in_the_middle(w, monkeypatch):
    c = await w.client("a@one.test")
    await on(c)
    # saved, but the program ends before it looks: the clock finds it
    monkeypatch.setattr(w.ctx.alerts, "closing", True)
    await w.ticket()
    assert w.sends() == []
    await w.end()
    await w.begin()
    await w.work()
    assert w.sends() == ["sent"] and len(w.box.to("a@one.test")) == 1
    # taken, and the program ends before sending: after five minutes somebody else sends it, not earlier
    monkeypatch.setattr(w.ctx.alerts, "deliver", lambda *a: asyncio.sleep(0))
    await w.ticket()
    async with w.db.tenant(1) as con:
        assert await alerts.take(con, 1, "email", w.ctx.keys, "x")
    await w.end()
    await w.begin()
    await w.work()
    assert w.sends() == ["sent", "waiting"]
    w.con.execute("UPDATE alert_sends SET next_try=next_try-interval '5 minutes' WHERE state='waiting'")
    await w.work()
    assert w.sends() == ["sent", "sent"] and len(w.box.to("a@one.test")) == 2
    # sent, and the program ends before it is marked: it arrives twice. This is "at least once".
    w.con.execute("UPDATE alert_sends SET state='waiting',next_try=now() WHERE id=(SELECT max(id) FROM alert_sends)")
    await w.work()
    assert len(w.box.to("a@one.test")) == 3
    for _ in range(3):
        await w.end()
        await w.begin()
        await w.work()
    assert len(w.box.to("a@one.test")) == 3


async def test_two_senders_take_each_message_once(w):
    c = await w.client("a@one.test")
    await on(c)
    w.box.trouble = mail.Failed("connection")
    for _ in range(4):
        await w.ticket()
    w.box.trouble = None
    await w.due_now()
    other = alerts.Alerts(w.ctx)
    await asyncio.gather(*(x.deliver(1, "email") for x in (w.ctx.alerts, other, w.ctx.alerts, other)))
    assert w.sends() == ["sent"] * 4 and len(w.box.to("a@one.test")) == 4


async def test_failures_grow_and_end(w, caplog):
    c = await w.client("a@one.test")
    await on(c)
    w.box.trouble = mail.Failed("connection")
    await w.ticket()
    waits = []
    while w.sends() == ["waiting"]:
        waits.append(w.con.execute("SELECT extract(epoch FROM next_try-now()) FROM alert_sends").fetchone()[0])
        assert len(waits) < 20
        await w.due_now()
        await w.work()
    assert len(waits) == alerts.TRIES - 1 and waits == sorted(waits) and waits[0] > 50 and waits[-1] > 40000
    last = (await (await c.get("/api/state")).json())["alerts"]["last"][0]
    assert (last["state"], last["error"], last["tries"]) == ("failed", "connection", alerts.TRIES)
    w.box.trouble = mail.Failed("address", final=True)
    await w.ticket()
    assert w.sends("tries")[-1] == 1 and w.sends()[-1] == "failed"
    w.box.trouble = ValueError("a@one.test")                # an error nobody thought of
    await w.ticket()
    assert "a@one.test" not in caplog.text and "Traceback" not in caplog.text


async def test_the_hourly_limit(w):
    c = await w.client("a@one.test")
    await on(c)
    n = await w.ticket()
    async with w.db.tenant(1) as con:
        for i in range(2, 60):
            await con.execute("INSERT INTO tickets(org_id,number,rule,dedupe,severity,stage,count,first_ts,last_ts,data) VALUES(1,%s,'x',%s,'high','L3',1,now(),now(),'{}')", (i, str(i)))
        con.tickets_changed = True
    await w.work()
    mails = w.box.to("a@one.test")
    assert len(mails) == 15 and mails[-1]["text"].startswith("45 avisos más.")           # 14 tickets and one for the rest
    # the clock of a breach still gets through
    await c.post(f"/api/tickets/{n}", json={"action": "breach", "aware_at": time.time() - 71.5 * 3600}, headers=H)
    await w.work()
    assert "Quedan 0 h 29 min" in w.box.to("a@one.test")[-1]["text"]
    for _ in range(3):
        await w.ticket()
    assert len(w.box.to("a@one.test")) == 16 and (await (await c.get("/api/state")).json())["alerts"]["held"] == 3
    w.con.execute("UPDATE alerts SET created=created-interval '61 minutes'")
    await w.work()
    assert w.box.to("a@one.test")[-1]["text"].startswith("3 avisos más.")
    assert w.con.execute("SELECT count(*) FROM alerts WHERE state='held'").fetchone()[0] == 0


async def test_ingest_does_not_wait_for_a_slow_channel(w):
    c = await w.client("a@one.test")
    await on(c)
    sending, go_on, sent = threading.Event(), threading.Event(), []

    def once(*a):                       # a mail server that does not answer until the test lets it
        sending.set()
        assert go_on.wait(30)
        sent.append(a)
    w.box.once = once
    r = await (await c.post("/api/agents", json={"name": "h", "platform": "x"}, headers=H)).json()
    try:
        for i in range(3):
            events = [{"uid": f"event-{i}-{n:05d}", "kind": k, "service": "ssh", "ts": time.time(), "src_ip": f"203.0.113.{i}"} for n, k in enumerate(["ssh.failed"] * 6 + ["ssh.accepted"])]
            x = await c.post("/ingest", json={"events": events}, headers={"Authorization": "Bearer " + r["token"]})
            assert (await x.json())["stored"] == 7
            await w.db.settle()
        assert w.con.execute("SELECT count(*) FROM tickets").fetchone()[0] == 3
        assert await asyncio.to_thread(sending.wait, 10) and not sent
        # And no transaction is open while it waits. Short ones of the search for new alerts may still be ending; one that is
        # held during the sending would never go away, because the sending has no end here.
        end = time.time() + 5
        while w.con.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND usename='ontagio_app' AND state LIKE 'idle in transaction%'").fetchone()[0]:
            assert time.time() < end, "a transaction stays open during the sending"
            await asyncio.sleep(.05)
        assert not sent
    finally:
        go_on.set()
    await w.ctx.alerts.settle()
    assert sent


# --- one company and another
async def test_companies_are_apart(w):
    a, b = await w.client("a@one.test"), await w.client("b@two.test")
    await on(a)
    await on(b)
    await linked(w, a, 555)
    await linked(w, b, 777)
    w.box.box.clear()
    before = len(w.bot.sent(777))
    await w.ticket(org=1)
    assert [m["to"] for m in w.box.box] == ["a@one.test"] and len(w.bot.sent(555)) == 2 and len(w.bot.sent(777)) == before
    assert (await (await b.get("/api/state")).json())["alerts"]["last"] == []
    async with w.db.tenant(2) as con:
        for t in ("alerts", "alert_sends"):
            assert await alerts.rows(con, f"SELECT * FROM {t}") == []
        assert (await con.execute("UPDATE alert_settings SET chat='x' WHERE org_id=1")).rowcount == 0
    # a dead channel of one does not hold the other
    real = w.box.once

    def once(to, subject, text):
        if to == "a@one.test":
            time.sleep(1.5)
            raise mail.Failed("connection")
        real(to, subject, text)
    w.box.once = once
    async with w.db.tenant(1) as con:
        for i in range(10, 15):
            await con.execute("INSERT INTO tickets(org_id,number,rule,dedupe,severity,stage,count,first_ts,last_ts,data) VALUES(1,%s,'x',%s,'high','L3',1,now(),now(),'{}')", (i, str(i)))
        con.tickets_changed = True
    t = time.time()
    w.work, work = (lambda: asyncio.sleep(0)), w.work
    await w.ticket(org=2)
    while w.sends(org=2)[:1] != ["sent"]:
        await asyncio.sleep(.02)
        assert time.time() - t < 1.4
    w.work = work
    await w.ctx.alerts.settle()


async def test_only_active_people_of_the_company(w):
    await add_user(w.db, "one", "old@one.test", "Old", PW)
    c = await w.client("a@one.test")
    await on(c)
    w.box.trouble = mail.Failed("connection")
    await w.ticket()
    w.con.execute("UPDATE users SET deactivated_at=now() WHERE email='old@one.test'")
    w.box.trouble = None
    await w.due_now()
    await w.work()
    assert sorted(w.sends()) == ["sent", "skipped"] and w.box.to("old@one.test") == []
    await w.ticket()
    assert len(w.sends()) == 3
    w.con.execute("UPDATE orgs SET deactivated_at=now() WHERE id=1")
    await w.ticket()
    assert len(w.sends()) == 3


# --- the page
async def test_who_may_change(w):
    await add_user(w.db, "one", "v@one.test", "V", PW, "customer")
    a, v = await w.client("a@one.test"), await w.client("v@one.test")
    w.con.execute("UPDATE users SET role='viewer' WHERE email='v@one.test'")
    for job in ("settings", "test", "telegram-link", "telegram-unlink"):
        r = await v.post("/api/alerts/" + job, json={"email_on": True, "min_severity": "low", "lang": "es"}, headers=H)
        assert r.status == 403 and (await a.post("/api/alerts/" + job, json={})).status == 403
    assert (await TestClient(w.server).post("/api/alerts/test", json={}, headers=H)).status == 401
    assert (await a.post("/api/alerts/nothing", json={}, headers=H)).status == 404
    assert w.con.execute("SELECT count(*) FROM alert_settings").fetchone()[0] == 0
    for bad in ({}, {"email_on": 1, "min_severity": "high", "lang": "es"}, {"email_on": True, "min_severity": "all", "lang": "es"}, {"email_on": True, "min_severity": "low", "lang": "fa"}):
        assert "bad_settings" in str(await do(a, "settings", ok=False, **bad))
    await on(a)
    await linked(w, a)
    await do(a, "telegram-unlink")
    log = [str(r) for r in w.con.execute("SELECT actor,user_id,action,target,details FROM audit WHERE action LIKE 'alerts.%' ORDER BY id")]
    assert [re.search(r"alerts\.\w+", x).group() for x in log] == ["alerts.save", "alerts.telegram_code", "alerts.telegram_on", "alerts.telegram_off"]
    assert "@" not in "".join(log) and "555" not in "".join(log)


async def test_test_message_has_a_limit(w):
    await add_user(w.db, "one", "other@one.test", "O", PW)
    c = await w.client("a@one.test")
    await on(c)
    for _ in range(3):
        await do(c, "test")
    assert "too_many_tests" in str(await do(c, "test", ok=False))
    await w.work()
    assert len(w.box.to("a@one.test")) == 3 and w.box.to("other@one.test") == [] and "Mensaje de prueba" in w.box.to("a@one.test")[0]["text"]


async def test_without_accounts(db, root):
    w = World(db, root)
    await add_user(db, "one", "a@one.test", "one", PW)
    await w.begin(mailer=mail.MemoryMailer(), telegram=False)
    try:
        c = await w.client("a@one.test")
        assert "no_mail_account" in str(await do(c, "settings", ok=False, email_on=True, min_severity="high", lang="es")) and "no_bot" in str(await do(c, "telegram-link", ok=False))
    finally:
        await w.end()


# --- Telegram
async def test_link_and_unlink(w):
    c = await w.client("a@one.test")
    code = await linked(w, c)
    s = (await (await c.get("/api/state")).json())["alerts"]
    assert s["linked_at"] and s["bot"] == "ontagio_test_bot" and "vinculado" in w.bot.sent(555)[0]
    stored = "".join(str(r) for r in w.con.execute("SELECT * FROM alert_settings"))
    assert "555" not in re.sub(r"datetime.*?\)", "", stored) and code not in stored
    assert "already_linked" in str(await do(c, "telegram-link", ok=False))
    # the same code again, from another chat
    w.bot.write("/start " + code, 666)
    await w.work()
    await w.ticket()
    assert len(w.bot.sent(555)) == 2 and w.bot.sent(666) == []
    # unlinking works at once, also for what was waiting
    w.bot.trouble = (500, {})
    await w.ticket()
    assert w.sends()[-1] == "waiting"
    await do(c, "telegram-unlink")
    w.bot.trouble = None
    n = len(w.bot.sent())
    await w.due_now()
    await w.ticket()
    assert w.sends()[-1] == "skipped" and len(w.bot.sent()) == n


async def test_codes_are_short_lived_and_guessing_is_limited(w):
    a, b = await w.client("a@one.test"), await w.client("b@two.test")
    old = (await do(a, "telegram-link"))["code"]
    code = (await do(a, "telegram-link"))["code"]
    assert re.fullmatch(r"1-[A-Z0-9]{16}", code)

    def is_linked():
        return [r[0] != "" for r in w.con.execute("SELECT chat FROM alert_settings ORDER BY org_id")]
    for text, chat, kind in ((old, 1, "private"), ("2" + code[1:], 2, "private"), ("99" + code[1:], 3, "private"), (code, -4, "group"), (code.lower(), 5, "private"), (code + "x", 6, "private"),
                             (EVIL, 7, "private"), ("/start", 8, "private"), ("9" * 17 + code[1:], 9, "private")):
        w.bot.write(text, chat, kind)
    w.bot.updates += [{"update_id": 9000 + i, "message": m} for i, m in enumerate([None, 5, {}, {"chat": 1, "text": code}, {"chat": {"id": "1", "type": "private"}, "text": code}])]
    await w.work()
    assert is_linked() == [False] and w.bot.sent() == [] and w.con.execute("SELECT count(*) FROM alert_settings").fetchone()[0] == 1
    w.bot.updates = []
    w.con.execute("UPDATE alert_settings SET code_until=now()-interval '1 second'")
    w.bot.updates = [{"update_id": 9100, "message": {"chat": {"id": 10, "type": "private"}, "text": code}}]
    await w.work()
    assert is_linked() == [False]
    code = (await do(a, "telegram-link"))["code"]
    # five wrong ones, and this chat is not heard for ten minutes, not even with the right one
    w.bot.updates = [{"update_id": 9200 + i, "message": {"chat": {"id": 11, "type": "private"}, "text": t}} for i, t in enumerate([f"1-{'ABCDEFGHJKMNPQR'}{x}" for x in "23456"] + [code])]
    await w.work()
    assert is_linked() == [False]
    w.bot.updates = [{"update_id": 9300, "message": {"chat": {"id": 12, "type": "private"}, "text": "/start@ontagio_test_bot " + code}}]
    await w.work()
    assert is_linked() == [True]
    for _ in range(5):
        await do(b, "telegram-link")
    assert "too_many_codes" in str(await do(b, "telegram-link", ok=False))


async def test_a_lost_server_key_unlinks(w):
    """After new-key the number of the chat cannot be read: nothing is sent, the page says "not linked", and it can be linked again."""
    c = await w.client("a@one.test")
    await linked(w, c)
    n = len(w.bot.sent())
    w.ctx.keys = keys.Keys(b"n" * 32)
    await w.ticket()
    assert w.sends() == ["skipped"] and len(w.bot.sent()) == n
    assert (await (await c.get("/api/state")).json())["alerts"]["linked_at"] is None
    await linked(w, c)
    await w.ticket()
    assert w.sends()[-1] == "sent"


async def test_guessed_codes_raise_an_alert(w):
    """The ticket that sign-in opens by itself (S1) comes through too, with fixed words."""
    c = await w.client("a@one.test")
    await on(c)
    async with w.db.door() as con:
        u = await signin.user_by_email(con, "a@one.test")
    await w.door._guessing(u)
    await w.work()
    assert "Alguien prueba códigos de acceso" in w.box.to("a@one.test")[-1]["text"]


async def test_the_code_dies_with_the_account(w):
    c = await w.client("a@one.test")
    code = (await do(c, "telegram-link"))["code"]
    w.con.execute("UPDATE users SET deactivated_at=now() WHERE id=1")
    w.bot.write(code)
    await w.work()
    assert w.bot.sent() == []


async def test_messages_to_the_bot_are_only_read_when_needed(w):
    c = await w.client("a@one.test")
    w.ctx.alerts.listen_until = 0
    await w.work()
    assert w.bot.calls == []
    await linked(w, c)
    assert [m for m, _ in w.bot.calls][:2] == ["getMe", "getUpdates"]


async def test_telegram_trouble(w, caplog, monkeypatch):
    c = await w.client("a@one.test")
    await linked(w, c)
    for trouble, state, word in (((429, {"parameters": {"retry_after": 7200}}), "waiting", "busy"), ((502, {}), "waiting", "busy"), ((401, {}), "waiting", "login"),
                                 ((403, {}), "failed", "address"), ((302, {}), "waiting", "busy")):
        w.bot.trouble = trouble
        await w.ticket()
        assert (w.sends()[-1], w.sends("error")[-1]) == (state, word), trouble
    assert w.con.execute("SELECT next_try>now()+interval '119 minutes' FROM alert_sends ORDER BY id LIMIT 1").fetchone()[0]
    monkeypatch.setattr(alerts, "API", "http://127.0.0.1:1")
    await w.ticket()
    await do(c, "telegram-unlink")
    await do(c, "telegram-link")
    await w.work()
    assert w.sends("error")[-1] == "connection" and TOKEN not in caplog.text and "555" not in caplog.text
    assert TOKEN not in await (await c.get("/api/state")).text()


async def test_demo_makes_no_network_call(db, root, monkeypatch):
    def never(*a, **k):
        raise AssertionError("network")
    monkeypatch.setattr(mail.smtplib, "SMTP", never)
    monkeypatch.setattr(alerts.aiohttp, "ClientSession", never)
    w = World(db, root)
    await add_user(db, "one", "a@one.test", "one", PW)
    await w.begin(mailer=mail.MemoryMailer(), telegram=True, demo=True)         # even with a token in the settings
    try:
        c = await w.client("a@one.test")
        await on(c)
        assert "no_bot" in str(await do(c, "telegram-link", ok=False))
        await w.ticket()
        await tick(w.ctx)
        await w.ctx.alerts.settle()
        assert w.sends() == ["sent"] and "Gravedad: alta" in w.box.box[-1]["text"] and w.ctx.alerts.http is None
    finally:
        await w.end()


async def test_rights_in_the_database(w, root):
    c = await w.client("a@one.test")
    await on(c)
    await w.ticket()
    for t in ("alert_settings", "alerts", "alert_sends"):
        for right in ("DELETE", "TRUNCATE"):
            assert not root.execute("SELECT has_table_privilege('ontagio_app',%s,%s)", (t, right)).fetchone()[0]
        assert not root.execute("SELECT has_table_privilege('ontagio_login',%s,'SELECT')", (t,)).fetchone()[0]
    with pytest.raises(Exception, match="row-level security"):
        async with w.db.tenant(2) as con:
            await con.execute("INSERT INTO alerts(org_id,kind,state) VALUES(1,'test','out')")
    with pytest.raises(Exception, match="foreign key"):
        async with w.db.tenant(2) as con:
            await con.execute("INSERT INTO alert_sends(org_id,alert_id,channel) VALUES(2,1,'telegram')")


# --- the command for the operator, as a real program and without any database
def test_alert_operator(post, tmp_path):
    for bad in ("", "the server web01 is down", "backup_failed\nBcc: x"):
        with pytest.raises(SystemExit, match="needs one of"):
            alerts.tell_operator(bad, tmp_path)
    p, box = post(), tmp_path / "home"
    box.mkdir()
    file = box / "x.local.json"

    def run(word, **more):
        file.write_text(json.dumps({"mail": p.settings(), "alerts": {"operator_email": "op@mail.test"}} | more))
        file.chmod(0o600)
        done = subprocess.run([sys.executable, "-m", "ontagio", "alert-operator", word], cwd=SERVER, capture_output=True, text=True, timeout=30,
                              env={"PATH": "/usr/bin:/bin", "ONTAGIO_CONFIG": str(file), "ONTAGIO_DATA": str(box), "SSL_CERT_FILE": str(post.cert[0])})
        assert SECRET not in done.stdout + done.stderr and "op@" not in done.stdout + done.stderr
        return done.returncode, done.stdout + done.stderr
    assert "off" in run("backup_failed", mail={}, alerts={})[1] and p.got == []
    p.say = {"RCPT": "550 no"}
    assert run("backup_failed")[0] == 1
    p.say = {}
    assert run("backup_failed") == (0, "operator alert sent\n")
    assert "less than an hour" in run("backup_failed")[1]
    assert [to for to, *_ in p.got] == ["op@mail.test"] and "ha fallado una copia de seguridad" in p.got[0][1].get_content() and "a backup failed" in p.got[0][1].get_content()
    assert not (box / "pg").exists()                    # it did not start a database


def test_a_half_filled_account_stops_the_start(home):
    """And without one, the start says plainly that nothing is sent."""
    import signal

    from homes import free_port
    run = subprocess.run([sys.executable, "-c", "import asyncio,os\nfrom pathlib import Path\nfrom ontagio import keys,pg\nfrom ontagio.db import DB\nfrom ontagio.__main__ import add_user\n"
                          "keys.load(Path(os.environ['ONTAGIO_DATA'])/'server.key',may_create=True)\nc=pg.Cluster(Path(os.environ['ONTAGIO_DATA']),fast=True).start()\nc.prepare('ontagio')\n"
                          "async def go():\n d=await DB(c,'ontagio').open()\n await add_user(d,'one','a@one.test','one','a long password 1')\n await d.close()\n"
                          "asyncio.run(go())\nc.stop_if_idle()"], cwd=SERVER, env=home.env, capture_output=True, text=True, timeout=40)
    assert run.returncode == 0, run.stderr
    file = home.folder / "settings.local.json"
    good = json.loads(file.read_text())
    file.write_text(json.dumps(good | {"mail": {"password": SECRET}}))
    out = home.run("serve", "--port", free_port(), ok=False)
    assert "config: mail: host is missing" in out and SECRET not in out
    good["database"] = json.loads(file.read_text())["database"]
    file.write_text(json.dumps(good))
    p = home.start("serve", "--port", free_port())
    try:
        assert "messages are NOT sent" in p.stdout.readline()
    finally:
        p.send_signal(signal.SIGINT)
        p.wait(15)


def test_no_text_of_errors_in_the_log():
    """log.exception would print addresses and the token from below."""
    source = (SERVER / "ontagio/alerts.py").read_text() + (SERVER / "ontagio/mail.py").read_text()
    assert "log.exception" not in source and "set_debuglevel" not in source
