"""Connections to models, and the one place that opens connections to typed addresses."""
import asyncio
import ipaddress
import json
import logging
import socket

import pytest
from ai_world import KEY, PW, api, said, w            # noqa: F401
from aiohttp import web

from ontagio import models, outgoing


def refused(url, **where):
    with pytest.raises(outgoing.Blocked) as e:
        asyncio.run(outgoing.address_of(url, **where))
    return e.value.code


WRONG, ACCOUNT = KEY + "x", KEY.replace("api03", "oat01")
INSIDE = ["http://127.0.0.1/", "http://127.9.9.9:8090/", "http://2130706433/", "http://0x7f.1/", "http://localhost/", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "http://[::127.0.0.1]/", "http://[64:ff9b::7f00:1]/", "http://[2002:7f00:1::]/",
          "http://0.0.0.0/", "http://[::]/", "http://169.254.169.254/latest/meta-data", "http://[fd00:ec2::254]/", "http://100.100.100.200/", "http://10.77.1.1:8092/", "http://[::ffff:10.77.0.1]/", "http://224.0.0.1/", "http://255.255.255.255/", "http://240.0.0.1/"]


@pytest.mark.parametrize("url", INSIDE)
def test_never_inside(url):
    """Not even with the permission for the own network."""
    for private in (False, True):
        assert refused(url, private=private, networks=(ipaddress.ip_network("10.77.0.0/20"),)) == "address_refused"


def test_the_own_network_needs_a_yes():
    for url in ("http://192.168.7.7:1234/v1", "http://10.1.2.3/", "http://100.64.1.1/", "https://[fd12::7]/v1"):
        assert refused(url) == "private_address"
        assert asyncio.run(outgoing.address_of(url, private=True))
    assert refused("http://1.1.1.1/", private=True) == "https_needed" and asyncio.run(outgoing.address_of("https://1.1.1.1/v1"))


@pytest.mark.parametrize("url", ["", "x", "ftp://a.test", "file:///etc/passwd", "https://user:pw@a.test", "https://a.test/?x=1", "https://a.test/#x", "https://a.test/../b", "https://a.test/ b", "https://a.test:99999/", "https:///x", "https://a.test/\u00e9", "gopher://a.test", "https://a.test\\@b.test"])
def test_only_plain_addresses(url):
    assert refused(url) == "bad_url"


async def test_a_name_that_changes_its_answer(monkeypatch):
    """The first look says something harmless, the second one 127.0.0.1. Only the checked address is ever used."""
    looked, used = [], []

    async def look(host, port, **_):
        looked.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34" if len(looked) == 1 else "127.0.0.1", port))]
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", look)

    async def connect(self, sockets, *a, **k):
        used.append([x[4][0] for x in sockets])
        raise OSError
    monkeypatch.setattr("aiohttp.connector.aiohappyeyeballs.start_connection", lambda addr_infos, **k: connect(None, addr_infos))
    with pytest.raises(outgoing.Blocked, match="no_connection"):
        await outgoing.ask("GET", "https://changes.test/v1")
    assert looked == ["changes.test"] and used == [["93.184.216.34"]]


async def test_one_bad_address_among_good_ones(monkeypatch):
    async def look(host, port, **_):
        return [(socket.AF_INET, 1, 6, "", ("93.184.216.34", port)), (socket.AF_INET, 1, 6, "", ("127.0.0.1", port))]
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", look)
    with pytest.raises(outgoing.Blocked, match="address_refused"):
        await outgoing.address_of("https://two.test/")


async def test_no_redirect_no_endless_answer(api):          # noqa: F811
    exact = {("127.0.0.1", api.port)}

    async def away(request):
        return web.Response(status=302, headers={"Location": "http://127.0.0.1:8090/"})
    api.reply = away
    assert (await outgoing.ask("POST", api.url + "/x", exact=exact))[0] == 302 and len(api.got) == 1

    async def much(request):
        return web.Response(body=b"x" * 300_000)
    api.reply = much
    with pytest.raises(outgoing.Blocked, match="too_big"):
        await outgoing.ask("POST", api.url + "/x", exact=exact)
    api.reply, api.delay = said(), 3
    with pytest.raises(outgoing.Blocked, match="timeout"):
        await outgoing.ask("POST", api.url + "/x", exact=exact, seconds=.3)


# --- the page
async def test_a_connection(w, caplog, capfd):             # noqa: F811
    caplog.set_level(logging.DEBUG)
    s, r = await w.connect()
    assert (s, r) == (200, {"id": 1, "note": ""})
    c = (await w.s())["catalog"]["connections"][0]
    assert c["has_key"] and "key" not in c and (c["month_money"], c["input_price"], c["money"]) == (5_000_000, 100_000, 0) and c["consent_to"] == f"127.0.0.1:{w.api.port}"
    # the test asked only for the model, which costs nothing
    assert [(m, p) for m, p, _, _ in w.api.got] == [("GET", "/v1/models/claude-haiku-5-5")] and w.api.got[0][2]["anthropic-version"] == models.API_VERSION
    # the key is nowhere: not in an answer, the log, the audit or in the clear in the database
    sealed = w.row("SELECT key FROM model_connections")[0]
    assert KEY not in sealed and w.ctx.keys.open(sealed, "model:1:1") == KEY and not w.ctx.keys.opens(sealed, "model:2:1")
    whole = json.dumps(await w.s()) + caplog.text + "".join(capfd.readouterr()) + str(w.con.execute("SELECT * FROM audit").fetchall()) + str(w.con.execute("SELECT * FROM model_connections").fetchall())
    assert KEY not in whole and "invented-key" not in whole and sealed not in json.dumps(await w.s())
    # removing it empties the key
    assert (await w.do("ai/connections/1", action="limit", limit=7))[0] == 200 and w.row("SELECT month_money FROM model_connections") == (7,)
    assert (await w.do("ai/connections/1", action="remove"))[0] == 200 and w.row("SELECT key,has_key FROM model_connections") == ("", False)
    assert (await w.s())["catalog"]["connections"] == [] and (await w.do("ai/connections/1", action="limit", limit=7))[0] == 404


@pytest.mark.parametrize("change,error", [
    ({"limit": None}, "limit_needed"), ({"limit": 0}, "limit_needed"), ({"limit": True}, "limit_needed"), ({"limit": 1.5}, "limit_needed"), ({"consent": True}, "consent_needed"), ({"consent": "api.anthropic.com"}, "consent_needed"),
    ({"password": "wrong"}, "bad_password"), ({"key": ""}, "bad_key"), ({"key": ACCOUNT}, "account_key"), ({"key": WRONG}, "bad_key"), ({"key": "a\nb"}, "bad_key"),
    ({"model": "gpt"}, "model_unknown"), ({"kind": "claude-login"}, "bad_kind"), ({"kind": "simulated"}, "bad_kind"), ({"name": " "}, "name_needed")])
async def test_what_is_refused(w, change, error):            # noqa: F811
    assert await w.connect(**change) == (400, {"error": error})
    assert w.row("SELECT count(*) FROM model_connections") == (0,)
    if change.get("password") or "consent" in change:
        assert w.api.got == []              # nothing went out before the password and the yes


async def test_an_own_model(w):          # noqa: F811
    own = {"kind": "openai", "url": w.api.url + "/v1/", "model": "local-1", "key": "", "limit": 100_000}
    assert await w.connect(**own) == (400, {"error": "address_refused"}) and await w.connect(**own, private_network=True) == (400, {"error": "address_refused"}) and w.api.got == []
    with pytest.raises(ValueError, match="belongs to Ontagio"):
        models.allow(w.con, "a@one.test", "127.0.0.1:8090", True)
    with pytest.raises(ValueError):
        models.allow(w.con, "nobody@one.test", f"127.0.0.1:{w.api.port}", True)
    models.allow(w.con, "a@one.test", f"127.0.0.1:{w.api.port}", True)
    assert await w.connect(**own) == (200, {"id": 1, "note": ""})
    c = (await w.s())["catalog"]["connections"][0]
    assert (c["month_tokens"], c["month_money"], c["input_price"], c["has_key"], c["url"]) == (100_000, None, None, False, w.api.url + "/v1")
    assert "Authorization" not in w.api.got[0][2]
    assert (await w.connect(**own | {"model": "other"}))[1] == {"error": "model_unknown"} and (await w.connect(**own | {"key": "wrong"}))[1] == {"error": "bad_key"}
    assert (await w.connect(**own, input_price=5))[1] == {"error": "bad_price"}
    w.api.models = None                     # a server without a list of its models
    assert (await w.connect(**own, input_price=5, output_price=6))[1]["note"] == "not_listed"
    # it was allowed for this company only
    b = await w.client("b@two.test")
    assert await w.connect(b, **own) == (400, {"error": "address_refused"})
    models.allow(w.con, "a@one.test", f"127.0.0.1:{w.api.port}", False)
    assert (await w.connect(**own))[1] == {"error": "address_refused"}


async def test_not_a_tool_to_search_networks(w):             # noqa: F811
    for _ in range(10):
        await w.connect(key=WRONG)
    assert await w.connect() == (429, {"error": "too_many"})


async def test_companies_apart(w):           # noqa: F811
    await w.connect()
    b = await w.client("b@two.test")
    assert (await w.s(b))["catalog"]["connections"] == [] and (await w.do("ai/connections/1", b, action="remove"))[0] == 404 and (await w.do("ai/installs", b, version=w.ours("L1"), connection=1)) == (400, {"error": "no_connection_chosen"})
    assert w.row("SELECT removed_at FROM model_connections") == (None,)
