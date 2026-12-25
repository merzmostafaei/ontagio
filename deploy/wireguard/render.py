#!/usr/bin/env python3
"""Fills the WireGuard templates. Python 3.9+, no packages.

    python3 render.py clients.json OUT server          writes OUT/server.conf
    python3 render.py clients.json OUT client NAME     writes OUT/client-NAME.conf

Each side reads only the key files it needs, so a private key never has to leave its own machine.
It makes no keys, prints no keys, and does not touch the network. Paths in clients.json are relative to that file.
"""
import base64
import binascii
import ipaddress
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
ENDPOINT = re.compile(r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\]):([0-9]{1,5})")
REPEAT = "# --- the part below is repeated for each client ---\n"


class Refused(ValueError):
    """The input is wrong; nothing was written. The text never contains a key."""


def check_port(value):
    if type(value) is not int or not 1 <= value <= 65535:
        raise Refused("a port must be a number from 1 to 65535")
    return value


def check_address(value, network):
    """One IPv4 host address inside the tunnel network, without a mask."""
    try:
        address = ipaddress.IPv4Address(value if isinstance(value, str) else "")
    except ValueError:
        raise Refused(f"not an IPv4 address: {value!r}") from None
    if address not in network or address in (network.network_address, network.broadcast_address):
        raise Refused(f"{address} is not a host address in {network}")
    return address


def load(path):
    """Reads and checks everything in the JSON except the key files."""
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        network = ipaddress.IPv4Network(config["network"])
        server, clients = config["server"], config["clients"]
        check_port(server["listen_port"])
        endpoint = ENDPOINT.fullmatch(server["endpoint"])
        if not endpoint:
            raise Refused("endpoint must be host:port")
        check_port(int(endpoint[1]))
        names, addresses = set(), {check_address(server["address"], network)}
        for c in clients:
            if not isinstance(c["name"], str) or not NAME.fullmatch(c["name"]):
                raise Refused(f"bad client name {c['name']!r}: use a-z, 0-9 and -, at most 40")
            if c["name"] in names:
                raise Refused(f"client name used twice: {c['name']}")
            address = check_address(c["address"], network)
            if address in addresses:
                raise Refused(f"address used twice: {address}")
            names.add(c["name"])
            addresses.add(address)
    except KeyError as exc:
        raise Refused(f"missing in the JSON file: {exc.args[0]}") from None
    except (TypeError, AttributeError):
        raise Refused("the JSON file does not have the shape of clients.example.json") from None
    return config


class Keys:
    """Reads key files and refuses the same key in two places."""

    def __init__(self, folder):
        self.folder, self.seen = folder, {}

    def read(self, entry, field):
        if not isinstance(entry.get(field), str):
            raise Refused(f"missing in the JSON file: {field}")
        path = self.folder / entry[field]
        try:
            text = path.read_text(encoding="ascii").strip()
            raw = base64.b64decode(text, validate=True)
        except (UnicodeDecodeError, binascii.Error):
            raise Refused(f"not a WireGuard key: {path}") from None
        if len(raw) != 32 or not any(raw) or base64.b64encode(raw).decode() != text:
            raise Refused(f"not a WireGuard key: {path}")
        if raw in self.seen:
            raise Refused(f"the same key is in {self.seen[raw]} and {path}")
        self.seen[raw] = path
        return text


def fill(template, values):
    """Replaces every {{NAME}}. The template and the values must match exactly."""
    wanted = set(re.findall(r"\{\{(.*?)\}\}", template))
    if wanted != set(values):
        raise Refused(f"template and values differ: {', '.join(sorted(wanted ^ set(values)))}")
    return re.sub(r"\{\{(.*?)\}\}", lambda m: str(values[m[1]]), template)


def server_conf(config, keys, templates=HERE):
    head, mark, peer = (templates / "server.conf.template").read_text(encoding="utf-8").partition(REPEAT)
    if not mark:
        raise Refused("server.conf.template has lost its 'repeated for each client' line")
    server = config["server"]
    # The server's own address carries the network mask, so a new client needs no new route (see README).
    mask = config["network"].split("/")[1]
    out = fill(head, {"SERVER_ADDRESS": f"{server['address']}/{mask}", "LISTEN_PORT": server["listen_port"],
                      "SERVER_PRIVATE_KEY": keys.read(server, "private_key_file")})
    for c in config["clients"]:
        out += fill(peer, {"CLIENT_NAME": c["name"], "CLIENT_ADDRESS": c["address"] + "/32",
                           "CLIENT_PUBLIC_KEY": keys.read(c, "public_key_file"),
                           "PRESHARED_KEY": keys.read(c, "preshared_key_file")})
    return out


def client_conf(config, name, keys, templates=HERE):
    client = next((c for c in config["clients"] if c["name"] == name), None)
    if not client:
        raise Refused(f"no client with the name {name!r}")
    server = config["server"]
    return fill((templates / "client.conf.template").read_text(encoding="utf-8"), {
        "CLIENT_NAME": name, "CLIENT_ADDRESS": client["address"] + "/32", "SERVER_ADDRESS": server["address"] + "/32",
        "ENDPOINT": server["endpoint"], "CLIENT_PRIVATE_KEY": keys.read(client, "private_key_file"),
        "SERVER_PUBLIC_KEY": keys.read(server, "public_key_file"), "PRESHARED_KEY": keys.read(client, "preshared_key_file")})


def write(folder, name, text):
    """Writes one file with mode 0600, whole or not at all, never inside a git repository."""
    folder = Path(folder).resolve()
    if any((p / ".git").exists() for p in (folder, *folder.parents)):
        raise Refused(f"{folder} is inside a git repository; choose a folder outside it")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder)          # mode 0600 from the start
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, folder / name)
    except BaseException:
        os.unlink(tmp)
        raise
    return folder / name


def main(args):
    if not (len(args) == 3 and args[2] == "server" or len(args) == 4 and args[2] == "client"):
        sys.exit(__doc__)
    try:
        config, keys = load(args[0]), Keys(Path(args[0]).resolve().parent)
        if args[2] == "server":
            path = write(args[1], "server.conf", server_conf(config, keys))
        else:
            path = write(args[1], f"client-{args[3]}.conf", client_conf(config, args[3], keys))
    except (OSError, ValueError) as exc:
        sys.exit(f"refused: {exc}")
    print(f"written: {path}")


if __name__ == "__main__":
    main(sys.argv[1:])
