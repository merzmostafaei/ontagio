"""server.key: never replaced silently, noticed when it is the wrong one, and a way out when it is lost."""
import secrets
import sqlite3

from homes import free_port, home       # noqa: F401
from ontagio import keys, pg
from test_backup import old_file


def rows_in(home, monkeypatch, database, query):
    c = home.cluster(monkeypatch).start()
    try:
        with c.connect(database, pg.SUPER) as con:
            return con.execute(query).fetchall()
    finally:
        assert c.stop_if_idle()


def test_import_needs_the_right_key_and_an_honest_log(home, monkeypatch, tmp_path):
    database, file, key = "ontagio_import2", tmp_path / "ontagio.db", home.folder / "server.key"
    right = key.read_bytes() if key.exists() else secrets.token_bytes(32)
    old_file(file, 1, keys.Keys(right))
    home.env["ONTAGIO_DB"] = database
    try:
        key.unlink(missing_ok=True)
        assert "Put server.key back" in home.run("import-sqlite", file, ok=False) and not key.exists()          # no new key in its place
        key.write_bytes(secrets.token_bytes(32))
        assert "authenticator app of user 1" in home.run("import-sqlite", file, "--accept-broken-log", ok=False)
        key.write_bytes(right)
        with sqlite3.connect(file) as con:
            con.execute("DROP TRIGGER auth_log_no_update")
            con.execute("UPDATE auth_log SET ip='6.6.6.6' WHERE id=2")
        con.close()
        same, copies = file.read_bytes(), set((home.folder / "backups").glob("*"))
        assert "from line 2 on" in home.run("import-sqlite", file, ok=False)
        assert file.read_bytes() == same and set((home.folder / "backups").glob("*")) == copies and not list(tmp_path.glob("ontagio.db-*"))
        assert rows_in(home, monkeypatch, database, "SELECT (SELECT count(*) FROM users),(SELECT count(*) FROM auth_log)") == [(0, 0)]
        assert "LOG WAS CHANGED from line 2" in home.run("import-sqlite", file, "--accept-broken-log")
        assert rows_in(home, monkeypatch, database, "SELECT action,details FROM auth_log ORDER BY id DESC LIMIT 1") == [
            ("import.sqlite", {"lines": 2, "old_log": "changed", "first_wrong": 2})]
        assert "intact (3 lines)" in home.run("check-log")

        # A lost key is never replaced once there is data: not by a command, not by the server, not by a restore.
        dump = next(w for w in home.run("backup").split() if w.endswith(".dump"))
        key.unlink()
        for command in (["check-log"], ["serve", "--port", free_port()], ["restore", dump], ["backup"]):
            out = home.run(*command, ok=command == ["backup"])
            assert (command == ["backup"] or "Put server.key back" in out) and not key.exists()
    finally:
        key.write_bytes(right)
        del home.env["ONTAGIO_DB"]


def test_a_wrong_key_is_noticed_and_a_lost_one_has_a_way_out(home, monkeypatch):
    database, key = "ontagio_import2", home.folder / "server.key"                           # one person with an app, and a log
    right, names = key.read_bytes(), "SELECT datname FROM pg_database WHERE datname LIKE 'ontagio_import2%' ORDER BY 1"
    home.env["ONTAGIO_DB"] = database
    try:
        dump = next(w for w in home.run("backup").split() if w.endswith(".dump"))
        assert "fits this data" in home.run("new-key", ok=False) and key.read_bytes() == right          # no accident with a good key
        before = rows_in(home, monkeypatch, "postgres", names)
        for step in ("the secret", "the log"):
            if step == "the log":                           # nobody with an app: the log alone must show it
                rows_in(home, monkeypatch, database, "UPDATE users SET totp='' RETURNING id")
                dump = next(w for w in home.run("backup").split() if w.endswith(".dump"))
            key.write_bytes(secrets.token_bytes(32))
            for command in (["serve", "--port", free_port()], ["restore", dump], ["reset-2fa"]):
                assert "does not fit this data. Nothing was changed" in home.run(*command, ok=False), (step, command)
            assert "changed at line 1" in home.run("check-log", ok=False)
            assert rows_in(home, monkeypatch, "postgres", names) == before                               # the half-made one is gone, the others stay
            key.write_bytes(right)
            assert "intact (3 lines)" in home.run("check-log")
        home.run("restore", dump)                                                                        # the right key

        # lost for good, on a new machine: the backup, then a new key
        key.unlink()
        assert "run new-key now" in home.run("restore", dump, "--key-lost")
        assert "server.key" in home.run("serve", "--port", free_port(), ok=False) and not key.exists()
        assert "Nothing was changed" in home.run("new-key", ok=False, text="yes\n") and not key.exists()
        key.write_bytes(bad := secrets.token_bytes(32))
        rows_in(home, monkeypatch, database, "UPDATE users SET totp='unreadable' WHERE id=1 RETURNING id")
        rows_in(home, monkeypatch, database, "UPDATE users SET setup='old' WHERE id=3 RETURNING id")
        assert "removed for 2 people" in home.run("new-key", text="the key is lost\n")
        assert key.read_bytes() not in (bad, right) and [f.read_bytes() for f in home.folder.glob("server.key.*")] == [bad] and key.stat().st_mode & 0o077 == 0
        assert "3 older lines cannot be checked" in home.run("check-log")
        assert rows_in(home, monkeypatch, database, "SELECT count(*) FROM users WHERE totp||totp_new||setup<>''") == [(0,)]
        assert rows_in(home, monkeypatch, database, "SELECT count(*) FROM recovery_codes") == [(0,)]
        assert "Second step reset" in home.run("reset-2fa", text="a@c.test\n")
        dump = next(w for w in home.run("backup").split() if w.endswith(".dump"))
        home.run("restore", dump)                                                                        # the new key fits from now on
    finally:
        key.write_bytes(right)
        del home.env["ONTAGIO_DB"]
