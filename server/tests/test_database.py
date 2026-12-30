"""What PostgreSQL itself guarantees, whatever the program above it does."""
import asyncio
import re

import psycopg
import pytest
from psycopg.types.json import Jsonb

from ontagio import pg
from ontagio.__main__ import add_user
from ontagio.db import audit, one, rows

PW = "a long password 1"
CUSTOMER = ("orgs", "users", "devices", "sessions", "recovery_codes", "challenges", "mail_links", "auth_log", "agents", "events", "tickets", "incidents",
            "incident_history", "audit")
CATALOG = ("agent_definitions", "agent_versions", "agent_decisions", "parked_migrations", "bad_list")          # for all companies: what it holds is public
APPEND_ONLY = ("audit", "auth_log", "incident_history")


def tables(root):
    return [r[0] for r in root.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename<>'schema_migrations' ORDER BY 1")]


async def two(db):
    """Two companies with one row in every table that the app may fill."""
    out = []
    for name in ("one", "two"):
        u = await add_user(db, name, f"a@{name}.test", name, PW)
        async with db.tenant(u["org_id"]) as con:
            a = await one(con, "INSERT INTO agents(org_id,name,platform,token) VALUES(%s,%s,'x',%s) RETURNING id", (u["org_id"], name, name))
            await con.execute("INSERT INTO events(org_id,agent_id,uid,ts,kind,service,src_ip,suspicious,data) VALUES(%s,%s,'u',now(),'k','s','',false,'{}')", (u["org_id"], a["id"]))
            t = await one(con, "INSERT INTO tickets(org_id,agent_id,number,rule,dedupe,severity,stage,count,first_ts,last_ts,data) "
                          "VALUES(%s,%s,1,'r',%s,'low','L1',1,now(),now(),'{}') RETURNING id", (u["org_id"], a["id"], name))
            i = await one(con, "INSERT INTO incidents(org_id,ticket_id,number,status,aware_at) VALUES(%s,%s,1,'open',now()) RETURNING id", (u["org_id"], t["id"]))
            await con.execute("INSERT INTO incident_history(org_id,incident_id,user_id,action,status,fields) VALUES(%s,%s,%s,'open','open',%s)", (u["org_id"], i["id"], u["id"], Jsonb({})))
            await audit(con, u["org_id"], u["id"], "x", "y")
        out.append({"org": u["org_id"], "user": u["id"], "agent": a["id"], "ticket": t["id"], "incident": i["id"]})
    return out


async def refused(db, org, sql, args=()):
    with pytest.raises(psycopg.Error) as e:
        async with db.tenant(org) as con:
            await con.execute(sql, args)
    return e.value


def test_roles_have_no_special_rights(root):
    found = {r[0]: r[1:] for r in root.execute("SELECT rolname,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolreplication FROM pg_roles WHERE rolname IN ('ontagio_app','ontagio_login','ontagio_owner','ontagio_staff')")}
    assert len(found) == 4 and all(not any(v) for v in found.values())
    assert {r[0] for r in root.execute("SELECT tableowner FROM pg_tables WHERE schemaname='public'")} == {"ontagio_owner"}
    assert not root.execute("SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname LIKE 'ontagio%'").fetchone()


def test_every_table_is_protected(root):
    assert set(tables(root)) >= set(CUSTOMER)
    for t in tables(root):
        assert root.execute("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid=%s::regclass", (t,)).fetchone()[0], f"{t} has no forced row security"
        assert t == "orgs" or t in CATALOG or root.execute("SELECT 1 FROM information_schema.columns WHERE table_name=%s AND column_name='org_id'", (t,)).fetchone(), f"{t} has no org_id"
    # whatever the app may touch, its rule names the current company
    for t, using, check in root.execute("SELECT tablename,qual,with_check FROM pg_policies WHERE 'ontagio_app'=ANY(roles) OR 'public'=ANY(roles)"):
        for rule in (using, check):
            assert rule is None or "current_org()" in rule, f"{t}: {rule}"


def test_foreign_keys_restrict(root):
    """No CASCADE, no SET NULL, nothing implicit."""
    keys = root.execute("SELECT conrelid::regclass::text,conname,confdeltype::text FROM pg_constraint WHERE contype='f'").fetchall()
    assert len(keys) > 20 and [k for k in keys if k[2] != "r"] == []


async def test_a_unique_value_tells_nothing_about_another_company(db, root):
    """A company that tries another one's values gets the same answer whether they exist there or not."""
    a, b = await two(db)
    texts = []
    for uid in ("u", "never seen"):                         # company b has "u"
        e = await refused(db, a["org"], "INSERT INTO events(org_id,agent_id,uid,ts,kind,service,src_ip,suspicious,data) VALUES(%s,%s,%s,now(),'k','s','',false,'{}')", (a["org"], b["agent"], uid))
        texts.append((type(e), e.diag.message_primary, e.diag.constraint_name))
    for ticket in (b["ticket"], 9999):                      # company b has a case for its ticket
        e = await refused(db, a["org"], "INSERT INTO incidents(org_id,ticket_id,number,status,aware_at) VALUES(%s,%s,9,'open',now())", (a["org"], ticket))
        texts.append((type(e), e.diag.message_primary, e.diag.constraint_name))
    assert texts[0] == texts[1] and texts[2] == texts[3] and texts[0][0] is psycopg.errors.ForeignKeyViolation
    found = root.execute("SELECT t.relname,i.indisprimary,(SELECT string_agg(attname,',' ORDER BY k.n) FROM unnest(i.indkey) WITH ORDINALITY k(c,n) JOIN pg_attribute ON attrelid=t.oid AND attnum=k.c) "
                         "FROM pg_index i JOIN pg_class t ON t.oid=i.indrelid WHERE i.indisunique AND t.relnamespace='public'::regnamespace AND has_table_privilege('ontagio_app',t.oid,'INSERT')").fetchall()
    open_ones = {(t, c) for t, primary, c in found if not primary and not c.startswith("org_id,")}
    assert open_ones <= {("agents", "token"), ("agents", "enroll"), ("tunnels", "address"), ("tunnels", "public_key"), ("agent_definitions", "repo"), ("agent_versions", "definition_id,commit")}, "a random token cannot be guessed; anything else must begin with org_id"


def test_times_have_a_zone(root):
    assert root.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public' AND data_type='timestamp without time zone'").fetchall() == []
    assert root.execute("SHOW timezone").fetchone()[0] == "UTC"


async def test_without_a_company_there_is_nothing(db):
    await two(db)
    async with db.app.connection() as con:
        for t in ("orgs", "agents", "events", "tickets", "incidents", "incident_history", "audit"):
            assert await rows(con, f"SELECT * FROM {t}") == []
        assert await rows(con, "SELECT id FROM users") == []


async def test_a_connection_given_back_keeps_no_company(db):
    a, b = await two(db)

    async def work(n):
        me = (a, b)[n % 2]
        try:
            async with db.tenant(me["org"]) as con:
                await asyncio.sleep(0)
                assert {r["org_id"] for r in await rows(con, "SELECT org_id FROM tickets")} == {me["org"]}
                if n % 3 == 0:
                    raise KeyError                  # also after a failure
        except KeyError:
            pass
    await asyncio.gather(*(work(n) for n in range(60)))
    held = [await db.app.getconn() for _ in range(db.app.max_size)]
    try:
        for con in held:
            r = await one(con, "SELECT current_org() AS org,(SELECT count(*) FROM tickets) AS n")
            assert r == {"org": None, "n": 0}
    finally:
        for con in held:
            await db.app.putconn(con)


async def test_one_company_cannot_read_or_change_another(db, root):
    a, b = await two(db)
    before = {t: root.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in tables(root)}
    async with db.tenant(a["org"]) as con:
        for t in ("events", "tickets", "incidents", "incident_history", "audit", "agents"):
            assert {r["org_id"] for r in await rows(con, f"SELECT org_id FROM {t}")} == {a["org"]}
        assert [r["id"] for r in await rows(con, "SELECT id FROM orgs")] == [a["org"]] and [r["id"] for r in await rows(con, "SELECT id FROM users")] == [a["user"]]
        for sql in ("UPDATE tickets SET verdict='x' WHERE org_id=%s", "UPDATE incidents SET status='approved' WHERE org_id=%s", "UPDATE agents SET name='x' WHERE org_id=%s",
                    "UPDATE orgs SET name='x' WHERE id=%s", "DELETE FROM events WHERE org_id=%s"):
            assert (await con.execute(sql, (b["org"],))).rowcount == 0
        assert (await con.execute("UPDATE users SET layout='{}' WHERE id=%s", (b["user"],))).rowcount == 0
    for sql, args in (("INSERT INTO agents(org_id,name,platform,token) VALUES(%s,'x','x','new')", (b["org"],)), ("INSERT INTO audit(org_id,actor,action,target) VALUES(%s,'rules','x','y')", (b["org"],)),
                      ("UPDATE tickets SET org_id=%s", (b["org"],)), ("UPDATE incidents SET org_id=%s", (b["org"],))):
        assert "row-level security" in str(await refused(db, a["org"], sql, args))
    # and a row of one's own cannot point into another company
    assert isinstance(await refused(db, a["org"], "INSERT INTO events(org_id,agent_id,uid,ts,kind,service,src_ip,suspicious,data) VALUES(%s,%s,'z',now(),'k','s','',false,'{}')",
                                    (a["org"], b["agent"])), psycopg.errors.ForeignKeyViolation)
    assert before == {t: root.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in tables(root)}


async def test_rights_of_the_app_and_of_sign_in(db, root):
    a, _ = await two(db)
    denied = psycopg.errors.InsufficientPrivilege
    for sql in ("SELECT pw FROM users", "SELECT totp FROM users", "SELECT * FROM sessions", "SELECT * FROM recovery_codes", "SELECT * FROM challenges", "SELECT * FROM auth_log",
                "UPDATE users SET role='admin'", "UPDATE orgs SET plan='dora'", "CREATE TABLE x(y int)", "ALTER TABLE tickets DISABLE ROW LEVEL SECURITY", "SET ROLE ontagio_owner"):
        assert isinstance(await refused(db, a["org"], sql), denied), sql
    for sql in ("SELECT * FROM tickets", "SELECT * FROM incidents", "SELECT * FROM events", "SELECT * FROM audit", "SELECT snapshot FROM agents"):
        with pytest.raises(denied):
            async with db.door() as con:
                await con.execute(sql)
    for t in ("orgs", "users", "tickets", "incidents", "staff_assignments", "ticket_comments", *APPEND_ONLY):
        for role in ("ontagio_app", "ontagio_login", "ontagio_staff"):
            assert not root.execute("SELECT has_table_privilege(%s,%s,'DELETE') OR has_table_privilege(%s,%s,'TRUNCATE')", (role, t, role, t)).fetchone()[0], (role, t)


async def test_records_cannot_be_changed(db, root):
    a, _ = await two(db)
    for t in APPEND_ONLY:
        for role in ("ontagio_app", "ontagio_login", "ontagio_staff"):
            for right in ("UPDATE", "DELETE", "TRUNCATE"):
                assert not root.execute("SELECT has_table_privilege(%s,%s,%s)", (role, t, right)).fetchone()[0]
            assert not root.execute("SELECT has_any_column_privilege(%s,%s,'UPDATE')", (role, t)).fetchone()[0]
        for sql in (f"UPDATE {t} SET action='x'", f"DELETE FROM {t}", f"TRUNCATE {t}"):
            if t != "auth_log":
                assert isinstance(await refused(db, a["org"], sql), psycopg.errors.InsufficientPrivilege)
            with pytest.raises(psycopg.Error, match="append only"):         # not even the superuser, by mistake
                root.execute(sql)


async def test_no_names_in_the_records(db, root):
    a, _ = await two(db)
    text = "\n".join(str(r) for t in APPEND_ONLY for r in root.execute(f"SELECT * FROM {t}"))
    assert text and "@" not in text
    with pytest.raises(psycopg.errors.CheckViolation):
        root.execute("INSERT INTO audit(org_id,actor,action,target) VALUES(%s,'user','x','y')", (a["org"],))         # a person without a number


def test_migrations(cluster, tmp_path):
    name = "ontagio_test_migrations"
    cluster.create_database(name)
    (tmp_path / "0001_a.sql").write_text("CREATE TABLE a(x int);")
    (tmp_path / "0002_b.sql").write_text("CREATE TABLE b(x int); SELECT 1/0;")
    with cluster.connect(name, pg.OWNER) as con:
        with pytest.raises(psycopg.errors.DivisionByZero):
            pg.migrate(con, tmp_path)
        there = "SELECT to_regclass('a') IS NOT NULL, to_regclass('b') IS NOT NULL, (SELECT array_agg(version) FROM schema_migrations)"
        assert con.execute(there).fetchone() == (True, False, [1])          # all of a file, or nothing
        (tmp_path / "0002_b.sql").write_text("CREATE TABLE b(x int);")
        for _ in range(2):
            pg.migrate(con, tmp_path)
        assert con.execute(there).fetchone() == (True, True, [1, 2])
        (tmp_path / "0001_a.sql").write_text("CREATE TABLE a(x bigint);")
        with pytest.raises(SystemExit, match="changed after it was applied"):
            pg.migrate(con, tmp_path)
        (tmp_path / "0001_a.sql").write_text("CREATE TABLE a(x int);")
        (tmp_path / "0002_b.sql").unlink()
        with pytest.raises(SystemExit, match="newer"):
            pg.migrate(con, tmp_path)


def test_migration_files():
    names = sorted(f.name for f in pg.MIGRATIONS.glob("*.sql"))
    assert names[0].startswith("0001") and all(re.fullmatch(r"\d{4}_\w+\.sql", n) for n in names) and len({n[:4] for n in names}) == len(names)
    for f in pg.MIGRATIONS.glob("*.sql"):
        text = re.sub(r"--.*", "", f.read_text()).upper()
        assert "CASCADE" not in text and "SET NULL" not in text, f.name


def test_only_this_machine_and_only_with_a_password(cluster, database):
    good = cluster.args(database, pg.APP)
    assert cluster.set["port"] != 5432
    for wrong in ({"password": "wrong"}, {"password": None}, {"host": "/tmp"}):
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(**(good | wrong), connect_timeout=3)
    with cluster.connect(database, pg.SUPER) as con:
        assert con.execute("SHOW listen_addresses").fetchone()[0] == "127.0.0.1" and con.execute("SHOW unix_socket_directories").fetchone()[0] == ""
        assert con.execute("SHOW data_checksums").fetchone()[0] == "on"


def test_going_back_and_forth_loses_nothing(db, root, cluster, tmp_path):
    """An earlier release opens the database, works with it, and the newer one finds all that it had."""
    old, new = tmp_path / "old", tmp_path / "new"
    for folder, files in ((old, {"0001_a.sql": "CREATE TABLE a(x int);"}),
                          (new, {"0001_a.sql": "CREATE TABLE a(x int);", "0002_b.sql": "-- parkable\nCREATE TABLE b(x int); ALTER TABLE a ADD y int NOT NULL DEFAULT 7;"})):
        folder.mkdir()
        for name, text in files.items():
            (folder / name).write_text(text)
    name = "ontagio_test_park"
    cluster.create_database(name)
    try:
        with cluster.connect(name, pg.OWNER) as con:
            pg.migrate(con, new)
            con.execute("INSERT INTO a VALUES(1,8); INSERT INTO b VALUES(5)")
            with pytest.raises(SystemExit, match="newer"):
                pg.migrate(con, old)
            assert pg.park(con, 1, new) == ["0002_b.sql"] and pg.park(con, 1, new) == []
            pg.migrate(con, old)
            con.execute("INSERT INTO a(x) VALUES(2)")
            pg.migrate(con, new)
            assert con.execute("SELECT x,y FROM a ORDER BY x").fetchall() == [(1, 8), (2, 7)] and con.execute("SELECT x FROM b").fetchall() == [(5,)]
            assert con.execute("SELECT version FROM schema_migrations ORDER BY 1").fetchall() == [(1,), (2,)] and not con.execute("SELECT 1 FROM parked_migrations").fetchone()
            with pytest.raises(SystemExit, match="needs a backup"):
                pg.park(con, 0, new)                    # 0001 is no addition
            pg.park(con, 1, new)
            (new / "0002_b.sql").write_text("-- parkable\nCREATE TABLE c(x int);")
            with pytest.raises(SystemExit, match="another release"):
                pg.migrate(con, new)
    finally:
        with cluster.connect("postgres", pg.SUPER) as con:
            con.execute(f"DROP DATABASE {name}")
