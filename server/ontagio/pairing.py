"""One code connects a device. The device shows it (agent/install.sh); it holds the device's public tunnel key, where it is, and a one-time secret.
Ontagio calls the device: one UDP message on the port that the tunnel will use, signed with that secret, again and again until the device answers.
The message carries only public things (our tunnel key, two addresses, a number). The other half of this is in agent/ontagio_agent.py."""
import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import re
import socket

from .errors import Refused

CALL = b"ontagio2"
PORTS = range(51820, 51840)         # what the installer uses. Nobody can make Ontagio send to another port with a code
EVERY = 4                           # seconds between two calls
WG_KEY = re.compile(r"[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=")


def read(text, own):
    """{key, port, secret, ends, name, version, kept} of a code. `own`: our network inside the tunnel, where no device can be."""
    text = re.sub(r"\s+", "", text) if isinstance(text, str) and len(text) < 3000 else ""          # a terminal may have broken the line
    found = re.search(r"ontagio2(?:~[^~]*){7}~[0-9a-f]{8}", text)
    if not found:
        raise Refused("bad_device_code")
    body, _, check = found.group().rpartition("~")
    _, key, port, secret, ends, name, version, kept = body.split("~")
    if (hashlib.sha256(body.encode()).hexdigest()[:8] != check or not WG_KEY.fullmatch(key) or not re.fullmatch(r"[0-9]{5}", port) or int(port) not in PORTS
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", secret) or not re.fullmatch(r"[A-Za-z0-9._-]{1,60}", name) or not re.fullmatch(r"[0-9.]{1,20}", version) or not re.fullmatch(r"[0-9,]{0,200}", kept)):
        raise Refused("bad_device_code")
    good = []
    for a in ends.split(",")[:4]:
        try:
            a = ipaddress.ip_address(a)
        except ValueError:
            continue
        if not (a.is_loopback or a.is_unspecified or a.is_multicast or a.is_link_local or a in own):
            good.append(str(a))
    return {"key": key, "port": int(port), "secret": base64.urlsafe_b64decode(secret + "="), "ends": good, "name": name, "version": version,
            "kept": [int(n) for n in kept.split(",") if n and len(n) < 16]}


def sign(secret, what, body=b""):
    return hmac.new(secret, what + body, hashlib.sha256).digest()


def token(secret):
    return "once_" + base64.urlsafe_b64encode(sign(secret, b"token")).decode().rstrip("=")


def knock(secret, **facts):
    """The call and the only answer that counts, as text for the database."""
    body = json.dumps(facts, separators=(",", ":")).encode()
    call = CALL + body + sign(secret, b"call", body)
    return " ".join(base64.b64encode(x).decode() for x in (call, CALL + sign(secret, b"heard", call)))


class Caller:
    """Sends the calls that wait, and tells `heard(knock, address)` which address was right."""
    def __init__(self, heard):
        self.heard, self.waiting, self.done, self.task, self.sockets = heard, {}, set(), None, {}

    def want(self, found):
        """found: [(knock, port, [addresses])], all that wait now."""
        self.done &= {k for k, *_ in found}
        self.waiting = {base64.b64decode(k.split(" ")[1]): (k, base64.b64decode(k.split(" ")[0]), port, ends) for k, port, ends in found if k not in self.done}
        if self.waiting and (not self.task or self.task.done()):
            self.task = asyncio.create_task(self.run())

    async def run(self):
        loop = asyncio.get_running_loop()
        try:
            for family in (socket.AF_INET, socket.AF_INET6):
                try:
                    s = self.sockets[family] = socket.socket(family, socket.SOCK_DGRAM)
                    s.setblocking(False)
                    loop.add_reader(s, self.listen, s)
                except OSError:
                    self.sockets.pop(family, None)          # a computer without IPv6
            while self.waiting:
                for _, call, port, ends in list(self.waiting.values()):
                    for a in ends:
                        s = self.sockets.get(socket.AF_INET6 if ":" in a else socket.AF_INET)
                        try:
                            s and s.sendto(call, (a, port))
                        except OSError:
                            pass                            # no way to that address from here; another one may work
                await asyncio.sleep(EVERY)
        finally:
            for s in self.sockets.values():
                loop.remove_reader(s)
                s.close()
            self.sockets = {}

    def listen(self, s):
        try:
            data, sender = s.recvfrom(2048)
        except OSError:
            return
        found = self.waiting.get(data)
        address = str(ipaddress.ip_address(sender[0].split("%")[0]))
        if found and address in found[3]:
            del self.waiting[data]
            self.done.add(found[0])
            self.heard(found[0], address)

    async def stop(self):
        self.waiting = {}
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
