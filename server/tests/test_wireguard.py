"""deploy/wireguard: only files are made here. No test touches the network or runs a WireGuard tool."""
import base64
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parents[2] / "deploy" / "wireguard"
SCRIPT = FOLDER / "render.py"


def fake_key():
    return base64.b64encode(os.urandom(32)).decode()


def run(*args, script=SCRIPT):
    return subprocess.run([sys.executable, "-B", str(script), *map(str, args)], capture_output=True, text=True, timeout=20)


@pytest.fixture
def setup(tmp_path):
    """The example list with random false keys, in a folder outside the repository."""
    config = json.loads((FOLDER / "clients.example.json").read_text())
    (tmp_path / "keys").mkdir()
    for entry in (config["server"], *config["clients"]):
        for field, path in entry.items():
            if field.endswith("_file"):
                (tmp_path / path).write_text(fake_key() + "\n")
    return config, tmp_path


def render(setup, *what, out=None, script=SCRIPT):
    config, tmp = setup
    (tmp / "clients.json").write_text(json.dumps(config))
    return run(tmp / "clients.json", out or tmp / "out", *what, script=script)


def refused(setup, text, *what, **more):
    r = render(setup, *(what or ("server",)), **more)
    assert r.returncode == 1 and r.stderr.startswith("refused: ") and text in r.stderr, r.stderr
    assert not (setup[1] / "out").exists()
    for f in (setup[1] / "keys").iterdir():
        assert f.read_text().strip() not in r.stdout + r.stderr


def parse(path):
    """[(section, {key: value})]; configparser cannot hold several [Peer] sections."""
    out = []
    for line in path.read_text().splitlines():
        if line.startswith("["):
            out.append((line.strip("[]"), {}))
        elif line and not line.startswith("#"):
            key, value = line.split(" = ")
            assert key not in out[-1][1]
            out[-1][1][key] = value
    return out


def key(setup, name):
    return (setup[1] / "keys" / name).read_text().strip()


def test_server_file(setup):
    r = render(setup, "server")
    assert r.returncode == 0, r.stderr
    path = setup[1] / "out" / "server.conf"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert parse(path) == [
        ("Interface", {"Address": "10.77.0.1/24", "ListenPort": "51820", "PrivateKey": key(setup, "server.key")}),
        *[("Peer", {"PublicKey": key(setup, n + ".pub"), "PresharedKey": key(setup, n + ".psk"), "AllowedIPs": ip})
          for n, ip in (("example-web-1", "10.77.0.11/32"), ("example-pbx-1", "10.77.0.12/32"))]]
    assert key(setup, "server.key") not in r.stdout + r.stderr


def test_client_file(setup):
    r = render(setup, "client", "example-web-1")
    assert r.returncode == 0, r.stderr
    path = setup[1] / "out" / "client-example-web-1.conf"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert parse(path) == [
        ("Interface", {"Address": "10.77.0.11/32", "PrivateKey": key(setup, "example-web-1.key")}),
        ("Peer", {"PublicKey": key(setup, "server.pub"), "PresharedKey": key(setup, "example-web-1.psk"),
                  "Endpoint": "vpn.ontagio.example:51820", "AllowedIPs": "10.77.0.1/32", "PersistentKeepalive": "25"})]


def test_each_side_needs_only_its_own_private_key(setup):
    keys = setup[1] / "keys"
    for name in ("example-web-1.key", "example-pbx-1.key"):
        (keys / name).rename(setup[1] / name)
    assert render(setup, "server").returncode == 0
    (setup[1] / "example-web-1.key").rename(keys / "example-web-1.key")
    for name in ("server.key", "example-pbx-1.pub", "example-pbx-1.psk"):
        (keys / name).unlink()
    assert render(setup, "client", "example-web-1").returncode == 0


def test_an_old_open_file_is_replaced_by_a_closed_one(setup):
    out = setup[1] / "out"
    out.mkdir()
    (out / "server.conf").write_text("old")
    (out / "server.conf").chmod(0o644)
    assert render(setup, "server").returncode == 0
    assert stat.S_IMODE((out / "server.conf").stat().st_mode) == 0o600
    assert [p.name for p in out.iterdir()] == ["server.conf"]


@pytest.mark.parametrize("address", ["10.78.0.5", "10.77.0.0", "10.77.0.255", "10.77.0.5/24", "0.0.0.0", "fd00::1", "10.77.0.5\n", 172818437, None])
def test_bad_address(setup, address):
    setup[0]["clients"][0]["address"] = address
    refused(setup, "address")


@pytest.mark.parametrize("address", ["10.77.0.12", "10.77.0.1"])
def test_address_twice(setup, address):
    setup[0]["clients"][0]["address"] = address
    refused(setup, "address used twice")


@pytest.mark.parametrize("name", ["a\nAllowedIPs = 0.0.0.0/0", "a\n", "a\r", "../a", "A b", "", "a" * 41, 7])
def test_bad_name(setup, name):
    setup[0]["clients"][0]["name"] = name
    refused(setup, "bad client name")


def test_name_twice_and_unknown(setup):
    refused(setup, "no client", "client", "nobody")
    setup[0]["clients"][0]["name"] = "example-pbx-1"
    refused(setup, "name used twice")


@pytest.mark.parametrize("endpoint", ["host:1\nPostUp = id", "host", "host:0", "host:70000", "a b:1"])
def test_bad_endpoint(setup, endpoint):
    setup[0]["server"]["endpoint"] = endpoint
    refused(setup, "port", "client", "example-web-1")


@pytest.mark.parametrize("port", ["51820\nPostUp = id", 0, 70000, True])
def test_bad_listen_port(setup, port):
    setup[0]["server"]["listen_port"] = port
    refused(setup, "port")


@pytest.mark.parametrize("a,b", [("example-web-1.pub", "example-pbx-1.pub"), ("example-web-1.psk", "example-pbx-1.psk"), ("server.key", "example-web-1.pub")])
def test_key_twice(setup, a, b):
    (setup[1] / "keys" / a).write_text(key(setup, b))
    refused(setup, "the same key is in")


@pytest.mark.parametrize("text", ["", "hello", base64.b64encode(bytes(31)).decode(), base64.b64encode(bytes(32)).decode(), "é", "two lines"])
def test_bad_key_file(setup, text):
    (setup[1] / "keys" / "example-web-1.pub").write_text(f"{fake_key()}\n{fake_key()}" if text == "two lines" else text)
    # refused() looks for each file's text in the output; an empty one would always be found.
    r = render(setup, "server")
    assert r.returncode == 1 and "not a WireGuard key" in r.stderr and not (setup[1] / "out").exists()


def test_missing_key_file_and_field(setup):
    (setup[1] / "keys" / "server.key").unlink()
    refused(setup, "server.key")
    del setup[0]["server"]["private_key_file"]
    refused(setup, "missing in the JSON file: private_key_file")
    del setup[0]["clients"][0]["address"]
    refused(setup, "missing in the JSON file: address")


@pytest.mark.parametrize("old,new", [("{{PRESHARED_KEY}}", "x"), ("{{PRESHARED_KEY}}", "{{PRESHARED_KEY}}{{OTHER}}"), ("repeated for", "")])
def test_template_must_match(setup, old, new):
    copy = setup[1] / "copy"
    copy.mkdir()
    for name in ("render.py", "server.conf.template"):
        text = (FOLDER / name).read_text()
        (copy / name).write_text(text.replace(old, new) if name != "render.py" else text)
    refused(setup, "template", script=copy / "render.py")


def test_output_inside_a_repository(setup):
    inside = FOLDER / "out-test"
    refused(setup, "inside a git repository", out=inside)
    assert not inside.exists()
    (setup[1] / "link").symlink_to(FOLDER)
    refused(setup, "inside a git repository", out=setup[1] / "link" / "out-test")
    assert not inside.exists()


def test_files_in_git_are_clean():
    """No key, no wide route, and nothing that changes DNS, NAT or forwarding."""
    for path in FOLDER.iterdir():
        if path.is_file():
            assert not re.search(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{43}=", path.read_text()), path.name
    for name in ("server.conf.template", "client.conf.template"):
        lines = [x for x in (FOLDER / name).read_text().splitlines() if not x.startswith("#")]
        assert not re.search(r"DNS|PostUp|PreUp|PostDown|PreDown|Table|SaveConfig|0\.0\.0\.0|::/0", "\n".join(lines))
        assert ("PersistentKeepalive = 25" in lines) == name.startswith("client")


def test_render_has_no_way_to_run_or_connect():
    text = SCRIPT.read_text()
    assert set(re.findall(r"^(?:import|from) (\w+)", text, re.M)) == {
        "base64", "binascii", "ipaddress", "json", "os", "re", "sys", "tempfile", "pathlib"}
    assert not re.search(r"os\.(system|popen|exec|spawn)", text)
