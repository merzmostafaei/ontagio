"""What a service has, and which alerts follow: every rule with one event that must raise it and one normal event, and what ticks may and may not do."""
import json
import re
import time

import pytest

import ontagio_agent as oa
from ontagio import rules, watch
from test_services import H, Lab, enroll, ev, options, send

APP = [{"from": "file", "parser": "app", "name": "/var/log/a.log"}]
OPTIONAL = [r for r in watch.DATA["rules"] if not r.get("basic")]


@pytest.fixture
async def w(db, root, tmp_path):
    x = await Lab(db, root, tmp_path, tunnel=False).ready()
    yield x
    await x.close()


async def service(w, c, has=(), name="shop", logs=APP, **more):
    status, r = await w.post(c, "services", name=name, system="linux", logs=logs, has=list(has), **more)
    assert status == 200, r
    status, _, key = await enroll(c, options(r["command"]))
    assert status == 200
    return r["id"], key


def own(event_type, ago=0, ip="203.0.113.9", **data):
    return ev("service.event", ago=ago, service="shop", src_ip=ip, data={"type": event_type, **data})


def tickets(w, n=None):
    return w.con.execute("SELECT rule,severity,stage,count,data FROM tickets WHERE agent_id=COALESCE(%s,agent_id) ORDER BY id", (n,)).fetchall()


async def page(c, n):
    r = await c.get(f"/api/services/{n}")
    return await r.json() if r.status == 200 else r.status


# --- the file
def test_the_file_and_the_words_fit_together():
    ids = [r["id"] for r in watch.DATA["rules"]]
    assert len(set(ids)) == len(ids) and len(set(watch.ITEMS)) == len(watch.ITEMS) == 23
    text = (watch.FILE.parent / "words.js").read_text()
    old = set(re.findall(r"(\w+): \['", text.split("export const RULE")[1].split("export const KIND")[0]))
    assert old | {r["id"] for r in watch.DATA["rules"] if "name" in r} == set(ids)              # each rule has a name in one place only
    assert not old & {r["id"] for r in watch.DATA["rules"] if "name" in r}
    known = (watch.FILE.parents[1] / "agent/docs/events.md").read_text()
    assert set(re.findall(r"^\| ((?:`[a-z._]+`(?:, )?)+) \|", known.split("## Types")[1], re.M)) and all(f"`{t}`" in known for t in watch.EVENTS)
    # the document of the agent and the reader of the agent agree with the server
    line = re.search(r'^\{"ontagio": 1, "type".*$', known, re.M).group()
    ip, _, data = oa.own_event(line)
    assert ip == "203.0.113.9" and watch.kind_of(data["type"]) == "call.expensive" and watch.slug(data["reason"]) == data["reason"]
    assert watch.SLUG.pattern == oa.OWN_TYPE.pattern


# --- one event that must, one normal event that must not
@pytest.mark.parametrize("rule", OPTIONAL, ids=[r["id"] for r in OPTIONAL])
async def test_each_optional_rule(w, rule):
    c = await w.person()
    kind = next(t for t in watch.EVENTS if watch.kind_of(t) == rule["kind"])
    for item in rule["for"]:
        n, key = await service(w, c, [item], name=item)
        normal = ev("signin.accepted", src_ip="203.0.113.5") if rule["count"] == 1 else own(kind)
        assert (await send(c, key, normal))[1]["stored"] == 1 and tickets(w, n) == []
        many = [own(kind, count=rule["count"])] if rule.get("sudden") else [own(kind) for _ in range(rule["count"])]
        assert (await send(c, key, *many))[1]["stored"] == len(many)
        found = tickets(w, n)
        assert [t[0] for t in found] == [rule["id"]], found
        assert found[0][1] == (watch.higher(rule["severity"]) if item in watch.DELICATE else rule["severity"]) and found[0][2] == rules.STAGE[found[0][1]]


async def test_signing_in_after_many_failures(w):
    c = await w.person()
    n, key = await service(w, c)                                        # basic: no tick is needed
    await send(c, key, *(own("signin.refused") for _ in range(4)), own("signin.accepted"))
    assert tickets(w) == []
    await send(c, key, own("signin.refused"), own("signin.accepted", ip="203.0.113.77"))
    assert tickets(w) == []                                             # somebody else
    await send(c, key, own("signin.accepted"))
    assert [t[:3] for t in tickets(w)] == [("account_takeover", "high", "L3")]


async def test_a_campaign_every_day_is_not_sudden(w):
    c = await w.person()
    n, key = await service(w, c, ["email"])
    for day in range(1, 7):
        await send(c, key, *(own("message.sent", ago=day * 86400 + m * 600, count=100) for m in range(140)))
    await send(c, key, own("message.sent", count=350))
    assert tickets(w) == []                                             # 350 is less than five times the usual 80
    await send(c, key, own("message.sent", count=900))
    assert [t[0] for t in tickets(w)] == ["mass_sending"] and tickets(w)[0][4]["amount"] == 1250


async def test_one_line_for_each_message(w, monkeypatch):
    c = await w.person()
    n, key = await service(w, c, ["sms"])
    real, asked = rules._sum, []

    async def count(con, org, agent, kind, start, end):
        asked.append((end - start).days)
        return await real(con, org, agent, kind, start, end)
    monkeypatch.setattr(rules, "_sum", count)
    for _ in range(4):
        await send(c, key, *(own("message.sent") for _ in range(75)))
    assert [t[0] for t in tickets(w)] == ["mass_sending"] and asked.count(6) == 1           # exactly 300; the week was added up once


# --- ticks
async def test_a_missing_tick_never_hides_something_serious(w):
    c = await w.person()
    n, key = await service(w, c)
    await send(c, key, own("ai.key_leaked"), own("payment.unusual"), own("message.sent", count=10**6), own("door.forced"), own("door.checked", severity="info"), own("door.broken", severity="critical"))
    assert [(t[0], t[1], t[4]["type"]) for t in tickets(w)] == [("service_report", "critical", "ai.key_leaked"), ("service_report", "high", "payment.unusual"),
                                                               ("service_report", "medium", "door.forced"), ("service_report", "critical", "door.broken")]


async def test_ticks_and_the_service_only_raise(w):
    assert all(watch.weigh(r["id"], s, has, said)[0] in watch.SEVERITIES[watch.SEVERITIES.index(s):]
               for r in watch.DATA["rules"] for s in watch.SEVERITIES for has in ([], list(watch.ITEMS)) for said in (None, "info", "low", "critical", "x"))
    c = await w.person()
    n, key = await service(w, c, ["accounts", "sensitive"])
    await send(c, key, own("access.other_user", severity="low"))
    rule, severity, stage, _, data = tickets(w)[0]
    assert (rule, severity, stage, data["review"]) == ("other_user_data", "critical", "L3", True)
    # it only asks for a person: no case, no decision, no 72 hours
    assert w.con.execute("SELECT count(*) FROM incidents").fetchone()[0] == 0 and w.con.execute("SELECT DISTINCT verdict FROM tickets").fetchall() == [("",)]


async def test_basic_alerts_do_not_depend_on_ticks(w):
    c = await w.person()
    n, key = await service(w, c, ["iot"])
    m, key2 = await service(w, c, name="calls", has=["voice"])
    for k in (key, key2):
        await send(c, k, *(own("call.login_failed") for _ in range(19)))
        await send(c, k, ev("sip.failed", src_ip="203.0.113.9"))
    assert [t[:2] for t in tickets(w, n)] == [("sip_bruteforce", "medium")] and [t[:2] for t in tickets(w, m)] == [("sip_bruteforce", "high")]


async def test_repeats_are_one_alert_and_it_can_become_more_serious(w):
    c = await w.person()
    n, key = await service(w, c, ["uploads"])
    await send(c, key, own("upload.dangerous"), own("upload.dangerous"), own("upload.dangerous", severity="critical"), own("upload.dangerous"))
    assert [t[:4] for t in tickets(w)] == [("upload_dangerous", "critical", "L3", 4)]
    # a false alarm closes this one only: the rule stays on
    assert (await w.post(c, "tickets/1", action="false_positive"))[0] == 200
    await send(c, key, own("upload.dangerous"))
    assert [t[:4] for t in tickets(w)][1:] == [("upload_dangerous", "medium", "L2", 1)]


async def test_changed_ticks_count_from_now_on(w):
    c = await w.person()
    n, key = await service(w, c, ["voice"], other="Un robot de cocina")
    assert (await w.state(c, n))["has"] == ["voice"] and (await w.state(c, n))["other"] == "Un robot de cocina"
    await send(c, key, own("call.expensive"))
    assert (await w.post(c, f"services/{n}/has", has=["iot", "email"], other=""))[0] == 200
    s = await w.state(c, n)
    assert (s["has"], s["other"]) == (["email", "iot"], "") and [t[0] for t in tickets(w)] == ["call_expensive"]          # the open one stays
    await send(c, key, own("device.unknown"))
    assert [t[0] for t in tickets(w)] == ["call_expensive", "unknown_device"]
    assert w.con.execute("SELECT details FROM audit WHERE action='agent.has'").fetchone()[0] == {"added": ["email", "iot"], "removed": ["voice"]}
    for bad in ({"has": ["x"]}, {"has": "voice"}, {}, {"has": [["voice"]]}, {"has": [], "other": 5}):
        assert await w.post(c, f"services/{n}/has", **bad) == (400, {"error": "bad_items"})


# --- "on" only if it can work
def states(p):
    return {x["rule"]: x["state"] for x in p["watch"]}


async def test_a_rule_is_on_only_with_its_facts(w):
    c = await w.person()
    n, key = await service(w, c, ["voice", "personal"], logs=[{"from": "ssh"}])
    s = states(await page(c, n))
    assert s["ssh_bruteforce"] == s["agent_silent"] == s["new_port"] == "on"
    assert {s[r] for r in ("signin_refused", "sip_bruteforce", "call_expensive", "data_export", "file_changed", "service_report", "account_takeover")} == {"needs"} and "payment_unusual" not in s
    need = {x["rule"]: (x["need"], x["types"]) for x in (await page(c, n))["watch"]}
    assert need["call_expensive"] == ("own", ["call.expensive"]) and need["file_changed"][0] == "wazuh" and need["signin_refused"][0] == "log" and need["ssh_bruteforce"][0] is None
    await send(c, key, own("", sends=["call.expensive"]))
    assert states(await page(c, n))["call_expensive"] == "needs"                        # there is no log any more through which it could come
    assert w.con.execute("SELECT DISTINCT kind FROM events").fetchall() == [("service.sends",)] and rules.KINDS["service.sends"] is False          # not shown as a warning
    n, key = await service(w, c, ["voice", "personal"], logs=[{"from": "ssh"}, *APP, {"from": "file", "parser": "asterisk", "name": "/var/log/asterisk/full"}])
    s = states(await page(c, n))
    assert (s["sip_bruteforce"], s["signin_refused"], s["call_expensive"], s["service_report"]) == ("on", "listening", "needs", "listening")
    await send(c, key, own("", sends=["call.expensive", "nonsense", "signin.accepted", "signin.refused"]))
    s = states(await page(c, n))
    assert (s["call_expensive"], s["call_spam"], s["signin_refused"], s["account_takeover"]) == ("on", "needs", "on", "on") and tickets(w) == []
    # a log that cannot be read gives nothing
    await send(c, key, snapshot={"host": "h"}, problems=[{"log": "/var/log/asterisk/full", "word": "not_found"}, {"log": "/var/log/a.log", "word": "not_found"}])
    s = states(await page(c, n))
    assert s["sip_bruteforce"] == s["signin_refused"] == s["call_expensive"] == "needs"


async def test_suggestions_ask_and_never_tick(w):
    c = await w.person()
    n, key = await service(w, c, ["accounts"])
    assert (await page(c, n))["suggest"] == []
    await send(c, key, own("message.sent"), own("signin.refused"), own("payment.refund"), own("call.spam"))
    assert (await page(c, n))["suggest"] == [["voice", "video"], ["sms", "chat", "email"], ["payments"]] and (await w.state(c, n))["has"] == ["accounts"]
    await w.post(c, f"services/{n}/has", no=["sms", "chat", "email"])
    await w.post(c, f"services/{n}/has", has=["accounts", "shop", "video"])
    assert (await page(c, n))["suggest"] == []


async def test_nobody_changes_the_ticks_of_another(w):
    c, other, viewer = await w.person(), await w.person("b@two.test"), await w.person("v@one.test")
    n, key = await service(w, c, ["voice"], other="secret plan")
    assert (await w.post(other, f"services/{n}/has", has=[]))[0] == 404 and (await w.post(viewer, f"services/{n}/has", has=[])) == (403, {"error": "not_allowed"})
    assert (await other.post(f"/api/services/{n}/has", data="{}")).status in (400, 403) and (await page(other, n)) == 404
    assert "secret plan" not in await (await other.get("/api/state")).text() and (await w.state(c, n))["has"] == ["voice"]
    assert (await (await w.browser()).post(f"/api/services/{n}/has", json={"has": []}, headers=H)).status == 401


# --- what may come in
@pytest.mark.parametrize("data", [{}, {"type": "Call Me"}, {"type": "a.b", "count": 0}, {"type": "a.b", "count": "x"}, {"type": "called.34600111222"}, {"type": ["a"]}, {"sends": "x"}])
async def test_bad_own_events_are_refused(w, data):
    c = await w.person()
    _, key = await service(w, c)
    assert (await send(c, key, ev("service.event", data=data)))[1] == {"stored": 0, "duplicates": 0, "refused": 1}


async def test_no_private_words_get_in(w):
    c = await w.person()
    _, key = await service(w, c, ["voice"])
    await send(c, key, own("call.expensive", reason="Ana called +34600111222", text="SECRET", severity="terrible"))
    assert w.con.execute("SELECT data FROM events").fetchone()[0] == {"type": "call.expensive"} and "review" not in tickets(w)[0][4]


def test_the_owner_reads_what_was_typed(tmp_path):
    class Con:
        def execute(self, q):
            assert "org" not in q and "name" not in q               # not who it was
            return self

        def fetchall(self):
            return []
    assert watch.others(Con()) == [] and time.time() and json.dumps(watch.DATA)
