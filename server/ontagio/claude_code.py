"""Questions for the person's own Claude Code. Ontagio cannot see that program or its login: a small helper (helper/ontagio_claude.py), started by
the person, asks here whether a question waits and brings the answer back. Only from this computer. No login, code or token of Claude ever comes here."""
import asyncio
import collections
import hmac
import re
import secrets
import time
from pathlib import Path

from . import auth
from .db import one
from .models import Failed, whole
from .web_tools import answer, body_of

DEFAULTS = {}
WAIT = 25               # seconds that a helper waits here for a question
ALIVE = 40              # after so long without a sign the helper counts as stopped
MAX_SAID = 100_000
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
        self.lines, self.closing = {}, False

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

    async def owner(request):
        """(company, connection) of this key, or None. Only from this computer, never through a proxy, never from a web page."""
        if request.remote not in ("127.0.0.1", "::1") or any(h in request.headers for h in ("Origin", "X-Forwarded-For", "Forwarded", "Sec-Fetch-Site")):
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
    app.router.add_post("/helper/next", next_one)
    app.router.add_post("/helper/answer", said)
