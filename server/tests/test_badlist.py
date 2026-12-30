"""The public list of bad addresses: downloaded, compared here, and what follows from a match."""
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from ai_world import api, said, w            # noqa: F401
from test_server import ev, send

from ontagio import badlist, config, outgoing
from ontagio.web_tools import Ctx

BAD, OTHER = "203.0.113.77", "203.0.113.5"
LIST = "\n".join(f"8.8.{n // 250}.{n % 250 + 1}" for n in range(300))


@pytest.fixture(autouse=True)
def clean():
    yield
    badlist.use(())


def test_read():
    got = badlist.read((LIST + "\n# a comment\n10.0.0.1\n127.0.0.1 9\n192.168.1.1\n1.2.3.4\t12\n2606:4700::1111 # x\nnonsense\n<html>\n").encode())
    assert {"1.2.3.4", "2606:4700::1111", "8.8.0.1"} <= got and len(got) == 302           # nothing of the own network
    for wrong in (b"", b"<html>Not found</html>", b"1.2.3.4\n5.6.7.8", b"\xff\xfe" * 500):
        with pytest.raises(outgoing.Blocked):
            badlist.read(wrong)
    badlist.use(got)
    assert badlist.is_known("1.2.3.4") and badlist.is_known("::ffff:1.2.3.4") and not any(map(badlist.is_known, ("", "no", None, "1.2.3.5")))


@pytest.mark.parametrize("wrong", [{"url": "http://x.test/a"}, {"url": "https://u:p@x.test/"}, {"url": 5}, {"hours": 0}, {"hours": True}, {"on": "yes"}])
def test_settings(wrong):
    cfg = config.defaults()
    cfg["badlist"] = cfg["badlist"] | wrong
    with pytest.raises(SystemExit):
        badlist.List(Ctx(None, None, cfg, None, None))


async def test_download(w):          # noqa: F811
    """Nothing about the company goes out; a failed download keeps the last good list, also after a start."""
    b, answers = w.ctx.badlist, [web.Response(text=LIST), web.Response(text="<html>oops</html>"), web.Response(status=503)]
    seen = []

    async def reply(request):
        seen.append((request.method, request.path_qs, request.headers.get("User-Agent"), await request.text()))
        return answers[len(seen) - 1]
    app = web.Application()
    app.router.add_get("/list", reply)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    b.url, b.where = str(server.make_url("/list")), {"exact": {("127.0.0.1", server.port)}}
    try:
        await b.fetch()
        assert badlist.is_known("8.8.0.1") and seen == [("GET", "/list", "Ontagio", "")]
        s = (await w.s())["badlist"]
        assert s["n"] == 300 and s["fetched_at"] and not s["error"] and "addresses" not in s
        for word in ("bad_answer", "http_503"):
            await b.fetch()
            s = (await w.s())["badlist"]
            assert s["error"] == word and s["n"] == 300 and badlist.is_known("8.8.0.1")
    finally:
        await server.close()
    badlist.use(())
    await b.load()
    assert badlist.is_known("8.8.0.1")


async def test_trying_and_getting_in(w):          # noqa: F811
    badlist.use({BAD})
    # one knock: noted, no alert
    await send(w.c, w.host["token"], [ev(1, "ssh.failed", ip=BAD, service="ssh"), ev(2, "ssh.failed", ip=OTHER, service="ssh"), ev(3, "test.event", ip=BAD)])
    s = await w.s()
    assert s["tickets"] == [] and [(x["address"], x["n"], x["entered"], x["ticket"]) for x in s["badlist"]["seen"]] == [(BAD, 1, False, None)] and s["badlist"]["total"] == 1
    # got in, without failures enough for the other rule: a serious alert, for a person
    await send(w.c, w.host["token"], [ev(4, "ssh.accepted", ip=BAD, service="ssh"), ev(5, "ssh.accepted", ip=OTHER, service="ssh")])
    s = await w.s()
    assert [(t["rule"], t["severity"], t["stage"], t["data"]["src_ip"], t["data"]["known_bad"]) for t in s["tickets"]] == [("bad_address", "high", "L3", BAD, True)]
    assert s["badlist"]["seen"][0]["entered"] and s["badlist"]["seen"][0]["ticket"] == 1
    # the same again counts up; the same event twice changes nothing
    await send(w.c, w.host["token"], [ev(4, "ssh.accepted", ip=BAD, service="ssh"), ev(6, "ssh.accepted", ip=BAD, service="ssh")])
    s = await w.s()
    assert len(s["tickets"]) == 1 and s["tickets"][0]["count"] == 2 and s["badlist"]["seen"][0]["n"] == 3


async def test_one_alert_not_two(w):          # noqa: F811
    """After many failures the other rule speaks already; it says that the address is listed."""
    badlist.use({BAD})
    await send(w.c, w.host["token"], [*(ev(i, "ssh.failed", ago=60, ip=BAD, service="ssh") for i in range(6)), ev(9, "ssh.accepted", ip=BAD, service="ssh")])
    s = await w.s()
    assert [(t["rule"], t["data"]["known_bad"]) for t in s["tickets"]] == [("ssh_success_after_failures", True)]


async def test_never_the_lowest_and_the_agent_is_told(w):          # noqa: F811
    badlist.use({BAD})
    await w.connect()
    await w.agent("L2")
    await w.errors(ip=BAD)
    t = (await w.s())["tickets"][0]
    assert (t["rule"], t["severity"], t["stage"]) == ("service_errors", "medium", "L2")
    q = w.api.questions()[-1]["messages"][0]["content"]
    assert '"address_is_on_a_public_list_of_bad_ones": true' in q and BAD not in q


async def test_kept_apart_and_deleted(w):          # noqa: F811
    from ontagio import rules
    badlist.use({BAD})
    await send(w.c, w.host["token"], [ev(1, "ssh.failed", ip=BAD, service="ssh")])
    assert (await w.s(await w.client("b@two.test")))["badlist"]["seen"] == []
    w.con.execute("UPDATE bad_seen SET last_ts=now()-interval '31 days'")
    async with w.ctx.db.tenant(1) as con:
        await rules.tick(con, 1, 30)
    assert w.row("SELECT count(*) FROM bad_seen") == (0,)
