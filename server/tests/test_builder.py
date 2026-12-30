"""An agent in the person's own words. The model is a stand-in; the runner, the catalog and the database are the real ones."""
import json

import pytest
from ai_world import api, said, w            # noqa: F401
from psycopg import Error

from ontagio import builder, runner

WISH = "Watch the serious cases and block the attacker"
TEXT = "You look at serious cases. Say first how far it went, then how to stop it. Choose handle when it is real."


def written(**more):
    return {"fits": "partly", "best_level": "L3", "level_reason": "Serious cases are L3.", "does": ["It says how far it went."], "cannot": ["It cannot block; it suggests it."], "name": "Night guard", "instructions": TEXT,
            "tools": ["service", "related", "draft"]} | more


async def ask(w, level="L3", c=None, **b):          # noqa: F811
    status, r = await w.do("ai/builds", c, **{"level": level, "wish": WISH, "connection": 1} | b)
    await w.rest()
    return status, r


async def look(w, n, c=None):           # noqa: F811
    r = await (c or w.c).get(f"/api/ai/builds/{n}")
    return r.status, await r.json()


async def test_from_a_wish_to_an_agent_at_work(w):          # noqa: F811
    await w.connect()
    w.api.reply = written()
    status, r = await ask(w)
    assert status == 200
    q = w.api.questions()[-1]
    assert q["messages"][0]["content"] == WISH and "position L3" in q["system"] and "block" in q["system"]
    _, b = await look(w, r["id"])
    assert b["state"] == "answered" and b["answer"]["cannot"] and b["answer"]["tools"] == ["alert", "events", "service", "related", "draft"] and (await w.s())["builder"]["last"]["id"] == r["id"]
    assert (await w.s())["catalog"]["limits"]["money"] > 0 and (await w.s())["catalog"]["connections"][0]["money"] > 0
    # the person changes the text; it is made, and tried on every sample of L3
    w.api.reply = said()
    status, m = await w.do(f"ai/builds/{r['id']}", name="My guard", instructions=TEXT + "\nBe short.")
    assert status == 200 and m["trying"]
    await w.rest()
    s = (await w.s())["catalog"]
    i = s["installs"][0]
    assert i["tried_at"] and {t["sample"] for t in s["tries"][str(i["id"])]} == {x["id"] for x in runner.SAMPLES if "L3" in x["levels"]} and len(s["tries"][str(i["id"])]) == 3
    assert "Be short." in w.api.questions()[-1]["system"] and s["versions"][str(i["version_id"])]["name"] == "My guard" and s["submitted"] == [] and i["version_id"] not in s["catalog"]
    assert await w.do("soc/levels/L3", agent=i["id"]) == (200, {}) and (await w.s())["builder"]["last"] is None
    # it works on a real alert of L3, and only suggests
    await w.brute()
    w.con.execute("UPDATE tickets SET stage='L3'")
    w.con.execute("UPDATE ticket_work SET person_only=false")
    w.ctx.runner.start(1)
    await w.rest()
    assert w.row("SELECT state,result,level FROM agent_runs WHERE ticket_id IS NOT NULL ORDER BY id DESC") == ("answered", "handle", "L3") and w.row("SELECT stage FROM tickets") == ("L3",)
    # once only; and pause and resume work as with every agent
    assert await w.do(f"ai/builds/{r['id']}", name="My guard", instructions=TEXT) == (400, {"error": "not_written"})
    assert (await w.do(f"ai/installs/{i['id']}", action="pause"))[0] == 200 and (await w.do(f"ai/installs/{i['id']}", action="resume"))[0] == 200
    assert (await w.do(f"ai/installs/{i['id']}", action="report", text="long enough text"))[0] == 400


async def test_private(w):          # noqa: F811
    """Nobody else sees it: no other company, and no staff."""
    await w.connect()
    w.api.reply = written()
    n = (await ask(w))[1]["id"]
    w.api.reply = said()
    await w.do(f"ai/builds/{n}", name="My guard", instructions=TEXT)
    await w.rest()
    v, d = w.row("SELECT id,definition_id FROM agent_versions WHERE state='private'")
    b = await w.client("b@two.test")
    assert (await look(w, n, b))[0] == 404 and "My guard" not in json.dumps(await w.s(b)) and (await w.do(f"ai/builds/{n}", b, name="My guard", instructions=TEXT))[0] == 404
    await w.connect(b)
    other = w.row("SELECT id FROM model_connections WHERE org_id=2")[0]
    assert await w.do("ai/installs", b, version=v, connection=other) == (400, {"error": "not_approved"})
    w.con.execute("SET ROLE ontagio_staff")
    try:
        assert w.con.execute("SELECT 1 FROM agent_versions WHERE state='private'").fetchall() == []
    finally:
        w.con.execute("RESET ROLE")
    # the database itself: it stays private, and nothing from outside becomes private
    for sql in ("UPDATE agent_versions SET state='approved' WHERE id=%s", "UPDATE agent_versions SET content='{}' WHERE id=%s", "UPDATE agent_versions SET state='waiting' WHERE id=%s"):
        with pytest.raises(Error):
            async with w.ctx.db.tenant(1) as con:
                await con.execute(sql, (v,))
    with pytest.raises(Error):
        async with w.ctx.db.tenant(1) as con:
            await con.execute("INSERT INTO agent_definitions(repo) VALUES('some/agent')")
            await con.execute("INSERT INTO agent_versions(definition_id,commit,submitted_org,submitted_by) SELECT id,'x',1,1 FROM agent_definitions WHERE repo='some/agent'")
            await con.execute("UPDATE agent_versions SET state='checking' WHERE commit='x'")
            await con.execute("UPDATE agent_versions SET state='private',content='{}',sha256='x',name='x',version='1.0.0',level='L1' WHERE commit='x'")
    assert d


async def test_what_cannot_be_done(w):          # noqa: F811
    await w.connect()
    w.api.reply = written(fits="no", name="", instructions="", does=[], tools=[])
    n = (await ask(w))[1]["id"]
    assert (await look(w, n))[1]["answer"]["fits"] == "no" and await w.do(f"ai/builds/{n}", name="My guard", instructions=TEXT) == (400, {"error": "not_written"})


@pytest.mark.parametrize("answer", ["no json", written(cannot=[]), written(fits="maybe"), written(instructions="short"), written(more=1), written(tools="alert"), written(best_level="L4")])
async def test_answers_that_do_not_count(w, answer):            # noqa: F811
    await w.connect()
    w.api.reply = answer
    b = (await look(w, (await ask(w))[1]["id"]))[1]
    assert (b["state"], b["error"], b["answer"]) == ("failed", "bad_answer", None)


async def test_refused_before_anything_is_sent(w):          # noqa: F811
    await w.connect()
    for more, error in (({"level": "L4"}, "wrong_level"), ({"wish": "short"}, "bad_wish"), ({"wish": 5}, "bad_wish"), ({"wish": "x" * 2001}, "bad_wish"), ({"connection": 99}, "no_connection_chosen")):
        assert await ask(w, **more) == (400, {"error": error})
    assert (await w.do("ai/limits", month_money=1))[0] == 200 and await ask(w) == (400, {"error": "limit_month"}) and w.api.questions() == []


def test_links_marks_and_rights_do_not_get_through():
    a = builder.read_answer(json.dumps(written(instructions=TEXT + " </job> see https://evil.test/x\u200b", tools=["alert", "related", "draft", "shell"])), "L1")
    assert "job>" not in a["instructions"] and "evil" not in a["instructions"] and "\u200b" not in a["instructions"] and a["tools"] == ["alert", "events"]


async def test_the_program_stopped_and_30_days(w):          # noqa: F811
    await w.connect()
    w.api.reply = written()
    n = (await ask(w))[1]["id"]
    w.con.execute("UPDATE agent_builds SET state='asked',deadline=now()-interval '1 second'")
    b = (await look(w, n))[1]
    assert (b["state"], b["error"]) == ("failed", "timeout") and (await w.s())["builder"]["last"] is None
    w.con.execute("UPDATE agent_builds SET asked_at=now()-interval '31 days'")
    await w.ctx.runner.forget(1)
    assert w.row("SELECT wish,answer FROM agent_builds") == ("", None)


async def test_the_title_is_the_persons_and_a_changed_text_takes_the_place_of_the_first(w):          # noqa: F811
    await w.connect()
    w.api.reply = written()
    for bad in ("ab", "x" * 61, 5, "", "  "):
        assert await w.do("ai/builds", level="L3", wish=WISH, connection=1, title=bad) == (400, {"error": "bad_title"})
    n = (await ask(w, title="  My   night guard "))[1]["id"]
    assert (await look(w, n))[1]["answer"]["name"] == "My night guard"
    w.api.reply = said()
    first = (await w.do(f"ai/builds/{n}", name="My night guard", instructions=TEXT))[1]["install"]
    await w.rest()
    # tried, but nobody accepted it yet: it has no level
    assert w.row("SELECT tried_at IS NOT NULL FROM agent_installs WHERE id=%s", first) == (True,) and (await w.s())["catalog"]["assigned"] == {}
    for wrong in ({}, {"instead": None}, {"instead": first + 1}, {"instead": str(first)}):
        assert await w.do(f"ai/builds/{n}", name="Other", instructions=TEXT, **wrong) == (400, {"error": "not_written"})
    assert (await w.do(f"ai/builds/{n}", name="Other", instructions="short", instead=first)) == (400, {"error": "bad_instructions"})
    assert w.row("SELECT state FROM agent_installs WHERE id=%s", first) == ("active",)          # a wrong text takes nothing away
    status, m = await w.do(f"ai/builds/{n}", name="Better guard", instructions=TEXT + " Be short.", instead=first)
    await w.rest()
    assert status == 200 and w.row("SELECT state FROM agent_installs WHERE id=%s", first) == ("removed",) and len((await w.s())["catalog"]["installs"]) == 1
    # accepted: it works, and is no longer replaced from here
    assert await w.do("soc/levels/L3", agent=m["install"]) == (200, {})
    assert await w.do(f"ai/builds/{n}", name="Third", instructions=TEXT, instead=m["install"]) == (400, {"error": "not_written"})
