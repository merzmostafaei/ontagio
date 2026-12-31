"""The account of whoever runs the installation, and that nothing is for sale any more."""
import json
import re
from pathlib import Path

import psycopg
import pytest
from ai_world import api, w            # noqa: F401
from test_signin import PW, H

from ontagio import config, desk, owner, pg
from ontagio.db import rows

ROOT = Path(__file__).resolve().parents[2]


def switch(cluster, database, mail, on):
    with cluster.connect(database, pg.SUPER) as con:
        owner.set_owner(con, mail, on)


async def test_only_one_and_only_a_customer(w, cluster, database):          # noqa: F811
    switch(cluster, database, "a@one.test", True)
    for mail, on, why in (("a@one.test", True, "already"), ("b@two.test", True, "another"), ("b@two.test", False, "not the internal"), ("x@x.test", True, "no active")):
        with pytest.raises(ValueError, match=why):
            switch(cluster, database, mail, on)
    switch(cluster, database, "a@one.test", False)
    assert w.con.execute("SELECT actor,action FROM audit WHERE action LIKE 'owner.%' ORDER BY id").fetchall() == [("local", "owner.on"), ("local", "owner.off")]


async def test_the_web_app_cannot_make_itself_the_owner(w, cluster, database):          # noqa: F811
    """Not a missing route but a missing right: none of the roles that programs use may write there."""
    switch(cluster, database, "a@one.test", True)
    for role in (pg.APP, pg.LOGIN, pg.STAFF, pg.OWNER):
        for sql in ("INSERT INTO internal_account(org_id,user_id) VALUES(1,1)", "UPDATE internal_account SET ended_at=now()", "DELETE FROM internal_account"):
            with cluster.connect(database, pg.SUPER) as con, con.transaction(force_rollback=True):
                con.execute(f"SET LOCAL ROLE {role}")
                if role == pg.OWNER:                    # it made the table; the row rules leave it nothing to do
                    con.execute("SELECT set_config('app.org','2',true)")
                try:
                    with con.transaction():
                        assert con.execute(sql).rowcount == 0, (role, sql)
                except psycopg.errors.InsufficientPrivilege:
                    pass
    async with w.ctx.db.tenant(2) as con:
        assert await rows(con, "SELECT * FROM internal_account") == []


async def test_everybody_has_everything_whatever_the_old_plan_says(w):          # noqa: F811
    """The column and the tables of the pretend payments stay as they are, and nothing reads them."""
    w.con.execute("UPDATE orgs SET plan='basico' WHERE id=1")
    s = await w.s()
    assert "billing" not in s and "plan" not in s["org"]
    await w.brute()
    n = (await w.s())["tickets"][0]["number"]
    assert (await w.do(f"tickets/{n}", action="breach", aware_at=(await w.s())["now"] - 60))[0] == 200
    assert (await w.do("incidents/1", action="save", fields={"nature": "x"}))[0] == 200 and (await w.do("incidents/1/dora", fields={}))[1] != {"error": "not_available"}
    for path in ("billing/checkout", "billing/cancel", "billing/test/x"):
        assert (await w.c.post("/api/" + path, json={"plan": "dora", "password": PW}, headers=H)).status == 404
    for method, path in (("GET", "/billing/test"), ("POST", "/billing/webhook"), ("GET", "/static/billing-test.html"), ("GET", "/static/parts/plans.js")):
        assert (await w.c.request(method, path, headers={"X-Ontagio": "1"})).status == 404
    assert w.con.execute("SELECT plan FROM orgs WHERE id=1").fetchone() == ("basico",)
    assert {t for t, in w.con.execute("SELECT table_name FROM information_schema.tables WHERE table_name LIKE 'billing_%%'")} == {"billing_accounts", "billing_cancellations", "billing_checkouts", "billing_events"}


async def test_a_desktop_that_was_saved_with_the_old_app(w):          # noqa: F811
    me = w.row("SELECT id FROM users WHERE email='a@one.test'")[0]
    w.con.execute("DELETE FROM panels WHERE user_id=%s", (me,))
    w.con.execute("INSERT INTO panels(org_id,user_id,name,pos,ic) VALUES(1,%s,'mine',0,%s)", (me, json.dumps([{"k": "plans", "c": 0, "r": 5}, {"k": "team", "c": 0, "r": 0}])))
    w.con.execute("""UPDATE users SET desk=COALESCE(desk,'{}'::jsonb)||'{"pins":["plans","alerts"]}'::jsonb WHERE org_id=1""")
    d = (await w.s())["desk"]
    assert [i["k"] for i in d["panels"][0]["ic"]] == ["team"] and d["pins"] == ["alerts"] and "plans" not in desk.APPS


def test_old_settings_still_start(tmp_path, monkeypatch):
    f = tmp_path / "s.json"
    f.write_text('{"billing": {"mode": "test"}, "base_url": "http://x.test"}')
    f.chmod(0o600)
    monkeypatch.setenv("ONTAGIO_CONFIG", str(f))
    assert "billing" not in config.read() and config.read()["base_url"] == "http://x.test"
    f.write_text('{"biling": {}}')
    with pytest.raises(SystemExit, match="unknown setting"):
        config.read()


def test_no_price_and_no_plan_in_the_pages():
    pages = [f for d in ("web", "web-staff") for f in (ROOT / d).rglob("*") if f.suffix in (".js", ".html", ".css", ".json") and not {"vendor", "dev", "node_modules"} & set(f.parts)]
    assert len(pages) > 20
    for f in pages:
        assert not re.search(r"€|B[áa]sico|/mes\b|/month|\bbilling|\bplanes\b|data-plan", f.read_text(), re.I), f
