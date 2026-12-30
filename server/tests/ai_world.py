"""An invented AI provider on this machine, and a company that uses it. Nothing here talks to a real one."""
import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from test_server import PW, H, ev, new_agent, send, sign_in, state          # noqa: F401

from ontagio import catalog, config, keys, mail, signin
from ontagio.__main__ import add_user
from ontagio.app import make_app
from ontagio.web_tools import Ctx

KEY = "sk-ant-" "api03-invented-key-for-the-tests"


def said(result="handle", **more):
    return {"result": result, "priority": "medium", "confidence": "high", "reason": "ADDRESS-1 tried SERVICE-1.", "evidence": [1], "next_step": "Look at SERVICE-1."} | more


class Fake:
    """Answers like Claude's API and like an OpenAI-compatible server. reply: the answer, or a function of the request that gives a web.Response."""
    def __init__(self):
        self.got, self.reply, self.delay, self.usage, self.models, self.draft, self.stop = [], said(), 0, (900, 100), ["local-1", "claude-haiku-5-5"], True, None

    async def handle(self, request):
        body = await request.text()
        self.got.append((request.method, request.path, dict(request.headers), body))
        if request.method == "GET":
            if request.headers.get("x-api-key", KEY) != KEY or request.headers.get("Authorization", "Bearer local") != "Bearer local":
                return web.json_response({"error": "no"}, status=401)
            if request.path == "/v1/models" and self.models is None:
                return web.Response(status=404)
            return web.json_response({"data": [{"id": m} for m in self.models]}) if request.path == "/v1/models" else web.json_response({"id": "x"}, status=200 if request.path.split("/")[-1] in self.models else 404)
        await asyncio.sleep(self.delay)
        if callable(self.reply):
            return await self.reply(request)
        a = self.reply
        if isinstance(a, dict) and "result" in a and '"draft"' in body and "draft" not in a and self.draft:
            a = a | {"draft": dict.fromkeys(("nature", "data_types", "consequences", "measures", "impact", "cause"), "") | {"nature": "Somebody at ADDRESS-1 got in."}}
        text, (i, o) = a if isinstance(a, str) else json.dumps(a), self.usage
        if request.path == "/v1/messages":
            return web.json_response({"stop_reason": self.stop or "end_turn", "content": [{"type": "text", "text": text}], "usage": {"input_tokens": i, "output_tokens": o}})
        return web.json_response({"choices": [{"finish_reason": self.stop or "stop", "message": {"content": text}}], "usage": {"prompt_tokens": i, "completion_tokens": o}})

    def questions(self):
        return [json.loads(b) for m, _, _, b in self.got if m == "POST"]


@pytest.fixture
async def api():
    f = Fake()
    app = web.Application()
    app.router.add_route("*", "/{any:.*}", f.handle)
    f.server = TestServer(app, host="127.0.0.1")
    await f.server.start_server()
    f.url, f.port = str(f.server.make_url("")).rstrip("/"), f.server.port
    yield f
    await f.server.close()


class Company:
    def __init__(self, con, ctx, client, api):
        self.con, self.ctx, self.client, self.api = con, ctx, client, api

    async def do(self, path, c=None, **b):
        r = await (c or self.c).post("/api/" + path, json=b, headers=H)
        return r.status, await r.json()

    async def rest(self):
        await self.ctx.db.settle()
        while self.ctx.runner.tasks:
            await asyncio.wait(list(self.ctx.runner.tasks))
            await self.ctx.db.settle()

    async def connect(self, c=None, **b):
        """Claude with the key, to the stand-in."""
        body = {"kind": "anthropic", "name": "Claude", "model": "claude-haiku-5-5", "key": KEY, "limit": 5_000_000, "consent": f"127.0.0.1:{self.api.port}", "password": PW} | b
        return await self.do("ai/connections", c, **body)

    def ours(self, level):
        return self.con.execute("SELECT v.id FROM agent_versions v JOIN agent_definitions d ON d.id=v.definition_id WHERE d.repo=%s ORDER BY v.id DESC", (f"ours:{level.lower()}",)).fetchone()[0]

    async def agent(self, level="L1", c=None):
        """Installed, tried and at work. Returns its number."""
        n = (await self.do("ai/installs", c, version=self.ours(level), connection=1))[1]["id"]
        assert (await self.do(f"ai/installs/{n}", c, action="try"))[0] == 200
        await self.rest()
        assert await self.do(f"soc/levels/{level}", c, agent=n) == (200, {}), self.con.execute("SELECT sample,state,error FROM agent_runs").fetchall()
        await self.rest()
        self.api.got.clear()
        return n

    async def errors(self, n=5, start=0, service="app", ip=""):
        """Repeated errors: an L1 alert."""
        r = await send(self.c, self.host["token"], [ev(start + i, "service.error", ago=60, ip=ip, service=service) for i in range(n)])
        assert r.status == 200, await r.text()
        await self.rest()

    async def brute(self, start=100, ip="203.0.113.77"):
        """Many refused sign-ins: an L2 alert."""
        await send(self.c, self.host["token"], [ev(start + i, "ssh.failed", ago=60, ip=ip, service="ssh") for i in range(12)])
        await self.rest()

    async def s(self, c=None):
        return await state(c or self.c)

    def row(self, sql, *args):
        return self.con.execute(sql, args).fetchone()


@pytest.fixture
async def w(db, root, api):
    """Company one (a@one.test) with a service, company two (b@two.test). Both could use the stand-in as Claude."""
    catalog.put_ours(root)
    cfg = config.defaults()
    cfg["runner"] = cfg["runner"] | {"anthropic_url": api.url, "timeout_seconds": 3}
    cfg["catalog"] = cfg["catalog"] | {"github_url": api.url}
    k, mailer, clients = keys.Keys(bytes(32)), mail.MemoryMailer(), []
    door = signin.SignIn(db, k, mailer, "http://ontagio.test")
    ctx = Ctx(db, k, cfg, mailer, door)
    await add_user(db, "one", "a@one.test", "one", PW)
    await add_user(db, "two", "b@two.test", "two", PW)
    server = TestServer(make_app(ctx, background=False))

    async def client(email="a@one.test"):
        c = TestClient(server)
        await c.start_server()
        clients.append(c)
        await sign_in(c, door, email)
        return c
    x = Company(root, ctx, client, api)
    x.c = await client()
    x.host = await new_agent(x.c)
    yield x
    for c in clients:
        await c.close()
    await door.drain()
