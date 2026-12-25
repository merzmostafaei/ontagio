"""Copying the old SQLite data, and a real backup and restore."""
import json
import secrets
import sqlite3
from pathlib import Path

import pytest

from homes import SERVER, free_port, home          # noqa: F401
from ontagio import auth, authlog, keys, pg


def old_file(path, version, key=None):
    """A database as the first versions wrote it, with invented people."""
    con = sqlite3.connect(path)
    con.executescript((SERVER / "tests" / "old" / f"v{version}.sql").read_text())
    pw = auth.hash_password("a long password 1")
    con.execute("INSERT INTO orgs(slug,name,dpo,created) VALUES('c','Compañía','dpo@c.test',1000)")
    for n, mail in ((1, "a@c.test"), (3, "b@c.test")):
        con.execute("INSERT INTO users(id,org_id,email,name,pw,layout,created) VALUES(?,1,?,?,?,?,1000.5)", (n, mail, "Persona Uno", pw, '{"items":{"map":[0,0,8,6]}}' if n == 1 else ""))
    con.execute("INSERT INTO agents(id,org_id,name,platform,token,created,last_seen,snapshot) VALUES(4,1,'lab','Lab','h',1000,2000.25,'{\"host\":\"x\"}')")
    con.execute("INSERT INTO events(org_id,agent_id,uid,ts,kind,service,src_ip,suspicious,data) VALUES(1,4,'uid-00001',1700000000.123456,'port.new','host','',1,'{\"port\":44}')")
    ticket = "INSERT INTO tickets(id,org_id,agent_id,number,rule,dedupe,severity,stage,verdict,count,first_ts,last_ts,data,closed_by,closed_at) VALUES(?,1,?,?,?,?,'high',?,?,1,1000,1000,?,?,?)"
    con.execute(ticket, (7, 4, 1, "new_port", "new_port:4:44", "L3", "breach", '{"port":44}', "", None))
    con.execute(ticket, (8, 0, 2, "signin_denied", "signin_denied:0:3", "closed", "resolved", '{"service":"ontagio","account":"b@c.test"}', "a@c.test", 3000))
    con.execute(ticket, (9, 4, 3, "disk_high", "disk_high:4:/", "closed", "quiet", "{}", "rules", 3000))
    con.execute("INSERT INTO incidents(org_id,ticket_id,number,status,aware_at,created,fields,approved_by,approved_at) VALUES(1,7,1,'approved',1000,1000,'{\"nature\":\"x\"}','b@c.test',2000)")
    for actor, action, target, details in (("rules", "ticket.open", "ticket:1", '{"rule":"new_port"}'), ("a@c.test", "login", "session", "{}"), ("gone@c.test", "login", "session", "{}"),
                                           ("local command", "second_factor.reset", "b@c.test", '{"x":"a@c.test"}')):
        con.execute("INSERT INTO audit(org_id,ts,actor,action,target,details) VALUES(1,1000,?,?,?,?)", (actor, action, target, details))
    con.execute("INSERT INTO sessions(token,user_id,expires) VALUES('t',1,9e9)")
    if version:
        con.execute("INSERT INTO devices(id,user_id,token,browser,device,created,last_used,expires) VALUES(5,1,'d','Chrome','Linux',1000,1000,9e9)")
        con.execute("INSERT INTO recovery_codes VALUES(1,'c1',NULL),(1,'c2',2000)")
        chain = ""
        for line in ([1000.5, 1, "login.ok", "1.2.3.4", '{"how": "email"}'], [1001.0, None, "login.failed", "", "{}"]):
            chain = key.chain(chain, json.dumps(line))                                      # as the first versions did it
            con.execute("INSERT INTO auth_log(ts,user_id,action,ip,details,chain) VALUES(?,?,?,?,?,?)", (*line, chain))
        con.execute("UPDATE users SET totp=? WHERE id=1", (key.seal("SECRET", 1),))
    con.commit()
    con.close()


@pytest.mark.parametrize("version", [0, 1])
def test_import_backup_and_a_real_restore(home, monkeypatch, tmp_path, version):
    database = f"ontagio_import{version}"
    home.env["ONTAGIO_DB"] = database
    file = tmp_path / "ontagio.db"
    if version and not (home.folder / "server.key").exists():
        (home.folder / "server.key").write_bytes(secrets.token_bytes(32))
    old_file(file, version, keys.load(home.folder / "server.key") if version else None)
    same = file.read_bytes()
    out = home.run("import-sqlite", file)
    assert "the counts are equal" in out and "1 log lines" in out and file.read_bytes() == same
    assert "already has data" in home.run("import-sqlite", file, ok=False)
    saved = sorted((home.folder / "backups").glob("sqlite-*.db"))[-1]
    assert sqlite3.connect(saved).execute("SELECT count(*) FROM audit").fetchone()[0] == 4

    c = home.cluster(monkeypatch).start()
    try:
        n = c.counts(database)
        assert {k: n[k] for k in ("orgs", "users", "agents", "events", "tickets", "incidents", "audit", "devices", "recovery_codes", "auth_log", "sessions", "incident_history")} == {
            "orgs": 1, "users": 2, "agents": 1, "events": 1, "tickets": 3, "incidents": 1, "audit": 4, "devices": version, "recovery_codes": 2 * version, "auth_log": 2 * version + 1,
            "sessions": 0, "incident_history": 1}
        with c.connect(database, pg.SUPER) as con:
            assert con.execute("SELECT id,closed_by,data->>'user_id',data ? 'account' FROM tickets ORDER BY id").fetchall() == [(7, None, None, False), (8, 1, "3", False), (9, None, None, False)]
            assert con.execute("SELECT approved_by,extract(epoch FROM approved_at)::int FROM incidents").fetchone() == (3, 2000)
            assert con.execute("SELECT actor,user_id,target,details FROM audit ORDER BY id").fetchall() == [("rules", None, "ticket:1", {"rule": "new_port"}), ("user", 1, "session", {}),
                                                                                                          ("unknown", None, "session", {}), ("local", None, "user:3", {})]
            assert con.execute("SELECT extract(epoch FROM ts)::text FROM events").fetchone()[0] == "1700000000.123456"
            assert "@" not in str(con.execute("SELECT * FROM audit").fetchall()) + str(con.execute("SELECT * FROM auth_log").fetchall())
            assert con.execute("INSERT INTO orgs(slug,name) VALUES('new','new') RETURNING id").fetchone()[0] == 2           # the numbering goes on
            before = {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in n}
        assert c.stop_if_idle()

        text = home.run("backup")
        dump = next(Path(w) for w in text.split() if w.endswith(".dump"))
        assert dump.stat().st_mode & 0o077 == 0 and "server.key" in text
        c.start()
        with c.connect(database, pg.SUPER) as con:                  # an accident after the backup
            con.execute("UPDATE tickets SET verdict='lost'")
            con.execute("INSERT INTO orgs(slug,name) VALUES('later','later')")
            other = c.connect(database, pg.APP)
            assert "Stop Ontagio first" in home.run("restore", dump, ok=False)
            other.close()
        c.stop_if_idle()
        assert "is kept in the database" in home.run("restore", dump)
        c.start()
        with c.connect(database, pg.SUPER) as con:
            assert before == {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in before}
            assert all(r[0] for r in con.execute("SELECT relforcerowsecurity FROM pg_class WHERE relname IN ('users','tickets','audit')"))
            kept = [r[0] for r in con.execute("SELECT datname FROM pg_database WHERE datname LIKE %s", (database + "_before_%",))]
        with c.connect(kept[0], pg.SUPER) as con:
            assert con.execute("SELECT count(*) FROM orgs WHERE slug='later'").fetchone()[0] == 1                           # nothing was thrown away
        with c.connect(database, pg.APP) as con:
            assert con.execute("SELECT count(*) FROM tickets").fetchone()[0] == 0                                           # the rights came back too
            with pytest.raises(Exception, match="permission denied"):
                con.execute("DELETE FROM audit")
        chain = keys.load(home.folder / "server.key")
        with c.connect(database, pg.LOGIN) as con:
            last = ""
            for r in con.execute("SELECT ts,org_id,user_id,action,ip,details,chain FROM auth_log ORDER BY id"):
                last = chain.chain(last, authlog.line(*r[:6]))
                assert last == r[6]
            assert r[3] == "import.sqlite" and r[5] == {"lines": 2 * version, "old_log": "intact"}
    finally:
        assert c.stop_if_idle()
        del home.env["ONTAGIO_DB"]


def test_a_broken_backup_changes_nothing(home, monkeypatch, tmp_path):
    bad = tmp_path / "bad.dump"
    bad.write_bytes(b"PGDMP not really")
    home.env["ONTAGIO_DB"] = "ontagio_import1"
    try:
        assert "failed" in home.run("restore", bad, ok=False)
    finally:
        del home.env["ONTAGIO_DB"]
    c = home.cluster(monkeypatch).start()
    try:
        assert c.counts("ontagio_import1")["users"] == 2
        with c.connect("postgres", pg.SUPER) as con:
            assert not con.execute("SELECT 1 FROM pg_database WHERE datname LIKE '%_new_%'").fetchone()
    finally:
        assert c.stop_if_idle()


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
        assert "from line 2 on" in home.run("import-sqlite", file, ok=False)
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
