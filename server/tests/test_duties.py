"""The two positions that look at no single alert: AEPD and the manager of the desk. The model is a stand-in, the rest is real."""
import json

import pytest
from ai_world import api, w            # noqa: F401
from psycopg import Error
from test_server import H

from ontagio import duties, models

CASE = {"summary": "Three facts are missing and there is time.", "points": [{"text": "Ask who used the account.", "case": 0}], "draft": {"nature": "Acceso desde ADDRESS-1.", "data_types": "", "consequences": "", "measures": "Cambiar contraseñas."}}
LEAD = {"summary": "One alert waits.", "points": [{"text": "Look at it now.", "ticket": 0}]}


def about(numbers, a):
    k = "ticket" if a is LEAD else "case"
    return a | {"points": [p | {k: min(numbers, default=0)} for p in a["points"]]}


def by_question(w):          # noqa: F811
    """Answers in the right form for whatever position asks."""
    from aiohttp import web

    async def reply(request):
        q = json.loads(json.loads(await request.text())["messages"][0]["content"])
        a = about({x["ticket"] for x in q["open_alerts"]}, LEAD) if "open_alerts" in q else about({q["case"]["number"]}, CASE)
        return web.json_response({"stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(a)}], "usage": {"input_tokens": 900, "output_tokens": 100}})
    w.api.reply = reply


async def breach(w):          # noqa: F811
    await w.brute()
    n = (await w.s())["tickets"][0]["number"]
    assert (await w.do(f"tickets/{n}", action="breach", aware_at=(await w.s())["now"] - 3600))[0] == 200
    await w.rest()


async def tick(w):          # noqa: F811
    await duties.tick(w.ctx)
    await w.rest()


async def test_manager(w):          # noqa: F811
    await w.connect()
    by_question(w)
    n = await w.agent("LEAD")
    s = await w.s()
    assert {t["sample"]: t["result"] for t in s["catalog"]["tries"][str(n)]} == {"lead_busy": "found", "lead_quiet": "found"} and s["catalog"]["assigned"] == {"LEAD": n}
    await w.brute()
    assert w.api.questions() == []              # it sees no single alert
    await tick(w)
    q = w.api.questions()
    assert len(q) == 1
    facts = json.loads(q[0]["messages"][0]["content"])
    assert facts["open_alerts"][0]["rule"] == "ssh_bruteforce" and "203.0.113.77" not in json.dumps(q) and "a@one.test" not in json.dumps(q)
    p = {x["level"]: x for x in (await w.s())["duties"]["positions"]}["LEAD"]
    assert p["last"][0]["answer"]["points"] == [{"text": "Look at it now.", "ticket": 1}] and p["person"] == 1 and (await w.s())["tickets"][0]["stage"] == "L2"
    await tick(w)
    assert len(w.api.questions()) == 1          # once a day
    w.con.execute("UPDATE agent_duties SET asked_at=asked_at-interval '25 hours'")
    await tick(w)
    assert len(w.api.questions()) == 2
    # weekly, and only on the button
    w.con.execute("UPDATE agent_duties SET asked_at=asked_at-interval '25 hours'")
    assert await w.do(f"ai/installs/{n}", action="settings", rhythm="weekly") == (200, {})
    await tick(w)
    assert len(w.api.questions()) == 2
    assert (await w.do(f"ai/installs/{n}", action="settings", rhythm="button"))[0] == 200 and (await w.do(f"ai/installs/{n}", action="settings", rhythm="hourly"))[1] == {"error": "bad_rhythm"}
    w.con.execute("UPDATE agent_duties SET asked_at=asked_at-interval '25 days'")
    await tick(w)
    assert len(w.api.questions()) == 2
    status, r = await w.do("ai/duties", level="LEAD")
    await w.rest()
    assert status == 200 and len(w.api.questions()) == 3 and (await w.do("ai/duties", level="LEAD"))[1] == {"error": "wait_a_little"}
    assert "open_alerts" in (await (await w.c.get(f"/api/ai/duties/{r['id']}")).json())["sent"]
    other = await w.client("b@two.test")
    assert (await other.get(f"/api/ai/duties/{r['id']}")).status == 404 and (await w.do("ai/duties", other, level="LEAD"))[1] == {"error": "agent_stopped"}
    assert w.row("SELECT count(*) FROM agent_duties WHERE money>0") == (5,) and (await w.s())["catalog"]["limits"]["money"] > 0
    # paused: nothing any more
    await w.do(f"ai/installs/{n}", action="pause")
    assert (await w.do("ai/duties", level="LEAD"))[1] == {"error": "agent_stopped"}


async def test_case(w):          # noqa: F811
    await w.connect()
    by_question(w)
    n = await w.agent("AEPD")
    await tick(w)
    assert w.api.questions() == [] and (await w.do("ai/duties", level="AEPD"))[1] == {"error": "no_open_case"}
    await breach(w)
    await w.do("incidents/1", action="save", fields={"nature": "Marta Prueba, tel 600123123"})
    await tick(w)
    q = w.api.questions()
    assert len(q) == 1 and "always in Spanish" in q[0]["system"]
    sent = q[0]["messages"][0]["content"]
    facts = json.loads(sent)
    assert facts["case"]["missing"] and facts["case"]["filled_in_by_a_person"] == ["nature"] and 70 < facts["case"]["hours_left_of_72"] < 72
    assert not any(x in sent for x in ("Marta", "600123123", "203.0.113.77")) and facts["events_around_it"] == {"ssh.failed": 12}
    s = await w.s()
    i = s["incidents"][0]
    assert [(p["field"], p["text"], p["names"]["ADDRESS-1"]) for p in i["proposals"]] == [("nature", "Acceso desde ADDRESS-1.", "203.0.113.77"), ("measures", "Cambiar contraseñas.", "203.0.113.77")]
    assert i["fields"]["measures"] == "" and i["status"] == "open"              # nothing is taken over or sent by itself
    assert {x["level"]: x["last"][0]["case"] for x in s["duties"]["positions"] if x["last"]} == {"AEPD": 1}
    await tick(w)
    assert len(w.api.questions()) == 1
    # without texts, if the person does not want them; a week is too long for this one
    assert (await w.do(f"ai/installs/{n}", action="settings", draft=False, rhythm="button"))[0] == 200 and (await w.do(f"ai/installs/{n}", action="settings", rhythm="weekly"))[1] == {"error": "bad_rhythm"}
    w.con.execute("UPDATE agent_duties SET asked_at=asked_at-interval '1 hour'")
    async def no_draft(request):
        from aiohttp import web
        return web.json_response({"stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps({k: v for k, v in about({1}, CASE).items() if k != "draft"})}], "usage": {"input_tokens": 9, "output_tokens": 9}})
    w.api.reply = no_draft
    assert (await w.do("ai/duties", level="AEPD", case=7))[1] == {"error": "no_open_case"} and (await w.do("ai/duties", level="AEPD", case=1))[0] == 200
    await w.rest()
    assert w.row("SELECT state,answer ? 'draft' FROM agent_duties ORDER BY id DESC") == ("answered", False) and len((await w.s())["incidents"][0]["proposals"]) == 2


async def test_when_it_fails(w):          # noqa: F811
    await w.connect()
    by_question(w)
    await w.agent("LEAD")
    w.api.reply = "no"
    await tick(w)
    assert w.row("SELECT state,error FROM agent_duties ORDER BY id DESC") == ("failed", "bad_answer")
    asked = len(w.api.questions())
    await tick(w)
    assert len(w.api.questions()) == asked          # not again and again
    w.con.execute("UPDATE agent_duties SET state='asked',deadline=now()-interval '1 minute',answer=NULL WHERE id=(SELECT max(id) FROM agent_duties)")
    await tick(w)
    assert w.row("SELECT state,error FROM agent_duties ORDER BY id DESC") == ("failed", "timeout")
    w.con.execute("UPDATE agent_duties SET asked_at=now()-interval '31 days'")
    w.api.reply = None
    by_question(w)
    await tick(w)
    assert w.row("SELECT count(*) FROM agent_duties WHERE sent<>''") == (1,)          # only the new one


async def test_only_its_own_position(w):          # noqa: F811
    await w.connect()
    by_question(w)
    n = await w.agent("LEAD")
    assert (await w.do("soc/levels/AEPD", agent=n))[1] == {"error": "wrong_level"} and (await w.do("soc/levels/L1", agent=n))[1] == {"error": "wrong_level"}
    with pytest.raises(Error):
        w.con.execute("INSERT INTO soc_levels(org_id,level,user_id,changed_by,install_id) VALUES(1,'AEPD',1,1,%s)", (n,))
    assert await w.do("soc/levels/LEAD", user=1) == (200, {})           # a person does it again
    await tick(w)
    assert w.api.questions() == [] and (await w.s())["catalog"]["assigned"] == {}
    assert (await w.c.post("/api/soc/levels/BOSS", json={"user": 1}, headers=H)).status in (404, 405)


async def test_own_agent_for_a_position(w):          # noqa: F811
    from test_builder import TEXT, ask, written
    await w.connect()
    w.api.reply = written(best_level="LEAD", tools=["desk", "events"], cannot=["It cannot send an e-mail."])
    status, r = await ask(w, "LEAD")
    assert status == 200 and "position LEAD" in w.api.questions()[-1]["system"]
    by_question(w)
    status, m = await w.do(f"ai/builds/{r['id']}", name="My manager", instructions=TEXT)
    await w.rest()
    s = (await w.s())["catalog"]
    assert status == 200 and s["installs"][0]["tried_at"] and s["versions"][str(s["installs"][0]["version_id"])]["about"]["tools"] == ["desk"]
    assert await w.do("soc/levels/LEAD", agent=m["install"]) == (200, {})


@pytest.mark.parametrize("wrong", [{"summary": ""}, {"summary": 5}, {"points": "x"}, {"points": [{"text": "x", "ticket": 99}]}, {"points": [{"text": "x", "ticket": True}]}, {"points": [{"text": "x"}]}, {"more": 1}])
def test_read_answer(wrong):
    content = {"level": "LEAD", "tools": ["desk"]}
    good = {"summary": "All is quiet.", "points": [{"text": "See https://bad.example/x now", "ticket": 7}]}
    assert duties.read_answer("```json\n" + json.dumps(good) + "\n```", content, {7})["points"] == [{"text": "See [...] now", "ticket": 7}]
    with pytest.raises(models.Failed):
        duties.read_answer(json.dumps(good | wrong), content, {7})
