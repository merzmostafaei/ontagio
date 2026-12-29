"""The three levels with people only: who has an alert, passing it on, closing what is suggested, and what an analyst may."""
import time

import pytest
from psycopg.errors import RaiseException
from test_server import H, PW, env, ev, new_agent, send, state          # noqa: F401

from ontagio import people
from ontagio.__main__ import add_user
from ontagio.app import CTX, tick


async def do(c, path, **b):
    r = await c.post("/api/" + path, json=b, headers=H)
    return r.status, (await r.json()).get("error")


@pytest.fixture
async def team(env, db):            # noqa: F811
    """Company one: a@one.test decides, lisa is an analyst, vera looks. One alert of each level: L1 (1), L2 (2), L3 (3)."""
    con, client = env
    ids = {"a": con.execute("SELECT id FROM users WHERE email='a@one.test'").fetchone()[0]}
    for name, role in (("lisa", "analyst"), ("vera", "viewer"), ("carl", "customer")):
        ids[name] = (await add_user(db, "one", f"{name}@one.test", name, PW, role))["id"]
    c = await client("a@one.test")
    a = await new_agent(c)
    await send(c, a["token"], [ev(i, "service.error", ip="", service="app") for i in range(5)])
    await send(c, a["token"], [ev(10, "service.down", ip="", service="db")])
    await send(c, a["token"], [ev(20 + i, "ssh.failed", ago=30, ip="203.0.113.5", service="ssh") for i in range(6)] + [ev(30, "ssh.accepted", ip="203.0.113.5", service="ssh")])
    s = await state(c)
    by = {t["stage"]: t["number"] for t in s["tickets"]}
    assert set(by) >= {"L1", "L2", "L3"}
    return con, client, c, a, ids, by


async def test_all_levels_are_mine_at_first(team):
    con, client, c, a, ids, by = team
    s = (await state(c))["soc"]
    assert [(x["level"], x["person"]) for x in s["levels"]] == [("L1", ids["a"]), ("L2", ids["a"]), ("L3", ids["a"])]
    assert {p["name"]: p["role"] for p in s["people"]} == {"one": "customer", "lisa": "analyst", "carl": "customer"}           # not vera
    assert all(t == {"person": ids["a"], "taken": False, "reason": "", "back": None} for t in s["tickets"].values())
    assert sum(x["open"] for x in s["levels"]) == len(s["tickets"])


async def test_a_level_for_a_colleague(team, db):
    con, client, c, a, ids, by = team
    assert await do(c, "soc/levels/L1", user=ids["lisa"]) == (200, None)
    s = (await state(c))["soc"]
    assert s["levels"][0]["person"] == ids["lisa"] and s["tickets"][str(by["L1"])]["person"] == ids["lisa"] and s["tickets"][str(by["L2"])]["person"] == ids["a"]
    two = con.execute("SELECT id FROM users WHERE email='b@two.test'").fetchone()[0]
    for bad in (ids["vera"], two, 99999, None, True, "1"):
        assert await do(c, "soc/levels/L1", user=bad) == (400, "not_a_worker")
    assert (await c.post("/api/soc/levels/L4", json={"user": ids["a"]}, headers=H)).status == 404
    # Lisa takes one alert of L2, and then her account ends: the level and that alert go back
    lisa = await client("lisa@one.test")
    assert await do(lisa, f"tickets/{by['L2']}", action="assign", user=ids["lisa"]) == (200, None)
    assert (await state(c))["soc"]["tickets"][str(by["L2"])] == {"person": ids["lisa"], "taken": True, "reason": "", "back": None}
    ctx = c.server.app[CTX]
    async with db.door() as x:
        await people.deactivate_user(x, ctx.door.keys, ids["lisa"], "local")
    s = (await state(c))["soc"]
    assert s["levels"][0]["person"] == ids["a"] and {t["person"] for t in s["tickets"].values()} == {ids["a"]}
    async with db.door() as x:          # and if the first one who decides leaves, the next one has everything
        await people.deactivate_user(x, ctx.door.keys, ids["a"], "local")
    assert {t["person"] for t in (await state(await client("carl@one.test")))["soc"]["tickets"].values()} == {ids["carl"]}


async def test_from_l1_to_l3(team):
    con, client, c, a, ids, by = team
    n = by["L1"]
    await do(c, "soc/levels/L2", user=ids["lisa"])
    assert await do(c, f"tickets/{n}", action="pass") == (400, "why_needed")
    assert await do(c, f"tickets/{n}", action="pass", reason="many errors since noon") == (200, None)
    s = await state(c)
    assert next(t for t in s["tickets"] if t["number"] == n)["stage"] == "L2"
    assert s["soc"]["tickets"][str(n)] == {"person": ids["lisa"], "taken": False, "reason": "many errors since noon", "back": "L1"}
    lisa = await client("lisa@one.test")
    assert await do(lisa, f"tickets/{n}", action="pass", reason="x" * 900) == (200, None)
    assert await do(lisa, f"tickets/{n}", action="pass", reason="again") == (400, "already_l3")
    s = (await state(c))["soc"]
    assert s["tickets"][str(n)]["person"] == ids["a"] and len(s["tickets"][str(n)]["reason"]) == 500
    assert [(h["by"], h["from_level"], h["to_level"]) for h in s["handovers"][str(n)]] == [("a@one.test", "L1", "L2"), ("lisa@one.test", "L2", "L3")]
    assert con.execute("SELECT count(*) FROM audit WHERE action='ticket.escalate' AND target=%s", (f"ticket:{n}",)).fetchone()[0] == 2
    with pytest.raises(RaiseException):
        con.execute("UPDATE handovers SET reason='another'")


async def test_an_analyst(team):
    con, client, c, a, ids, by = team
    lisa, vera = await client("lisa@one.test"), await client("vera@one.test")
    s = await state(lisa)
    assert s["soc"]["works"] and not s["soc"]["mine"] and not s["people"]["mine"]
    for path, body in (("settings", {"org": "x"}), ("soc/levels/L1", {"user": ids["lisa"]}), ("mcp/tokens", {"name": "x", "password": PW}), ("services", {"name": "x"}), ("ai/installs", {"version": 1}), ("ai/connections", {}), ("ai/catalog", {"url": "x"}), ("ai/installs/1", {"action": "pause"}), ("incidents/1/dora", {"fields": {}}),
                       ("billing/checkout", {"plan": "aepd", "password": PW}), ("people", {}), (f"tickets/{by['L2']}/responses", {}), ("incidents/1", {"action": "approve"}), ("alerts/settings", {}),
                       (f"tickets/{by['L2']}", {"action": "breach", "aware_at": time.time() - 60}), (f"agents/{a['id']}/revoke", {}), ("tickets/1/close", {}), ("tickets/close/x", {})):
        assert await do(lisa, path, **body) == (403, "not_allowed"), path
    for path, body in ((f"tickets/{by['L1']}", {"action": "resolved"}), ("tickets/close", {"numbers": [by["L1"]]}), (f"tickets/{by['L1']}", {"action": "assign", "user": ids["vera"]})):
        assert await do(vera, path, **body) == (403, "not_allowed"), path
    # her work: a false alarm, a risk, and closing that risk again
    assert await do(lisa, f"tickets/{by['L1']}", action="false_positive") == (200, None)
    assert await do(lisa, f"tickets/{by['L2']}", action="risk") == (200, None) and await do(lisa, f"tickets/{by['L2']}", action="resolved") == (200, None)
    # what somebody else called a breach is not hers
    assert await do(c, f"tickets/{by['L3']}", action="breach", aware_at=time.time() - 60) == (200, None)
    for action in ("resolved", "risk", "pass", "assign"):
        assert await do(lisa, f"tickets/{by['L3']}", action=action, user=ids["lisa"], reason="because") == (403, "not_allowed")


async def test_the_database_knows_what_an_analyst_may(team, db):
    """Also if the program above it is wrong, or is the release before."""
    con, client, c, a, ids, by = team
    await do(c, f"tickets/{by['L3']}", action="breach", aware_at=time.time() - 60)
    for sql in ("UPDATE incidents SET status='approved' WHERE org_id=1", f"UPDATE tickets SET stage='closed',verdict='resolved' WHERE org_id=1 AND number={by['L3']}",
                f"INSERT INTO incidents(org_id,ticket_id,number,status,aware_at) SELECT 1,id,77,'open',now() FROM tickets WHERE number={by['L2']}"):
        with pytest.raises(RaiseException, match="analyst|only a person"):
            async with db.tenant(1) as x:
                await x.execute("SELECT set_config('app.user_id',%s,true)", (str(ids["lisa"]),))
                await x.execute(sql)
    with pytest.raises(RaiseException, match="analyst"):
        async with db.door() as x:
            await x.execute("INSERT INTO mcp_tokens(org_id,user_id,name,token,expires) VALUES(1,%s,'x','x',now())", (ids["lisa"],))


async def test_closing_several_with_one_click(team):
    con, client, c, a, ids, by = team
    ctx, lisa = c.server.app[CTX], await client("lisa@one.test")
    await send(c, a["token"], [ev(40, "service.up", ip="", service="db")])
    con.execute("UPDATE tickets SET last_ts=last_ts-interval '25 hours'")
    for _ in range(2):
        await tick(ctx)
    s = await state(c)
    assert all(t["stage"] != "closed" for t in s["tickets"]), "nothing closes by itself"
    assert s["soc"]["suggested"] == {str(by["L1"]): "quiet", str(by["L2"]): "recovered"}
    for bad in ([by["L1"], by["L3"]], [by["L1"], 99], [by["L3"]]):          # one serious or unknown alert among them: nothing is closed
        assert await do(lisa, "tickets/close", numbers=bad) == (409, "not_suggested")
    for bad in ([], None, "1", [True], ["1"], list(range(1, 102)), {"a": 1}):
        assert await do(lisa, "tickets/close", numbers=bad) == (400, "bad_numbers")
    assert all(t["stage"] != "closed" for t in (await state(c))["tickets"])
    assert await do(lisa, "tickets/close", numbers=[by["L1"], by["L2"], by["L1"]]) == (200, None)
    done = {t["number"]: (t["stage"], t["verdict"], t["closed_by"]) for t in (await state(c))["tickets"]}
    assert done[by["L1"]] == ("closed", "quiet", "lisa@one.test") and done[by["L2"]] == ("closed", "recovered", "lisa@one.test") and done[by["L3"]][0] == "L3"


@pytest.mark.parametrize("change", ["severity='high'", "severity='critical'", "stage='L3'", "verdict='risk'", "data=data||'{\"review\":true}'"])
async def test_never_a_serious_one(team, change):
    con, client, c, a, ids, by = team
    await send(c, a["token"], [ev(40, "service.up", ip="", service="db")])
    assert str(by["L2"]) in (await state(c))["soc"]["suggested"]
    con.execute(f"UPDATE tickets SET {change} WHERE number=%s", (by["L2"],))
    assert (await state(c))["soc"]["suggested"] == {} and await do(c, "tickets/close", numbers=[by["L2"]]) == (409, "not_suggested")


async def test_it_happens_again_before_the_click(team):
    con, client, c, a, ids, by = team
    await send(c, a["token"], [ev(40, "service.up", ip="", service="db")])
    await send(c, a["token"], [ev(41, "service.down", ip="", service="db")])
    assert await do(c, "tickets/close", numbers=[by["L2"]]) == (409, "not_suggested")


async def test_companies_do_not_see_each_other(team):
    con, client, c, a, ids, by = team
    await do(c, f"tickets/{by['L1']}", action="pass", reason="secret of one")
    b = await client("b@two.test")
    two = con.execute("SELECT id FROM users WHERE email='b@two.test'").fetchone()[0]
    s = (await state(b))["soc"]
    assert s["tickets"] == {} and s["handovers"] == {} and [p["id"] for p in s["people"]] == [two] and {x["person"] for x in s["levels"]} == {two}
    assert await do(b, f"tickets/{by['L1']}", action="assign", user=two) == (404, "not_found") and await do(b, "tickets/close", numbers=[by["L1"]]) == (409, "not_suggested")
    assert await do(c, f"tickets/{by['L2']}", action="assign", user=two) == (400, "not_a_worker")
