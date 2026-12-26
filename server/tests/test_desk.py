"""Panels, shortcuts, pins and the language: everything belongs to one person, and the server holds the limits."""
import pytest
from test_server import H, PW, env, state          # noqa: F401

from ontagio import desk
from ontagio.__main__ import add_user
from ontagio.app import CTX, tick


async def do(c, **body):
    r = await c.post("/api/desk", json=body, headers=H)
    return r.status, await r.json()


async def started(c):
    status, d = await do(c, action="start")
    assert status == 200
    return d


@pytest.fixture
async def people(env, db):            # noqa: F811
    con, client = env
    for name, role in (("lisa", "analyst"), ("vera", "viewer")):
        await add_user(db, "one", f"{name}@one.test", name, PW, role)
    return con, client, await client("a@one.test")


async def test_the_first_panel(people):
    con, client, c = people
    assert (await state(c))["desk"] == {"panels": [], "bin": [], "pins": [], "hinted": False, "lang": "es"}
    d = await started(c)
    (p,) = d["panels"]
    assert p["name"] == "" and p["ready"] and p["open"] and [w["id"] for w in p["w"]] == ["squad", "feed", "analytics", "tk", "crit"] and [i["k"] for i in p["ic"]] == ["team", "alerts", "hosts"]
    assert len((await started(c))["panels"]) == 1           # asking again adds nothing
    assert (await state(c))["desk"]["panels"] == d["panels"]


async def test_the_saved_dashboard_becomes_the_panel(people):
    con, client, c = people
    old = {"items": {"map": [0, 0, 8, 6], "stats": [8, 0, 4, 3], "ai": [5, 6, 4, 3], "evil<script>": [0, 0, 1, 1], "tree": [0, 6, "x", 4]}, "free": True}
    assert (await c.post("/api/layout", json={"layout": old}, headers=H)).status == 200
    (p,) = (await started(c))["panels"]
    w = {x["id"]: x for x in p["w"]}
    assert set(w) == {"net", "stats", "detect"}
    assert (w["net"]["x"], w["net"]["y"], w["net"]["w"], w["net"]["h"]) == (0, 0, round(8 / 12, 5), round(6 / 9, 5))
    assert (await state(c))["layout"] == old                # the classic dashboard keeps its own


@pytest.mark.parametrize("bad", [None, 1, "x", {}, {"items": 3}, {"items": {"map": [0, 0, 0, 0]}}, {"items": {"map": [-1, 0, 2, 2]}}])
async def test_an_unusable_layout_gives_the_ready_panel(bad):
    assert desk.converted(bad) is None


async def test_panels_and_their_limits(people):
    con, client, c = people
    first = (await started(c))["panels"][0]["id"]
    assert await do(c, action="delete", id=first) == (400, {"error": "last_panel"})
    assert await do(c, action="close", id=first) == (400, {"error": "last_open_panel"})
    status, d = await do(c, action="new", name="  <b>Noche</b>\n ")
    second = d["new"]
    assert status == 200 and [p["name"] for p in d["panels"]] == ["", "<b>Noche</b>"]           # text, the page never reads it as HTML
    assert await do(c, action="new", name="x" * 25) == (400, {"error": "name_long"})
    assert await do(c, action="close", id=first) != (400, {"error": "last_open_panel"})
    status, d = await do(c, action="delete", id=second)          # the only open one: another one opens
    assert status == 200 and [p["open"] for p in d["panels"]] == [True] and [p["id"] for p in d["bin"]] == [second]
    assert (await do(c, action="rename", id=second, name="y"))[0] == 404          # in the bin
    status, d = await do(c, action="restore", id=second)
    assert status == 200 and d["bin"] == [] and len(d["panels"]) == 2
    for _ in range(18):
        assert (await do(c, action="new", name="n"))[0] == 200
    assert await do(c, action="new", name="n") == (400, {"error": "too_many_panels"})
    assert await do(c, action="duplicate", id=first, name="n") == (400, {"error": "too_many_panels"})


async def test_only_known_widgets_and_numbers(people):
    con, client, c = people
    n = (await started(c))["panels"][0]["id"]
    one = {"id": "note", "x": 0, "y": 0, "w": .5, "h": .5, "z": 3, "text": "llamar a Ana", "evil": "<img>"}
    status, d = await do(c, action="layout", id=n, w=[one], ic=[{"k": "vpn", "c": 1, "r": 2, "x": 1}])
    assert status == 200 and d["panels"][0]["w"] == [{k: v for k, v in one.items() if k != "evil"}] and d["panels"][0]["ic"] == [{"k": "vpn", "c": 1, "r": 2}]
    for bad in ([one, one], [one | {"id": "nothing"}], [one | {"x": 2}], [one | {"w": True}], [one | {"x": float("inf")}], [one | {"text": "a" * 1001}], "x", [1]):
        r = await c.post("/api/desk", data=__import__("json").dumps({"action": "layout", "id": n, "w": bad}), headers=H)
        assert r.status == 400, bad
    for bad in ([{"k": "nothing", "c": 0, "r": 0}], [{"k": "vpn", "c": -1, "r": 0}]):
        assert (await do(c, action="layout", id=n, ic=bad))[0] == 400
    assert await do(c, action="reset", id=n) and len((await state(c))["desk"]["panels"][0]["w"]) == 5


async def test_each_person_has_their_own(people):
    con, client, c = people
    mine = (await started(c))["panels"][0]["id"]
    for mail in ("lisa@one.test", "vera@one.test", "b@two.test"):
        other = await client(mail)
        d = await started(other)
        assert [p["id"] for p in d["panels"]] != [mine] and len(d["panels"]) == 1
        for action in ("rename", "layout", "delete", "close", "open", "duplicate", "reset", "restore", "purge"):
            assert (await do(other, action=action, id=mine, name="taken", w=[]))[0] == 404, (mail, action)
    (p,) = (await state(c))["desk"]["panels"]
    assert p["id"] == mine and p["name"] == "" and len(p["w"]) == 5


async def test_pins_and_language(people):
    con, client, c = people
    status, d = await do(c, action="prefs", pins=["alerts", "vpn"], hinted=True)
    assert status == 200 and d["pins"] == ["alerts", "vpn"] and d["hinted"]
    for bad in (["alerts", "alerts"], ["nothing"], "alerts"):
        assert (await do(c, action="prefs", pins=bad))[0] == 400
    assert (await do(c, action="lang", lang="fr"))[0] == 400
    assert (await do(c, action="lang", lang="en"))[1]["lang"] == "en"
    assert con.execute("SELECT lang FROM users WHERE email='a@one.test'").fetchone() == ("en",)            # e-mails follow it
    assert (await do(c, action="nothing"))[0] == 400


async def test_the_bin_is_emptied_after_30_days(people, db):
    con, client, c = people
    first = (await started(c))["panels"][0]["id"]
    old = (await do(c, action="new", name="old"))[1]["new"]
    young = (await do(c, action="new", name="young"))[1]["new"]
    for n in (old, young):
        await do(c, action="delete", id=n)
    con.execute("UPDATE panels SET deleted_at=now()-interval '31 days' WHERE id=%s", (old,))
    await tick(c.server.app[CTX])
    assert [r[0] for r in con.execute("SELECT id FROM panels ORDER BY id").fetchall()] == [first, young]
    status, d = await do(c, action="purge", id="all")
    assert status == 200 and d["bin"] == [] and len(d["panels"]) == 1
