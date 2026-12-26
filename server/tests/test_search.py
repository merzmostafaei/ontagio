"""The search: only the own company, the same for every role that may read, limited, and forgiving a typing mistake."""
import pytest
from test_server import H, PW, env, ev, new_agent, send          # noqa: F401

from ontagio import search
from ontagio.__main__ import add_user


async def ask(c, q):
    r = await c.post("/api/search", json={"q": q}, headers=H)
    return r.status, await r.json()


async def find(c, q):
    status, d = await ask(c, q)
    assert status == 200
    return d


@pytest.fixture
async def world(env, db):            # noqa: F811
    con, client = env
    a, b = await client("a@one.test"), await client("b@two.test")
    one, two = await new_agent(a, "web-uno"), await new_agent(b, "secreto-dos")
    await send(a, one["token"], [ev(i, ip="203.0.113.9") for i in range(10)])
    await send(b, two["token"], [ev(i, ip="198.51.100.77") for i in range(10)])
    return con, client, a, b


async def test_what_is_found(world):
    con, client, a, b = world
    d = await find(a, "ssh")
    assert [t["rule"] for t in d["tickets"]] == ["ssh_bruteforce"] and d["tickets"][0]["agent"] == "web-uno" and d["days"] == 30 and d["more"] == []
    for q in ("fuerza bruta", "brute force", "fuerzza bruta", "contrasena", "web-uno", "#1", "203.0.113"):
        assert [t["number"] for t in (await find(a, q))["tickets"]] == [1], q
    assert [x["name"] for x in (await find(a, "web-uno"))["devices"]] == ["web-uno"]
    (address,) = (await find(a, "113.9"))["addresses"]
    assert address["address"] == "203.0.113.9" and address["events"] == 10 and address["ticket"] == 1
    for q in ("", "zzzz", "disco", "#999", "203.0.113.8", "%", "_", "' OR 1=1 --", "<script>"):
        d = await find(a, q)
        assert not (d["tickets"] or d["cases"] or d["devices"] or d["addresses"]), q


async def test_one_company_never_sees_another(world):
    con, client, a, b = world
    for q in ("secreto", "198.51.100.77", "51.100"):
        d = await find(a, q)
        assert not (d["tickets"] or d["devices"] or d["addresses"]), q
        assert (await find(b, q))["tickets" if "." in q else "devices"], q
    assert (await (await a.get("/api/tickets/1")).json())["agent"] == "web-uno"
    assert (await (await b.get("/api/tickets/1")).json())["agent"] == "secreto-dos"       # numbers are each company's own
    assert (await a.get("/api/tickets/999")).status == 404


async def test_every_role_reads_and_nobody_without_a_session(world, db):
    con, client, a, b = world
    for name, role in (("lisa", "analyst"), ("vera", "viewer")):
        await add_user(db, "one", f"{name}@one.test", name, PW, role)
        c = await client(f"{name}@one.test")
        assert [t["number"] for t in (await find(c, "ssh"))["tickets"]] == [1]
        assert (await c.get("/api/tickets/1")).status == 200
    out = await client()
    assert (await ask(out, "ssh"))[0] == 401 and (await out.get("/api/tickets/1")).status == 401
    assert (await a.post("/api/search", json={"q": "ssh"})).status == 403           # without our header


async def test_limits(world, monkeypatch):
    con, client, a, b = world
    for bad in (None, 7, ["ssh"], "x" * 81):
        assert (await ask(a, bad))[0] == 400
    for n in range(search.SHOWN + 3):
        await new_agent(a, f"granja-{n}")
    d = await find(a, "granja")
    assert len(d["devices"]) == search.SHOWN and d["more"] == ["devices"]
    monkeypatch.setattr(search, "PER_MINUTE", 8)
    codes = [(await ask(b, "ssh"))[0] for _ in range(12)]
    assert codes.count(200) == 8 and codes[-1] == 429
    assert (await ask(a, "ssh"))[0] in (200, 429)


async def test_it_only_reads(world):
    con, client, a, b = world
    before = con.execute("SELECT count(*) FROM audit").fetchone()[0]
    await find(a, "ssh")
    assert con.execute("SELECT count(*) FROM audit").fetchone()[0] == before


@pytest.mark.parametrize("word,text,yes", [("tikcet", "ticket", True), ("alrta", "alerta", True), ("servdor", "servidor", True), ("disco", "disk", False),
                                           ("ssh", "ssl", False), ("192.0.2.1", "192.0.2.2", False), ("fuerza", "fuerzas armadas", True)])
def test_typing_mistakes(word, text, yes):
    assert search.matches([word], text) is yes
