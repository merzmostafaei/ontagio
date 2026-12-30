"""Questions for the person's own Claude Code. Ontagio cannot see that program or its login: a small helper (helper/ontagio_claude.py), started by
the person, asks here whether a question waits and brings the answer back. Only from this computer. No login, code or token of Claude ever comes here.

To connect, the helper asks for a short code and opens the console with it; the person allows it there, and the helper fetches its key. No page shows the key."""
import asyncio
import collections
import hmac
import re
import secrets
import time
from pathlib import Path

from . import auth, totp
from .db import one
from .models import Failed, whole
from .web_tools import answer, body_of

DEFAULTS = {}
WAIT = 25               # seconds that a helper waits here for a question
ALIVE = 40              # after so long without a sign the helper counts as stopped
MAX_SAID = 100_000
PAIR = 600              # seconds that a helper waits for the person's yes
PAIRS = 20              # helpers that may wait at the same time
MARGIN = 3              # the helper gets a little less time than we wait
WORDS = ("signed_out", "quota", "claude_missing", "claude_failed", "timeout")          # all that a helper may say about a failure
KEY = re.compile(r"ontagio-helper\.([0-9]{1,15})\.([0-9]{1,15})\.([A-Za-z0-9_-]{43})")
FILE = Path(__file__).resolve().parents[2] / "helper/ontagio_claude.py"


def new_key(org, n):
    """(the key, shown once; what is kept of it)"""
    secret = secrets.token_urlsafe(32)
    return f"ontagio-helper.{org}.{n}.{secret}", auth.token_hash(secret)


def program():
    """Where the helper is on this computer. The installed one keeps its address after an update."""
    fixed = Path("/opt/ontagio/current/helper/ontagio_claude.py")
    return str(fixed if fixed.exists() and fixed.resolve() == FILE else FILE)


class Line:
    def __init__(self):
        self.jobs, self.given, self.bell, self.seen = collections.deque(), {}, asyncio.Event(), -ALIVE


class Helpers:
    def __init__(self):
        self.lines, self.closing, self.pairs = {}, False, {}

    # --- a helper that wants to be connected. Only in memory: after a restart it asks again.
    def pair(self):
        """(the code that the person sees, the secret with which only this helper gets the key), or None if too many wait."""
        self.pairs = {c: p for c, p in self.pairs.items() if p["until"] > time.monotonic()}
        if len(self.pairs) >= PAIRS:
            return None
        code, secret = totp.random_code(8), secrets.token_urlsafe(32)
        self.pairs[code] = {"secret": auth.token_hash(secret), "until": time.monotonic() + PAIR, "key": None}
        return code, secret

    def waits(self, code):
        p = self.pairs.get(code) if isinstance(code, str) else None
        return bool(p and not p["key"] and p["until"] > time.monotonic())

    def allow(self, code, key):
        if self.waits(code):
            self.pairs[code]["key"] = key

    def fetch(self, code, secret):
        """The key, once; "" while the person has not answered; None if there is nothing to wait for."""
        p = self.pairs.get(code) if isinstance(code, str) and isinstance(secret, str) else None
        if not p or p["until"] <= time.monotonic() or not hmac.compare_digest(p["secret"], auth.token_hash(secret)):
            return None
        return self.pairs.pop(code)["key"] if p["key"] else ""

    def line(self, org, n):
        return self.lines.setdefault((org, n), Line())

    def on(self, org, n):
        """Is a helper there now? While it works on a question it does not call; ask() ends that after its time."""
        line = self.lines.get((org, n))
        return bool(line and (line.given or time.monotonic() - line.seen < ALIVE))

    def forget(self, org, n):
        """Its key ended: whoever still waits gets nothing more."""
        line = self.lines.pop((org, n), None)
        for job in (*line.jobs, *line.given.values()) if line else ():
            if not job["done"].done():
                job["done"].set_exception(Failed("helper_off"))

    async def ask(self, org, n, text, seconds):
        """(the text of the answer, tokens in or None, tokens out or None), or Failed."""
        line = self.line(org, n)
        job = {"id": secrets.token_urlsafe(16), "text": text, "until": time.monotonic() + seconds, "done": asyncio.get_running_loop().create_future()}
        line.jobs.append(job)
        line.bell.set()
        try:
            async with asyncio.timeout(seconds):
                return await job["done"]
        except TimeoutError:
            raise Failed("timeout") from None
        finally:
            line.given.pop(job["id"], None)
            if job in line.jobs:
                line.jobs.remove(job)

    async def next(self, org, n):
        """The next question, or None after a while."""
        line, end = self.line(org, n), time.monotonic() + WAIT
        while not self.closing:
            line.seen = time.monotonic()
            while line.jobs:
                job = line.jobs[0]
                if job["until"] - time.monotonic() > MARGIN + 1:
                    return line.jobs.popleft()
                line.jobs.popleft()             # too late for it; ask() says "timeout"
            line.bell.clear()
            try:
                async with asyncio.timeout(max(0, end - time.monotonic())):
                    await line.bell.wait()
            except TimeoutError:
                return None


def setup(app, ctx):
    helpers = ctx.runner.models.helpers

    def here(request):
        """Only from this computer, never through a proxy, never from a web page."""
        return request.remote in ("127.0.0.1", "::1") and not any(h in request.headers for h in ("Origin", "X-Forwarded-For", "Forwarded", "Sec-Fetch-Site"))

    async def pair(request):
        if not here(request) or ctx.demo:
            return answer({"error": "unauthorized"}, status=401)
        got = helpers.pair()
        return answer({"code": got[0], "secret": got[1], "seconds": PAIR}) if got else answer({"error": "too_many"}, status=429)

    async def paired(request):
        if not here(request):
            return answer({"error": "unauthorized"}, status=401)
        b = await body_of(request)
        key = helpers.fetch(b.get("code"), b.get("secret"))
        return answer({"error": "pair_gone"}, status=410) if key is None else answer({"key": key} if key else {})

    async def owner(request):
        """(company, connection) of this key, or None."""
        if not here(request):
            return None
        m = KEY.fullmatch(request.headers.get("Authorization", "").removeprefix("Bearer "))
        if not m:
            return None
        org, n = int(m[1]), int(m[2])
        async with ctx.db.tenant(org) as con:
            c = await one(con, "SELECT c.helper FROM model_connections c JOIN orgs o ON o.id=c.org_id WHERE c.org_id=%s AND c.id=%s AND c.kind='claude_code' AND c.removed_at IS NULL AND o.deactivated_at IS NULL", (org, n))
        return (org, n) if c and c["helper"] and hmac.compare_digest(c["helper"], auth.token_hash(m[3])) else None

    async def next_one(request):
        me = await owner(request)
        if not me:
            return answer({"error": "unauthorized"}, status=401)
        job = await helpers.next(*me)
        if not job:
            return answer({})
        if await owner(request) != me:          # the key ended while it waited here
            if not job["done"].done():
                job["done"].set_exception(Failed("helper_off"))
            return answer({"error": "unauthorized"}, status=401)
        line = helpers.line(*me)
        if request.transport is None:           # that helper is gone; the next one gets the question
            line.jobs.appendleft(job)
            line.bell.set()
            return answer({})
        line.given[job["id"]] = job
        return answer({"id": job["id"], "seconds": int(job["until"] - time.monotonic() - MARGIN), "question": job["text"]})

    async def said(request):
        me = await owner(request)
        if not me:
            return answer({"error": "unauthorized"}, status=401)
        b = await body_of(request)
        line = helpers.line(*me)
        line.seen = time.monotonic()
        job = line.given.pop(b["id"], None) if isinstance(b.get("id"), str) else None
        if not job or job["done"].done():
            return answer({"error": "too_late"}, status=409)
        text, tokens = b.get("said"), (b.get("tokens_in"), b.get("tokens_out"))
        if isinstance(text, str) and len(text) <= MAX_SAID and "error" not in b:
            job["done"].set_result((text, *(tokens if all(whole(v, 10**9) for v in tokens) else (None, None))))
        else:
            job["done"].set_exception(Failed(b["error"] if b.get("error") in WORDS else "bad_answer"))
        return answer({})

    async def stop(app):            # a helper that waits must not hold up the end of the program
        helpers.closing = True
        for line in helpers.lines.values():
            line.bell.set()
    app.on_shutdown.append(stop)
    app.router.add_post("/helper/pair", pair)
    app.router.add_post("/helper/paired", paired)
    app.router.add_post("/helper/next", next_one)
    app.router.add_post("/helper/answer", said)
