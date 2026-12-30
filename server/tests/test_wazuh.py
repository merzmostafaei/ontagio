"""The Wazuh intake with invented alerts. In the samples, "want" is the expected event and SECRET marks what must never leave."""
import http.server
import json
import os
import pathlib
import subprocess
import sys
import threading
import time

import ontagio_wazuh as ow
import pytest
from ontagio import ingest, rules

SAMPLES = [json.loads(x) for x in (pathlib.Path(__file__).parent / "wazuh-samples.jsonl").read_text().splitlines()]
FAILED_LOGIN = SAMPLES[0]


def fresh(alert, **more):
    """The sample as Wazuh would write it now."""
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000+0000", time.gmtime())
    return {**{k: v for k, v in alert.items() if k != "want"}, "timestamp": stamp, **more}


def intake(tmp_path, **config):
    log = tmp_path / "alerts.json"
    log.touch()
    a = ow.Intake({"url": "http://localhost", "key": "t", "alerts_file": str(log), **config}, str(tmp_path / "state.json"))
    a.read_logs()
    return a, log


def write(log, *alerts):
    with log.open("a") as f:
        f.writelines((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in alerts)


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s["rule"]["id"])
def test_each_sample(tmp_path, sample):
    a, log = intake(tmp_path, send_agent_names=True)
    write(log, fresh(sample))
    a.read_logs()
    if sample["want"] is None:
        assert a.queue == [] and sum(a.skipped.values()) == 1
        return
    kind, service, ip = sample["want"]
    e = ingest.clean_event(a.queue[0], time.time())
    assert len(a.queue) == 1 and (e["kind"], e["service"], e["src_ip"]) == (kind, service + "@web-01", ip)
    assert e["data"] == ({"port": 4444} if kind == "port.new" else {})


def test_every_translated_kind_is_known_and_has_a_sample():
    kinds = {row[0] for row in ow.TABLE}
    assert kinds <= rules.KINDS.keys() and kinds == {s["want"][0] for s in SAMPLES if s["want"]}


@pytest.mark.parametrize("names", [False, True])
def test_no_private_text_leaves(tmp_path, names):
    a, log = intake(tmp_path, send_agent_names=names)
    write(log, *map(fresh, SAMPLES))
    msg = json.dumps(a.message())
    assert len(a.queue) > 10 and "SECRET" not in msg and ("web-01" in msg) == names
    for e in a.queue:
        assert set(e) == {"uid", "kind", "service", "ts", "src_ip", "data"} and set(e["data"]) <= {"port"}
    assert names or "service.up" not in msg                         # one machine must not close the ticket of another


def test_time_is_the_alerts_own():
    assert ow.when("2026-12-24T21:00:00.500+0100") == 1798142400.5
    for bad in (None, 5, [], "yesterday", "2999-01-01T00:00:00.000+0000"):
        assert abs(ow.when(bad) - time.time()) < 5
    ow.when("0001-01-01T00:00:00.000+2300")                         # must not raise


def test_unknown_and_broken_lines_are_counted_and_do_not_stop_the_next(tmp_path, capsys):
    a, log = intake(tmp_path)
    nested = "[" * 200000
    deep = '{"rule":' * 5000 + "1" + "}" * 5000
    write(log, {"rule": {"id": "99999", "groups": ["custom"]}}, '{"rule": {"id": "57', nested, deep, "[]", "null", "7", "\x00\x1b[2J",
          '{"timestamp": ' + "9" * 9000 + "}", "x" * (5 * 1024 * 1024), fresh(FAILED_LOGIN))
    for _ in range(3):
        a.read_logs()
    assert [e["kind"] for e in a.queue] == ["ssh.failed"]
    assert a.skipped["custom 99999"] == 1 and a.skipped["unreadable"] >= 7
    a.print_skipped()
    assert "not sent: 1 x custom 99999" in capsys.readouterr().err and not a.skipped


JUNK = [None, True, 5, -1.5, "", "x" * 100000, "\ud800\x1b[31m", [], [[]], {}, {"a": {"b": []}}, ["sshd", {}, None]]


@pytest.mark.parametrize("path", ["timestamp", "id", "rule", "rule.id", "rule.groups", "agent", "agent.name", "data", "data.srcip",
                                  "decoder", "decoder.name", "full_log", "previous_log"])
def test_wrong_types_anywhere(tmp_path, path):
    a, log = intake(tmp_path, send_agent_names=True)
    port = next(s for s in SAMPLES if s["rule"]["id"] == "533")
    for sample in (FAILED_LOGIN, port):
        for junk in JUNK:
            alert = json.loads(json.dumps(fresh(sample)))
            *above, last = path.split(".")
            target = alert
            for k in above:
                target = target.setdefault(k, {})
            target[last] = junk
            write(log, alert)
    write(log, fresh(FAILED_LOGIN, id="last"))
    a.message()
    assert "unreadable" not in a.skipped
    assert a.queue[-1]["kind"] == "ssh.failed" and a.queue[-1]["src_ip"] == "203.0.113.9"
    for e in a.queue:
        ingest.clean_event(e, time.time())
        assert "SECRET" not in json.dumps(e)


def test_addresses():
    assert ow.address("198.51.100.23:5071") == "198.51.100.23" and ow.address("[2001:db8::5]:5060") == "2001:db8::5"
    for bad in ("fe80::1%SECRET", "SECRET", "192.0.2.300", "192.0.2.1 SECRET", 3221225985, True, None, ["192.0.2.1"], "1" * 5000):
        assert ow.address(bad) == ""


def test_only_new_public_ports():
    def port(before, now):
        return ow.new_port({"previous_log": before, "full_log": now})
    ssh = "tcp 0.0.0.0:22 0.0.0.0:* 1/sshd\n"
    assert port(ssh, ssh + "tcp 0.0.0.0:8080 0.0.0.0:* 2/x\n") == 8080
    assert port(ssh, ssh + "udp 0.0.0.0:40000 0.0.0.0:* 2/x\ntcp 127.0.0.1:9 0.0.0.0:* 2/x\ntcp6 ::1:9 :::* 2/x\ntcp 0.0.0.0:99999 0.0.0.0:* 2/x\n") is None
    assert port(ssh + "tcp 0.0.0.0:80 0.0.0.0:* 2/x\n", ssh) is None and port(None, ssh) is None


def test_same_alert_has_the_same_uid(tmp_path):
    a, log = intake(tmp_path)
    one, other = fresh(FAILED_LOGIN), fresh(FAILED_LOGIN, id="1798142400.9")
    write(log, one, one, other)
    a.read_logs()
    uids = [e["uid"] for e in a.queue]
    assert uids[0] == uids[1] != uids[2]


def test_rotation_reads_the_rest_of_the_old_file(tmp_path):
    a, log = intake(tmp_path)
    day = tmp_path / "2026" / "Dec"
    day.mkdir(parents=True)
    os.link(log, day / "ossec-alerts-24.json")                      # the way Wazuh does it
    write(log, fresh(FAILED_LOGIN, id="1"))
    a.read_logs()
    write(log, fresh(FAILED_LOGIN, id="2"))
    log.unlink()
    a.read_logs()                                                   # the moment without a file
    write(log, fresh(FAILED_LOGIN, id="3"))
    os.link(log, day / "ossec-alerts-25.json")
    a.read_logs()
    a.read_logs()
    assert len(a.queue) == 3 == len({e["uid"] for e in a.queue}) and list(a.state["files"]) == [str(log)]
    log.write_text("")                                              # emptied in place
    a.read_logs()
    write(log, fresh(FAILED_LOGIN, id="4"))
    a.read_logs()
    assert len(a.queue) == 4


def test_events_wait_while_the_server_is_away(tmp_path):
    a, log = intake(tmp_path)
    write(log, fresh(FAILED_LOGIN))

    def fail(msg):
        raise OSError("away")
    a.send = fail
    with pytest.raises(OSError):
        a.step()
    b, got = ow.Intake(a.c, a.path), []
    b.send = got.append
    b.step()
    assert len(got[0]["events"]) == 1 and b.queue == []


def test_another_product_can_be_plugged_in(tmp_path):
    a, log = intake(tmp_path)
    a.translate = lambda alert: {"kind": "sip.failed", "service": "pbx", "ts": time.time(), "src_ip": alert["from"], "data": {}}
    write(log, {"other": 1}, {"from": "192.0.2.1"})
    a.read_logs()
    assert [(e["kind"], e["src_ip"]) for e in a.queue] == [("sip.failed", "192.0.2.1")] and a.skipped["unreadable"] == 1


def test_show_sends_nothing(tmp_path):
    hits = []

    class Server(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(self.path)
    server = http.server.HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        log, conf = tmp_path / "alerts.json", tmp_path / "wazuh.json"
        write(log, *map(fresh, SAMPLES))
        conf.write_text(json.dumps({"url": f"http://127.0.0.1:{server.server_port}", "key": "t", "alerts_file": str(log)}))
        r = subprocess.run([sys.executable, ow.__file__, str(conf), "--show"], capture_output=True, text=True, timeout=20)
    finally:
        server.shutdown()
        server.server_close()
    assert r.returncode == 0 and len(json.loads(r.stdout)["events"]) > 10 and "not sent: 1 x pam syslog" in r.stderr
    assert "SECRET" not in r.stdout + r.stderr and hits == [] and sorted(os.listdir(tmp_path)) == ["alerts.json", "wazuh.json"]


def test_the_wazuh_of_the_laptop(tmp_path):
    """"central": only facts about files and the Wazuh agents, each with the address of its machine, to the entrance for this computer."""
    a, log = intake(tmp_path, central=True, key="k")
    def alert(rule, path=None, ip="10.77.0.5", **more):
        return fresh({"id": rule + str(path), "rule": {"id": rule, "groups": ["ossec"], "description": "SECRET"}, "agent": {"id": "001", "name": "SECRET", "ip": ip}, "full_log": "SECRET",
                      **({"syscheck": {"path": path, "diff": "SECRET", "uname_after": "SECRET"}} if path else {}), **more})
    write(log, alert("550", "/etc/passwd"), alert("554", "/home/SECRET/x"), alert("510"), alert("504"), alert("550", "/etc/hosts", ip="any"), fresh(FAILED_LOGIN), alert("553", 5))
    a.read_logs()
    assert [(e["kind"], e["machine"], e["data"]) for e in a.queue] == [("file.changed", "10.77.0.5", {"reason": "/etc/passwd"}), ("file.changed", "10.77.0.5", {}),
        ("malware.suspected", "10.77.0.5", {}), ("service.down", "10.77.0.5", {}), ("wazuh.other", "192.0.2.10", {}), ("file.changed", "10.77.0.5", {})]          # a sign-in: only for the page
    assert "SECRET" not in json.dumps(a.queue) and sum(a.skipped.values()) == 1
    for e in a.queue:
        if e["kind"] == ow.ONLY_SHOWN:
            continue
        ingest.clean_event(e, time.time())
    asked = []
    ow.oa.ask, real = lambda *x: asked.append(x) or {}, ow.oa.ask
    try:
        a.step()
    finally:
        ow.oa.ask = real
    assert asked[0][1] == "/ingest/wazuh" and set(asked[0][2]) == {"events", "reads"} and asked[0][2]["reads"] and len(asked[0][2]["events"]) == 6 and a.queue == []


REAL = (pathlib.Path(__file__).parent / "wazuh-real.jsonl").read_text().splitlines()          # written by a real Wazuh 4.14.12 with our two configurations, 2026-12-30


def test_real_alerts(tmp_path):
    a, log = intake(tmp_path, central=True, key="k")
    write(log, *(fresh(json.loads(x)) for x in REAL))
    a.read_logs()
    # the manager itself has no address and is not shown
    assert [(e["kind"], e["alert"]["rule"], e["alert"]["about"], e["alert"]["path"], e["alert"]["changed"][:2]) for e in a.queue] == [
        ("service.up", 501, "agent", "", []), ("service.down", 506, "agent", "", []), ("service.up", 503, "agent", "", []), ("malware.suspected", 510, "malware", "/dev/.hidden-ontagio", []),
        ("file.changed", 550, "file", "/etc/hosts.allow", ["size", "mtime"]), ("file.changed", 554, "file", "/etc/ontagio-new", []), ("file.changed", 553, "file", "/etc/ontagio-test", []),
        ("file.changed", 550, "file", "/etc/crontab", ["permission"]), ("file.changed", 554, "file", "/etc/newdir/a", []), ("file.changed", 550, "file", "/usr/bin/ls2", ["size", "mtime"])]
    assert {e["machine"] for e in a.queue} == {"10.89.0.3"} and a.queue[3]["alert"]["title"] == "File present on /dev."


def test_the_page_gets_no_private_words(tmp_path):
    a, log = intake(tmp_path, central=True, key="k")
    def alert(rule, words, **more):
        return fresh({"id": rule, "rule": {"id": rule, "level": 5, "groups": ["syslog", "sshd"], "description": words}, "agent": {"id": "001", "name": "SECRET", "ip": "10.77.0.5"}, "full_log": "SECRET", **more})
    write(log, alert("5715", "sshd: SECRET signed in"), alert("555", "Syscheck Audit: SECRET"), alert("510", "Rootcheck.", data={"title": "File '/home/SECRET' is odd", "file": "/home/SECRET/x"}),
          alert("554", "File added.", syscheck={"path": "/home/SECRET/x", "changed_attributes": ["size", "SECRET!", 5]}), alert("x", "SECRET"))
    a.read_logs()
    assert [e["kind"] for e in a.queue] == ["wazuh.other", "wazuh.other", "malware.suspected", "file.changed"] and "SECRET" not in json.dumps(a.queue)
    assert [e["alert"]["title"] for e in a.queue] == ["syslog sshd 5715", "syslog sshd 555", "Rootcheck.", "File added."] and a.queue[3]["alert"]["changed"] == ["size"]


def test_no_alerts_file_is_said(tmp_path):
    a = ow.Intake({"url": "http://localhost", "key": "k", "central": True, "alerts_file": str(tmp_path / "none.json")}, str(tmp_path / "state.json"))
    asked = []
    ow.oa.ask, real = lambda *x: asked.append(x[2]) or {}, ow.oa.ask
    try:
        a.step()
    finally:
        ow.oa.ask = real
    assert asked == [{"events": [], "reads": False}]
