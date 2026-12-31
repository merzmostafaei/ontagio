"""Devices in other networks, with the kernel's real WireGuard. Started by test_real_tunnel.py inside private Linux namespaces: nothing of this
computer's own network is touched, no root is needed, and nothing goes out.

      laptop 192.168.1.2 -- home router (NAT) --+
                                             "internet" -- rented server 198.51.100.7
      office 10.20.0.5 -- office router (NAT) --+

Real: Ontagio as a program of its own without network rights, its database, sign-in, deploy/laptop/tunnel.py with its firewall, NAT, the code, the call,
the agent, wg-quick with the file that install.sh writes, a password attack that becomes a ticket.
Stand-ins: the internet is one computer, and in place of Tailscale there is a second WireGuard network with its kind of addresses and packet size."""
import contextlib
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TMP = Path(sys.argv[1])
PW = "a long password 1"
OWN = "10.77.0.1"
RUNNING, T0 = [], time.monotonic()


def sh(text, ns=None, check=True, **kw):
    cmd = ["sh", "-ec", text]
    r = subprocess.run(["ip", "netns", "exec", ns, *cmd] if ns else cmd, capture_output=True, text=True, timeout=60, **kw)
    if check and r.returncode:
        raise SystemExit(f"{ns or 'laptop'}: {text}\n{r.stdout}{r.stderr}")
    return r.stdout.strip() if check else r.returncode == 0


def start(cmd, ns=None, log="log", **kw):
    p = subprocess.Popen(["ip", "netns", "exec", ns, *cmd] if ns else cmd, stdout=open(TMP / log, "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kw)
    RUNNING.append(p)
    return p


def ok(what, good, more=""):
    print(f"{'ok  ' if good else 'FAIL'} {time.monotonic() - T0:5.1f}s  {what}{'' if good else '   ' + str(more)[:600]}", flush=True)
    if not good:
        for ns in (None, "vps", "desk"):
            print(sh("wg show; ip -br address; ip route", ns))
        raise SystemExit(1)


def until(what, f, seconds=40):
    end, r = time.monotonic() + seconds, None
    while time.monotonic() < end:
        r = f()
        if r:
            break
        time.sleep(.5)
    ok(what, r, r)
    return r


# --- the networks
def wire(a, a_dev, a_ip, b, b_dev, b_ip):
    """A cable between two computers. None: the laptop, where this program runs."""
    sh("ip link add one type veth peer name two")
    for ns, raw, dev, ip in ((a, "one", a_dev, a_ip), (b, "two", b_dev, b_ip)):
        sh(f"ip link set {raw} netns {ns} name {dev}" if ns else f"ip link set {raw} name {dev}")
        sh(f"ip addr add {ip} dev {dev}; ip link set {dev} up", ns)


def networks():
    sh("mount -t tmpfs none /run; mkdir -p /run/netns; ip link set lo up")
    for ns in ("net", "home", "office", "vps", "desk"):
        sh(f"ip netns add {ns}")
        sh("ip link set lo up; sysctl -qw net.ipv4.ip_forward=1" if ns in ("net", "home", "office") else "ip link set lo up", ns)
    wire(None, "eth0", "192.168.1.2/24", "home", "lan", "192.168.1.1/24")
    wire("home", "wan", "203.0.113.10/24", "net", "n1", "203.0.113.1/24")
    wire("vps", "eth0", "198.51.100.7/24", "net", "n2", "198.51.100.1/24")
    wire("office", "wan", "192.0.2.20/24", "net", "n3", "192.0.2.1/24")
    wire("desk", "eth0", "10.20.0.5/24", "office", "lan", "10.20.0.1/24")
    for ns, via in ((None, "192.168.1.1"), ("home", "203.0.113.1"), ("vps", "198.51.100.1"), ("office", "192.0.2.1"), ("desk", "10.20.0.1")):
        sh(f"ip route add default via {via}", ns)
    sh("""nft 'table ip t { chain f { type filter hook forward priority 0; ip saddr { 10.0.0.0/8, 192.168.0.0/16 } drop; ip daddr { 10.0.0.0/8, 192.168.0.0/16 } drop; }; }'""", "net")
    for ns in ("home", "office"):           # as a router at home: out is translated, nothing new comes in
        sh("""nft 'table ip t { chain n { type nat hook postrouting priority 100; oifname "wan" masquerade; }; chain f { type filter hook forward priority 0; iifname "wan" ct state != { established, related } drop; }; }'""", ns)


def overlay():
    """In place of Tailscale: addresses 100.64.x, packets of 1280, and both computers reach a relay on the internet."""
    keys = {}
    for who in ("relay", "laptop", "desk"):
        private = sh("wg genkey")
        (TMP / f"ts-{who}").write_text(private + "\n")
        keys[who] = sh("wg pubkey", input=private)
    sh(f"ip link add ts0 type wireguard; wg set ts0 private-key {TMP}/ts-relay listen-port 41641 peer {keys['laptop']} allowed-ips 100.64.0.1 peer {keys['desk']} allowed-ips 100.64.0.2; "
       "ip addr add 100.64.0.9/24 dev ts0; ip link set ts0 mtu 1280 up", "net")
    for who, ns, ip in (("laptop", None, "100.64.0.1"), ("desk", "desk", "100.64.0.2")):
        sh(f"ip link add ts0 type wireguard; wg set ts0 private-key {TMP}/ts-{who} peer {keys['relay']} allowed-ips 100.64.0.0/24 persistent-keepalive 25 endpoint 203.0.113.1:41641; "
           f"ip addr add {ip}/24 dev ts0; ip link set ts0 mtu 1280 up", ns)


# --- Ontagio on the laptop
APP = ["unshare", "-U", "--map-user=1000", "--map-group=1000", sys.executable, "-B", "-m", "ontagio"]          # an ordinary user, without rights over the network


def ontagio():
    for d in ("data", "run", "state", "mail"):
        (TMP / d).mkdir(exist_ok=True)
    conf = TMP / "conf.json"
    conf.write_text(json.dumps({"services": {"tunnel": True, "wanted": str(TMP / "run/tunnels.json"), "state": str(TMP / "state/state.json")}, "billing": {"mode": "off"}}))
    conf.chmod(0o600)
    env = {**os.environ, "ONTAGIO_CONFIG": str(conf), "ONTAGIO_DATA": str(TMP / "data"), "ONTAGIO_NO_DOWNLOADS": "1", "ONTAGIO_PG_FAST": "1"}
    at = {"env": env, "cwd": ROOT / "server", "start_new_session": True}
    r = subprocess.run([*APP, "add-user"], input=f"One\na@one.test\nA\n{PW}\n{PW}\n", capture_output=True, text=True, timeout=60, **at)
    ok("an account is made with the local command", r.returncode == 0, r.stdout + r.stderr)
    # the tunnel service, as root, only with its files in our own folder
    start([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); import tunnel as t; d = sys.argv.pop(1); "
           "t.KEY_FILE, t.WANTED, t.STATE, t.SIGN_IN = d + '/tunnel-key', d + '/run/tunnels.json', d + '/state/state.json', d + '/run/tailscale'; t.read_wanted.__defaults__ = (t.WANTED,); t.main()",
           str(ROOT / "deploy/laptop"), str(TMP)], log="tunnel.log")
    start([*APP, "serve", "--port", "8090"], log="serve.log", **at)


JAR = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def api(path, **body):
    q = urllib.request.Request("http://127.0.0.1:8090/api/" + path, json.dumps(body).encode() if body else None,
                               {"X-Ontagio": "1", "Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/140.0 Safari/537.36"})
    try:
        with JAR.open(q, timeout=10) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        return {"status": exc.code, "body": exc.read().decode()[:300]}
    except OSError:
        return None


def sign_in():
    until("Ontagio runs", lambda: JAR.open("http://127.0.0.1:8090/healthz", timeout=2).status == 200 if sh("ss -ltnH 'sport = 8090' | grep -q .", check=False) else None)
    r = api("login", email="a@one.test", password=PW)
    letter = until("the sign-in letter is there", lambda: next((x for f in (TMP / "data/mail").rglob("*") if f.is_file() for x in re.findall(r"/link#(\S+)", f.read_text())), None))
    api("link/answer", token=letter, answer="yes", number=r["number"])
    ok("signed in", api("login/status", now=1) == {"signed_in": True})


def service(n):
    return api("state")["services"]["each"].get(str(n), {})


# --- a device
class Device:
    def __init__(self, ns):
        self.ns, self.dir, self.n, self.agent = ns, TMP / ns, None, None
        for d in ("settings", "wg", "agent"):
            (self.dir / d).mkdir(parents=True)
        (self.dir / "auth.log").write_text("")
        self.key = sh(f"umask 077; wg genkey > {self.dir}/settings/tunnel.key; wg pubkey < {self.dir}/settings/tunnel.key")

    def run(self, *args, **kw):
        return subprocess.run(["ip", "netns", "exec", self.ns, sys.executable, "-B", str(ROOT / "agent/ontagio_agent.py"), *map(str, args)], capture_output=True, text=True, timeout=30, **kw)

    def show_code(self, address):
        out, log = self.dir / "call", f"{self.ns}-code.log"
        out.unlink(missing_ok=True)
        self.waiting = start([sys.executable, "-u", "-B", str(ROOT / "agent/ontagio_agent.py"), "code", "51820", self.key, address, str(self.n or ""), str(out)], self.ns, log)
        for _ in range(100):
            found = re.search(r"ontagio2~\S+", (TMP / log).read_text())
            if found:
                return found.group()
            time.sleep(.1)
        ok("the device shows a code", False, (TMP / log).read_text())

    def tunnel(self):
        """What install.sh does after the call: its own function writes the file, and wg-quick opens the tunnel."""
        code = (ROOT / "agent/install.sh").read_text()
        write = re.search(r"^write_tunnel\(\) \{\n.*?^\}\n", code, re.M | re.S).group()
        (self.dir / "w.sh").write_text(f"""set -e
SETTINGS={self.dir}/settings WG={self.dir}/wg TUNNEL=ontagio PORT=51820 MAC= WG_TOOL=wg
have() {{ command -v "$1" > /dev/null 2>&1; }}
note() {{ echo "$1" >> $SETTINGS/installed; }}
noted() {{ grep -qx "$1" $SETTINGS/installed; }}
. {self.dir}/call
{write}
[ ! -e /sys/class/net/ontagio ] || wg-quick down $WG/ontagio.conf
write_tunnel
wg-quick up $WG/ontagio.conf
""")
        sh(f"sh {self.dir}/w.sh", self.ns)

    def connect(self):
        call = dict(re.findall(r"^(\w+)='(.*)'$", (self.dir / "call").read_text(), re.M))
        c = self.dir / "agent/agent.json"
        old = json.loads(c.read_text()) if c.exists() else {}
        c.write_text(json.dumps({"every_seconds": 5, "services": [], "destinations": [], "logs": [{"file": str(self.dir / "auth.log"), "parser": "ssh", "service": "ssh"}], **old, "url": call["URL"], "bind": call["MY_IP"]}))
        until(f"{self.ns}: the tunnel is open", lambda: sh(f"wg show ontagio latest-handshakes | awk '{{exit !$2}}'", self.ns, check=False))
        said = self.run("enroll", c, input=call["TOKEN"] + "\n")
        ok(f"{self.ns}: the agent signs in through the tunnel", said.returncode == 0, said.stdout + said.stderr)
        if not self.agent:
            self.agent = start([sys.executable, "-B", str(ROOT / "agent/ontagio_agent.py"), "run", str(c)], self.ns, f"{self.ns}-agent.log")
        r = self.run("test", c)
        ok(f"{self.ns}: {r.stdout.strip() or 'test event'}", r.returncode == 0, r.stderr)
        until(f"{self.ns}: Ontagio shows it as connected", lambda: service(self.n).get("step") == "connected")

    def join(self, address):
        text = self.show_code(address)
        r = api("services/device", code=text)
        ok(f"{self.ns}: the code is accepted", "id" in r, r)
        ok(f"{self.ns}: it is the same service as before", self.n in (None, r["id"]), r)
        self.n = r["id"]

    def attack(self, ip):
        with open(self.dir / "auth.log", "a") as f:
            for i in range(12):
                f.write(f"{time.strftime('%b %e %H:%M:%S')} {self.ns} sshd[{4000 + i}]: Failed password for root from {ip} port {50000 + i} ssh2\n")
        until(f"{self.ns}: a password attack there is a ticket here", lambda: any(ip in json.dumps(t) for t in api("state")["tickets"]))


PROBE = """import socket, sys
from concurrent.futures import ThreadPoolExecutor
def opens(p):
    try:
        socket.create_connection((sys.argv[1], int(p)), 2).close()
        return p
    except OSError:
        return ""
print(*filter(None, ThreadPoolExecutor(16).map(opens, sys.argv[2:])))"""


def opens(ns, ip, *ports):
    """Which of these TCP ports take a connection?"""
    cmd = [sys.executable, "-c", PROBE, ip, *map(str, ports)]
    r = subprocess.run(["ip", "netns", "exec", ns, *cmd] if ns else cmd, capture_output=True, text=True, timeout=30, check=True)
    return [int(p) for p in r.stdout.split()]


def closed():
    ports = sh("ss -ltnH | awk '{print $4}' | sort -u").split()
    ok(f"Ontagio listens only on this computer and inside the tunnel: {' '.join(ports)}", ports and all(p.startswith(("127.0.0.1:", "[::1]:", OWN + ":")) for p in ports))
    ok("the entrance inside the tunnel opens for the device", opens("vps", OWN, 8092))
    for ns, ip in (("vps", OWN), ("home", "192.168.1.2"), ("home", OWN), ("net", "203.0.113.10"), ("office", "203.0.113.10")):
        if (ns, ip) == ("home", OWN):
            sh(f"ip route add {OWN}/32 via 192.168.1.2", "home")
        found = [p for p in opens(ns, ip, 22, 80, 443, 1514, 1515, 5432, 8025, 8090, 8091, 8092) if (ns, p) != ("vps", 8092)]
        ok(f"from {ns} to {ip}: nothing{' else' if (ns, ip) == ('vps', OWN) else ''} opens", not found, found)
    for path in ("", "api/state", "api/login", "static/app.js"):
        said = sh(f"{sys.executable} -c 'import http.client as h; c = h.HTTPConnection(\"{OWN}\", 8092, timeout=5); c.request(\"GET\", \"/{path}\"); print(c.getresponse().status)'", "vps")
        ok(f"the entrance inside the tunnel has no dashboard: /{path} is {said}", said == "404", said)
    start([sys.executable, "-m", "http.server", "8000", "--bind", "0.0.0.0"], "vps", "web.log")
    time.sleep(1)
    ok("Ontagio cannot open a connection to the device through the tunnel either", opens("net", "198.51.100.7", 8000) and not opens(None, sh(f"wg show ontagio0 allowed-ips | grep '{vps.key}' | cut -f2 | cut -d/ -f1"), 8000))


networks()
try:
    ontagio()
    sign_in()
    until("the laptop's end of the tunnel is ready", lambda: api("state")["services"]["ready"])

    vps = Device("vps")
    ok("the laptop has no open way in: the server cannot reach it", not sh("ping -c1 -W1 192.168.1.2 > /dev/null", "vps", check=False))
    vps.join("198.51.100.7")
    until("vps: Ontagio called it through the home router", lambda: (vps.dir / "call").exists() and vps.waiting.poll() == 0)
    vps.tunnel()
    vps.connect()
    vps.attack("203.0.113.77")
    closed()

    sh("ip addr del 192.168.1.2/24 dev eth0; ip addr add 192.168.1.77/24 dev eth0; ip route add default via 192.168.1.1")
    vps.attack("203.0.113.78")
    ok("the laptop got another address and the server is still connected", True)

    sh("ip addr del 198.51.100.7/24 dev eth0; ip addr add 198.51.100.8/24 dev eth0; ip route add default via 198.51.100.1; wg-quick down " + str(vps.dir / "wg/ontagio.conf"), "vps")
    vps.join("198.51.100.8")
    until("vps: with another IP address and a new code, Ontagio called it again", lambda: (vps.dir / "call").exists() and vps.waiting.poll() == 0)
    vps.tunnel()
    vps.connect()
    vps.attack("203.0.113.79")

    desk = Device("desk")
    desk.join("10.20.0.5")
    time.sleep(9)
    ok("desk: behind another router and without Tailscale it is NOT reached, as the guide says", desk.waiting.poll() is None)
    desk.waiting.terminate()
    overlay()
    desk.join("100.64.0.2,10.20.0.5")
    until("desk: over the stand-in for Tailscale Ontagio called it", lambda: (desk.dir / "call").exists() and desk.waiting.poll() == 0)
    desk.tunnel()
    desk.connect()
    desk.attack("203.0.113.80")
    size = int(sh(f"{sys.executable} -c 'import http.client as h; c = h.HTTPConnection(\"{OWN}\", 8092, timeout=8); c.request(\"GET\", \"/agent/bundle\"); print(len(c.getresponse().read()))'", "desk"))
    ok(f"a tunnel inside a tunnel carries large packets too: the agent program, {size} bytes, arrived", size > 20000)
    print("DONE", flush=True)
finally:
    for p in reversed(RUNNING):
        with contextlib.suppress(OSError):
            p.terminate()
    for p in RUNNING:
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(12)
