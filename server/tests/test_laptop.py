"""The parts of deploy/laptop that can be tried without a laptop: what the tunnel service believes and does, staying awake, the packing."""
import importlib.util
import json
import os
import re
import subprocess
import tarfile
from pathlib import Path

import pytest

from ontagio import config, mail, services

REPO = Path(__file__).resolve().parents[2]
KIT = REPO / "deploy/laptop"
spec = importlib.util.spec_from_file_location("tunnel", KIT / "tunnel.py")
tunnel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tunnel)
A, B, C = ("A" * 42 + "E=", "B" * 42 + "E=", "C" * 42 + "E=")


def text(*peers, network="10.77.0.0/20"):
    return json.dumps({"network": network, "peers": list(peers)})


def peer(key=A, address="10.77.0.2", port=51820, ends=("203.0.113.7",), **more):
    return {"public_key": key, "address": address, "port": port, "endpoints": list(ends), **more}


def test_both_sides_mean_the_same_network():
    d = services.DEFAULTS
    assert (d["network"], d["port"], d["wanted"], d["state"]) == (str(tunnel.NETWORK), tunnel.INGEST, tunnel.WANTED, tunnel.STATE)
    assert tunnel.KEY.pattern == services.WG_KEY.pattern


@pytest.mark.parametrize("bad", [peer(key="x"), peer(key=A + "\n"), peer(key="--help"), peer(address="10.77.0.1"), peer(address="10.77.0.0"), peer(address="10.77.15.255"), peer(address="192.168.1.2"),
                                 peer(address="10.77.0.2/8"), peer(port="1"), peer(port=0), peer(port=True), peer(ends=["evil.example"]), peer(ends=["1.2.3.4;id"]), {}, 5, None, peer(ends=[None])])
def test_a_bad_line_is_left_out(bad):
    assert tunnel.clean(text(bad, peer(B, "10.77.0.3"))) == {B: ("10.77.0.3", 51820, ["203.0.113.7"])}


def test_nobody_takes_the_place_of_another():
    assert set(tunnel.clean(text(peer(A), peer(B), peer(A, "10.77.0.9")))) == {A}
    ends = ["127.0.0.1", "::1", "10.77.0.1", "169.254.1.1", "192.168.1.5", "8.8.8.8"]
    assert tunnel.clean(text(peer(ends=ends)))[A][2] == [] and tunnel.clean(text(peer(ends=ends[2:])))[A][2] == ["192.168.1.5", "8.8.8.8"]
    for whole in ("", "[]", "{}", text(network="0.0.0.0/0"), '{"network":"10.77.0.0/20","peers":{}}'):
        with pytest.raises(ValueError):
            tunnel.clean(whole)


def test_only_a_plain_file_is_read(tmp_path):
    secret, link, fifo = tmp_path / "s", tmp_path / "l", tmp_path / "f"
    secret.write_text("x")
    link.symlink_to(secret)
    os.mkfifo(fifo)
    assert [tunnel.read_wanted(str(p)) for p in (secret, link, fifo, tmp_path, tmp_path / "none")] == ["x", None, None, None, None]
    secret.write_text("x" * (2 * 1024 * 1024 + 1))
    assert tunnel.read_wanted(str(secret)) is None


class WireGuard:
    """Stands for `wg`: remembers what it was told."""
    def __init__(self, monkeypatch):
        self.peers, self.calls, self.text, self.wifi = {}, [], text(), "2: wlan0    inet 192.168.1.5/24 brd 192.168.1.255 scope global dynamic wlan0\\       valid_lft 3600sec"
        monkeypatch.setattr(tunnel, "run", self.run)
        monkeypatch.setattr(tunnel, "read_wanted", lambda: self.text)

    def run(self, *cmd, text=None, check=True):
        if cmd[:2] == ("wg", "show"):
            return "\n".join(["own"] + [f"{k}\t(none)\t{p['end']}\t{p['ip']}\t{p['last']}\t0\t0\t25" for k, p in self.peers.items()])
        if cmd[0] == "ip":
            return "" if "route" in cmd else "1: lo    inet 127.0.0.1/8\n3: ontagio0    inet 10.77.0.1/20\n" + self.wifi
        assert cmd[:4] == ("wg", "set", tunnel.DEVICE, "peer")
        key, more = cmd[4], cmd[5:]
        self.calls.append(more)
        if more == ("remove",):
            del self.peers[key]
        else:
            o = dict(zip(more[::2], more[1::2]))
            assert o["persistent-keepalive"] == "25"
            self.peers[key] = {"end": o.get("endpoint"), "ip": o["allowed-ips"], "last": self.peers.get(key, {}).get("last", 0)}


def test_tunnels_are_opened_kept_and_closed(monkeypatch):
    g, t, now = WireGuard(monkeypatch), tunnel.Tunnels(), 1_000_000
    g.text = text(peer(A, ends=["203.0.113.7", "2a0e::5"]), peer(B, "10.77.0.3", 51821))
    assert t.round(now) == {}
    assert g.peers == {A: {"end": "203.0.113.7:51820", "ip": "10.77.0.2/32", "last": 0}, B: {"end": "203.0.113.7:51821", "ip": "10.77.0.3/32", "last": 0}}
    t.round(now + 10)
    assert len(g.calls) == 2                                            # nothing new, nothing done
    g.peers[B]["last"] = now + 5
    t.round(now + 30)
    assert g.peers[A]["end"] == "[2a0e::5]:51820" and len(g.calls) == 3             # no answer: the next address
    t.round(now + 60)
    assert g.peers[A]["end"] == "203.0.113.7:51820" and len(g.calls) == 4
    g.peers[A]["last"] = now + 61
    assert t.round(now + 200) == {A: now + 61, B: now + 5} and len(g.calls) == 5    # B was silent too long: sent again, which also finds a new network path
    g.wifi = g.wifi.replace("3600sec", "3500sec")
    t.round(now + 202)
    assert len(g.calls) == 5                                            # the same address, only later
    g.wifi = g.wifi.replace("192.168.1.5", "10.1.1.8")
    t.round(now + 204)
    assert len(g.calls) == 7 and g.peers[A]["end"] == "203.0.113.7:51820"           # another wifi: at once, and the same servers
    t.round(now + 208)
    assert len(g.calls) == 7
    g.text = text(peer(A, port=51822, ends=["203.0.113.7", "2a0e::5"]), peer(B, "10.77.0.3", 51821))
    t.round(now + 209)
    assert g.calls[7] == ("remove",) and len(g.calls) == 9 and g.peers[A] == {"end": "203.0.113.7:51822", "ip": "10.77.0.2/32", "last": 0}      # the same device, connected anew: a new session at once
    g.text = None
    t.round(now + 210)
    assert set(g.peers) == {A, B}                                       # Ontagio restarts: the tunnels stay
    g.text = "broken"
    t.round(now + 211)
    assert set(g.peers) == {A, B}
    g.text = text(peer(B, "10.77.0.3", 51821))
    t.round(now + 212)
    assert set(g.peers) == {B}


def test_the_rules_let_only_the_agent_ports_in():
    ports = re.findall(r"dport \{ ([\d, ]+) \}", tunnel.RULES)
    assert ports == ["8092, 1514, 1515"] and "8090" not in tunnel.RULES and tunnel.RULES.count("drop") == 5


@pytest.mark.parametrize("supplies,awake", [({}, True), ({"AC": ("Mains", 1)}, True), ({"AC": ("Mains", 0), "BAT0": ("Battery", None)}, False),
                                            ({"AC": ("Mains", 0), "usb": ("USB", 1)}, True), ({"BAT0": ("Battery", None)}, True)])
def test_awake_only_while_plugged_in(tmp_path, supplies, awake):
    for name, (kind, online) in supplies.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "type").write_text(kind + "\n")
        if online is not None:
            (tmp_path / name / "online").write_text(f"{online}\n")
    assert subprocess.run(["sh", KIT / "awake.sh", "plugged"], env={**os.environ, "ONTAGIO_POWER": str(tmp_path)}).returncode == (0 if awake else 1)


def test_mail_without_tls_only_on_this_computer():
    good = {"host": "127.0.0.1", "port": 1025, "security": "local", "user": "", "password": "", "from": "Ontagio <ontagio@laptop.local>"}
    assert mail.check(good) is True
    for change in ({"host": "mail.example.com"}, {"host": "localhost"}, {"host": "192.168.1.5"}, {"user": "u", "password": "p"}, {"security": "none"}, {"security": ""}, {"security": "starttls", "port": 25}):
        with pytest.raises(SystemExit):
            mail.check(good | change)
    with pytest.raises(AssertionError):
        mail.SmtpMailer(good | {"host": "mail.example.com"})


def test_the_settings_of_the_installer_are_valid(tmp_path):
    code = re.search(r"<< 'PY'\nimport json, secrets, sys\n(.*?)\nPY\n", (KIT / "install.sh").read_text(), re.S).group(1)
    subprocess.run(["python3", "-c", "import json, secrets, sys\n" + code, tmp_path / "s.json", "http://localhost:8090"], check=True)
    c = config.merge(config.defaults(), json.loads((tmp_path / "s.json").read_text()))
    assert mail.check(c["mail"]) and c["services"]["tunnel"] is True and c["base_url"] == "http://localhost:8090" and c["billing"]["mode"] == "off"


def test_the_release_holds_the_agent_and_no_secrets(tmp_path):
    out = subprocess.run([REPO / "deploy/make-release.sh", tmp_path], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    with tarfile.open(out.stdout.strip()) as t:
        names = set(t.getnames())
    assert {"agent/ontagio_agent.py", "agent/install.sh", "deploy/laptop/install.sh", "server/ontagio/__main__.py"} <= names
    assert not [n for n in names if n.endswith((".key", ".age", ".dump", ".log", ".env", ".zip")) or "local.json" in n or n.startswith((".git/", "server/data", "design"))]


@pytest.mark.parametrize("system, version, ok", [("ubuntu", "24.04", 1), ("ubuntu", "26.04", 1), ("ubuntu", "22.04", 0), ("parrot", "7.5", 1), ("parrot", "7", 1), ("parrot", "6.4", 0),
                                                 ("parrot", "", 0), ("parrot", "x", 0), ("debian", "13", 0), ("", "", 0)])
def test_systems_of_the_installer(system, version, ok):
    assert (shell(f'supported "{system}" "{version}"').returncode == 0) == bool(ok)


def test_docker_packages_have_the_names_of_the_system():
    assert shell("docker_packages ubuntu").stdout.split() == ["docker.io", "docker-compose-v2"]
    assert shell("docker_packages parrot").stdout.split() == ["docker.io", "docker-cli", "apparmor", "docker-compose"]


def shell(line):
    return subprocess.run(["sh", "-euc", f'HERE="{KIT}"; . "$HERE/../server/lib.sh"; . "$HERE/common.sh"; {line}'], capture_output=True, text=True)


def test_scripts_and_units():
    for f in [*KIT.glob("*.sh"), REPO / "deploy/make-release.sh"]:
        assert subprocess.run(["sh", "-n", f]).returncode == 0
        for line in f.read_text().splitlines():
            for word in re.findall(r"rm -r?f -- (.*)", line):
                assert re.match(r"\"\$\{\w+:\?\}", word) or word.startswith("'"), line            # an empty variable must never remove anything
    units = "\n".join(f.read_text() for f in (KIT / "systemd").iterdir())
    for path in re.findall(r"/opt/ontagio/current/(\S+?)(?=[\s\"]|$)", units):
        assert path.startswith(".venv") or (REPO / path).is_file(), path


def test_the_sign_in_to_tailscale(tmp_path, monkeypatch):
    """Nothing starts by itself; one press starts one sign-in, and only a link of Tailscale itself is passed on."""
    fake, calls, ask = tmp_path / "bin/tailscale", tmp_path / "calls", tmp_path / "tailscale"
    fake.parent.mkdir()

    def says(state, link="", up="/bin/sleep 30"):
        fake.write_text(f"#!/bin/sh\necho \"$1\" >> {calls}\n[ \"$1\" != up ] || exec {up}\nprintf '%s' '{json.dumps({'BackendState': state, 'AuthURL': link})}'\n")
        fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake.parent))                # and not the real one of this computer
    monkeypatch.setattr(tunnel, "SIGN_IN", str(ask))
    t, now, good = tunnel.Tailscale(), 1_800_000_000, "https://login.tailscale.com/a/1b2c3d"
    ups = lambda: calls.read_text().split().count("up")         # noqa: E731
    assert t.round(now) == {"state": "none"}                    # not installed
    says("NeedsLogin", good)
    assert t.round(now + 10) == {"state": "none"} and t.round(now + 31) == {"state": "NeedsLogin"} and ups() == 0
    ask.touch()
    os.utime(ask, (now + 32, now + 32))
    assert t.round(now + 33) == {"state": "NeedsLogin"}         # this round starts it
    for _ in range(50):
        if ups():
            break
        tunnel.time.sleep(.05)
    assert t.round(now + 37) == {"state": "NeedsLogin", "link": good} and ups() == 1
    for bad in ("https://login.tailscale.com.evil.test/a", "http://login.tailscale.com/a/1", good + "\n", 5):
        says("NeedsLogin", bad)
        assert t.round(now + 41) == {"state": "NeedsLogin"}, bad
    says("Running")
    assert t.round(now + 45) == {"state": "Running"} and ups() == 1
    t.up.kill()
    t.up.wait()
    says("NeedsLogin", good)
    assert t.round(now + 90) == {"state": "NeedsLogin"} and ups() == 1           # the same press does not start a second one
    says("<b>", good)
    assert t.round(now + 130) == {"state": "other"}
    fake.write_text("#!/bin/sh\necho broken\n")
    assert t.round(now + 170) == {"state": "none"}
