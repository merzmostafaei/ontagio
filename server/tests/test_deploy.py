"""deploy/server: the scripts run in a temporary folder with stand-ins for system programs. Nothing on this machine changes."""
import configparser
import http.client
import importlib.metadata
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from ontagio import __main__ as program
from ontagio import config, pg, response

REPO = Path(__file__).resolve().parents[2]
SERVER = REPO / "deploy" / "server"
SCRIPTS = sorted(SERVER.glob("*.sh"))
UNITS = sorted((SERVER / "systemd").iterdir())
AGENT_UNITS = sorted((REPO / "deploy" / "wazuh").glob("*.service"))

# $T is the temporary "/". The invented database is a file with the names of the migrations it has had.
STUBS = {
    "systemctl": """
echo "systemctl $*" >> "$T/calls"
case "$1 $2" in
  "is-active ontagio-staff") cat "$T/staff"; grep -qx active "$T/staff"; exit ;;
  "is-enabled ontagio-staff") [ -e "$T/staff-on" ]; exit ;;
  "restart ontagio-staff") exit ;;
esac
case "$1" in start|restart) [ ! -e "$T/staff-on" ] || echo active > "$T/staff" ;; stop) echo inactive > "$T/staff" ;; esac
case "$1" in
  start|restart) echo active > "$T/state"; [ -e "$T/opt/ontagio/current/server/BROKEN" ] || (cd "$T/opt/ontagio/current/server/migrations" && ls; cat "$T/db") | sort -u > "$T/db.new" && mv "$T/db.new" "$T/db" ;;
  stop) case "$2" in ontagio) echo inactive > "$T/state" ;; esac ;;
  is-active) cat "$T/state"; grep -qx active "$T/state" ;;
esac""",
    # healthy: running, not broken, and the release knows every migration in the database
    "curl": """
case "$*" in *:8091/*) grep -qx active "$T/staff" && [ ! -e "$T/staff-mute" ] || exit 7 ;; esac
grep -qx active "$T/state" && [ ! -e "$T/mute" ] && [ ! -e "$T/opt/ontagio/current/server/BROKEN" ] || exit 7
for m in $(cat "$T/db"); do [ -e "$T/opt/ontagio/current/server/migrations/$m" ] || exit 7; done
echo '{"ok": true}'""",
    "runuser": """
echo "runuser $*" >> "$T/calls"
while [ "$1" != -- ]; do shift; done; shift; exec "$@" """,
    "python3": """
[ "$1 $2" = "-m venv" ] || exit 9
mkdir -p "$3/bin"; cp "$T/fakes/release-python" "$3/bin/python" """,
    "release-python": """
echo "python $*" >> "$T/calls"
case "$2 ${3:-}" in
  "pip install") [ ! -e "$T/no-pip" ] ;;
  "ontagio backup") [ ! -e "$T/no-backup" ] || exit 1
      n=$(($(cat "$T/count") + 1)); echo $n > "$T/count"; mkdir -p "$ONTAGIO_DATA/backups"
      cp "$T/db" "$ONTAGIO_DATA/backups/ontagio-20270101_$(printf %06d $n).dump" ;;
  "ontagio park") [ ! -e "$T/no-park" ] || exit 1; while read -r m; do [ "${m%%_*}" -gt "$4" ] || echo "$m"; done < "$T/db" > "$T/db.p"; cat "$T/db" > "$T/db.whole"; mv "$T/db.p" "$T/db" ;;
  "ontagio restore") [ ! -e "$T/no-restore" ] || exit 1; cp "$T/db" "$T/db.kept"; cp "$4" "$T/db" ;;
esac""",
    "nft": """
echo "nft $*" >> "$T/calls"
case "$1" in -c) [ ! -e "$T/bad-rules" ] ;; -f) touch "$T/table" ;; list) [ -e "$T/table" ] ;; delete) rm "$T/table" ;; esac""",
    "caddy": 'echo "caddy $*" >> "$T/calls"; [ ! -e "$T/bad-caddy" ]',
    "pg_restore": '[ ! -e "$T/bad-dump" ]',
    "age": 'echo "age $*" >> "$T/calls"; cp "$5" "$4"',
    "sftp": 'echo "sftp $*" >> "$T/calls"; cat "$2" >> "$T/calls"',
    **{name: f'echo "{name} $*" >> "$T/calls"' for name in ("systemd-run", "apt-get", "useradd", "chown")},
}


class Machine:
    def __init__(self, root):
        self.root, self.opt = root, root / "opt/ontagio"
        self.backups = root / "var/lib/ontagio/backups"
        for d in ("fakes", "etc/ontagio-server", "etc/caddy", "run/ontagio-health", "in"):
            (root / d).mkdir(parents=True)
        for name, body in STUBS.items():
            f = root / "fakes" / name
            f.write_text(f"#!/bin/sh\nT={root}\n{body}\n")
            f.chmod(0o755)
        for name, text in {"calls": "", "state": "inactive\n", "staff": "inactive\n", "db": "", "count": "0", "etc/machine-id": "abc123\n", "etc/ontagio-server/target": "abc123\n",
                           "etc/ontagio-server/server.env": "DOMAIN=console.test.invalid\nPUBLIC_ADDRESSES=192.88.1.7 2a0e:1:2:3::/64\nADMIN_ADDRESSES=10.1.2.3 fd00::/8\nWIREGUARD=no\n"}.items():
            (root / name).write_text(text)
        self.env = {"PATH": f"{root}/fakes:/usr/bin:/bin", "ONTAGIO_ROOT": str(root), "ONTAGIO_HEALTH_TRIES": "2", "ONTAGIO_HEALTH_PAUSE": "0",
                    "ONTAGIO_PG_BIN": f"{root}/fakes"}

    def run(self, script, *args, ok=True, text=None, **env):
        """text: what a person would type."""
        done = subprocess.run([str(SERVER / script), *map(str, args)], env=self.env | env, input=text or "", start_new_session=True,
                              capture_output=True, text=True, timeout=60, cwd=self.root)
        assert (done.returncode == 0) == ok, done.stdout + done.stderr
        return done.stdout + done.stderr

    def archive(self, version, migrations=("0001_first.sql",), broken=False, extra=None):
        src = self.root / "in" / version
        for name in ("server/ontagio/__main__.py", "server/requirements.txt", "web/index.html", "web/watch.json", "agent/ontagio_agent.py", *(f"server/migrations/{m}" for m in migrations),
                     *(["server/BROKEN"] if broken else []), *([extra] if extra else [])):
            (src / name).parent.mkdir(parents=True, exist_ok=True)
            (src / name).write_text(("-- parkable\n" if "_added" in name else "") + version)
        shutil.copytree(SERVER, src / "deploy/server")
        file = self.root / "in" / f"ontagio-{version}.tar.gz"
        with tarfile.open(file, "w:gz") as t:
            for f in sorted(src.rglob("*")):
                if f.is_file():
                    t.add(f, str(f.relative_to(src)))
        return file

    def installed(self, version="1.0", **kind):
        self.run("install.sh", self.archive(version, **kind))
        subprocess.run([str(self.root / "fakes/systemctl"), "start", "ontagio"], check=True, timeout=5)
        return self

    def touch(self, name):
        (self.root / name).touch()

    def current(self):
        return os.readlink(self.opt / "current").split("/")[-1]

    def calls(self):
        return (self.root / "calls").read_text()

    def state(self):
        return (self.root / "state").read_text().strip()

    def db(self):
        return (self.root / "db").read_text().split()


@pytest.fixture
def machine(tmp_path):
    return Machine(tmp_path)


# --- the files themselves
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_shell_syntax(script):
    shells = [["sh", "-n"], ["bash", "-n"]] + ([["shellcheck", "-x", "-S", "warning", "-e", "SC1091,SC2154,SC2034,SC2010"]] if shutil.which("shellcheck") else [])
    for shell in shells:
        done = subprocess.run([*shell, str(script)], capture_output=True, text=True, timeout=20)
        assert done.returncode == 0, done.stdout + done.stderr
    if script.name != "lib.sh":
        assert os.access(script, os.X_OK) and "\nset -eu\n" in script.read_text()


def unit(name):
    p = configparser.RawConfigParser(strict=False, delimiters=("=",), comment_prefixes=("#",))
    p.optionxform = str
    p.read_string((SERVER / "systemd" / name).read_text())
    return p


def test_units():
    for f in UNITS:
        for section in unit(f.name).values():
            for key, value in section.items():
                if key.startswith("Exec") and "/opt/ontagio/current/deploy" in value:
                    assert (REPO / value.removeprefix("/opt/ontagio/current/")).is_file()
    s = unit("ontagio.service")["Service"]
    assert (s["User"], s["KillMode"], s["Restart"], s["ProtectSystem"]) == ("ontagio", "mixed", "always", "strict")
    assert s["ReadWritePaths"].split() == ["/var/lib/ontagio", "/etc/ontagio"] and "MemoryDenyWriteExecute" not in s
    assert "--behind-https" in s["ExecStart"]


def test_the_unit_of_the_staff_app():
    """The same locks as the console's. It never starts or stops the database, and ends and starts with the console."""
    u, s, console = unit("ontagio-staff.service")["Unit"], unit("ontagio-staff.service")["Service"], unit("ontagio.service")["Service"]
    assert u["After"] == u["PartOf"] == unit("ontagio-staff.service")["Install"]["WantedBy"] == "ontagio.service"
    assert s["ExecStart"].endswith("-m ontagio serve-staff --behind-https --port 8091 --wait-for-console") and "ExecStop" not in s
    assert s["ReadWritePaths"] == "/var/lib/ontagio"
    own = {"ExecStart", "ExecStop", "TimeoutStopSec", "OOMPolicy", "ReadWritePaths"}
    assert {k: v for k, v in s.items() if k not in own} == {k: v for k, v in console.items() if k not in own}


def test_the_staff_app_goes_along(machine):
    """Off by default. Once enabled it starts and stops with the console, and its failure takes neither the console nor the release away."""
    m = machine.installed()
    assert "ontagio-staff" not in "".join(line for line in m.calls().splitlines() if "enable" in line or "start" in line)
    m.touch("staff-on")
    assert "STAFF APP" not in m.run("update.sh", m.archive("2.0")) and (m.root / "staff").read_text() == "active\n"
    m.touch("staff-mute")
    assert "THE STAFF APP DOES NOT ANSWER" in m.run("rollback.sh") and m.current() == "1.0" and m.state() == "active"
    for _ in range(4):
        m.run("health.sh")
    assert "restart ontagio" not in m.calls()
    m.run("health.sh")
    assert m.calls().count("restart ontagio-staff") == 1 and "restart ontagio\n" not in m.calls() and "alert@" not in m.calls()
    (m.root / "staff").write_text("inactive\n")
    for _ in range(6):
        m.run("health.sh")                                          # stopped on purpose
    assert m.calls().count("restart ontagio-staff") == 1


def test_the_proxy_block_of_the_staff_app():
    """Commented out, and right once the marks are removed: an address filter first, and only the paths that the program has."""
    text = (SERVER / "Caddyfile").read_text()
    block = "\n".join(line.removeprefix("# ") for line in re.search(r"(?ms)^# staff\.ontagio\.example \{\n.*?^# \}$", text)[0].splitlines())
    assert block.count("{") == block.count("}") == 7 and "reverse_proxy 127.0.0.1:8091" in block
    # Inside "route" the order is the written one. Outside it Caddy puts "abort" after every "handle".
    assert re.findall(r"(?m)^\t*(?:route|handle|abort|respond|reverse_proxy)\b.*", block) == [
        "\troute {", "\t\thandle @outside {", "\t\t\tabort", "\t\thandle @staff {", "\t\t\treverse_proxy 127.0.0.1:8091", "\t\thandle {", "\t\t\trespond 404"]
    for f in (SERVER / "Caddyfile", SERVER / "wireguard/ingest.caddy"):
        assert not re.search(r"(?m)^[#\s]*(abort|respond|error|redir) @", f.read_text()), f
    assert re.search(r"@staff path (.*)", block)[1].split() == ["/", "/static/*", "/api/*"] and "/static/staff*" in text
    served = set(re.findall(r"""routes\.\w+\(f?"(/[^"]*)\"""", (REPO / "server/ontagio/staff.py").read_text()))
    assert {p for p in served if not p.startswith(("/api/", "/static/"))} == {"/", "/healthz"}


def test_the_operator_hears_of_failures(machine):
    """systemd itself starts the message when a backup or its copy fails; the words are from the program's own list."""
    from ontagio.alerts import OPERATOR
    name = "ontagio-alert@{}.service".format
    assert unit("ontagio-backup.service")["Unit"]["OnFailure"] == name("backup_failed")
    s = unit(name(""))["Service"]
    assert s["ExecStart"].endswith("-m ontagio alert-operator %i") and s["User"] == "ontagio" and s["ReadWritePaths"] == "/var/lib/ontagio"
    used = {w for f in [*SCRIPTS, *UNITS] for w in re.findall(r"ontagio-alert@(\w+)\.service", f.read_text())}
    assert used == set(OPERATOR)
    m = machine.installed()
    assert (m.root / "etc/systemd/system" / name("")).is_file()
    m.touch("mute")
    stub = m.root / "fakes/systemctl"
    stub.write_text(stub.read_text().replace('case "$1" in', 'case "$*" in *alert@*) exit 1 ;; esac\ncase "$1" in', 1))
    for _ in range(5):
        m.run("health.sh")
    order = [m.calls().index(x) for x in (name("console_restarted"), "restart ontagio")]            # the message failed, the restart did not
    assert order == sorted(order)


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="no systemd-analyze")
def test_units_with_systemd(tmp_path):
    """Only reads the files; the paths of the server are replaced by a program that exists here."""
    names = []
    for f in [*UNITS, *AGENT_UNITS]:
        text = re.sub(r"(?m)^(Exec\w+=)\S+", r"\1/bin/true", f.read_text())
        (tmp_path / f.name).write_text(text.replace("/opt/ontagio/current/server", "/").replace("WorkingDirectory=/var/lib/ontagio-wazuh", "WorkingDirectory=/"))
        names.append(str(tmp_path / f.name))
    done = subprocess.run(["systemd-analyze", "verify", "--man=no", "--recursive-errors=no", *names], capture_output=True, text=True, timeout=30,
                          env={**os.environ, "SYSTEMD_UNIT_PATH": f"{tmp_path}:"})
    ours = [line for line in done.stderr.splitlines() if "ontagio" in line]
    assert done.returncode == 0 and not ours, done.stderr


def test_caddyfile():
    text = "\n".join(line for line in (SERVER / "Caddyfile").read_text().splitlines() if not line.lstrip().startswith("#"))
    assert "trusted_proxies" not in text and "X-Forwarded-For" not in text      # Caddy's own behaviour is the safe one
    assert not re.search(r"(?m)^\s*log\b", text) and "admin off" in text and "8091" not in text
    assert text.count("{") == text.count("}") and set(re.findall(r"reverse_proxy (\S+)", text)) == {"127.0.0.1:8090"}
    listener = (SERVER / "wireguard/ingest.caddy").read_text()
    assert "bind 10.77.0.1" in listener and "reverse_proxy" not in listener


@pytest.mark.skipif(not shutil.which("caddy"), reason="Caddy is not installed here")
def test_caddyfile_with_caddy():
    done = subprocess.run(["caddy", "adapt", "--adapter", "caddyfile", "--config", str(SERVER / "Caddyfile")], capture_output=True, text=True, timeout=20)
    assert done.returncode == 0, done.stderr


@pytest.fixture
def proxy(tmp_path):
    """The real Caddy with our files on 127.0.0.1: other names, ports and addresses, the staff block open, and small servers behind it."""
    seen, servers, ports = [], [], []
    for name in ("console", "staff"):
        class Behind(BaseHTTPRequestHandler):
            def do_GET(self, name=name):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                seen.append((name, self.path, self.headers["X-Forwarded-For"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(name.encode())
            do_POST = do_GET

            def log_message(self, *_):
                pass
        servers.append(ThreadingHTTPServer(("127.0.0.1", 0), Behind))
        threading.Thread(target=servers[-1].serve_forever, daemon=True).start()
        ports.append(servers[-1].server_port)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    text = (SERVER / "Caddyfile").read_text().replace("import /etc/caddy/ontagio.d/*.caddy\n", (SERVER / "wireguard/ingest.caddy").read_text())
    text = re.sub(r"(?ms)^# staff\.ontagio\.example \{\n.*?^# \}$", lambda m: re.sub(r"(?m)^# ", "", m[0]), text)
    for old, new in (("\nontagio.example {", f"\nhttp://console.test:{port} {{"), ("\nstaff.ontagio.example {", f"\nhttp://staff.test:{port} {{"),
                     ("https://ingest.ontagio.example:8443 {", f"http://ingest.test:{port} {{"), ("bind 10.77.0.1", "bind 127.0.0.1"), ("\tadmin off\n", "\tadmin off\n\tdefault_bind 127.0.0.1\n"),
                     ("not remote_ip 203.0.113.10/32", "not remote_ip 127.0.0.1/32"), ("127.0.0.1:8090", f"127.0.0.1:{ports[0]}"), ("127.0.0.1:8091", f"127.0.0.1:{ports[1]}")):
        assert old in text, old
        text = text.replace(old, new)
    (tmp_path / "Caddyfile").write_text(text)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path / "data"), "XDG_CONFIG_HOME": str(tmp_path / "config")}
    with (tmp_path / "log").open("w") as log:
        caddy = subprocess.Popen(["caddy", "run", "--adapter", "caddyfile", "--config", str(tmp_path / "Caddyfile")], env=env, stdout=log, stderr=log)

    def ask(host, path, source="127.0.0.1", body=None, **headers):
        """The status, or None: closed without an answer."""
        con = http.client.HTTPConnection("127.0.0.1", port, timeout=10, source_address=(source, 0))
        try:
            con.request("GET" if body is None else "POST", path, body, {"Host": f"{host}.test:{port}", **headers})
            return con.getresponse().status
        except (http.client.RemoteDisconnected, ConnectionResetError):
            return None
        finally:
            con.close()
    ask.seen = seen
    try:
        for _ in range(100):
            assert caddy.poll() is None, (tmp_path / "log").read_text()
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(.1)
        yield ask
    finally:
        caddy.terminate()
        try:
            caddy.wait(10)
        except subprocess.TimeoutExpired:
            caddy.kill()
            caddy.wait(10)
        for s in servers:
            s.shutdown()
            s.server_close()


@pytest.mark.skipif(not shutil.which("caddy"), reason="Caddy is not installed here")
def test_what_the_proxy_lets_through(proxy):
    stranger = "127.0.0.2"
    for path in ("/", "/static/staff.js", "/api/state", "/healthz", "/nothing"):
        assert proxy("staff", path, stranger) is None, path
        assert proxy("staff", path, stranger, **{"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1", "Forwarded": "for=127.0.0.1"}) is None, path
        assert proxy("staff", path, stranger, body=b"{}") is None, path
    assert not proxy.seen
    assert [proxy("staff", p) for p in ("/", "/static/staff.js", "/api/state", "/healthz", "/nothing", "/ingest", "/mcp")] == [200, 200, 200, 404, 404, 404, 404]
    assert {s[0] for s in proxy.seen} == {"staff"} and proxy("staff", "/api/x", body=b"x" * 200_000) in (413, None)
    # the console is for everybody, and gets the visitor's real address
    proxy.seen.clear()
    assert [proxy("console", p, stranger, **{"X-Forwarded-For": "6.6.6.6"}) for p in ("/", "/static/app.js", "/api/state", "/healthz")] == [200] * 4
    assert {(s[0], s[2]) for s in proxy.seen} == {("console", stranger)}
    for path in ("/static/staff.js", "/static/dev", "/static/dev/check.mjs", "/static/demo-mail.html", "/demo/mail", "/ingest", "/nothing"):
        assert proxy("console", path) == 404, path
    big = b"x" * 200_000
    assert proxy("console", "/ingest", body=big) == proxy("ingest", "/ingest", body=big) == 200 and proxy("console", "/api/x", body=big) in (413, None)
    assert [proxy("ingest", p) for p in ("/", "/ingest", "/api/state")] == [404] * 3 and proxy("ingest", "/", body=b"x") == 404


def test_the_proxy_knows_every_entrance():
    """A path that the program serves and Caddy does not pass on would work here and give 404 on the server."""
    caddy = (SERVER / "Caddyfile").read_text()
    passed = re.search(r"(?m)^\t\tpath (/ .*)$", caddy)[1].split() + re.findall(r"(?m)^\t\tpath (/\w+)$", caddy)
    served = {p for f in (REPO / "server/ontagio").glob("*.py") if f.name != "staff.py"
              for p in re.findall(r"""(?:routes\.\w+\(|add_(?:get|post|static)\(|add_route\("[*A-Z]+", )"(/[^"]*)\"""", f.read_text())}
    assert {"/", "/ingest", "/mcp", "/healthz", "/static"} <= served
    for path in served:
        known = path in passed or f"{path}/*" in passed or any(p.endswith("/*") and path.startswith(p[:-1]) for p in passed)
        assert known != path.startswith(("/demo/", "/ingest/wazuh", "/helper/")), path          # the last two are only for programs of the same computer


# --- the Python packages
def pinned(name):
    """{package: version}; every line of the file must be a version with hashes."""
    text = re.sub(r"(?m)^(#.*|-r .*)\n", "", (REPO / "server" / name).read_text())
    blocks = re.findall(r"([a-z0-9-]+)==([\w.]+)((?: \\\n    --hash=sha256:[0-9a-f]{64})+)\n", text)
    assert blocks and "".join(f"{n}=={v}{h}\n" for n, v, h in blocks) == text
    return {n: v for n, v, _ in blocks}


def test_packages():
    run, test = pinned("requirements.txt"), pinned("requirements-test.txt")
    assert "pytest" in test and not set(run) & set(test) and not [n for n in run if "pytest" in n]
    assert "\n-r requirements.txt\n" in (REPO / "server/requirements-test.txt").read_text()
    direct = re.findall(r"(?m)^([a-z0-9-]+)(?:\[.*\])?==(.+)$", (REPO / "server/requirements-direct.txt").read_text())
    assert direct and all(run[n] == v for n, v in direct)
    here = {re.sub(r"[-_.]+", "-", d.metadata["Name"]).lower(): d.version for d in importlib.metadata.distributions()}
    assert {n: v for n, v in here.items() if n not in ("pip", "setuptools", "wheel")} == run | test      # what was tested is what a server gets
    listed = dict(re.findall(r"(?m)^\| (?:\*.*\* )?([a-z-]+) \| ([\d.]+) \|", (REPO / "docs/dependencies.md").read_text()))
    assert {n: listed.get(n) for n in run | test} == run | test


# --- settings
def test_example_settings():
    example = json.loads((REPO / "config/ontagio.example.json").read_text())
    whole = config.defaults()
    assert config.merge(whole, example) == whole                    # only known names, and copying it changes nothing
    assert {"mail", "alerts", "runner", "response", "mcp"} <= set(example)
    assert response.own_networks({"own_addresses": ["192.88.1.7", "2a0e:1:2:3::/64"]}, "https://x.invalid")


# --- the intake for a customer's own Wazuh
def test_agent_units():
    assert [f.name for f in AGENT_UNITS] == ["ontagio-wazuh.service"]
    guide = (REPO / "deploy/wazuh/README.md").read_text()
    for f in AGENT_UNITS:
        p = configparser.RawConfigParser(strict=False, delimiters=("=",), comment_prefixes=("#",))
        p.optionxform = str
        p.read_string(f.read_text())
        s, user = p["Service"], f.stem
        python, _, script, settings = s["ExecStart"].split()
        assert python == "/usr/bin/python3" and (REPO / "deploy/wazuh" / Path(script).name).is_file() and script.startswith("/opt/ontagio-wazuh/")
        assert s["User"] == s["Group"] == s["StateDirectory"] == user and Path(settings).parent == Path("/var/lib") / user      # its state goes beside it
        assert settings in guide and (s["StateDirectoryMode"], s["UMask"], s["Restart"]) == ("0700", "0077", "always")
        assert (s["ProtectSystem"], s["NoNewPrivileges"], s["CapabilityBoundingSet"]) == ("strict", "yes", "") and "ReadWritePaths" not in s
        assert "AF_UNIX" in s["RestrictAddressFamilies"] and "AF_NETLINK" not in s["RestrictAddressFamilies"]


# --- never on the wrong machine
@pytest.mark.parametrize("script,args", [("install.sh", ["x"]), ("update.sh", ["x"]), ("rollback.sh", []), ("firewall.sh", ["try"]), ("health.sh", []), ("ontagio.sh", ["backup"])])
def test_refuses_another_machine(machine, script, args):
    assert "not marked" in machine.run(script, *args, ok=False, ONTAGIO_ROOT="")        # this very computer
    (machine.root / "etc/ontagio-server/target").write_text("another\n")
    assert "not marked" in machine.run(script, *args, ok=False)
    (machine.root / "etc/ontagio-server/target").unlink()
    assert "not marked" in machine.run(script, *args, ok=False)
    assert machine.calls() == ""
    (machine.root / "fakes/systemctl").unlink()
    assert "without its own systemctl" in machine.run(script, *args, ok=False)          # tests never reach the real one


# --- install
def test_install(machine):
    m = machine
    (m.root / "etc/caddy/Caddyfile").write_text("the package's own\n")
    m.run("install.sh", m.archive("1.0"))
    settings = m.root / "etc/ontagio/ontagio.local.json"
    assert m.current() == "1.0" and settings.stat().st_mode & 0o777 == 0o600
    assert json.loads(settings.read_text()) == {"base_url": "https://console.test.invalid", "response": {"own_addresses": ["192.88.1.7", "2a0e:1:2:3::/64"]}}
    assert "--require-hashes" in m.calls() and "--only-binary :all:" in m.calls() and "requirements-test" not in m.calls()
    assert (m.root / "var/lib/ontagio").stat().st_mode & 0o777 == 0o700
    caddy = m.root / "etc/caddy/Caddyfile"
    assert "\nconsole.test.invalid {" in caddy.read_text() and "ontagio.example" not in caddy.read_text()
    assert (m.root / "etc/caddy/Caddyfile.before-ontagio").read_text() == "the package's own\n"
    assert {f.name for f in UNITS} == {f.name for f in (m.root / "etc/systemd/system").iterdir()}
    assert "systemctl start" not in m.calls() and "nft" not in re.findall(r"(?m)^\w+", m.calls())
    # again, after the owner changed things: nothing of his is lost
    settings.write_text('{"mine": 1}')
    caddy.write_text(caddy.read_text() + "# mine\n")
    (m.root / "var/lib/ontagio/data").write_text("data")
    assert "stays" in m.run("install.sh", m.archive("2.0"))
    assert m.current() == "1.0" and settings.read_text() == '{"mine": 1}' and caddy.read_text().endswith("# mine\n")
    assert (m.root / "var/lib/ontagio/data").read_text() == "data"


@pytest.mark.parametrize("domain", ["ontagio.example", "", "a b.com", "x.com;reboot", "x.com/y", "X.com", "-x.com"])
def test_install_bad_domain(machine, domain):
    (machine.root / "etc/ontagio-server/server.env").write_text(f"DOMAIN={domain}\n")
    assert "DOMAIN" in machine.run("install.sh", machine.archive("1.0"), ok=False)
    assert machine.calls() == ""


@pytest.mark.parametrize("given", ["", "203.0.113.10", "0.0.0.0/0", "::/0", "2001:db8:1::/64", "example.org", '1.2.3.4",'])
def test_install_wants_the_own_addresses(machine, given):
    (machine.root / "etc/ontagio-server/server.env").write_text(f"DOMAIN=console.test.invalid\nPUBLIC_ADDRESSES={given}\n")
    text = machine.run("install.sh", machine.archive("1.0"), ok=False)
    assert "PUBLIC_ADDRESSES" in text and machine.calls() == ""


def test_bad_archives(machine):
    m = machine.installed()
    before = m.calls()
    good = m.archive("2.0")
    for name in ("x.tar.gz", "ontagio-.tar.gz", "ontagio-a b.tar.gz", "ontagio-..tar.gz", "ontagio-2.zip"):
        shutil.copy(good, m.root / "in" / name)
        assert "ontagio-VERSION" in m.run("update.sh", m.root / "in" / name, ok=False)
    assert "no file" in m.run("update.sh", m.root / "in/ontagio-9.tar.gz", ok=False)
    (m.root / "in/ontagio-3.tar.gz").write_text("no archive")
    assert "not a .tar.gz" in m.run("update.sh", m.root / "in/ontagio-3.tar.gz", ok=False)
    with tarfile.open(m.root / "in/ontagio-4.tar.gz", "w:gz") as t:
        t.add(good, "../../escape")
    assert "outside" in m.run("update.sh", m.root / "in/ontagio-4.tar.gz", ok=False)
    with tarfile.open(m.root / "in/ontagio-5.tar.gz", "w:gz") as t:
        t.add(good, "prefix/server/ontagio/__main__.py")
    assert "make-release.sh" in m.run("update.sh", m.root / "in/ontagio-5.tar.gz", ok=False)
    m.run("update.sh", ok=False)
    assert m.calls() == before and m.current() == "1.0" and m.state() == "active"


# --- update
def test_update(machine):
    m = machine.installed()
    m.run("update.sh", m.archive("2.0", migrations=("0001_first.sql", "0002_more.sql")))
    assert m.current() == "2.0" and m.state() == "active" and m.db() == ["0001_first.sql", "0002_more.sql"]
    order = [m.calls().rindex(x) for x in ("pip install", "systemctl stop ontagio", "ontagio backup", "systemctl start ontagio")]
    assert order == sorted(order)
    assert len(list(m.backups.glob("*.dump"))) == 1 and (m.opt / "releases/1.0/.ready").exists()
    assert "already in use" in m.run("update.sh", m.root / "in/ontagio-2.0.tar.gz", ok=False)


def test_update_returns_by_itself(machine):
    m = machine.installed()
    assert "release 1.0 works again" in m.run("update.sh", m.archive("2.0", broken=True), ok=False)
    assert m.current() == "1.0" and m.state() == "active" and "restore" not in m.calls()


def test_update_returns_with_the_database(machine):
    """The new release changed the database and then did not answer: the earlier one cannot open that database."""
    m = machine.installed()
    file = m.archive("2.0", migrations=("0001_first.sql", "0002_more.sql"))
    stub = m.root / "fakes/curl"
    stub.write_text(stub.read_text().replace("\ngrep", '\n[ "$(readlink "$T/opt/ontagio/current")" != releases/2.0 ] || exit 7\ngrep'))
    assert "works again" in m.run("update.sh", file, ok=False)
    assert m.current() == "1.0" and m.db() == ["0001_first.sql"]
    assert "0002_more.sql" in (m.root / "db.kept").read_text()


def test_nothing_is_lost_when_a_release_only_added_something(machine):
    m, more = machine.installed(), ("0001_first.sql", "0002_added.sql", "0003_added.sql")
    m.run("update.sh", m.archive("2.0", migrations=more))
    assert "same data" in m.run("rollback.sh") and m.current() == "1.0" and m.state() == "active"
    assert m.db() == ["0001_first.sql"] and "restore" not in m.calls() and "ontagio park 0001" in m.calls()
    order = [m.calls().rindex(x) for x in ("systemctl stop ontagio", "ontagio backup", "ontagio park", "systemctl start ontagio")]
    assert order == sorted(order)
    m.run("rollback.sh", "2.0")
    assert m.db() == list(more)
    # it cannot be set aside: the release that works stays
    m.touch("no-park")
    m.run("rollback.sh", ok=False)
    assert m.current() == "2.0" and m.state() == "active"
    (m.root / "no-park").unlink()
    # one change among them that is more than an addition: only with a backup, as before
    m.run("rollback.sh")
    m.run("update.sh", m.archive("3.0", migrations=("0001_first.sql", "0002_added.sql", "0004_more.sql")))
    assert "nothing was changed" in m.run("rollback.sh", ok=False) and m.current() == "3.0"


def test_a_failed_update_that_only_added_keeps_all_data(machine):
    m = machine.installed()
    file, stub = m.archive("2.0", migrations=("0001_first.sql", "0002_added.sql")), m.root / "fakes/curl"
    stub.write_text(stub.read_text().replace("\ngrep", '\n[ "$(readlink "$T/opt/ontagio/current")" != releases/2.0 ] || exit 7\ngrep'))
    assert "all data stays" in m.run("update.sh", file, ok=False)
    assert m.current() == "1.0" and m.state() == "active" and m.db() == ["0001_first.sql"] and "restore" not in m.calls()


@pytest.mark.parametrize("trouble", ["no-pip", "no-backup"])
def test_update_stops_early(machine, trouble):
    m = machine.installed()
    m.touch(trouble)
    m.run("update.sh", m.archive("2.0"), ok=False)
    assert m.current() == "1.0" and m.state() == "active"
    (m.root / trouble).unlink()
    m.run("update.sh", m.root / "in/ontagio-2.0.tar.gz")            # the same archive again
    assert m.current() == "2.0"


# --- rollback
def test_rollback(machine):
    m = machine.installed()
    m.run("update.sh", m.archive("2.0"))
    m.run("rollback.sh")
    assert m.current() == "1.0" and m.state() == "active" and "restore" not in m.calls()
    m.run("rollback.sh", "2.0")
    assert m.current() == "2.0"
    for bad in (["9.9"], ["../1.0"], ["--force"], ["1.0", "2.0"], ["2.0"], ["1.0", "--restore-database"], ["1.0", "--restore-database", "/etc/passwd"],
                ["1.0", "--restore-database", f"{m.backups}/../x.dump"], ["1.0", "--restore-database", f"{m.backups}/none.dump"]):
        m.run("rollback.sh", *bad, ok=False)
    assert m.current() == "2.0" and m.state() == "active"


def test_rollback_with_database_only_when_asked(machine):
    m = machine.installed()
    m.run("update.sh", m.archive("2.0", migrations=("0001_first.sql", "0002_more.sql")))
    before = m.calls()
    text = m.run("rollback.sh", ok=False)
    dump = next(m.backups.glob("*.dump"))
    assert "0002_more.sql" in text and str(dump) in text and "nothing was changed" in text
    assert m.calls() == before and m.current() == "2.0"
    m.touch("no-restore")
    m.run("rollback.sh", "--restore-database", dump, ok=False)
    assert m.current() == "2.0" and m.state() == "active"
    (m.root / "no-restore").unlink()
    m.run("rollback.sh", "--restore-database", dump)
    assert m.current() == "1.0" and m.db() == ["0001_first.sql"] and dump.exists()


# --- health check
def test_health(machine):
    m = machine.installed()
    m.run("health.sh")
    m.touch("mute")
    for _ in range(4):
        m.run("health.sh")
    assert "restart ontagio" not in m.calls()
    (m.root / "mute").unlink()
    m.run("health.sh")                                              # one good answer starts the count again
    m.touch("mute")
    for _ in range(4):
        m.run("health.sh")
    assert "restart ontagio" not in m.calls()
    lock = subprocess.Popen(["flock", str(m.opt / "deploy.lock"), "sh", "-c", "echo ready; read x"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        lock.stdout.readline()
        m.run("health.sh")                                          # a deployment is working
        assert "restart ontagio" not in m.calls()
    finally:
        lock.stdin.close()
        lock.stdout.close()
        lock.wait(5)
    m.run("health.sh")
    assert m.calls().count("restart ontagio") == 1
    (m.root / "state").write_text("inactive\n")
    for _ in range(6):
        m.run("health.sh")                                          # stopped on purpose
    assert m.calls().count("restart ontagio") == 1


# --- backups
def backup_env(m):
    return {"ONTAGIO_DATA": str(m.root / "var/lib/ontagio")}


def test_backup_rotation(machine):
    m = machine.installed()
    daily = m.backups / "daily"
    daily.mkdir(parents=True)
    old = [f"ontagio-202601{d:02}_023000.dump" for d in range(1, 21)]
    strange = ["ontagio-mine.dump", "ontagio-20200101_000000.dump.txt", "notes.txt", "x ontagio-20200101_000000.dump"]
    for name in old + strange:
        (daily / name).write_text("x")
    (m.backups / "ontagio-20200101_000000.dump").write_text("by hand")
    (daily / "ontagio-20190101_000000.dump").symlink_to(m.root / "db")
    m.touch("bad-dump")
    m.run("backup.sh", ok=False, **backup_env(m))
    assert all((daily / n).exists() for n in old)                   # a bad backup deletes nothing
    (m.root / "bad-dump").unlink()
    m.run("backup.sh", **backup_env(m))
    left = {f.name for f in daily.iterdir()}
    assert set(strange) < left and "ontagio-20190101_000000.dump" in left and (m.root / "db").exists()
    assert sorted(left & set(old)) == old[-13:] and (m.backups / "ontagio-20200101_000000.dump").exists()
    m.touch("mute")
    assert "does not answer" in m.run("backup.sh", ok=False, **backup_env(m))


def test_offsite(machine):
    m = machine.installed()
    assert "off" in m.run("offsite.sh")
    good = {"OFFSITE_RECIPIENT": "age1" + "q" * 58, "OFFSITE_TARGET": "u1@backup.invalid"}
    for bad in ({"OFFSITE_TARGET": ""}, {"OFFSITE_RECIPIENT": ""}, {"OFFSITE_TARGET": "-oProxyCommand=x@y"}, {"OFFSITE_RECIPIENT": "AGE-SECRET-KEY-1"}, {"OFFSITE_PORT": "x"}):
        m.run("offsite.sh", ok=False, **good | bad)
    m.run("backup.sh", **backup_env(m))
    assert "missing" in m.run("offsite.sh", ok=False, **good)
    for name in ("offsite_key", "offsite_key.known_hosts"):
        m.touch(f"etc/ontagio/{name}")
    m.run("offsite.sh", TMPDIR=str(m.root / "in"), **good)
    assert "StrictHostKeyChecking=yes" in m.calls() and ".dump.age.part" in m.calls()
    assert not list((m.root / "in").glob("tmp.*"))


# --- firewall
def test_firewall_rules(machine):
    m, settings = machine, machine.root / "etc/ontagio-server/server.env"
    text = m.run("firewall.sh", "show")
    assert "policy drop" in text and "ip saddr { 10.1.2.3 } tcp dport 22" in text and "ip6 saddr { fd00::/8 } tcp dport 22" in text
    assert "51820" not in text and "8443" not in text and len(re.findall("dport 22", text)) == 2
    settings.write_text("ADMIN_ADDRESSES=10.1.2.3\nWIREGUARD=yes\n")
    assert "udp dport 51820" in m.run("firewall.sh", "show")
    for bad in ("", "0.0.0.0/0", "::/0", "203.0.113.10", "10.0.0.1;drop", "home"):
        settings.write_text(f"ADMIN_ADDRESSES={bad}\n")
        assert "ADMIN_ADDRESSES" in m.run("firewall.sh", "try", ok=False)
    assert m.calls() == ""


def test_firewall_cannot_lock_out(machine):
    m, folder = machine, machine.root / "etc/ontagio-server"
    m.run("firewall.sh", "keep", ok=False)
    m.touch("bad-rules")
    m.run("firewall.sh", "try", ok=False)
    assert "nft -f" not in m.calls()
    (m.root / "bad-rules").unlink()
    m.run("firewall.sh", "try")
    assert m.calls().index("systemd-run") < m.calls().index("nft -f")   # the way back comes first
    m.run("firewall.sh", "undo")
    assert not (m.root / "table").exists() and not (folder / "firewall.nft").exists()
    m.run("firewall.sh", "try")
    m.run("firewall.sh", "keep")
    assert (folder / "firewall.nft").exists() and "enable ontagio-firewall.service" in m.calls()
    m.run("firewall.sh", "undo")                                        # a late timer changes nothing
    assert (m.root / "table").exists()
    m.run("firewall.sh", "try")
    m.run("firewall.sh", "undo")                                        # back to the kept rules
    assert (m.root / "table").exists() and m.calls().rstrip().endswith(str(folder / "firewall.nft"))


# --- stop
def test_stop(machine):
    """The program first, then PostgreSQL if it is still there."""
    m, data = machine, machine.root / "var/lib/ontagio"
    (data / "pg").mkdir(parents=True)
    (data / "pg/PG_VERSION").write_text("16\n")
    ctl = m.root / "fakes/pg_ctl"
    ctl.write_text(f'#!/bin/sh\necho "pg_ctl $1" >> {m.root}/calls\n')
    ctl.chmod(0o755)
    m.run("stop.sh", **backup_env(m))
    assert m.calls() == ""
    (data / "pg/postmaster.pid").write_text("1\n")
    # its own parent collects it, as systemd does on the server
    keeper = subprocess.Popen(["sh", "-c", "sleep 30 & echo $!; wait; read x"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    pid = keeper.stdout.readline().strip()
    try:
        m.run("stop.sh", MAINPID=pid, **backup_env(m))
        assert not Path(f"/proc/{pid}").exists()
    finally:
        keeper.communicate(timeout=35)
    assert m.calls().split("\n")[:2] == ["pg_ctl status", "pg_ctl stop"]


# --- the scripts with the real program: a later change there that the scripts do not know must fail here
def test_commands_match(machine):
    text = (SERVER / "ontagio.sh").read_text()
    usage = re.search(r'usage: ontagio (.*?)"', text)[1]
    named = {part.split()[0] for part in usage.split(" | ")}
    refused = set(re.search(r"(?m)^    ([a-z|-]+)\) die", text)[1].split("|"))
    assert named | refused == set(program.COMMANDS) and not named & refused
    source = Path(program.__file__).read_text()
    start, inside = unit("ontagio.service")["Service"]["ExecStart"], unit("ontagio-staff.service")["Service"]["ExecStart"]
    for option in {*re.findall(r"--[a-z-]+", f"{start} {inside} {usage}")}:
        assert f'p.add_argument("{option}"' in source
    port, inner = (re.search(r"--port (\d+)", s)[1] for s in (start, inside))
    for f, known in (("lib.sh", {port, inner}), ("Caddyfile", {port})):            # the proxy does not know the staff app until the owner says so
        assert set(re.findall(r"127\.0\.0\.1:(\d+)", re.sub(r"(?m)^#.*", "", (SERVER / f).read_text()))) == known
    for word in re.findall(r"`(?:\w+ && )?ontagio ([a-z][a-z0-9-]+)", (REPO / "docs/deploy.md").read_text()):
        assert word in named, word
    m = machine.installed()
    for bad in (["serve"], ["serve-staff"], ["stop"], ["restore", "x.dump"], ["import-sqlite", "x.db"], [], ["--demo"]):
        m.run("ontagio.sh", *bad, ok=False)
    assert "-m ontagio" not in m.calls()


@pytest.fixture
def real():
    """A Machine whose release is this repository and whose Python is the real one."""
    folder = Path(tempfile.mkdtemp(prefix="deploy-", dir=os.environ["ONTAGIO_TEST_CLUSTER"]))
    m = Machine(folder)
    stub = m.root / "fakes/release-python"
    stub.write_text(f'#!/bin/sh\necho "python $*" >> {m.root}/calls\n[ "$2" = ontagio ] || exit 0\nexec "{sys.executable}" "$@"\n')
    m.env |= {"ONTAGIO_PG_FAST": "1", "ONTAGIO_PG_BIN": str(Path(pg.Cluster(folder / "none").program("pg_restore")).parent)}
    file = m.root / "in/ontagio-1.0.tar.gz"
    with tarfile.open(file, "w:gz") as t:
        for name in ("server/ontagio", "server/migrations", "server/requirements.txt", "web/index.html", "web/watch.json", "deploy/server", "agent"):
            t.add(REPO / name, name, filter=lambda i: None if "__pycache__" in i.name else i)
    m.run("install.sh", file)
    yield m
    pid = m.root / "var/lib/ontagio/pg/postmaster.pid"
    left = pid.exists()
    if left:
        subprocess.run([f"{m.env['ONTAGIO_PG_BIN']}/pg_ctl", "stop", "-w", "-m", "immediate", "-D", str(pid.parent)], timeout=30)
    shutil.rmtree(folder)
    assert not left


def test_with_the_real_program(real):
    m, data = real, real.root / "var/lib/ontagio"
    password = "a long invented password"
    assert "Created" in m.run("ontagio.sh", "add-staff", text=f"boss@test.invalid\nBoss\nadmin\n{password}\n{password}\n")
    key = data / "server.key"
    assert key.stat().st_mode & 0o777 == 0o600
    settings = json.loads((m.root / "etc/ontagio/ontagio.local.json").read_text())
    assert settings["response"]["own_addresses"] and settings["database"]["super_password"]     # the program keeps what install.sh wrote
    m.run("ontagio.sh", "reset-2fa", text="boss@test.invalid\n")              # the first line of the sign-in log: from now on a wrong key is noticed
    assert "intact" in m.run("ontagio.sh", "check-log")
    assert "off" in m.run("ontagio.sh", "alert-operator", "backup_failed")

    # the names of the backups, for the nightly job, for update.sh and for rollback.sh
    subprocess.run([str(m.root / "fakes/systemctl"), "start", "ontagio"], check=True, timeout=5)
    m.run("backup.sh", ONTAGIO_DATA=str(data), ONTAGIO_CONFIG=str(m.root / "etc/ontagio/ontagio.local.json"))
    assert len(list((m.backups / "daily").glob("ontagio-*.dump"))) == 1 and not list(m.backups.glob("*.dump"))
    second = m.root / "in/ontagio-2.0.tar.gz"
    shutil.copy(m.root / "in/ontagio-1.0.tar.gz", second)
    m.run("update.sh", second)
    dump, = m.backups.glob("ontagio-*.dump")
    assert m.current() == "2.0" and str(dump) in (m.opt / "releases/2.0/.backup-before").read_text()
    m.run("rollback.sh", "--restore-database", dump)
    assert m.current() == "1.0" and m.state() == "active"

    # the names of the migrations are the names of the files that update.sh and rollback.sh compare
    assert pg.MIGRATIONS == REPO / "server/migrations"
    listing = subprocess.run([f"{m.env['ONTAGIO_PG_BIN']}/pg_restore", "-a", "-t", "schema_migrations", "-f", "-", str(dump)], capture_output=True, text=True, timeout=20).stdout
    assert re.findall(r"\t(\d{4}_\w+\.sql)\t", listing) == sorted(f.name for f in pg.MIGRATIONS.glob("*.sql"))

    # server.key: a restore without the right one changes nothing; the way out for a lost one
    before = key.read_bytes()
    key.unlink()
    assert "server.key" in m.run("ontagio.sh", "restore", dump, ok=False)
    key.write_bytes(b"x" * 32)
    key.chmod(0o600)
    m.run("ontagio.sh", "restore", dump, ok=False)
    assert "new-key" in m.run("ontagio.sh", "restore", dump, "--key-lost")
    assert "Nothing was changed" in m.run("ontagio.sh", "new-key", text="no\n", ok=False)
    m.run("ontagio.sh", "new-key", text="the key is lost\n")
    assert key.read_bytes() not in (before, b"x" * 32) and "intact" in m.run("ontagio.sh", "check-log")
    assert "Setup code" in m.run("ontagio.sh", "reset-2fa", text="boss@test.invalid\n")

    # step 14 of the guide reads the version of PostgreSQL in this line
    assert "starting PostgreSQL" in (data / "pg.log").read_text()
