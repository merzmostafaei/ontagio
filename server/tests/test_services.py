"""Connect a service: tokens, the line from the server, tunnels, what one company can see of another, and what is lost."""
import asyncio
import base64
import gzip
import hashlib
import io
import json
import re
import secrets
import shlex
import sys
import tarfile
import time
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import ontagio_agent as oa
from homes import new_service
from ontagio import config, ingest, people, rules, services, wazuh
from ontagio.__main__ import add_user
from ontagio.app import make_app, make_entrance, tick
from ontagio.web_tools import Ctx
from test_signin import PW, World

H = {"X-Ontagio": "1"}
LINUX = {"system": "linux", "logs": [{"from": "ssh"}, {"from": "file", "parser": "app", "name": "/var/log/app one.log"}]}


def wg_key():
    k = secrets.token_bytes(32)
    return base64.b64encode(k).decode()


class Lab(World):
    """Company One: a customer, a colleague and a viewer; company Two: a customer. With tunnels, and a stand-in for WireGuard."""
    def __init__(self, db, root, tmp, tunnel=True):
        super().__init__(db, root)
        self.tmp, self.key = tmp, wg_key()
        cfg = config.defaults()
        cfg["services"] = cfg["services"] | {"tunnel": tunnel, "wanted": str(tmp / "wanted.json"), "state": str(tmp / "state.json")}
        cfg["wazuh"] = {"key": "k" * 40}
        self.ctx = Ctx(self.db, self.keys, cfg, self.mailer, self.door, False)
        self.server = TestServer(make_app(self.ctx, background=False))
        self.heard()

    def heard(self, *keys, ago=5, now=None):
        """WireGuard has heard from these."""
        self.tmp.joinpath("state.json").write_text(json.dumps({"now": now or time.time(), "key": self.key, "peers": {k: time.time() - ago for k in keys}}))

    def wanted(self):
        return {p["public_key"]: p for p in json.loads(self.tmp.joinpath("wanted.json").read_text())["peers"]}

    async def ready(self):
        for org, mail, role in (("One", "a@one.test", "customer"), ("One", "v@one.test", "viewer"), ("Two", "b@two.test", "customer")):
            u = await add_user(self.db, org, mail, mail, PW, role)
            setattr(self, mail[0], u)
        return self

    async def machine(self, address):
        """A machine whose connection comes out of the tunnel at this address."""
        app = make_entrance(self.ctx)

        async def at(request, handler):
            return await handler(request.clone(remote=address))
        app.middlewares.insert(0, web.middleware(at))
        c = TestClient(TestServer(app))
        await c.start_server()
        self.clients.append(c)
        return c

    async def person(self, mail="a@one.test"):
        return await self.enter(await self.browser(), mail)

    async def state(self, c, n=None):
        s = (await (await c.get("/api/state")).json())["services"]
        return s if n is None else s["each"][str(n)]


@pytest.fixture
async def w(db, root, tmp_path):
    x = await Lab(db, root, tmp_path).ready()
    yield x
    await x.close()


def options(command):
    """What the installer is told."""
    words = shlex.split(command.split(" ontagio ", 1)[1])
    return {words[i][2:]: words[i + 1] for i in range(0, len(words) - 1) if words[i].startswith("--") and not words[i + 1].startswith("--")}


def line(n, o, key, port=51820, ends="203.0.113.7", **change):
    body = "~".join(("ontagio", str(change.get("service", n)), key, str(port), change.get("address", o["my-ip"]), ends))
    return body + "~" + hashlib.sha256(body.encode()).hexdigest()[:8]


async def add(w, c, name="shop", **more):
    status, r = await w.post(c, "services", name=name, **{**LINUX, **more})
    assert status == 200, r
    return r["id"], options(r["command"])


async def enroll(c, o, key=None, **more):
    key = key or "ont_" + secrets.token_urlsafe(32)
    r = await c.post("/enroll", json={"token": o["token"], "key": key, "version": "1", "system": "linux", **more})
    return r.status, await r.json(), key


async def send(c, key, *events, **more):
    r = await c.post("/ingest", json={"events": list(events), **more}, headers={"Authorization": "Bearer " + key})
    return r.status, await r.json()


def ev(kind="ssh.failed", ago=0, **more):
    return {"uid": secrets.token_hex(8), "kind": kind, "service": "ssh", "ts": time.time() - ago, **more}


async def connected(w, c, name="shop", **more):
    """The whole way, as a person and the installer go it: (number, key, wg key, client inside the tunnel, options)."""
    n, o = await add(w, c, name, **more)
    wg = wg_key()
    assert (await w.post(c, f"services/{n}/code", code=line(n, o, wg)))[0] == 200
    w.heard(wg)
    m = await w.machine(o["my-ip"])
    status, _, key = await enroll(m, o)
    assert status == 200 and (await send(m, key, ev("test.event")))[0] == 200
    return n, key, wg, m, o


# --- the whole way
async def test_the_whole_way(w):
    c = await w.person()
    n, o = await add(w, c)
    assert (await w.state(c, n))["step"] == "run"
    assert o["tunnel-key"] == w.key and o["url"] == "http://10.77.0.1:8092" and o["my-ip"].startswith("10.77.0.") and o["sum"] == w.ctx.services.program.sum
    wg = wg_key()
    assert await w.post(c, f"services/{n}/code", code="  " + line(n, o, wg, ends="203.0.113.7,10.0.0.5")[:60] + "\n" + line(n, o, wg, ends="203.0.113.7,10.0.0.5")[60:]) == (200, {})
    assert w.wanted() == {wg: {"address": o["my-ip"], "public_key": wg, "port": 51820, "endpoints": ["203.0.113.7", "10.0.0.5"]}}
    s = await w.state(c, n)
    assert s["step"] == "tunnel" and "why" not in s
    w.heard(wg)
    assert (await w.state(c, n))["step"] == "agent"
    m = await w.machine(o["my-ip"])
    v = await (await m.get("/agent/version")).json()
    data = await (await m.get("/agent/bundle")).read()
    assert hashlib.sha256(data).hexdigest() == v["sha256"] == o["sum"]
    status, r, key = await enroll(m, o)
    assert (status, r) == (200, {"id": n, "name": "shop"}) and (await w.state(c, n))["step"] == "test"
    assert await send(m, key, ev("test.event")) == (200, {"stored": 1, "duplicates": 0, "refused": 0})
    s = await w.state(c, n)
    assert s["step"] == "connected" and s["tunnel"] and s["last_event"] is None                 # a test is no event of the service
    assert w.con.execute("SELECT count(*) FROM tickets").fetchone()[0] == 0                      # harmless
    await send(m, key, ev(ago=30))
    assert 25 < time.time() - (await w.state(c, n))["last_event"] < 40


async def test_directly_without_a_tunnel(db, root, tmp_path):
    w = await Lab(db, root, tmp_path, tunnel=False).ready()
    try:
        c = await w.person()
        n, o = await add(w, c)
        assert set(o) == {"service", "token", "url", "sum", "log"} and o["url"] == w.door.base
        assert (await w.post(c, f"services/{n}/code", code="x"))[0] == 404
        status, _, key = await enroll(c, o)
        assert status == 200 and (await send(c, key, ev("test.event")))[0] == 200 and (await w.state(c, n))["step"] == "connected"
    finally:
        await w.close()


async def test_the_computer_of_ontagio_itself(w, tmp_path):
    """No tunnel for it, and the others keep theirs. The real agent signs in and sends."""
    c, s = await w.person(), w.ctx.services
    assert not s.local and (await w.post(c, "services", name="me", here=True, **LINUX)) == (400, {"error": "not_here"})
    for base, local in (("http://localhost:8090", "http://127.0.0.1:8090"), ("http://127.0.0.1", "http://127.0.0.1:80"), ("https://localhost", ""), ("https://ontagio.example", ""), ("http://192.168.1.5:8090", "")):
        w.door.base = base
        assert services.Services(w.ctx).local == local
    s.local = f"http://127.0.0.1:{c.server.port}"
    w.tmp.joinpath("state.json").unlink()                   # it does not even need the tunnel service
    assert (await w.post(c, "services", name="me", here=True, system="windows", logs=[{"from": "ssh"}])) == (400, {"error": "not_here"})
    n, o = await add(w, c, "me", here=True)
    assert set(o) == {"service", "token", "url", "sum", "log"} and o["url"] == s.local and "--wazuh" not in o
    v = await w.state(c, n)
    assert v["here"] and not v["wazuh"] and v["step"] == "run" and "tunnel" not in v and (await w.state(c))["local"]
    file = tmp_path / "agent.json"
    file.write_text(json.dumps({"url": o["url"], "logs": []}))
    file.chmod(0o600)

    async def agent(word, typed=""):
        p = await asyncio.create_subprocess_exec(sys.executable, "-B", oa.__file__, word, str(file), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(typed.encode()), 30)
        assert p.returncode == 0, out.decode()
    await agent("enroll", o["token"] + "\n")
    assert (await w.state(c, n))["step"] == "test"
    await agent("test")
    assert (await w.state(c, n))["step"] == "connected" and w.wanted() == {}
    # a new command stays without a tunnel, and it cannot become another system
    assert (await w.post(c, f"services/{n}/command", system="macos", logs=[{"from": "ssh"}])) == (400, {"error": "not_here"})
    status, r = await w.post(c, f"services/{n}/command")
    assert status == 200 and options(r["command"])["url"] == s.local
    w.heard()
    assert "tunnel-key" in (await add(w, c, "other"))[1]


def test_the_command_carries_the_installer():
    p = services.Program()
    for name in ("install.sh", "install.ps1"):
        assert gzip.decompress(base64.b64decode(p.inline(name))) == p.files[name]
    assert services.Program().bundle == p.bundle                    # always the same bytes
    with tarfile.open(fileobj=io.BytesIO(p.bundle)) as t:
        assert tuple(t.getnames()) == services.BUNDLE
    assert p.version == oa.VERSION


async def test_commands_for_the_three_systems(w):
    c = await w.person()
    name = "it's $(touch /tmp/x) `id`"
    _, r = await w.post(c, "services", name="a", system="linux", logs=[{"from": "file", "parser": "app", "name": f"/var/log/{name}.log"}])
    assert options(r["command"])["log"] == f"file:app:/var/log/{name}.log"          # quoted: no shell runs what is in a name
    _, r = await w.post(c, "services", name="b", system="windows", logs=[{"from": "ssh"}, {"from": "file", "parser": "web", "name": "C:\\it's\\a.log"}])
    assert "-Log 'ssh','file:web:C:\\it''s\\a.log'" in r["command"] and "-TunnelKey '" in r["command"] and "-MyIp '" in r["command"] and "sudo" not in r["command"]
    _, r = await w.post(c, "services", name="c", system="macos", logs=[{"from": "docker", "parser": "app", "name": "web-1"}])
    assert options(r["command"])["log"] == "docker:app:web-1"


BAD = [({"name": " "}, "name_needed"), ({"system": "bsd"}, "system_needed"), ({"logs": []}, "log_needed"), ({"logs": "ssh"}, "log_needed"), ({"logs": [1]}, "log_needed"),
       ({"logs": [{"from": "file", "parser": "x", "name": "/a"}]}, "log_needed"), ({"logs": [{"from": "file", "parser": "app", "name": "a.log"}]}, "bad_path"),
       ({"logs": [{"from": "file", "parser": "app", "name": "/a/../etc/shadow"}]}, "bad_path"), ({"logs": [{"from": "file", "parser": "app", "name": "/a\nb"}]}, "bad_path"),
       ({"logs": [{"from": "docker", "parser": "app", "name": "-v"}]}, "bad_container"), ({"logs": [{"from": "journal", "parser": "app", "name": "--root=/"}]}, "bad_unit"),
       ({"system": "windows", "logs": [{"from": "journal", "parser": "app", "name": "a"}]}, "log_needed"), ({"logs": [{"from": "ssh"}] * 11}, "log_needed")]


@pytest.mark.parametrize("change,word", BAD, ids=[f"{w}-{i}" for i, (_, w) in enumerate(BAD)])
async def test_wrong_answers_in_the_form(w, change, word):
    c = await w.person()
    assert await w.post(c, "services", **{"name": "x", **LINUX, **change}) == (400, {"error": word})
    assert w.con.execute("SELECT count(*) FROM agents").fetchone()[0] == 0


# --- the one-time token
async def test_the_token_is_kept_only_as_a_hash_and_works_once(w):
    c = await w.person()
    n, key, wg, m, o = await connected(w, c)
    whole = json.dumps([[str(v) for v in r] for t in ("agents", "audit", "tunnels") for r in w.con.execute(f"SELECT * FROM {t}").fetchall()])
    assert o["token"] not in whole and key not in whole and wg in whole
    assert (await enroll(m, o))[0] == 401                                               # another machine with the same token
    assert (await enroll(m, o, key))[0] == 200                                          # the same one, because an answer can be lost
    assert (await send(m, key))[0] == 200


async def test_a_token_ends(w):
    c = await w.person()
    n, o = await add(w, c)
    m = await w.machine(o["my-ip"])
    w.con.execute("UPDATE agents SET enroll_until=now()-interval '1 second'")
    assert (await enroll(m, o))[0] == 401 and (await w.state(c, n))["step"] == "expired"
    assert await w.post(c, f"services/{n}/code", code=line(n, o, wg_key())) == (400, {"error": "command_expired"})
    _, r = await w.post(c, f"services/{n}/command")                                      # a new one ends the one before
    _, r2 = await w.post(c, f"services/{n}/command")
    assert (await enroll(m, options(r["command"])))[0] == 401
    assert (await w.post(c, f"services/{n}/cancel"))[0] == 200
    assert (await enroll(m, options(r2["command"])))[0] == 401
    _, r3 = await w.post(c, f"services/{n}/command")
    assert (await w.post(c, f"agents/{n}/revoke"))[0] == 200
    assert (await enroll(m, options(r3["command"])))[0] == 401
    until = w.con.execute("SELECT enroll,enroll_until FROM agents").fetchone()
    assert until == (None, None)


async def test_two_machines_race_for_one_token(db, root, tmp_path):
    w = await Lab(db, root, tmp_path, tunnel=False).ready()
    try:
        c = await w.person()
        n, o = await add(w, c)
        got = await asyncio.gather(*(enroll(c, o) for _ in range(8)))
        assert sorted(s for s, _, _ in got) == [200] + [401] * 7
        good = next(k for s, _, k in got if s == 200)
        assert (await send(c, good))[0] == 200
    finally:
        await w.close()


@pytest.mark.parametrize("body", [{}, {"token": 5, "key": "x"}, {"token": "x", "key": None}, {"token": "x", "key": "short"}, {"token": "x", "key": "ont_" + "a" * 43}])
async def test_nonsense_at_the_door(w, body):
    m = await w.machine("10.77.0.9")
    r = await m.post("/enroll", json=body)
    assert (r.status, await r.json()) == (401, {"error": "unknown_token"})


async def test_guessing_tokens_is_slowed_down(w):
    m = await w.machine("10.77.0.9")
    got = [(await m.post("/enroll", json={"token": f"once_{i}", "key": "ont_" + "a" * 43})).status for i in range(70)]
    assert got[0] == 401 and got[-1] == 429


# --- the line from the server
async def test_lines_that_are_not_right(w):
    c = await w.person()
    n, o = await add(w, c)
    other, o2 = await add(w, c, "other")
    good, key = line(n, o, wg_key()), wg_key()
    for code, word in (("", "bad_code"), (None, "bad_code"), (good[:-1], "bad_code"), (good.replace("203", "204"), "bad_code"), ("x" * 5000, "bad_code"), (o["my-ip"], "bad_code"),
                       (line(n, o, key, service=other), "code_of_other_service"), (line(n, o, key, address=o2["my-ip"]), "code_of_old_command"),
                       (line(n, o, key, address="192.168.1.1"), "bad_code"), (line(n, o, key, port=0), "bad_code"), (line(n, o, key, port=70000), "bad_code"), (line(n, o, "A" * 44), "bad_code"),
                       (line(n, o, "$(id)" + "A" * 38 + "="), "bad_code")):
        assert await w.post(c, f"services/{n}/code", code=code) == (400, {"error": word}), code
    await w.ctx.services.tell()
    assert w.wanted() == {}
    # addresses that no server can have are left out, not passed on to WireGuard
    assert (await w.post(c, f"services/{n}/code", code=line(n, o, key, ends="127.0.0.1,10.77.0.1,0.0.0.0,224.0.0.1,x;id,2a0e:1::5")))[0] == 200
    assert w.wanted()[key]["endpoints"] == [] and (await w.state(c, n))["endpoints"] == []
    assert (await w.post(c, f"services/{n}/address", address="nonsense"))[1] == {"error": "bad_address"}
    assert (await w.post(c, f"services/{n}/address", address=" 203.0.113.99 "))[0] == 200 and w.wanted()[key]["endpoints"] == ["203.0.113.99"]


@pytest.mark.parametrize("ends,why", [("", "no_address"), ("192.168.1.20,100.64.3.4", "behind_router"), ("8.8.8.8,192.168.1.20", "no_answer")])
async def test_it_says_why_there_is_no_tunnel(w, ends, why):
    c = await w.person()
    n, o = await add(w, c)
    wg = wg_key()
    await w.post(c, f"services/{n}/code", code=line(n, o, wg, ends=ends))
    assert "why" not in await w.state(c, n)                             # it needs a moment
    w.con.execute("UPDATE tunnels SET opened_at=now()-interval '1 minute'")
    assert (await w.state(c, n))["why"] == why
    w.heard(now=time.time() - 300)
    s = await w.state(c)
    assert s["each"][str(n)]["why"] == "tunnel_off" and not s["ready"]
    assert await w.post(c, "services", name="x", **LINUX) == (503, {"error": "tunnel_off"})           # better now than on the server
    w.heard(wg, ago=1000)
    assert (await w.state(c, n))["step"] == "tunnel"


# --- several services
async def test_two_services_and_one_is_removed(w):
    c = await w.person()
    a, ka, wa, ma, _ = await connected(w, c, "shop")
    b, kb, wb, mb, _ = await connected(w, c, "phone")
    w.heard(wa, wb)
    await send(ma, ka, *(ev(src_ip="203.0.113.9") for _ in range(12)))
    await send(mb, kb, *(ev(src_ip="203.0.113.10") for _ in range(12)))
    count = w.con.execute("SELECT count(*) FROM events").fetchone()[0]
    assert (await w.post(c, f"agents/{a}/revoke"))[0] == 200
    assert (await send(ma, ka))[0] == 401 and (await send(mb, kb, ev()))[0] == 200              # one is out, the other does not notice
    assert set(w.wanted()) == {wb} and set((await w.state(c))["each"]) == {str(b)}
    assert w.con.execute("SELECT count(*) FROM events").fetchone()[0] == count + 1 and w.con.execute("SELECT count(*) FROM events WHERE agent_id=%s", (a,)).fetchone()[0] == 13
    d = await (await c.get(f"/api/services/{b}")).json()
    assert {e["src_ip"] for e in d["events"]} == {"203.0.113.10", ""} and {t["rule"] for t in d["tickets"]} == {"ssh_bruteforce"}
    assert (await c.get(f"/api/services/{a}")).status == 404
    assert [t["agent"] for t in (await (await c.get("/api/state")).json())["tickets"]].count("shop") == 1        # its past stays


async def test_two_services_on_one_machine_share_the_tunnel(w):
    c = await w.person()
    a, ka, wg, m, o = await connected(w, c, "shop")
    b, o2 = await add(w, c, "phone")
    assert o2["my-ip"] != o["my-ip"]
    status, _, kb = await enroll(m, o2)                                 # the installer uses the tunnel that is there; no line is needed
    assert status == 200 and (await send(m, kb, ev("test.event")))[0] == 200
    assert (await w.state(c, b))["step"] == "connected" and len(w.wanted()) == 1
    # the same if the tunnel was closed for a moment and the installer showed its line with the address it has
    d, o3 = await add(w, c, "third")
    assert (await w.post(c, f"services/{d}/code", code=line(d, {"my-ip": o["my-ip"]}, wg, ends="203.0.113.8")))[0] == 200
    assert w.wanted()[wg]["endpoints"] == ["203.0.113.8"] and len(w.wanted()) == 1
    for n in (a, d):
        await w.post(c, f"agents/{n}/revoke")
    assert set(w.wanted()) == {wg} and (await send(m, kb))[0] == 200              # still needed by the second
    await w.post(c, f"agents/{b}/revoke")
    assert w.wanted() == {}


async def test_connect_again_keeps_the_history(w):
    c = await w.person()
    n, key, wg, m, o = await connected(w, c)
    await send(m, key, ev())
    _, r = await w.post(c, f"services/{n}/command", system="linux", logs=[{"from": "ssh"}])
    s = await w.state(c, n)
    assert s["step"] == "run" and s["again"] and s["logs"] == [{"from": "ssh"}] and (await send(m, key))[0] == 200           # until it is done the old one works
    assert (await w.post(c, f"services/{n}/cancel"))[0] == 200 and (await w.state(c, n))["step"] == "connected"
    _, r = await w.post(c, f"services/{n}/command")
    o2, wg2 = options(r["command"]), wg_key()
    assert (await w.post(c, f"services/{n}/code", code=line(n, o2, wg2)))[0] == 200 and set(w.wanted()) == {wg, wg2}
    m2 = await w.machine(o2["my-ip"])
    status, _, key2 = await enroll(m2, o2)
    assert status == 200 and set(w.wanted()) == {wg2}                   # the old machine is out
    assert (await send(m, key))[0] == 401 and (await send(m2, key2, ev("test.event")))[0] == 200
    assert (await w.state(c, n))["step"] == "connected" and w.con.execute("SELECT count(*) FROM events WHERE agent_id=%s", (n,)).fetchone()[0] == 3


# --- nobody touches what belongs to another
async def test_another_company_sees_and_changes_nothing(w):
    a, b = await w.person(), await w.person("b@two.test")
    n, key, wg, m, o = await connected(w, a)
    before = [w.con.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in ("agents", "tunnels")]
    assert (await w.state(b))["each"] == {} and (await b.get(f"/api/services/{n}")).status == 404
    for path, body in ((f"services/{n}/command", {}), (f"services/{n}/cancel", {}), (f"services/{n}/address", {"address": "203.0.113.1"}), (f"agents/{n}/revoke", {})):
        assert (await w.post(b, path, **body))[0] == 404, path
    assert (await w.post(b, f"services/{n}/code", code=line(n, o, wg_key())))[1] == {"error": "command_expired"}
    # the tunnel of a machine belongs to one company: neither its key nor its address opens it to another one
    n2, o2 = await add(w, b, "mine")
    assert await w.post(b, f"services/{n2}/code", code=line(n2, o2, wg)) == (400, {"error": "other_account"})
    assert await w.post(b, f"services/{n2}/code", code=line(n2, {"my-ip": o["my-ip"]}, wg_key())) == (400, {"error": "code_of_old_command"})
    assert (await enroll(m, o2))[:2] == (403, {"error": "other_account"})
    assert [w.con.execute(f"SELECT * FROM {t} WHERE org_id={w.a['org_id']} ORDER BY id").fetchall() for t in ("agents", "tunnels")] == before


async def test_a_viewer_and_a_stranger(w):
    c, v = await w.person(), await w.person("v@one.test")
    n, *_ = await connected(w, c)
    assert (await v.get(f"/api/services/{n}")).status == 200 and str(n) in (await w.state(v))["each"]
    for path in ("services", f"services/{n}/command", f"services/{n}/code", f"services/{n}/address", f"services/{n}/cancel", f"agents/{n}/revoke"):
        assert await w.post(v, path) == (403, {"error": "not_allowed"}), path
        assert (await (await w.browser()).post("/api/" + path, json={}, headers=H)).status == 401


async def test_a_company_that_ended(w):
    c = await w.person()
    n, key, wg, m, o = await connected(w, c)
    n2, o2 = await add(w, c, "late")
    async with w.db.door() as con:
        await people.deactivate_org(con, w.keys, w.a["org_id"], "local", people.deactivate_sentence(w.con.execute("SELECT slug FROM orgs WHERE id=%s", (w.a["org_id"],)).fetchone()[0]))
    await tick(w.ctx)
    assert w.wanted() == {} and (await send(m, key))[0] == 401 and (await enroll(m, o2))[0] == 401


async def test_inside_the_tunnel_there_is_only_the_entrance(w):
    m = await w.machine("10.77.0.9")
    for path in ("/", "/api/state", "/healthz", "/static/app.js", "/mcp", "/link", "/ingest/wazuh"):
        assert (await m.get(path)).status in (404, 405), path
    for path in ("/api/login", "/api/services", "/ingest/wazuh", "/billing/webhook"):
        assert (await m.post(path, json={}, headers=H)).status in (404, 405), path
    routes = {r.resource.canonical for r in m.server.app.router.routes()}
    assert routes == {"/agent/version", "/agent/bundle", "/enroll", "/ingest"}


async def test_the_list_of_tunnels_holds_no_secret(w):
    c = await w.person()
    n, key, wg, m, o = await connected(w, c)
    text = w.tmp.joinpath("wanted.json").read_text()
    assert set(w.wanted()[wg]) == {"address", "public_key", "port", "endpoints"} and o["token"] not in text and key not in text and "shop" not in text


# --- silence and losses are shown
async def test_what_was_lost_is_shown(w):
    c = await w.person()
    n, key, wg, m, o = await connected(w, c)
    snap = {"host": "h"}
    await send(m, key, snapshot=snap, lost={"events": 7, "gaps": 1, "at": 1}, problems=[{"log": "/var/log/x", "word": "not_found"}, {"log": "y", "word": "<b>"}])
    s = await w.state(c, n)
    assert (s["lost_events"], s["lost_gaps"]) == (7, 1) and time.time() - s["lost_at"] < 20 and s["problems"] == [{"log": "/var/log/x", "word": "not_found"}, {"log": "y", "word": "unreadable"}]
    w.con.execute("UPDATE agents SET lost_at=now()-interval '1 hour'")
    await send(m, key, snapshot=snap, lost={"events": 2, "gaps": 0}, problems=[])
    s = await w.state(c, n)
    assert (s["lost_events"], s["problems"]) == (7, []) and time.time() - s["lost_at"] > 3000            # an agent that counts from the start again
    for bad in ({"events": -1}, {"events": "x"}, {"events": 1e40}, [1], "x"):
        assert (await send(m, key, snapshot=snap, lost=bad))[0] == 400
    w.con.execute("UPDATE agents SET last_seen=now()-interval '1 hour'")
    s = await (await c.get("/api/state")).json()
    assert s["agents"][0]["status"] == "silent" and s["score"] < 100
    await tick(w.ctx)
    assert [t["rule"] for t in (await (await c.get("/api/state")).json())["tickets"]] == ["agent_silent"]


def test_the_server_knows_the_words_of_the_agent(tmp_path):
    a = oa.Agent({"url": "http://localhost", "key": "k", "logs": []}, str(tmp_path / "s.json"))
    for _ in range(3):
        a.watch("ssh.service", "ssh", "x")
    a.watch("ssh.service", "ssh", "")
    _, good, refused, _, lost, problems = ingest.read(json.dumps({"version": oa.VERSION, "events": a.queue}))
    assert [(e["kind"], e["service"]) for e in good] == [("service.down", "log: ssh"), ("service.up", "log: ssh")] and not refused and (lost, problems) == ((0, 0), [])
    source = (services.AGENT / "ontagio_agent.py").read_text()
    assert set(re.findall(r'Unreadable\("(\w+)"', source)) <= set(ingest.WORDS)


# --- the Wazuh of this computer
async def test_wazuh_facts_find_their_service(w):
    c, other = await w.person(), await w.person("b@two.test")
    n, key, wg, m, o = await connected(w, c)
    n2, _, _, _, o2 = await connected(w, other, "theirs", wazuh=False)
    w.con.execute("UPDATE agents SET last_seen='2026-01-01'")
    inner = await w.browser()

    async def hand(*events, k="k" * 40):
        r = await inner.post("/ingest/wazuh", json={"events": list(events)}, headers={"Authorization": "Bearer " + k})
        return r.status, await r.json()
    fact = ev("file.changed", data={"reason": "/etc/passwd"}, machine=o["my-ip"])
    assert await hand(fact) == (200, {"stored": 1, "unknown": 0, "refused": 0}) and (await hand(fact))[1]["stored"] == 0
    assert (await hand(ev("file.changed", machine=o2["my-ip"]), ev("file.changed", machine="10.77.0.77")))[1] == {"stored": 0, "unknown": 2, "refused": 0}         # not wanted there, or nobody
    assert (await hand(ev("ssh.failed", machine=o["my-ip"]), ev("file.changed", machine="x"), 5))[1] == {"stored": 0, "unknown": 0, "refused": 3}
    assert w.con.execute("SELECT agent_id,kind FROM events WHERE kind<>'test.event'").fetchall() == [(n, "file.changed")]
    assert w.con.execute("SELECT count(*) FROM agents WHERE last_seen>'2026-01-02'").fetchone()[0] == 0             # Wazuh does not say that a service is alive
    assert w.con.execute("SELECT rule,severity FROM tickets").fetchall() == [("file_changed", "low")]
    assert rules.KINDS["malware.suspected"] and not rules.KINDS["test.event"]
    for k in ("wrong", ""):
        assert (await hand(fact, k=k))[0] == 403


async def test_the_wazuh_page(w):
    c, other, viewer = await w.person(), await w.person("b@two.test"), await w.person("v@one.test")
    n, _, _, _, o = await connected(w, c)
    inner = await w.browser()

    async def hand(*events, **more):
        r = await inner.post("/ingest/wazuh", json={"events": list(events)} | more, headers={"Authorization": "Bearer " + "k" * 40})
        return r.status, await r.json()

    async def look(who=c, **b):
        r = await who.post("/api/wazuh", json=b, headers=H)
        return r.status, await r.json()

    async def head(who=c):
        return (await (await who.get("/api/state")).json())["wazuh"]

    def shown(kind, rule, about="file", **more):
        return ev(kind, machine=o["my-ip"], data={"reason": "/etc/x"} if kind == "file.changed" else {}) | {"uid": hashlib.sha256(f"{rule}{more}".encode()).hexdigest()[:32],
                "alert": {"about": about, "rule": rule, "level": 7, "title": f"Title {rule}", "path": "/etc/x", "changed": ["size", "nonsense"]} | more}
    assert await head() == {"on": True, "runs": False, "reads": True, "devices": [{"id": n, "name": "shop", "week": 0, "last": None}], "week": {}}
    assert (await hand(reads=False))[0] == 200 and ((s := await head())["runs"], s["reads"]) == (True, False)
    a, b = shown("file.changed", 550), shown("wazuh.other", 599, "other", path="/etc/100%_y", level=3)
    assert await hand(a, b) == (200, {"stored": 1, "unknown": 0, "refused": 0})
    await hand(a, b)                                    # sent again: nothing twice
    s, r = await look()
    assert s == 200 and not r["more"] and [(x["rule"], x["agent"], x["path"], x["changed"]) for x in r["alerts"]] == [(599, "shop", "/etc/100%_y", ["size"]), (550, "shop", "/etc/x", ["size"])]
    assert (await head())["week"] == {"file": 1, "other": 1}
    # an alert without a rule of ours is only shown: no event, no ticket
    assert w.con.execute("SELECT kind FROM events WHERE kind<>'test.event'").fetchall() == [("file.changed",)] and w.con.execute("SELECT rule FROM tickets").fetchall() == [("file_changed",)]
    for b, found in (({"level": 7}, [550]), ({"about": "other"}, [599]), ({"q": "TITLE 55"}, [550]), ({"q": "0%_y"}, [599]), ({"q": "%"}, [599]), ({"agent": n}, [599, 550]), ({"agent": n + 99}, []), ({"before": r["alerts"][0]["id"]}, [550])):
        assert [x["rule"] for x in (await look(**b))[1]["alerts"]] == found, b
    for b in ({"level": 17}, {"level": True}, {"about": "x"}, {"q": 5}, {"q": "x" * 81}, {"agent": "1"}, {"before": -1}):
        assert (await look(**b))[0] == 400, b
    # whoever looks: a viewer of the company may, another company sees nothing
    assert len((await look(viewer))[1]["alerts"]) == 2 and (await look(other))[1]["alerts"] == [] and (await head(other))["devices"] == [] and (await c.post("/api/wazuh", json={})).status == 403
    # a strange alert: the fact still counts; without a fact it is refused
    assert (await hand(shown("file.changed", "x"), shown("wazuh.other", "x")))[1] == {"stored": 1, "unknown": 0, "refused": 1}
    # the newest are kept, and all go with the events
    was, wazuh.MOST = wazuh.MOST, 1
    try:
        await hand(shown("wazuh.other", 598))
    finally:
        wazuh.MOST = was
    assert [x["rule"] for x in (await look())[1]["alerts"]] == [598]
    w.con.execute("UPDATE wazuh_alerts SET ts=ts-interval '2 years'")
    async with w.db.tenant(w.a["org_id"]) as con:
        await rules.tick(con, w.a["org_id"], 90)
    assert (await look())[1]["alerts"] == []


async def test_alerts_of_a_real_wazuh(w, tmp_path):
    """From the file of a real manager through the reader to the page and the tickets."""
    import ontagio_wazuh as ow
    c = await w.person()
    _, _, _, _, o = await connected(w, c)
    log = tmp_path / "alerts.json"
    log.touch()
    a = ow.Intake({"url": "http://localhost", "key": "k", "central": True, "alerts_file": str(log)}, str(tmp_path / "s.json"))
    a.read_logs()
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000+0000", time.gmtime())
    log.write_text("".join(json.dumps(json.loads(x.replace("10.89.0.3", o["my-ip"])) | {"timestamp": stamp}) + "\n" for x in (Path(__file__).parent / "wazuh-real.jsonl").read_text().splitlines()))
    a.read_logs()
    r = await (await w.browser()).post("/ingest/wazuh", json={"events": a.queue}, headers={"Authorization": "Bearer " + "k" * 40})
    assert await r.json() == {"stored": 10, "unknown": 0, "refused": 0}
    found = (await (await c.post("/api/wazuh", json={}, headers=H)).json())["alerts"]
    assert len(found) == 10 and {"/etc/hosts.allow", "/dev/.hidden-ontagio"} <= {x["path"] for x in found}
    # stopped and started again: the alert says that it is over
    assert dict(w.con.execute("SELECT rule,hint FROM tickets").fetchall()) == {"service_down": "recovered", "malware_suspected": "", "file_changed": ""}


async def test_new_service_helper_and_limits(db, root, tmp_path):
    w = await Lab(db, root, tmp_path, tunnel=False).ready()
    try:
        c = await w.person()
        w.con.execute("INSERT INTO agents(org_id,name,platform,token) SELECT %s,'x','x',g::text FROM generate_series(1,50) g", (w.a["org_id"],))
        assert await new_service(c) == {"error": "too_many_services"}
    finally:
        await w.close()
