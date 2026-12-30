"""Every test runs against a real PostgreSQL, on a throw-away cluster (see run_all.py). With plain `pytest` one is made here."""
import os
import shutil
import tempfile
from pathlib import Path

import pytest

made = None
if "ONTAGIO_TEST_CLUSTER" not in os.environ:
    made = tempfile.mkdtemp(prefix="ontagio-test-", dir="/dev/shm" if os.path.isdir("/dev/shm") else None)
    os.environ.update(ONTAGIO_CONFIG=made + "/settings.local.json", ONTAGIO_DATA=made, ONTAGIO_TEST_CLUSTER=made, ONTAGIO_NO_DOWNLOADS="1")

from psycopg import sql                         # noqa: E402

from ontagio import auth, pg                    # noqa: E402
from ontagio.db import DB                       # noqa: E402


def pytest_unconfigure():
    if made and os.path.isdir(made):
        shutil.rmtree(made)


REAL_COST = auth._N


@pytest.fixture(autouse=True)
def cheap_passwords(monkeypatch):
    """Only the tests use a cheap hash; test_password_cost checks the real value."""
    monkeypatch.setattr(auth, "_N", 2**8)


@pytest.fixture(scope="session")
def cluster():
    c = pg.Cluster(Path(os.environ["ONTAGIO_TEST_CLUSTER"]), fast=True).start()
    yield c
    if made:
        assert c.stop_if_idle()
    else:
        c.keeper.close()


@pytest.fixture(scope="session")
def database(cluster):
    name = f"ontagio_test_{os.getpid()}"
    cluster.prepare(name)
    return name


@pytest.fixture
def root(cluster, database):
    """A superuser connection to an emptied database: for looking, and for moving time."""
    con = cluster.connect(database, pg.SUPER)
    tables = [r[0] for r in con.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename<>'schema_migrations'")]
    con.execute("SET session_replication_role=replica")             # the append-only tables refuse this otherwise
    con.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY").format(sql.SQL(",").join(map(sql.Identifier, tables))))
    con.execute("SET session_replication_role=origin")
    yield con
    con.close()


@pytest.fixture
async def db(cluster, database, root):
    d = await DB(cluster, database).open()
    yield d
    await d.close()
