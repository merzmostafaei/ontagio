"""E-mail. Without a mail account in the settings, messages are only written to local files."""
import asyncio
import logging
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime, parseaddr

from .db import now

log = logging.getLogger("ontagio")
GAPS = (0, 5, 20, 60, 120)      # seconds before each try of a sign-in message
USEFUL = 480                    # after these seconds its link or code is (almost) over: no more tries
WAITING = 200                   # sign-in messages on their way at the same time
TIMEOUT = 15                    # seconds for each step of the conversation with the mail server
_ADDRESS = re.compile(r"[^@\s,;:<>\"()\[\]\\\x00-\x1f\x7f]+@[^@\s,;:<>\"()\[\]\\\x00-\x1f\x7f]+")


class Failed(Exception):
    """Not sent. Only a fixed word: the server's own answer may repeat an address and never reaches a log or the page.
    final: another try would not help. wait: seconds that the other side asked for."""
    def __init__(self, word, final=False, wait=0):
        super().__init__(word)
        self.word, self.final, self.wait = word, final, wait


def valid(address):
    return isinstance(address, str) and len(address) <= 254 and bool(_ADDRESS.fullmatch(address))


def build(sender, to, subject, text):
    """Raises ValueError for anything that could add a header or a second receiver."""
    if not valid(to):
        raise ValueError("not one plain address")
    m = EmailMessage(policy=SMTP.clone(cte_type="7bit"))
    m["From"], m["To"], m["Subject"] = sender or "Ontagio <no-reply@localhost>", to, re.sub(r"[\s\x00-\x1f\x7f]+", " ", subject)
    # Our own domain, so that the name of this machine stays here.
    m["Date"], m["Message-ID"] = format_datetime(now()), f"<{secrets.token_hex(16)}@{domain(sender)}>"
    m["Auto-Submitted"] = "auto-generated"
    m.set_content(text)
    return m


def domain(sender):
    return parseaddr(sender)[1].rpartition("@")[2] or "localhost"


async def aside(f, *args, seconds):
    """Runs f on a thread of its own: a slow mail server must not use up the threads that check passwords, nor hold up the end."""
    loop = asyncio.get_running_loop()
    done = loop.create_future()

    def tell(result, exc):
        if not done.done():
            done.set_exception(exc) if exc else done.set_result(result)

    def run():
        result = error = None
        try:
            result = f(*args)
        except Exception as exc:
            error = exc
        try:
            loop.call_soon_threadsafe(tell, result, error)
        except RuntimeError:
            pass                # the program has ended meanwhile
    threading.Thread(target=run, daemon=True).start()
    return await asyncio.wait_for(done, seconds)


class FileMailer:
    """The stand-in: one file per message, readable only by the owner. Nothing is sent."""
    real = False

    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)

    def send(self, to, subject, text):
        path = self.folder / f"{time.time_ns()}.txt"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f"To: {to}\nSubject: {subject}\n\n{text}")

    def close(self):
        pass


def forget(folder, address):
    """Messages saved by the stand-in for somebody whose data are erased. Returns how many there were."""
    found = [f for f in folder.glob("*.txt") if f.read_text(encoding="utf-8").startswith(f"To: {address}\n")]
    for f in found:
        f.unlink()
    return len(found)


class MemoryMailer:
    """For the tests and demo mode."""
    real = False

    def __init__(self):
        self.box = []

    def send(self, to, subject, text):
        self.box.append({"ts": time.time(), "to": to, "subject": subject, "text": text})
        del self.box[:-50]

    once = send

    def close(self):
        pass


LOCAL = ("127.0.0.1", "::1")


class SmtpMailer:
    """A real mail account, always over TLS with the certificate and the name checked. There is no way back to clear text.
    The one exception is security "local": a mailbox for tests on this same computer, reached at 127.0.0.1 and nowhere else."""
    real = True

    def __init__(self, cfg, context=None):
        self.cfg, self.context = cfg, context or ssl.create_default_context()
        self.local = cfg["security"] == "local"
        assert not self.local or cfg["host"] in LOCAL
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.closing, self.turn, self.going = threading.Event(), threading.Semaphore(4), set()

    def once(self, to, subject, text):
        """One try. Returns when the server has taken the message; otherwise Failed."""
        c, s = self.cfg, None
        try:
            message = build(c["from"], to, subject, text)
        except ValueError:
            raise Failed("address", final=True) from None
        kind = {"timeout": TIMEOUT, "local_hostname": domain(c["from"])}        # without it smtplib tells the name of this machine
        try:
            if self.local:
                s = smtplib.SMTP(c["host"], c["port"], **kind)
                s.send_message(message, parseaddr(c["from"])[1], [to])
                return
            if c["security"] == "tls":
                s = smtplib.SMTP_SSL(c["host"], c["port"], context=self.context, **kind)
            else:
                s = smtplib.SMTP(c["host"], c["port"], **kind)
                try:
                    code = s.starttls(context=self.context)[0]
                except (smtplib.SMTPNotSupportedError, smtplib.SMTPResponseException):
                    code = 0
                if code != 220:
                    raise Failed("no_tls")
            if not isinstance(s.sock, ssl.SSLSocket):
                raise Failed("no_tls")
            s.login(c["user"], c["password"])
            s.send_message(message, parseaddr(c["from"])[1], [to])
        except Failed:
            raise
        except ssl.SSLCertVerificationError:
            raise Failed("certificate") from None
        except smtplib.SMTPAuthenticationError:
            raise Failed("login") from None
        except smtplib.SMTPRecipientsRefused as exc:
            final = all(code >= 500 for code, _ in exc.recipients.values())
            raise Failed("address" if final else "busy", final) from None
        except smtplib.SMTPResponseException as exc:
            raise Failed("refused" if exc.smtp_code >= 500 else "busy") from None
        except smtplib.SMTPNotSupportedError:                   # no way to sign in, or to write to an address with other letters
            raise Failed("refused") from None
        except (OSError, smtplib.SMTPException, ValueError):    # OSError: also time limits and broken TLS
            raise Failed("connection") from None
        finally:
            if s:
                s.close()       # no QUIT: the message is already taken, and a bad goodbye must not send it twice

    def send(self, to, subject, text):
        """For sign-in messages. Returns at once; tries a few times while the message is still useful."""
        if self.closing.is_set() or len(self.going) >= WAITING:
            log.error("e-mail not sent: too many are waiting")
            return
        t = threading.Thread(target=self._try, args=(to, subject, text, time.monotonic() + USEFUL), daemon=True)
        self.going.add(t)
        t.start()

    def _try(self, to, subject, text, end):
        word = "connection"
        try:
            for gap in GAPS:
                if self.closing.wait(gap) or time.monotonic() > end or not self.turn.acquire(timeout=max(0, end - time.monotonic())):
                    break
                try:
                    if time.monotonic() > end:
                        break
                    return self.once(to, subject, text)
                except Failed as exc:
                    word = exc.word
                    if exc.final:
                        break
                finally:
                    self.turn.release()
            log.error("e-mail not sent: %s", word)
        except Exception as exc:
            log.error("e-mail not sent: %s", type(exc).__name__)
        finally:
            self.going.discard(threading.current_thread())

    def close(self):
        """Messages on their way get five seconds; the rest is given up, and the person asks for a new one."""
        self.closing.set()
        end = time.monotonic() + 5
        for t in list(self.going):
            t.join(max(0, end - time.monotonic()))


def check(c):
    """Stops the start if the mail account is only half filled in. True: there is one."""
    def bad(text):
        raise SystemExit(f"config: mail: {text}")
    if not all(isinstance(c[k], str) for k in ("host", "user", "password", "from", "security")):
        bad("host, user, password, from and security must be texts")
    if not c["host"]:
        if c["user"] or c["password"] or c["from"]:
            bad("host is missing")
        return False
    if c["security"] == "local":
        if c["host"] not in LOCAL:
            bad('security "local" is only for a mailbox on this computer: host must be 127.0.0.1')
        if c["user"] or c["password"]:
            bad('security "local" has no user and no password')
    elif not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,250}[A-Za-z0-9])?", c["host"]):
        bad("host must be a plain name, for example smtp.provider.eu")
    if isinstance(c["port"], bool) or not isinstance(c["port"], int) or not 0 < c["port"] < 65536:
        bad("port must be a number from 1 to 65535")
    if c["security"] not in ("starttls", "tls", "local"):
        bad('security must be "starttls" (usual on port 587) or "tls" (usual on port 465). Without TLS nothing is sent.')
    if c["port"] == 465 and c["security"] != "tls" or c["port"] == 587 and c["security"] != "starttls":
        bad('port 587 goes with "starttls", port 465 with "tls"')
    if c["security"] != "local" and (not c["user"] or not c["password"]):
        bad("user or password is missing (the password may also come from ONTAGIO_MAIL_PASSWORD)")
    if not (c["user"] + c["password"]).isascii() or re.search(r"[\x00-\x1f\x7f]", c["user"] + c["password"]):
        bad("user and password may only have plain letters, numbers and signs")
    if re.search(r"[\x00-\x1f\x7f]", c["from"]) or not valid(parseaddr(c["from"])[1]) or not c["from"].isascii():
        bad('from must be an address, for example "Ontagio <avisos@your-domain.es>"')
    return True


def choose(c, folder):
    return SmtpMailer(c) if check(c) else FileMailer(folder)
