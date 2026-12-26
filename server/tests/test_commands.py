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
from ontagio import config, pg
from ontagio.__main__ import let_go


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


def alive(port):
    try:
        return urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5).status == 200
    except OSError:
        return False


def ended(p):
    if p.poll() is None:
        p.kill()
        p.wait()


def test_two_programs_one_database(home, monkeypatch):
    """The console and the staff app on the real database: whichever stops, crashes or starts first, the other goes on, and nothing stays behind."""
    monkeypatch.setitem(home.env, "PYTHONPATH", str(home.folder))
    (home.folder / "sitecustomize.py").write_text("import getpass\ngetpass.getpass = lambda *_: 'only for this test'\n")       # there is no terminal here
    home.run("add-user", text="C Uno\na@c.test\nEva\n")
    a, b, started = free_port(), free_port(), []

    def start(*args):
        started.append(home.start(*args))
        return started[-1]
    try:
        assert "Nobody of the staff yet" in home.run("serve-staff", "--port", b, ok=False)
        out = home.run("add-staff", text="s@staff.test\nSam\nadmin\n")
        assert "Setup code" in out or "setup code" in out.lower()
        console, staff = start("serve", "--port", a), start("serve-staff", "--port", b)                # both at once: only one starts the database
        assert wait_for(a, console) == wait_for(b, staff) == 200 and len(list(home.folder.glob("server-*.pid"))) == 2
        db = home.postmaster()
        staff.kill()
        staff.wait()
        assert alive(a) and home.postmaster() == db
        staff = start("serve-staff", "--port", b)
        wait_for(b, staff)
        console.kill()
        console.wait()
        assert alive(b) and home.postmaster() == db
        console = start("serve", "--port", a)
        wait_for(a, console)
        console.send_signal(signal.SIGTERM)
        console.wait(15)
        assert alive(b) and home.postmaster() == db
        console = start("serve", "--port", a)
        wait_for(a, console)
        staff.send_signal(signal.SIGINT)
        staff.wait(15)
        assert alive(a) and home.postmaster() == db
        staff = start("serve-staff", "--port", b)
        wait_for(b, staff)
        out = home.run("stop")                      # stops both, and then the database
        assert f"port {a}" in out and f"port {b}" in out and "The database is stopped" in out
        console.wait(15), staff.wait(15)
        assert home.postmaster() is None and not os.path.exists(f"/proc/{db}") and not list(home.folder.glob("*.pid"))
        assert "Traceback" not in staff.stdout.read() + console.stdout.read()
    finally:
        for p in started:
            ended(p)


def test_as_a_service_it_leaves_the_database_alone(home):
    """What ontagio-staff.service does: wait for the console, and never start or stop PostgreSQL."""
    a, b = free_port(), free_port()
    before = (home.folder / "settings.local.json").read_text(), (home.folder / "settings.local.json").stat().st_mtime_ns
    staff, console = home.start("serve-staff", "--port", b, "--wait-for-console"), None
    try:
        time.sleep(1.5)
        assert staff.poll() is None and home.postmaster() is None and not alive(b)
        console = home.start("serve", "--port", a)
        assert wait_for(a, console) == wait_for(b, staff) == 200
        db = home.postmaster()
        staff.send_signal(signal.SIGTERM)
        staff.wait(15)
        assert alive(a) and home.postmaster() == db
        staff = home.start("serve-staff", "--port", b, "--wait-for-console")
        wait_for(b, staff)
        console.send_signal(signal.SIGTERM)
        console.wait(15)
        assert home.postmaster() == db and alive(b)             # still connected; systemd ends this one first
        staff.send_signal(signal.SIGTERM)
        staff.wait(15)
        assert home.postmaster() == db                          # and it does not stop what it did not start
        assert before == ((home.folder / "settings.local.json").read_text(), (home.folder / "settings.local.json").stat().st_mtime_ns)       # its unit may only read them
        home.run("stop")
        assert home.postmaster() is None
    finally:
        for p in (staff, console):
            if p:
                ended(p)
    assert "only for serve-staff" in home.run("serve", "--wait-for-console", ok=False)


def test_the_staff_demo(home):
    port = free_port()
    p = home.start("serve-staff", "--demo", "--port", port)
    try:
        assert wait_for(port, p) == 200
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
        assert "staff.js" in page
    finally:
        p.send_signal(signal.SIGTERM)
        p.wait(15)
    text = p.stdout.read()
    assert all(f"{r}@example.com" in text for r in ("staff", "operator", "admin")) and "Traceback" not in text and home.postmaster() is None


def test_a_new_role_is_added_to_an_older_cluster(home, monkeypatch):
    """A cluster and settings from before the staff app. An earlier release refuses a settings file with a name that it does not know: after a
    failed update it must be able to read what this one left behind."""
    file, secret = home.folder / "settings.local.json", home.folder / "staff.password"
    old = file.read_text()
    c = home.cluster(monkeypatch).start()
    with c.connect("postgres", pg.SUPER) as con:
        for name, in con.execute("SELECT datname FROM pg_database WHERE datname LIKE 'ontagio%'").fetchall():
            con.execute(f'DROP DATABASE "{name}"')
        con.execute("DROP ROLE ontagio_staff")
    assert c.stop_if_idle()
    secret.unlink()
    c = home.cluster(monkeypatch).start()
    try:
        c.prepare("ontagio_demo_role")
        with c.connect("ontagio_demo_role", pg.STAFF) as con:
            assert con.execute("SELECT count(*) FROM tickets").fetchone() == (0,)
        assert len(secret.read_text().strip()) > 20 and secret.stat().st_mode & 0o777 == 0o600 and secret.read_text().strip() not in file.read_text() + (home.folder / "pg.log").read_text()
        assert file.read_text() == old
    finally:
        assert c.stop_if_idle()
    # The names that release s02-deletion knows. A new name here means: that release could not start again after a failed update.
    known = {"port", "super_password", "owner_password", "login_password", "app_password"}
    assert set(json.loads(old)) == {"database"} and set(json.loads(old)["database"]) == known


def test_a_start_writes_only_settings_that_exist(home, monkeypatch):
    home.cluster(monkeypatch)
    written, whole = json.loads((home.folder / "settings.local.json").read_text()), config.defaults()
    assert config.merge(whole, written).keys() == whole.keys() and set(written["database"]) <= set(whole["database"])
    assert not [k for k in whole["database"] if "staff" in k]


@pytest.mark.parametrize("spoilt", [None, "", "wrong password\n", "readable"])
def test_the_password_of_the_staff_role_heals_itself(home, monkeypatch, spoilt):
    """Missing, empty, another one than the database has (an older copy of the folder), or readable by others."""
    file = home.folder / "staff.password"
    before = file.read_text()
    if spoilt is None:
        file.unlink()
    elif spoilt == "readable":
        file.chmod(0o644)
    else:
        file.write_text(spoilt)
    c = home.cluster(monkeypatch).start()
    try:
        with c.connect("postgres", pg.APP), pytest.raises(psycopg.errors.InsufficientPrivilege), c.connect("postgres", pg.STAFF) as con:
            con.execute("SELECT * FROM pg_authid")
        assert file.stat().st_mode & 0o777 == 0o600 and (file.read_text() == before) is False
    finally:
        assert c.stop_if_idle()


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
    for f in ("settings.local.json", "pg.log", "server.key", "staff.password"):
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
    c.staff_password = "INVENTED"
    with socket.create_server(("127.0.0.1", 0)) as s:
        t = threading.Thread(target=listen, args=(s,), daemon=True)
        t.start()
        c.set["port"] = s.getsockname()[1]
        for role in (pg.SUPER, pg.OWNER, pg.LOGIN, pg.APP, pg.STAFF):
            with pytest.raises(psycopg.OperationalError, match="authentication method requirement"):
                c.connect("x", role)
        with pytest.raises(SystemExit, match="authentication method requirement"):
            c.run("pg_dump", "-h", "127.0.0.1", "-p", c.set["port"], "-U", pg.SUPER, "x")
        s.shutdown(socket.SHUT_RDWR)
        t.join(5)
    assert len(got) == 6 and not any(got)


@pytest.mark.parametrize("error", [SystemExit("pg_ctl failed: server does not shut down"), psycopg.OperationalError("the database system is shutting down")])
def test_a_slow_stop_does_not_fail_what_is_done(capsys, error):
    class Slow:
        def stop_if_idle(self):
            raise error

    let_go(Slow())
    assert "did not stop yet" in capsys.readouterr().err
