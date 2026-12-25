"""Copying the old SQLite data, and a real backup and restore."""
import json
import re
import secrets
import sqlite3
from pathlib import Path

import pytest

from homes import SERVER, home          # noqa: F401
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
    copies = list((home.folder / "backups").iterdir())
    assert "already has data" in home.run("import-sqlite", file, ok=False)
    assert list((home.folder / "backups").iterdir()) == copies and not [f for f in copies if f.suffix not in (".db", ".dump")]     # the copy of a refused import is gone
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
        out = home.run("restore", dump)
        assert "is kept in the database" in out and "nothing of this was done since the backup" in out and "signs in again" in out
        c.start()
        with c.connect(database, pg.SUPER) as con:
            after = {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in before}
            assert after.pop("devices") == [] and len(before.pop("devices")) == version             # remembered browsers end; the rest is the same, and both logs say what happened
            assert [r[-3:] for r in after["audit"][len(before["audit"]):]] == [("backup.restored", "database", {"ai_keys_revoked": 0})] * 2           # one for each company
            assert after.pop("audit")[:-2] == before.pop("audit") and after.pop("auth_log")[:-1] == before.pop("auth_log") and after == before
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
                if r[3] == "import.sqlite":
                    assert r[5] == {"lines": 2 * version, "old_log": "intact"}
            assert r[3] == "backup.restored" and r[5] == {"sessions": 0, "devices": version, "challenges": 0, "mail_links": 0, "ai_keys": 0}
    finally:
        assert c.stop_if_idle()
        del home.env["ONTAGIO_DB"]


WITHDRAWN = {
    "Companies deactivated": "company 2", "People deactivated": "user 5", "People erased": "user 5", "Access of Ontagio's staff ended": "user 6 in company 1", "Agents removed": "agent 1 of company 1",
    "Passwords changed": "user 1", "Authenticator apps removed or replaced": "user 2, user 3", "Recovery codes used or replaced": "user 2, user 3", "E-mail addresses changed": "user 4",
    "Telegram chats unlinked or replaced": "company 1", "Help from the AI switched off": "company 1"}


@pytest.mark.parametrize("key_lost", [False, True])
def test_a_restore_does_not_bring_back_access(home, monkeypatch, key_lost):
    """What ends by itself, what is listed for a person, and what the logs say."""
    database, c = f"ontagio_access{int(key_lost)}", home.cluster(monkeypatch)
    home.env["ONTAGIO_DB"] = database
    if not (home.folder / "server.key").exists():
        (home.folder / "server.key").write_bytes(secrets.token_bytes(32))
        (home.folder / "server.key").chmod(0o600)
    key = keys.load(home.folder / "server.key")
    try:
        c.start()
        c.prepare(database)
        with c.connect(database, pg.SUPER) as con:
            con.execute("INSERT INTO orgs(slug,name) VALUES('one','Secret Name'),('two','Two'),('_ontagio','Ontagio')")
            for n, (org, role) in enumerate(((1, "customer"), (1, "customer"), (1, "customer"), (1, "viewer"), (1, "customer"), (3, "staff"), (3, "admin")), 1):
                con.execute("INSERT INTO users(org_id,email,name,pw,role,totp) VALUES(%s,%s,'Secret Name','old',%s,%s)", (org, f"u{n}@x.test", role, key.seal("S", n) if n in (2, 3, 6) else ""))
            con.execute("UPDATE users SET setup='code',setup_until=now()+interval '1 day' WHERE id=7")
            con.execute("INSERT INTO recovery_codes(org_id,user_id,code) VALUES(1,2,'a'),(1,2,'b'),(1,3,'c'),(3,6,'d')")
            con.execute("INSERT INTO devices(org_id,user_id,token,browser,device,expires) VALUES(1,1,'d','','',now()+interval '9 days')")
            con.execute("INSERT INTO sessions(token,org_id,user_id,expires,device_id) VALUES('s',1,1,now()+interval '1 day',1)")
            con.execute("INSERT INTO sessions(token,org_id,user_id,expires,app) VALUES('t',3,6,now()+interval '1 day','staff')")
            con.execute("INSERT INTO challenges(org_id,user_id,browser_token,method,status,expires,browser,device,lang) VALUES(1,1,'b','email','approved',now()+interval '1 day','','','es')")
            con.execute("INSERT INTO mail_links(org_id,user_id,kind,token,expires) VALUES(1,1,'r','m',now()+interval '1 day')")
            con.execute("INSERT INTO mcp_tokens(org_id,user_id,name,token,expires,revoked) VALUES(1,1,'x','k1',now()+interval '9 days',NULL),(1,2,'x','k2',now()+interval '9 days','2026-01-01')")
            con.execute("INSERT INTO agents(org_id,name,platform,token) VALUES(1,'a','x','a1'),(1,'b','x','a2')")
            con.execute("INSERT INTO staff_assignments(org_id,user_id,assigned_by) VALUES(1,6,7),(2,6,7)")
            con.execute("INSERT INTO alert_settings(org_id,chat,code) VALUES(1,'chat','link'),(2,'chat','')")
            con.execute("INSERT INTO ai_settings(org_id,enabled,changed_by) VALUES(1,true,1)")
        c.stop_if_idle()
        dump = next(w for w in home.run("backup").split() if w.endswith(".dump"))
        c.start()
        with c.connect(database, pg.SUPER) as con:
            con.execute("DELETE FROM sessions; DELETE FROM devices; UPDATE mcp_tokens SET revoked=now() WHERE id=1; UPDATE agents SET revoked=now() WHERE id=1; UPDATE users SET pw='new' WHERE id=1")
            con.execute("UPDATE users SET totp='' WHERE id=2; UPDATE users SET totp=%s WHERE id=3" % f"'{key.seal('N', 3)}'")
            con.execute("DELETE FROM recovery_codes WHERE user_id=2; UPDATE recovery_codes SET used=now() WHERE user_id=3; UPDATE users SET email='new@x.test' WHERE id=4")
            con.execute("UPDATE users SET deactivated_at=now(),erased_at=now(),name='Deleted user',email='deleted-5',pw='' WHERE id=5")
            con.execute("UPDATE staff_assignments SET ended_at=now() WHERE org_id=1; UPDATE alert_settings SET chat='' WHERE org_id=1; UPDATE ai_settings SET enabled=false; UPDATE orgs SET deactivated_at=now() WHERE id=2")
            con.execute("INSERT INTO users(org_id,email,name,pw) VALUES(1,'later@x.test','L','x')")
        c.stop_if_idle()
        out = home.run("restore", dump, *["--key-lost"] * key_lost)
        found = dict(re.findall(r"(?m)^  - ([^:\n]+): (.+?)\. Repeat: .+\.$", out))
        assert found == WITHDRAWN and "break-in" in out and ("run new-key now" in out) == key_lost
        assert not re.search(r"Secret Name|@|chat\b.*=|'old'|" + re.escape(key.seal("S", 1)[:8]), out.split("Restored:")[1].replace("I forgot", ""))
        c.start()
        with c.connect(database, pg.SUPER) as con:
            for table in ("sessions", "devices", "challenges", "mail_links", "mcp_tokens WHERE revoked IS NULL", "users WHERE setup<>''", "alert_settings WHERE code<>''"):
                assert con.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table
            assert con.execute("SELECT revoked<now()-interval '1 day' FROM mcp_tokens WHERE id=2 AND revoked<'2026-02-01'").fetchone() == (True,)           # the earlier date stays
            assert con.execute("SELECT org_id,actor,action,details->>'ai_keys_revoked' FROM audit ORDER BY id").fetchall() == [(n, "local", "backup.restored", "1" if n == 1 else "0") for n in (1, 2, 3)]
            assert con.execute("SELECT action,details FROM auth_log").fetchall() == ([] if key_lost else [("backup.restored", {"sessions": 2, "devices": 1, "challenges": 1, "mail_links": 1, "ai_keys": 1})])
            assert con.execute("SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgenabled<>'O'").fetchone()[0] == 0
        c.stop_if_idle()
        if not key_lost:
            assert "intact (1 lines)" in home.run("check-log")
    finally:
        assert c.stop_if_idle()
        del home.env["ONTAGIO_DB"]


@pytest.mark.parametrize("state", ["no data yet", "another installation", "damaged"])
def test_a_restore_where_nothing_can_be_compared(home, monkeypatch, state):
    """The exercise on a second server, and a restore because the data is broken: it works, and does not call everything withdrawn."""
    source, database, c = "ontagio_access0", f"ontagio_other{len(state)}", home.cluster(monkeypatch)
    home.env["ONTAGIO_DB"] = source
    try:
        dump = next(w for w in home.run("backup").split() if w.endswith(".dump"))
        if state != "no data yet":
            c.start()
            c.prepare(database)
            with c.connect(database, pg.SUPER) as con:
                con.execute("INSERT INTO orgs(slug,name) VALUES('x','X'); INSERT INTO users(org_id,email,name,pw) VALUES(1,'x@x.test','X','x')")
                if state == "damaged":
                    con.execute("ALTER TABLE users RENAME TO lost")
            c.stop_if_idle()
        home.env["ONTAGIO_DB"] = database
        out = home.run("restore", dump)
        assert "Restored:" in out and "REPEAT BY HAND" in out and "Compared" not in out and ("could not be compared" in out) == (state != "no data yet")
    finally:
        c.stop_if_idle()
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


def test_import_of_a_file_in_wal_mode(home, tmp_path):
    """Nothing is left beside the copy or the old file, and what is still in its -wal file comes along."""
    file, backups = tmp_path / "ontagio.db", home.folder / "backups"
    old_file(file, 0)
    con = sqlite3.connect(file)
    con.execute("PRAGMA journal_mode=WAL")
    con.close()
    home.env["ONTAGIO_DB"] = "ontagio_import3"
    try:
        home.run("import-sqlite", file)
        assert not list(backups.glob("*-wal")) + list(backups.glob("*-shm")) and list(tmp_path.glob("ontagio.db*")) == [file]
        con = sqlite3.connect(file)                         # the old program ended badly: the last change is only in the -wal file
        con.execute("INSERT INTO orgs(slug,name,dpo,created) VALUES('late','late','',1)")
        con.commit()
        home.env["ONTAGIO_DB"] = "ontagio_import4"
        assert "orgs 2," in home.run("import-sqlite", file)
        con.close()
        assert not list(backups.glob("*-wal")) + list(backups.glob("*-shm"))
    finally:
        del home.env["ONTAGIO_DB"]
