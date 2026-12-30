"""One code connects a device: the real device side (agent/ontagio_agent.py) and the real calls, on this computer. Only WireGuard is a stand-in."""
import asyncio
import hashlib
import json
import socket
import time

import pytest
from test_services import Lab, enroll, ev, send, w, wg_key        # noqa: F401

import ontagio_agent as oa
from ontagio import pairing, services
from ontagio.app import tick
from ontagio.errors import Refused

SECRET = b"s" * 32


def free():
    for port in pairing.PORTS:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.bind(("0.0.0.0", port))
                return port
            except OSError:
                continue
    raise AssertionError("no free port")


def here():
    """An address of this computer that is not the loopback; Ontagio takes no loopback address from a code."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            pytest.skip("this computer has no network")


def code(secret=SECRET, key=None, port=51820, ends="203.0.113.7", name="lap top", kept=""):
    return oa.make_code(secret, key or wg_key(), port, ends, name, kept)


async def paste(w, c, text):            # noqa: F811
    return await w.post(c, "services/device", code=text)


async def test_the_whole_way(w):          # noqa: F811
    """Paste, call, answer, tunnel, own key, test event: nothing else is typed anywhere."""
    c, key, port = await w.person(), wg_key(), free()
    waits = asyncio.create_task(asyncio.to_thread(oa.wait_for_call, SECRET, port, 20))
    await asyncio.sleep(.2)
    status, r = await paste(w, c, "  " + code(key=key, port=port, ends="198.51.100.9," + here())[:80] + "\n" + code(key=key, port=port, ends="198.51.100.9," + here())[80:])
    assert status == 200
    n, said = r["id"], await waits
    address = said["MY_IP"]
    assert said == {"ONTAGIO_KEY": w.key, "ONTAGIO_IP": "10.77.0.1", "MY_IP": address, "URL": "http://10.77.0.1:8092", "SERVICE": str(n), "SUM": w.ctx.services.program.sum, "WITH_WAZUH": "yes"}
    for _ in range(50):
        if w.wanted()[key]["endpoints"][0] == here():       # the address that answered is tried first
            break
        await asyncio.sleep(.05)
    assert w.wanted()[key] | {"public_key": key} == {"address": address, "public_key": key, "port": port, "endpoints": [here(), "198.51.100.9"]}
    m = await w.state(c, n)
    assert (m["step"], m["code"], m["logs"], m["wazuh"]) == ("tunnel", True, [{"from": "ssh"}], True) and not w.ctx.services.caller.waiting
    w.heard(key)
    assert (await w.state(c, n))["step"] == "agent"
    door = await w.machine(address)
    status, r, own = await enroll(door, {"token": oa.once(SECRET)})
    assert status == 200 and r["name"] == "lap-top" and (await w.state(c, n))["step"] == "test"
    assert (await send(door, own, ev("test.event")))[0] == 200
    m = await w.state(c, n)
    assert m["step"] == "connected" and not m["code"]
    # the code works once
    assert (await paste(w, c, code(key=key, port=port)))[1] == {"error": "code_used"}
    everything = json.dumps(await (await c.get("/api/state")).json()) + (w.tmp / "wanted.json").read_text()
    assert oa.once(SECRET) not in everything and "c3Nz" not in everything


async def test_the_same_device_again(w):          # noqa: F811
    c, key = await w.person(), wg_key()
    n = (await paste(w, c, code(key=key)))[1]["id"]
    address = w.wanted()[key]["address"]
    door = await w.machine(address)
    assert (await enroll(door, {"token": oa.once(SECRET)}))[0] == 200
    status, r = await paste(w, c, code(b"t" * 32, key=key, port=51821, kept=str(n)))
    assert (status, r["id"]) == (200, n) and w.wanted()[key]["address"] == address and w.wanted()[key]["port"] == 51821
    assert (await w.state(c, n))["again"] is True
    assert (await enroll(door, {"token": oa.once(b"t" * 32)}))[0] == 200 and len((await w.state(c))["each"]) == 1
    # the first code stays used, also after another code, a command and a removal
    assert (await w.post(c, f"services/{n}/command"))[0] == 200 and await paste(w, c, code(key=key)) == (400, {"error": "code_used"})
    # another device is another service, with an address of its own
    other = (await paste(w, c, code(b"u" * 32, name="other")))[1]["id"]
    assert other != n and len({p["address"] for p in w.wanted().values()}) == 2


async def test_another_company_and_other_people(w):          # noqa: F811
    c, key = await w.person(), wg_key()
    assert (await paste(w, c, code(key=key)))[0] == 200
    two = await w.person("b@two.test")
    assert await paste(w, two, code(b"t" * 32, key=key)) == (400, {"error": "other_account"}) and (await w.state(two))["each"] == {}
    assert (await paste(w, await w.person("v@one.test"), code(b"v" * 32)))[0] == 403
    w.heard(now=time.time() - 300)
    assert await paste(w, c, code(b"x" * 32)) == (503, {"error": "tunnel_off"})


@pytest.mark.parametrize("text", [None, 5, "", "ontagio~1~x", code()[:-1], code().replace("ontagio2", "ontagio3"), code().replace("lap-top", "lap-tap"), code(port=22), code(port=52000), "x" * 5000])
async def test_a_code_that_is_not_right(w, text):          # noqa: F811
    assert await paste(w, await w.person(), text) == (400, {"error": "bad_device_code"})


def test_addresses_and_values_in_a_code():
    net = services.ipaddress.ip_network("10.77.0.0/20")
    c = pairing.read(code(ends="127.0.0.1,100.101.1.2,10.77.0.9,192.168.1.5"), net)
    assert c["ends"] == ["100.101.1.2", "192.168.1.5"] and c["secret"] == SECRET and pairing.token(SECRET) == oa.once(SECRET)
    body = "~".join(("ontagio2", wg_key(), "51820", "A" * 43, "", "<b>x</b>", "0.4.0", ""))
    with pytest.raises(Refused):
        pairing.read(body + "~" + hashlib.sha256(body.encode()).hexdigest()[:8], net)


def test_only_a_signed_call_with_right_values_counts():
    """install.sh writes these values into files of root."""
    good = {"key": wg_key(), "ip": "10.77.0.1", "my": "10.77.0.5", "port": 8092, "service": 3, "sum": "a" * 64, "wazuh": False}

    def call(secret=SECRET, **change):
        return pairing.base64.b64decode(pairing.knock(secret, **{**good, **change}).split()[0])
    assert oa.read_call(SECRET, call())["WITH_WAZUH"] == ""
    assert oa.read_call(SECRET, call(b"x" * 32)) is None and oa.read_call(SECRET, call()[:-1] + b"x") is None and oa.read_call(SECRET, b"") is None
    for bad in ({"key": "x';id;'"}, {"ip": "8.8.8.8"}, {"my": "10.77.0.1"}, {"my": "$(id)"}, {"port": 0}, {"port": "8092"}, {"service": True}, {"service": -1}, {"sum": "a" * 63 + "\n"}, {"wazuh": "yes"}):
        assert oa.read_call(SECRET, call(**bad)) is None, bad


async def test_strangers_get_no_answer():
    port = free()
    waits = asyncio.create_task(asyncio.to_thread(oa.wait_for_call, SECRET, port, 2))
    await asyncio.sleep(.2)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(.5)
        for data in (b"", b"x", oa.CALL + b"{}" + b"0" * 32, b"y" * 1400):
            s.sendto(data, ("127.0.0.1", port))
        with pytest.raises(TimeoutError):
            await asyncio.to_thread(s.recv, 100)
    assert await waits is None


async def test_the_calls_end(w):          # noqa: F811
    c = await w.person()
    n = (await paste(w, c, code()))[1]["id"]
    caller = w.ctx.services.caller
    assert len(caller.waiting) == 1
    # a restart of Ontagio goes on calling; the secret of the code is not needed for that
    w.ctx.services.caller = pairing.Caller(w.ctx.services.heard)
    await tick(w.ctx)
    assert len(w.ctx.services.caller.waiting) == 1
    await caller.stop()
    assert (await w.post(c, f"services/{n}/cancel"))[0] == 200 and not w.ctx.services.caller.waiting
    await w.ctx.services.caller.stop()
    assert (await w.post(c, f"agents/{n}/revoke"))[0] == 200


async def test_not_without_a_tunnel(db, root, tmp_path):
    x = await Lab(db, root, tmp_path, tunnel=False).ready()
    try:
        assert await paste(x, await x.person(), code()) == (404, {"error": "not_available"})
    finally:
        await x.close()


def says(w, **tailscale):        # noqa: F811
    path = w.tmp / "state.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"now": time.time(), "tailscale": tailscale}))


async def test_signing_in_to_tailscale_from_the_page(w):          # noqa: F811
    c, v, link = await w.person(), await w.person("v@one.test"), "https://login.tailscale.com/a/1b2c3d"
    assert (await w.state(c))["tailscale"] == ""                # an older tunnel service says nothing about it
    for said, shown in (("Running", "running"), ("NeedsLogin", "sign_in"), ("Stopped", "sign_in"), ("NeedsMachineAuth", "wait"), ("none", "none"), ("other", ""), (["x"], "")):
        says(w, state=said)
        assert (await w.state(c))["tailscale"] == shown
    says(w, state="NeedsLogin", link=link)
    assert link not in await (await c.get("/api/state")).text()
    assert (await w.post(v, "services/tailscale"))[0] == 403 and not (w.tmp / "tailscale").exists()
    assert await w.post(c, "services/tailscale") == (200, {"state": "sign_in", "link": link}) and (w.tmp / "tailscale").read_bytes() == b""
    says(w, state="NeedsLogin", link="https://evil.test/a")
    waits = asyncio.create_task(w.post(c, "services/tailscale"))
    await asyncio.sleep(1)
    assert not waits.done()
    says(w, state="Running")
    assert await waits == (200, {"state": "running"})
