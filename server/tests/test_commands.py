"""The local commands as real programs: start, stop, and what they leave behind."""
import json
import os
import signal
import socket
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request

import psycopg
import pytest

from homes import free_port, home       # noqa: F401
from ontagio import pg


def wait_for(port, p):
    for _ in range(200):
        try:
            return urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2).status
        except OSError:
            assert p.poll() is None, p.stdout.read()
            time.sleep(.05)
    raise AssertionError("did not start")


def test_demo_ends_cleanly(home):
    """Ctrl+C, SIGTERM and `stop` leave neither the server nor the database behind."""
    for how in (signal.SIGINT, signal.SIGTERM, "stop"):
        port = free_port()
        p = home.start("serve", "--demo", "--port", port)
        try:
            assert wait_for(port, p) == 200
            db = home.postmaster()
            assert db and (home.folder / f"server-{port}.pid").exists()
            if how == "stop":
                assert f"port {port}" in home.run("stop")
            else:
                p.send_signal(how)
            p.wait(15)
        finally:
            if p.poll() is None:
                p.kill()
        assert home.postmaster() is None and not os.path.exists(f"/proc/{db}") and not list(home.folder.glob("*.pid"))
        text = p.stdout.read()
        assert "Traceback" not in text and json.loads((home.folder / "settings.local.json").read_text())["database"]["app_password"] not in text


def test_the_database_stays_while_somebody_uses_it(home, monkeypatch):
    port = free_port()
    p = home.start("serve", "--demo", "--port", port)
    try:
        wait_for(port, p)
        assert "intact" in home.run("check-log")
        assert "already running" in home.run("serve", "--demo", "--port", free_port(), ok=False)
        assert wait_for(port, p) == 200
    finally:
        p.send_signal(signal.SIGINT)
        p.wait(15)
    assert home.postmaster() is None


def test_stop_never_touches_another_process(home):
    other = subprocess.Popen(["sleep", "30"])
    try:
        (home.folder / "server-1.pid").write_text(json.dumps({"pid": other.pid, "born": "1", "port": 1}))        # the number was used again
        (home.folder / "server-2.pid").write_text("not json")
        home.run("stop")
        assert other.poll() is None and not list(home.folder.glob("*.pid"))
    finally:
        other.kill()
        other.wait()


def test_the_files_are_private(home):
    for f in ("settings.local.json", "pg.log", "server.key"):
        assert (home.folder / f).stat().st_mode & 0o077 == 0, f


def test_another_port_if_ours_was_taken(home, monkeypatch):
    c = home.cluster(monkeypatch)
    old = c.set["port"]
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", old))
        s.listen()
        c.start()
        assert c.set["port"] != old and json.loads((home.folder / "settings.local.json").read_text())["database"]["port"] == c.set["port"]
    assert c.stop_if_idle()


def test_another_cluster_never_replaces_the_passwords(home, monkeypatch, tmp_path):
    home.cluster(monkeypatch)
    before = (home.folder / "settings.local.json").read_text()
    with pytest.raises(SystemExit, match="another database"):
        pg.Cluster(tmp_path, fast=True).start()
    assert (home.folder / "settings.local.json").read_text() == before


def test_the_note_of_a_failed_sign_in_is_saved_before_the_end(home, monkeypatch):
    port = free_port()
    p = home.start("serve", "--demo", "--port", port)
    try:
        wait_for(port, p)
        for _ in range(3):
            r = urllib.request.Request(f"http://127.0.0.1:{port}/api/login", b'{"email":"demo@example.com","password":"wrong"}', {"X-Ontagio": "1", "Content-Type": "application/json"})
            with pytest.raises(urllib.error.HTTPError, match="401"):
                urllib.request.urlopen(r, timeout=10)
    finally:
        p.send_signal(signal.SIGTERM)                   # at once after the answers
        p.wait(15)
    c = home.cluster(monkeypatch).start()
    try:
        with c.connect(pg.DEMO, pg.SUPER) as con:
            assert con.execute("SELECT count(*) FROM auth_log WHERE action='login.failed'").fetchone()[0] == 3
    finally:
        assert c.stop_if_idle()


def test_a_false_server_on_our_port_never_gets_a_password(home, monkeypatch):
    """It asks for the password in clear text, as any program that took our port could."""
    got = []

    def answer(c):
        with c:
            c.settimeout(5)
            while True:
                n = struct.unpack("!I", c.recv(4))[0]
                if struct.unpack("!I", c.recv(n - 4)[:4])[0] not in (80877103, 80877104):
                    break
                c.sendall(b"N")                         # no TLS, no GSS
            c.sendall(b"R" + struct.pack("!II", 8, 3))
            got.append(c.recv(500))

    def listen(s):
        while True:
            try:
                answer(s.accept()[0])
            except struct.error:
                pass
            except OSError:
                return

    c = home.cluster(monkeypatch)
    c.set = {"super_password": "INVENTED", "owner_password": "INVENTED", "login_password": "INVENTED", "app_password": "INVENTED"}
    with socket.create_server(("127.0.0.1", 0)) as s:
        t = threading.Thread(target=listen, args=(s,), daemon=True)
        t.start()
        c.set["port"] = s.getsockname()[1]
        for role in (pg.SUPER, pg.OWNER, pg.LOGIN, pg.APP):
            with pytest.raises(psycopg.OperationalError, match="authentication method requirement"):
                c.connect("x", role)
        with pytest.raises(SystemExit, match="authentication method requirement"):
            c.run("pg_dump", "-h", "127.0.0.1", "-p", c.set["port"], "-U", pg.SUPER, "x")
        s.shutdown(socket.SHUT_RDWR)
        t.join(5)
    assert len(got) == 5 and not any(got)
