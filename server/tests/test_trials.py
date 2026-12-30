"""Trying an agent: what the page is told, starting to work with one click, and alerts that waited because the agent could not work."""
from ai_world import api, said, w            # noqa: F401
from test_builder import ask                 # noqa: F401

from ontagio import runner


def installed(s, n):
    return next(i for i in s["catalog"]["installs"] if i["id"] == n)


async def add(w, level="L1"):          # noqa: F811
    await w.connect()
    return (await w.do("ai/installs", version=w.ours(level), connection=1))[1]["id"]


async def test_one_click(w):          # noqa: F811
    """Tested, and at work: nothing else to press. The page sees that it runs, and cannot start it twice."""
    n = await add(w)
    await w.errors()
    w.api.delay = .2
    assert await w.do(f"ai/installs/{n}", action="try", work=True) == (200, {})
    s = await w.s()
    assert installed(s, n)["trial"]["running"] and (await w.do(f"ai/installs/{n}", action="try"))[1] == {"error": "wait_a_little"}
    w.api.delay = 0
    await w.rest()
    s = await w.s()
    assert installed(s, n)["trial"] == {"running": False, "done": 3, "error": ""} and s["catalog"]["assigned"] == {"L1": n}
    assert w.row("SELECT state FROM agent_runs WHERE ticket_id IS NOT NULL") == ("answered",)         # the alert that was open already


async def test_only_tested_and_never_instead_of_another(w):          # noqa: F811
    n = await add(w)
    await w.do(f"ai/installs/{n}", action="try")
    await w.rest()
    assert (await w.s())["catalog"]["assigned"] == {}
    w.con.execute("INSERT INTO soc_levels(org_id,level,user_id,changed_by,install_id) VALUES(1,'L1',1,1,%s)", (n,))
    from psycopg.types.json import Jsonb
    v = w.row("INSERT INTO agent_versions(definition_id,commit,content,sha256,name,creator,version,level,state) SELECT definition_id,'x',content,'y','Other','me','9.0.0','L1','approved' FROM agent_versions WHERE id=%s RETURNING id", w.ours("L1"))[0]
    m = w.row("INSERT INTO agent_installs(org_id,version_id,connection_id,accepted_by) VALUES(1,%s,1,1) RETURNING id", v)[0]
    assert Jsonb and await w.do(f"ai/installs/{m}", action="try", work=True) == (200, {})
    await w.rest()
    s = await w.s()
    assert installed(s, m)["tried_at"] and s["catalog"]["assigned"] == {"L1": n}


async def test_the_reason_is_told(w):          # noqa: F811
    n = await add(w)
    w.api.reply = "no answer in the form"
    await w.do(f"ai/installs/{n}", action="try", work=True)
    await w.rest()
    s = await w.s()
    assert installed(s, n)["trial"]["error"] == "bad_answer" and not installed(s, n)["tried_at"] and s["catalog"]["assigned"] == {}
    w.con.execute("UPDATE agent_runs SET asked_at=asked_at-interval '1 minute'")
    assert (await w.do("ai/limits", month_money=1))[0] == 200           # nothing may be asked any more
    await w.do(f"ai/installs/{n}", action="try")
    await w.rest()
    assert installed(await w.s(), n)["trial"] == {"running": False, "done": 0, "error": "limit_month"}


async def test_alerts_that_waited(w):          # noqa: F811
    """The model did not answer, so a person has the alert. When the agent can work again it looks; not at one that a person took."""
    n = await add(w)
    await w.do(f"ai/installs/{n}", action="try", work=True)
    await w.rest()
    w.api.reply = "broken"
    await w.errors(service="one")
    await w.errors(service="two", start=20)
    assert w.con.execute("SELECT reason,person_only FROM ticket_work").fetchall() == [("agent:bad_answer", True)] * 2
    taken = (await w.s())["tickets"][0]["number"]
    assert (await w.do(f"tickets/{taken}", action="assign", user=1))[0] == 200
    w.api.reply = said("handle")
    await w.do(f"ai/installs/{n}", action="pause")
    await w.do(f"ai/installs/{n}", action="resume")
    await w.rest()
    got = dict(w.con.execute("SELECT t.number,w.reason FROM ticket_work w JOIN tickets t ON t.id=w.ticket_id").fetchall())
    assert got[taken] == "" and [r for t, r in got.items() if t != taken] == ["agent:done"]
    asked = len(w.api.questions())
    await w.do(f"ai/installs/{n}", action="resume")            # answered ones are not asked again
    await w.rest()
    assert len(w.api.questions()) == asked


async def test_the_helper_comes_back(w):          # noqa: F811
    n = await add(w)
    await w.do(f"ai/installs/{n}", action="try", work=True)
    await w.rest()
    w.con.execute("UPDATE model_connections SET kind='claude_code'")
    await w.errors()
    assert w.row("SELECT reason,person_only FROM ticket_work") == ("agent:helper_off", True)
    await runner.tick(w.ctx)
    assert w.row("SELECT person_only FROM ticket_work") == (True,)
    w.ctx.runner.models.helpers.line(1, 1).seen = __import__("time").monotonic()
    await w.ctx.runner.back(1)
    assert w.row("SELECT person_only FROM ticket_work") == (False,)


async def test_a_new_model_takes_over(w):          # noqa: F811
    n = await add(w)
    await w.do(f"ai/installs/{n}", action="try", work=True)
    await w.rest()
    await w.do("ai/connections/1", action="remove")
    assert w.row("SELECT state,why FROM agent_installs") == ("paused", "connection")
    status, r = await w.connect()
    assert status == 200 and w.row("SELECT state,connection_id,tried_at FROM agent_installs") == ("active", r["id"], None)
