import json
import os

import ontagio_agent as oa
import pytest


@pytest.mark.parametrize("line,expected", [
    ("Failed password for root from 203.0.113.9 port 51122 ssh2", ("ssh.failed", "203.0.113.9")),
    ("Failed password for invalid user a from 6.6.6.6 port 1 ssh2 from 203.0.113.9 port 51122 ssh2", ("ssh.failed", "203.0.113.9")),
    ("Connection closed by authenticating user root 203.0.113.9 port 4040 [preauth]", ("ssh.failed", "203.0.113.9")),
    ("Connection closed by invalid user  203.0.113.9 port 4040 [preauth]", ("ssh.failed", "203.0.113.9")),
    ("Accepted publickey for ubuntu from 2001:db8::5 port 5022 ssh2: ED25519 SHA256:abc", ("ssh.accepted", "2001:db8::5")),
    ("Server listening on 0.0.0.0 port 22.", None),
])
def test_ssh(line, expected):
    assert oa.parse_ssh(line) == expected


def test_asterisk():
    line = "NOTICE[1] res_pjsip/pjsip_distributor.c: Request 'REGISTER' from '<sip:100@h>' failed for '198.51.100.23:5071' (callid: x) - No matching endpoint found"
    assert oa.parse_asterisk(line) == ("sip.failed", "198.51.100.23")
    assert oa.parse_asterisk(line.replace("<sip:100@h>", "failed for '6.6.6.6:1' (callid: ")) == ("sip.failed", "")
    assert oa.parse_asterisk("VERBOSE[1] pbx.c: Executing") is None


# The formats of server/lab_server in the ximeron-lab repo, 2026-12-24.
@pytest.mark.parametrize("line,kind", [
    ("INFO lab.http sign-in refused: wrong audience", "signin.refused"),
    ("INFO lab.sessions start user=g:123 machine=lab-aa", "session.start"),
    ("INFO lab.sessions end user=g:123 machine=lab-aa reason=left seconds=44", "session.end"),
    ("WARNING lab.sessions machine lab-aa failed to start: OSError: x", "service.failed_start"),
    ("WARNING lab.sessions machine lab-aa was not ready in 30 s", "service.failed_start"),
    ("ERROR lab.sessions tick failed", "service.error"),
    ("INFO lab.docker removing leftover x", None),
])
def test_lab(line, kind):
    hit = oa.parse_lab("2026-12-24 20:00:00,123 " + line)
    assert (hit and hit[0]) == kind


def agent(tmp_path, **config):
    return oa.Agent({"url": "http://localhost", "token": "t", "services": [], **config}, str(tmp_path / "state.json"))


def test_file_from_its_end_with_rotation_and_no_private_text(tmp_path):
    log = tmp_path / "lab.log"
    line = "2026-12-24 20:00:00,1 INFO lab.sessions start user=secret@person machine=m1\n"
    log.write_text(line)
    a = agent(tmp_path, logs=[{"file": str(log), "parser": "lab", "service": "lab"}])
    a.read_logs()
    assert a.queue == []
    with log.open("a") as f:
        f.write(line + line + line[:20])
    a.read_logs()
    assert len(a.queue) == 2 and "secret" not in json.dumps(a.queue) and a.queue[0]["uid"] != a.queue[1]["uid"]
    with log.open("a") as f:
        f.write(line[20:])
    a.read_logs()
    assert len(a.queue) == 3
    os.rename(log, tmp_path / "old")
    log.write_text(line)
    a.read_logs()
    assert len(a.queue) == 4


def test_events_wait_while_the_server_is_away(tmp_path):
    a = agent(tmp_path)
    a.ports, a.snapshot = (lambda: []), (lambda: {})
    a.add("session.start", "lab")

    def fail(msg):
        raise OSError("away")
    a.send = fail
    with pytest.raises(OSError):
        a.step()
    b = agent(tmp_path)
    b.snapshot, got = (lambda: {}), []
    b.send = got.append
    b.step()
    assert len(got[0]["events"]) == 1 and b.queue == [] and agent(tmp_path).queue == []


def test_new_ports(tmp_path):
    a = agent(tmp_path)
    p = [{"port": 22, "proto": "tcp", "process": "sshd", "public": True}]
    a.check_ports(p)
    assert a.queue == []
    a.check_ports(p + [{"port": 4444, "proto": "tcp", "process": "nc", "public": True},
                       {"port": 9, "proto": "tcp", "process": "x", "public": False}, {"port": 40000, "proto": "udp", "process": "x", "public": True}])
    a.check_ports(p)
    assert [e["data"]["port"] for e in a.queue] == [4444]


def test_only_https_away_from_this_machine():
    oa.check_url("https://ontagio.example")
    oa.check_url("http://localhost:8090")
    for bad in ("http://ontagio.example", "http://localhost.evil.example", "ftp://x"):
        with pytest.raises(SystemExit):
            oa.check_url(bad)
