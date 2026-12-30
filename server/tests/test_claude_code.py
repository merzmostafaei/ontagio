"""The person's own Claude Code: the real helper as a program of its own, and an invented `claude` (fake_claude.py). No real one is ever started."""
import asyncio
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import pytest
from ai_world import H, PW, api, said, w            # noqa: F401
from test_runner import alert

from ontagio import claude_code, models

FILE = Path(__file__).resolve().parents[2] / "helper/ontagio_claude.py"
LOGIN = "invented-login-of-the-person-9f2c"
spec = importlib.util.spec_from_file_location("ontagio_claude", FILE)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class Person:
    """A home folder with an invented `claude` and an invented login in it."""
    def __init__(self, folder, port):
        self.home, self.port, self.p, self.said = folder, port, None, ""
        (folder / "bin").mkdir()
        self.claude = folder / "bin/claude"
        shutil.copy(Path(__file__).with_name("fake_claude.py"), self.claude)
        self.claude.write_text(self.claude.read_text().replace("#!/usr/bin/env python3", f"#!{sys.executable}", 1))
        self.claude.chmod(0o700)
        (folder / ".claude").mkdir()
        (folder / ".claude/.credentials.json").write_text(json.dumps({"token": LOGIN}))
        self.env = {"HOME": str(folder), "PATH": f"{folder}/bin:/usr/bin:/bin", "ANTHROPIC_API_KEY": "sk-ant-" "api03-not-for-this", "CLAUDE_CODE_OAUTH_TOKEN": LOGIN, "OTHER_SECRET": "x"}
        self.mode(answer=said())

    def mode(self, **m):
        (self.home / "bin/mode").write_text(json.dumps(m))

    def seen(self):
        f = self.home / "bin/seen"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    async def do(self, *args, typed=""):
        p = await asyncio.create_subprocess_exec(sys.executable, "-B", str(FILE), *args, env=self.env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await p.communicate(typed.encode())
        return p.returncode, out.decode()

    async def start(self):
        self.p = await asyncio.create_subprocess_exec(sys.executable, "-B", str(FILE), "run", env=self.env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)

    async def stop(self):
        if self.p and self.p.returncode is None:
            self.p.terminate()
        return (await self.p.communicate())[0].decode() if self.p else ""


async def until(check, seconds=10):
    for _ in range(int(seconds / .05)):
        if check():
            return
        await asyncio.sleep(.05)
    raise AssertionError("it did not happen")


async def connect(w, **b):              # noqa: F811
    return await w.do("ai/connections", **{"kind": "claude_code", "name": "Mine", "model": "claude-haiku-5-5", "consent": "Claude Code", "password": PW} | b)


@pytest.fixture
async def me(w, tmp_path):          # noqa: F811
    status, r = await connect(w)
    assert status == 200 and Path(r["program"]) == FILE
    w.ctx.runner.seconds = 20
    x = Person(tmp_path, w.c.server.port)
    x.key = r["helper"]
    code, out = await x.do("setup", "--port", str(x.port), typed=x.key + "\n")
    assert code == 0 and "Saved" in out and x.key not in out
    yield x
    await x.stop()


async def test_from_an_alert_to_an_answer(w, me):          # noqa: F811
    await me.start()
    await until(lambda: w.ctx.runner.models.helpers.on(1, 1))
    assert (await w.s())["catalog"]["connections"][0]["helper_on"] is True
    n = await w.agent("L1")
    count = len(me.seen())
    await w.errors(ip="203.0.113.99")
    assert await alert(w) == (("L1", "agent:done", True, ""), ("answered", "", "handle")) and w.api.got == []
    x = me.seen()[-1]
    a = x["args"]
    assert len(me.seen()) == count + 1 and a[0] == "-p" and a[a.index("--tools") + 1] == "" and a[a.index("--setting-sources") + 1] == "" and a[a.index("--model") + 1] == "claude-haiku-5-5"
    assert {"--strict-mcp-config", "--safe-mode", "--no-session-persistence"} <= set(a) and json.loads(a[a.index("--json-schema") + 1])["additionalProperties"] is False
    # an empty folder, the facts only through stdin, and none of the keys that lay in the environment
    assert x["around"] == [] and "SERVICE-1" in x["stdin"] and "SERVICE-1" not in "".join(a[:a.index("--system-prompt")]) and "203.0.113.99" not in json.dumps(x)
    assert not {"ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "OTHER_SECRET"} & set(x["env"]) and not os.path.exists(x["cwd"])
    # what was sent can be read here, word for word; it is counted, and costs no money
    run = w.row("SELECT id,money,tokens,simulated FROM agent_runs ORDER BY id DESC LIMIT 1")
    r = await (await w.c.get(f"/api/ai/runs/{run[0]}")).json()
    assert run[1:] == (0, 840, False) and json.loads(r["sent"])["user"] == x["stdin"] and (await w.s())["catalog"]["limits"]["questions"] == count + 1 and n
    out = await me.stop()
    assert "answered" in out and me.key not in out and "SERVICE" not in out


async def test_the_login_never_arrives(w, me, monkeypatch):          # noqa: F811
    """Neither the login nor any words of `claude` about an error (they may hold an e-mail address) reach Ontagio."""
    bodies, real = [], claude_code.body_of

    async def look(request):
        bodies.append(await request.text())
        return await real(request)
    monkeypatch.setattr(claude_code, "body_of", look)
    await me.start()
    await until(lambda: w.ctx.runner.models.helpers.on(1, 1))
    await w.agent("L1")
    me.mode(raw=f"Error for ana@example.com with {LOGIN}: please run /login", code=1)
    await w.errors()
    assert (await alert(w))[0][1] == "agent:signed_out" and len(bodies) > 1
    everything = "".join(bodies) + json.dumps(await w.s()) + str(w.con.execute("SELECT * FROM model_connections").fetchall()) + str(w.con.execute("SELECT * FROM audit").fetchall())
    assert LOGIN not in everything and "ana@example.com" not in everything and me.key not in everything
    source = FILE.read_text()
    assert ".credentials" not in source and "keychain" not in source.lower()
    assert (me.home / ".config/ontagio/claude.json").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("mode,code", [({"error": "You've hit your session limit"}, "quota"), ({"error": "Not logged in"}, "signed_out"), ({"error": "strange"}, "claude_failed"), ({"raw": "no json"}, "claude_failed"),
                                       ({"answer": {"result": "close_it"}}, "bad_answer"), ({"answer": None}, "claude_failed"), ({"sleep": 30, "answer": {}}, "timeout")])
async def test_every_failure_ends_with_a_person(w, me, mode, code):         # noqa: F811
    await me.start()
    await until(lambda: w.ctx.runner.models.helpers.on(1, 1))
    await w.agent("L1")
    me.mode(**mode)
    if code == "timeout":
        w.ctx.runner.seconds = 6
    await w.errors()
    (stage, reason, person, verdict), run = await alert(w)
    assert (stage, reason, person, verdict) == ("L1", "agent:" + code, True, "") and run[:2] == ("failed", code)


async def test_without_the_helper(w, me):         # noqa: F811
    """Nothing waits for a helper that is not there: the alert is with a person at once, and nothing is counted."""
    n = (await w.do("ai/installs", version=w.ours("L1"), connection=1))[1]["id"]
    assert await w.do(f"ai/installs/{n}", action="try") == (400, {"error": "helper_off"})
    w.con.execute("UPDATE agent_installs SET tried_at=now()")
    await w.do("soc/levels/L1", agent=n)
    await w.errors()
    assert await alert(w) == (("L1", "agent:helper_off", True, ""), None) and me.seen() == []


async def test_questions_a_day(w, me):         # noqa: F811
    await me.start()
    await until(lambda: w.ctx.runner.models.helpers.on(1, 1))
    await w.agent("L1")
    used = w.row("SELECT count(*) FROM agent_runs")[0]
    assert (await w.do("ai/limits", questions_day=used + 1))[0] == 200
    await w.errors(service="s1")
    assert (await w.s())["catalog"]["limits"]["warn"]["day"] == 100
    await w.errors(start=50, service="s2")
    assert (await alert(w, 1))[1][0] == "answered" and (await alert(w, 2)) == (("L1", "agent:limit_day", True, ""), None)
    # tomorrow
    w.con.execute("UPDATE agent_runs SET asked_at=asked_at-interval '1 day'")
    w.con.execute("ALTER TABLE handovers DISABLE TRIGGER append_only")
    w.con.execute("UPDATE handovers SET ts=ts-interval '1 day'")
    w.con.execute("ALTER TABLE handovers ENABLE TRIGGER append_only")
    assert (await w.s())["catalog"]["limits"]["warn"]["day"] == 0
    await w.errors(start=100, service="s3")
    assert (await alert(w, 3))[1][0] == "answered"


async def test_who_may_ask_for_questions(w, me, monkeypatch):         # noqa: F811
    async def ask(key, path="next", body=None, **more):
        r = await w.c.post(f"/helper/{path}", json=body or {}, headers={"Authorization": f"Bearer {key}"} | more)
        return r.status
    monkeypatch.setattr(claude_code, "WAIT", .1)
    assert await ask(me.key) == 200
    other = me.key.replace("ontagio-helper.1.", "ontagio-helper.2.")
    for bad in ("", "x", other, me.key[:-1] + ("A" if me.key[-1] != "A" else "B"), me.key + "x"):
        assert await ask(bad) == 401 and await ask(bad, "answer") == 401
    for header in ({"Origin": "http://localhost:8090"}, {"X-Forwarded-For": "127.0.0.1"}, {"Sec-Fetch-Site": "same-origin"}):
        assert await ask(me.key, **header) == 401
    assert await ask(me.key, "answer", {"id": "unknown", "said": "{}"}) == 409 and await ask(me.key, "answer", {"id": 5}) == 409
    # a new key ends the old one, and removing the connection ends both
    new = (await w.do("ai/connections/1", action="helper"))[1]["helper"]
    assert await ask(me.key) == 401 and await ask(new) == 200
    assert w.row("SELECT helper FROM model_connections")[0] not in ("", new) and new not in json.dumps(await w.s()) and "helper\"" not in json.dumps((await w.s())["catalog"]["connections"])
    assert (await w.do("ai/connections/1", action="remove"))[0] == 200 and await ask(new) == 401 and w.row("SELECT helper FROM model_connections") == ("",)


async def test_what_is_refused(w):         # noqa: F811
    assert await connect(w, key="sk-ant-" "oat01-a-login") == (400, {"error": "account_key"}) and await connect(w, key="anything") == (400, {"error": "account_key"})
    assert await connect(w, model="gpt") == (400, {"error": "model_unknown"}) and await connect(w, consent="") == (400, {"error": "consent_needed"})
    assert (await connect(w, password="wrong"))[1]["error"] == "bad_password" and w.row("SELECT count(*) FROM model_connections") == (0,)
    assert (await connect(w))[0] == 200 and await w.do("ai/connections/1", action="limit", limit=5) == (400, {"error": "unknown_action"})


async def test_an_answer_that_comes_too_late(w):         # noqa: F811
    h = models.Failed, w.ctx.runner.models.helpers
    asked = asyncio.create_task(h[1].ask(1, 1, "{}", 4.5))
    job = await h[1].next(1, 1)
    h[1].line(1, 1).given[job["id"]] = job
    with pytest.raises(models.Failed, match="timeout"):
        await asked
    assert h[1].line(1, 1).given == {} and not h[1].line(1, 1).jobs


async def test_a_busy_helper_is_there(w, me, monkeypatch):         # noqa: F811
    """While it works on one question it does not call; that must not look like a stopped helper."""
    h = w.ctx.runner.models.helpers
    asked = asyncio.create_task(h.ask(1, 1, "{}", 20))
    await asyncio.sleep(0)
    r = await w.c.post("/helper/next", json={}, headers={"Authorization": f"Bearer {me.key}"})
    job = await r.json()
    h.line(1, 1).seen -= 1000
    assert h.on(1, 1)
    r = await w.c.post("/helper/answer", json={"id": job["id"], "said": "{}", "tokens_in": 1, "tokens_out": 2}, headers={"Authorization": f"Bearer {me.key}"})
    assert r.status == 200 and await asked == ("{}", 1, 2)
    h.line(1, 1).seen -= 1000
    assert not h.on(1, 1)


async def test_a_question_is_not_lost_with_a_helper_that_left(w, me):         # noqa: F811
    h = w.ctx.runner.models.helpers
    head = {"Authorization": f"Bearer {me.key}"}
    gone = asyncio.create_task(w.c.post("/helper/next", json={}, headers=head))
    await until(lambda: h.on(1, 1))
    gone.cancel()
    await asyncio.sleep(.3)
    asked = asyncio.create_task(h.ask(1, 1, "{}", 20))
    await asyncio.sleep(.3)
    job = await (await w.c.post("/helper/next", json={}, headers=head)).json()
    assert job["question"] == "{}"
    # a new key while the question is out: whoever waits hears it at once
    assert (await w.do("ai/connections/1", action="helper"))[0] == 200
    with pytest.raises(models.Failed, match="helper_off"):
        await asyncio.wait_for(asked, 2)


def stand_in(person, name, text):
    """Instead of the browser and of systemctl: neither the screen nor the services of who runs the tests are touched."""
    f = person.home / "bin" / name
    f.write_text(f"#!/bin/sh\necho \"$*\" >> {person.home}/{name}.log\n{text}\n")
    f.chmod(0o700)
    return lambda: (person.home / f"{name}.log").read_text() if (person.home / f"{name}.log").exists() else ""


@pytest.fixture
async def new(w, tmp_path):         # noqa: F811
    x = Person(tmp_path, w.c.server.port)
    x.browser, x.systemctl = stand_in(x, "browser", "exit 0"), stand_in(x, "systemctl", "exit 0")
    x.env["BROWSER"] = f"{tmp_path}/bin/browser %s"

    async def ask():
        """Starts `connect`; gives the code that arrived in the browser."""
        x.p = await asyncio.create_subprocess_exec(sys.executable, "-B", str(FILE), "connect", "--port", str(x.port), env=x.env, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        await until(lambda: "#claude=" in x.browser())
        return x.browser().strip().rpartition("#claude=")[2]
    x.ask = ask
    yield x
    await x.stop()


async def test_one_command_and_one_yes(w, new):         # noqa: F811
    (new.home / "bin/signed-out").write_text("")            # claude opens its own sign-in first
    code = await new.ask()
    assert not (new.home / "bin/signed-out").exists() and f"http://localhost:{new.port}/#claude={code}" in new.browser()
    assert await connect(w, pair="ABCDEFGH") == (400, {"error": "pair_gone"}) and (await connect(w, pair=code, password="wrong"))[1]["error"] == "bad_password"
    assert w.row("SELECT count(*) FROM model_connections") == (0,)
    assert await connect(w, pair=code) == (200, {"id": 1, "note": ""})              # the page never sees the key
    out = (await asyncio.wait_for(new.p.communicate(), 15))[0].decode()
    file = new.home / ".config/ontagio/claude.json"
    key = json.loads(file.read_text())["key"]
    assert new.p.returncode == 0 and "Connected" in out and f"{code[:4]}-{code[4:]}" in out and key not in out and file.stat().st_mode & 0o777 == 0o600
    assert new.systemctl().split("\n")[:3] == ["--user daemon-reload", "--user enable ontagio-claude.service", "--user restart ontagio-claude.service"]
    assert f"{FILE} run" in (new.home / ".config/systemd/user/ontagio-claude.service").read_text() and await connect(w, pair=code) == (400, {"error": "pair_gone"})
    await new.start()
    await until(lambda: w.ctx.runner.models.helpers.on(1, 1))
    # the same again for a connection that is there: its agents stay, the helper before ends
    before = new.p
    code2 = await new.ask() if not (new.home / "browser.log").unlink() else None
    assert code2 != code and await w.do("ai/connections/1", action="helper", pair=code2) == (200, {})
    out = (await asyncio.wait_for(before.communicate(), 40))[0].decode()
    assert before.returncode == 3 and "does not accept this key" in out
    await asyncio.wait_for(new.p.wait(), 15)
    assert json.loads(file.read_text())["key"] != key


async def test_without_systemd_it_stays_in_the_window(w, new):          # noqa: F811
    stand_in(new, "systemctl", "exit 1")
    assert (await connect(w, pair=await new.ask()))[0] == 200
    await until(lambda: w.ctx.runner.models.helpers.on(1, 1))
    assert new.p.returncode is None


async def test_who_may_be_connected(w, tmp_path, monkeypatch):          # noqa: F811
    h = w.ctx.runner.models.helpers

    async def ask(path, body=None, **head):
        r = await w.c.post(f"/helper/{path}", json=body or {}, headers=head)
        return r.status, await r.json()
    for head in ({"Origin": "http://localhost:8090"}, {"X-Forwarded-For": "127.0.0.1"}, {"Sec-Fetch-Site": "none"}):
        assert (await ask("pair", **head))[0] == (await ask("paired", **head))[0] == 401
    one = (await ask("pair"))[1]
    mine = {k: one[k] for k in ("code", "secret")}
    assert await ask("paired", mine) == (200, {})
    for bad in ({}, {"code": 5, "secret": 5}, mine | {"secret": "x"}, mine | {"code": "ABCDEFGH"}):
        assert await ask("paired", bad) == (410, {"error": "pair_gone"})
    assert (await connect(w, pair=one["code"]))[0] == 200 and not h.waits(one["code"])
    # the wrong secret gets nothing, the right one gets the key once
    assert (await ask("paired", mine | {"secret": "x"}))[0] == 410
    assert claude_code.KEY.fullmatch((await ask("paired", mine))[1]["key"]) and (await ask("paired", mine))[0] == 410
    # not too many, and not for ever
    assert [(await ask("pair"))[0] for _ in range(claude_code.PAIRS + 1)] == [200] * claude_code.PAIRS + [429]
    late = next(iter(h.pairs))
    for p in h.pairs.values():
        p["until"] = 0
    assert not h.waits(late) and await connect(w, pair=late) == (400, {"error": "pair_gone"}) and (await ask("pair"))[0] == 200 and len(h.pairs) == 1


async def test_nobody_signs_in(tmp_path):
    x = Person(tmp_path, 1)
    (tmp_path / "bin/signed-out").write_text("stays")
    code, out = await x.do("connect", "--port", "1")
    assert code == 3 and "not signed in" in out and "ana@" not in out
    (tmp_path / "bin/signed-out").unlink()
    code, out = await x.do("connect", "--port", "1")
    assert code == 3 and "does not answer" in out and not (tmp_path / ".config/ontagio").exists()


async def test_the_helper_itself(tmp_path):
    x = Person(tmp_path, 1)
    code, out = await x.do("setup", typed="sk-ant-" "oat01-my-login\n")
    assert code == 3 and "Never type a login" in out and not (tmp_path / ".config/ontagio/claude.json").exists()
    assert (await x.do("run"))[0] == 3 and (await x.do("other"))[0] == 2
    f = tmp_path / ".config/ontagio/claude.json"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"host": "evil.test", "port": 80, "claude": "claude"} | dict(key="ontagio-helper.1.1." + "a" * 43)))
    code, out = await x.do("run")
    assert code == 3 and "only Ontagio on this computer" in out
    # a question cannot smuggle an option in
    for q in ("[]", "{}", json.dumps({"model": "--mcp-config", "system": "a", "user": "b", "schema": {}}), json.dumps({"model": "claude-x", "system": "--dangerously-skip-permissions", "user": "b", "schema": {}})):
        assert helper.ask(str(x.claude), q, 5) == {"error": "claude_failed"}
    assert x.seen() == [] and H
