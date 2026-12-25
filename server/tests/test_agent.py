import json
import os
import subprocess
import sys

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


# --- long and broken logs
JOURNALCTL = '''#!{python}
"""Stands in for journalctl. Entries are numbers 1..total; the cursor is the number."""
import json, os, sys, time
mode, total = open({conf!r}).read().split()
total, args = int(total), sys.argv[1:]
assert args[:2] == ["-u", "ssh.service"]
after = int(args[args.index("--after-cursor") + 1][1:]) if "--after-cursor" in args else total - 1
def entry(i):
    sys.stdout.write(json.dumps({{"__CURSOR": f"c{{i}}", "__REALTIME_TIMESTAMP": str((1700000000 + i) * 10**6),
                                 "MESSAGE": f"Failed password for secret{{i}} from 203.0.113.9 port 1 ssh2", "PAD": "x" * 300}}) + "\\n")
if mode == "hangs":
    time.sleep(60)
if mode == "denied":
    sys.exit("No journal files were opened due to insufficient permissions.")
for i in range(after + 1, total + 1):
    if mode == "slow" and i > after + 3:
        sys.stdout.flush(); time.sleep(60)
    if mode == "dies" and i > after + 1500:
        sys.stdout.write('{{"__CURSOR": "c9'); sys.stdout.flush(); os.kill(os.getpid(), 9)
    if mode == "broken" and i % 2:
        sys.stdout.write(["\\x00\\xff not json", "[]", "17", '{{"__CURSOR": "c1"}}', "", '{{"__CURSOR": 5, "__REALTIME_TIMESTAMP": "x"}}'][i // 2 % 6] + "\\n")
    if mode == "rubbish":
        sys.stdout.write("rubbish\\n"); continue
    if mode == "endless" and i == after + 2:
        for _ in range(100): sys.stdout.write("y" * 100000)
        sys.stdout.write("\\n")
    entry(i)
'''


@pytest.fixture
def journal(tmp_path, monkeypatch):
    """journal(mode, total): what the false journalctl does from now on."""
    (tmp_path / "bin").mkdir()
    program, conf = tmp_path / "bin/journalctl", tmp_path / "mode"
    program.write_text(JOURNALCTL.format(python=sys.executable, conf=str(conf)))
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}:{os.environ['PATH']}")
    monkeypatch.setattr(oa, "SECONDS", 2)

    def set_(mode, total):
        conf.write_text(f"{mode} {total}")
    set_("good", 1)
    return set_


def reader(tmp_path, accept=True, **config):
    a = agent(tmp_path, **{"logs": [{"journal": "ssh.service", "parser": "ssh", "service": "ssh"}], **config})
    a.snapshot, a.got = (lambda: {}), []

    def send(msg):
        if not accept:
            raise OSError("away")
        a.got += msg["events"]
    a.send = send
    return a


def seconds_of(events):
    return [int(e["ts"]) - 1700000000 for e in events if e["kind"] == "ssh.failed"]


def test_a_long_backlog_comes_in_parts_and_complete(tmp_path, journal):
    a = reader(tmp_path)
    a.step()                                                # the first time: only what comes from now on
    journal("good", 12001)
    rounds = 0
    while a.more or not rounds:
        a.step()
        rounds += 1
        assert len(a.state["queue"]) == 0
    assert rounds == 3 and seconds_of(a.got) == list(range(2, 12002)) and len({e["uid"] for e in a.got}) == 12000 and "secret" not in json.dumps(a.got)
    a.step()
    assert len(a.got) == 12000 and not a.more


def test_the_server_is_away_during_a_backlog(tmp_path, journal):
    """Nothing is thrown away and nothing skipped: when the queue is full, the rest waits in the journal. Also after a restart of the agent."""
    reader(tmp_path).step()
    journal("good", 9001)
    for _ in range(3):
        a = reader(tmp_path, accept=False)
        with pytest.raises(OSError):
            a.step()
    assert len(a.queue) <= oa.MAX_QUEUE - oa.KEEP_FREE
    b = reader(tmp_path)
    b.step()
    while b.more:
        b.step()
    assert seconds_of(b.got) == list(range(2, 9002))


def test_no_full_pause_while_there_is_more(tmp_path, monkeypatch):
    a, pauses = agent(tmp_path), []

    def step():
        a.more = len(pauses) < 2
        if len(pauses) == 4:
            a.more = True
            raise OSError("away")

    def sleep(n):
        pauses.append(n)
        if len(pauses) == 5:
            raise KeyboardInterrupt
    a.step = step
    monkeypatch.setattr(oa.time, "sleep", sleep)
    with pytest.raises(KeyboardInterrupt):
        a.forever()
    assert pauses == [1, 1, 15, 15, 15]


@pytest.mark.parametrize("mode,total", [("slow", 11), ("dies", 4000), ("broken", 3000), ("endless", 100)])
def test_a_journal_that_makes_trouble_still_gets_through(tmp_path, journal, mode, total):
    a = reader(tmp_path)
    a.step()
    journal(mode, total)
    a.step()
    rounds = 1
    while a.more:
        a.step()
        rounds += 1
        assert rounds < 9
    assert seconds_of(a.got) == list(range(2, total + 1)) and {e["kind"] for e in a.got} == {"ssh.failed"}


@pytest.mark.parametrize("mode,words", [("hangs", "did not finish in 2 seconds"), ("denied", "insufficient permissions"), ("rubbish", "not a journal entry")])
def test_a_journal_that_cannot_be_read_is_not_silent(tmp_path, journal, monkeypatch, capfd, mode, words):
    if mode == "hangs":
        monkeypatch.setattr(oa, "SECONDS", .5)
        words = "did not finish in 0.5 seconds"
    a = reader(tmp_path)
    a.step()
    position = dict(a.state["cursors"])
    journal(mode, 50)
    for n in range(5):
        a.step()
        assert not a.more and a.state["cursors"] == position and [(e["kind"], e["service"]) for e in a.got] == [("service.down", "log: ssh")] * (n >= 2)
        if n == 2:
            again = reader(tmp_path)                        # a restart does not report it a second time
            again.got, a = a.got, again
    out = capfd.readouterr().err
    assert words in out and out.count("cannot read ssh.service") == 2 and "secret" not in out
    journal("good", 50)
    a.step()
    assert [e["kind"] for e in a.got if e["kind"] != "ssh.failed"] == ["service.down", "service.up"] and seconds_of(a.got) == list(range(2, 51)) and "again" in capfd.readouterr().err


def test_no_journalctl_at_all(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))
    a = reader(tmp_path)
    a.step()
    assert "cannot read ssh.service" in capsys.readouterr().err and a.got == []


def test_the_server_knows_the_words(tmp_path):
    """What the agent says about an unreadable log is a message that the server takes today."""
    from ontagio import ingest
    a = agent(tmp_path)
    for _ in range(3):
        a.watch("ssh.service", "ssh", "x")
    a.watch("ssh.service", "ssh", "")
    _, good, refused, _ = ingest.read(json.dumps({"version": oa.VERSION, "events": a.queue}))
    assert [(e["kind"], e["service"]) for e in good] == [("service.down", "log: ssh"), ("service.up", "log: ssh")] and not refused


LINE = "2026-12-24 20:00:00,1 INFO lab.sessions start user=secret@person machine=m1\n"


def test_a_long_file_with_a_rotation(tmp_path):
    log = tmp_path / "lab.log"
    log.write_text("")
    a = reader(tmp_path, logs=[{"file": str(log), "parser": "lab", "service": "lab"}])
    a.step()
    log.write_text(LINE * 7000 + "half a line")
    a.step()
    assert len(a.got) == a.room() and a.more
    os.rename(log, tmp_path / "lab.log.1")
    log.write_text(LINE * 6000)
    rounds = 1
    while a.more:
        a.step()
        rounds += 1
    assert len(a.got) == len({e["uid"] for e in a.got}) == 13000 and rounds == 3
    log.write_text(LINE * 2)                                # emptied and written again
    a.step()
    assert len(a.got) == 13002


def test_a_file_that_cannot_be_read(tmp_path, capsys):
    log = tmp_path / "lab.log"
    a = reader(tmp_path, logs=[{"file": str(log), "parser": "lab", "service": "lab"}])
    for _ in range(4):
        a.step()
    assert [(e["kind"], e["service"]) for e in a.got] == [("service.down", "log: lab")] and capsys.readouterr().err.count("cannot read") == 1
    log.write_text(LINE)
    a.step()
    assert a.got[-1]["kind"] == "service.up"


def test_memory_stays_small(tmp_path, journal):
    """100,000 waiting lines; the unit allows 300 MB. In a process of its own, so that only the agent is measured."""
    reader(tmp_path).step()
    journal("good", 100001)
    code = """
import resource, sys
sys.path.insert(0, sys.argv[1])
import ontagio_agent as oa
a = oa.Agent({"logs": [{"journal": "ssh.service", "parser": "ssh", "service": "ssh"}]}, sys.argv[2])
a.snapshot, n = (lambda: {}), []
a.send = lambda m: n.append(len(m["events"]))
a.step()
while a.more:
    a.step()
print(sum(n), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
"""
    done = subprocess.run([sys.executable, "-c", code, os.path.dirname(oa.__file__), str(tmp_path / "state.json")], capture_output=True, text=True, timeout=60)
    n, mb = map(int, done.stdout.split())
    assert n == 100000 and mb < 100, done.stderr
