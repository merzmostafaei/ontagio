#!/usr/bin/env python3
"""The laptop's end of the WireGuard tunnels. Runs as root (ontagio-tunnel.service), with the system's Python and no packages.

Ontagio itself has no rights over the network. It writes the tunnels that it wants into a file; this program reads that file as text from
a stranger: only a public key, an address inside our own network, a port and up to four addresses, all checked. Nothing in it can become
a command. It answers with a file that holds our public key and when each server was last heard. The private key never leaves root.

This side calls: the servers have a public address, the laptop has none, so no router needs an open port. PersistentKeepalive keeps the
way open. After sleep or in another network the next packet simply goes out again; if a server stays silent, its other addresses are tried."""
import ipaddress
import json
import os
import re
import stat
import subprocess
import sys
import time

DEVICE = "ontagio0"
KEY_FILE = "/etc/ontagio-tunnel/private.key"
WANTED = "/run/ontagio/tunnels.json"
STATE = "/run/ontagio-tunnel/state.json"
SIGN_IN = "/run/ontagio/tailscale"         # Ontagio makes this empty file when a person presses "Sign in to Tailscale"; only its age is read
LINK = re.compile(r"https://login\.tailscale\.com/[A-Za-z0-9/_-]{1,200}")
TAILSCALE = ("Running", "NeedsLogin", "NeedsMachineAuth", "Stopped", "Starting", "NoState")
NETWORK = ipaddress.ip_network("10.77.0.0/20")
OWN = NETWORK.network_address + 1
INGEST, WAZUH = 8092, (1514, 1515)
LOST = 180                  # seconds without a handshake: try the next address, and give up an old network path
KEY = re.compile(r"[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=")
RULES = f"""table inet ontagio_laptop
delete table inet ontagio_laptop
table inet ontagio_laptop {{
  chain input {{
    type filter hook input priority -10; policy accept;
    iifname "{DEVICE}" ip saddr != {NETWORK} drop
    iifname "{DEVICE}" ct state established,related accept
    iifname "{DEVICE}" ip daddr {OWN} tcp dport {{ {INGEST}, {WAZUH[0]}, {WAZUH[1]} }} accept
    iifname "{DEVICE}" drop
    ip daddr {OWN} iifname != {{ "lo", "{DEVICE}" }} drop
  }}
  chain forward {{
    type filter hook forward priority -10; policy accept;
    iifname "{DEVICE}" ct status dnat ct original proto-dst {{ {WAZUH[0]}, {WAZUH[1]} }} accept
    iifname "{DEVICE}" drop
    oifname "{DEVICE}" ct state established,related accept
    oifname "{DEVICE}" drop
  }}
}}
"""


def run(*cmd, text=None, check=True):
    done = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=30)
    if check and done.returncode:
        raise OSError(f"{cmd[0]}: {done.stderr.strip()[:200]}")
    return done.stdout.strip() if check else done.returncode == 0


def say(text):
    print(text, file=sys.stderr, flush=True)


def clean(text):
    """{public key: (address, port, [endpoints])} from the file of the app. ValueError if the file as a whole is not ours."""
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("network") != str(NETWORK) or not isinstance(data.get("peers"), list):
        raise ValueError("another network, or not a list")
    out, used = {}, set()
    for p in data["peers"][:4096]:
        try:
            key, address, port = p["public_key"], ipaddress.ip_address(p["address"]), p["port"]
            ends = [ipaddress.ip_address(e) for e in p["endpoints"][:4]]
        except (KeyError, TypeError, ValueError):
            continue
        if not isinstance(key, str) or not KEY.fullmatch(key) or key in out or type(port) is not int or not 0 < port < 65536:
            continue
        if address not in NETWORK or address in (OWN, NETWORK.network_address, NETWORK.broadcast_address) or address in used:
            continue
        ends = [str(e) for e in ends if not (e.is_loopback or e.is_multicast or e.is_unspecified or e.is_link_local or e in NETWORK)]
        used.add(address)
        out[key] = (str(address), port, ends)
    return out


def read_wanted(path=WANTED):
    """The text, or None if there is no file now (Ontagio is starting): then everything stays as it is."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_size > 2 * 1024 * 1024:
        os.close(fd)
        return None
    with os.fdopen(fd, "rb") as f:
        return f.read(2 * 1024 * 1024).decode("utf-8", "replace")


def private_key():
    if not os.path.exists(KEY_FILE):
        os.makedirs(os.path.dirname(KEY_FILE), mode=0o700, exist_ok=True)
        fd = os.open(KEY_FILE + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(run("wg", "genkey") + "\n")
        os.replace(KEY_FILE + ".new", KEY_FILE)
    return KEY_FILE


def device():
    """Makes our interface if it is not there. Without the kernel's WireGuard, wireguard-go does the same if it is installed."""
    if not run("ip", "link", "show", DEVICE, check=False):
        if not run("ip", "link", "add", DEVICE, "type", "wireguard", check=False):
            run("wireguard-go", DEVICE)
    run("wg", "set", DEVICE, "private-key", private_key())
    run("ip", "address", "replace", f"{OWN}/{NETWORK.prefixlen}", "dev", DEVICE)
    run("ip", "link", "set", DEVICE, "mtu", "1200", "up")                # it must also fit inside Tailscale, which carries 1280
    run("nft", "-f", "-", text=RULES)


def peers():
    """{public key: (allowed address, seconds of the last handshake or 0)} as WireGuard has them."""
    out = {}
    for line in run("wg", "show", DEVICE, "dump").splitlines()[1:]:
        f = line.split("\t")
        out[f[0]] = (f[3].removesuffix("/32"), int(f[4]))
    return out


def end(address, port):
    return f"[{address}]:{port}" if ":" in address else f"{address}:{port}"


class Tailscale:
    """Is this computer signed in to Tailscale? And its sign-in, when a person asked for it in Ontagio: the link of Tailscale's own page goes
    to the browser, and the person signs in there. Ontagio sees no password and no token."""
    def __init__(self):
        self.view, self.looked, self.asked, self.up = {"state": "none"}, 0, 0, None

    def round(self, now):
        try:
            st = os.lstat(SIGN_IN)
            asked = st.st_mtime if stat.S_ISREG(st.st_mode) and 0 <= now - st.st_mtime < 600 else 0
        except OSError:
            asked = 0
        signing = self.up is not None and self.up.poll() is None
        if not signing and asked == self.asked and now - self.looked < 30:
            return self.view
        self.looked = now
        try:
            said = json.loads(subprocess.run(("tailscale", "status", "--json", "--peers=false"), capture_output=True, text=True, timeout=10).stdout)
            state, link = said.get("BackendState"), said.get("AuthURL")
            self.view = {"state": state if state in TAILSCALE else "other"}
            if signing and state == "NeedsLogin" and isinstance(link, str) and LINK.fullmatch(link):
                self.view["link"] = link
            if asked and asked != self.asked and not signing and state in ("NeedsLogin", "Stopped"):
                self.up = subprocess.Popen(("tailscale", "up", "--accept-dns=false", "--timeout=10m"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.asked = asked
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            self.view = {"state": "none"}
        return self.view


class Tunnels:
    def __init__(self):
        self.wanted, self.tried = {}, {}                    # tried: public key -> (which address, since when, port and addresses)
        self.path = None                                    # our own addresses and way out, as they were

    def round(self, now):
        text = read_wanted()
        if text is not None:
            try:
                self.wanted = clean(text)
            except ValueError as exc:
                say(f"the list of tunnels was not used: {exc}")
        # Another wifi, or awake again: WireGuard may still send from the address that we had. Naming the server again makes it look anew.
        path = "\n".join(sorted(x for x in run("ip", "-o", "address", "show", "up").splitlines() if DEVICE not in x and " lo " not in x and "temporary" not in x))
        path = re.sub(r"\\.*|valid_lft.*", "", path) + run("ip", "-o", "route", "show", "default")
        moved, self.path = self.path not in (None, path), path
        have = peers()
        for key in have.keys() - self.wanted.keys() if text is not None else ():
            run("wg", "set", DEVICE, "peer", key, "remove")
            self.tried.pop(key, None)
        # First take away, then give: an address belongs to one key only.
        for key, (address, port, ends) in self.wanted.items():
            known, last = have.get(key, ("", 0))
            n, since, before = self.tried.get(key, (0, 0, None))
            new = before != (port, ends) or known != address
            if not new and (not ends or not moved and now - max(last, since) < (LOST if last else 25)):
                continue
            n = 0 if new else n if moved else (n + 1) % len(ends)
            if new and before and key in have:              # connected anew there: the old session is dead, and WireGuard would notice it only after minutes
                run("wg", "set", DEVICE, "peer", key, "remove")
            more = ["endpoint", end(ends[n], port)] if ends else []
            run("wg", "set", DEVICE, "peer", key, "allowed-ips", address + "/32", "persistent-keepalive", "25", *more)
            self.tried[key] = (n, now, (port, ends))
        return {k: last for k, (_, last) in peers().items() if last}

    @staticmethod
    def write(state):
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE + ".new", "w") as f:
            json.dump(state, f)
        os.chmod(STATE + ".new", 0o644)
        os.replace(STATE + ".new", STATE)


def main():
    if sys.argv[1:] == ["down"]:
        run("nft", "delete", "table", "inet", "ontagio_laptop", check=False)
        run("ip", "link", "delete", DEVICE, check=False)
        return
    os.umask(0o022)
    t, tailscale, problem = Tunnels(), Tailscale(), None
    while True:
        try:
            device()                                        # cheap, and brings back what something else took away
            t.write({"now": int(time.time()), "key": run("wg", "show", DEVICE, "public-key"), "peers": t.round(time.time()), "tailscale": tailscale.round(time.time())})
            problem = None
        except (OSError, subprocess.SubprocessError) as exc:
            if str(exc) != problem:
                problem = str(exc)
                say(f"trying again: {problem}")
        time.sleep(4)


if __name__ == "__main__":
    main()
