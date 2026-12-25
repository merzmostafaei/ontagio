"""Ontagio's own PostgreSQL: a private cluster of this user, in server/data/pg, on 127.0.0.1 only and never on port 5432.
Other clusters on the machine are not touched. Passwords live in the settings file, which is not in git."""
import contextlib
import fcntl
import glob
import hashlib
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

import psycopg
from psycopg import sql

from . import config

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
SUPER, OWNER, LOGIN, APP = "ontagio_super", "ontagio_owner", "ontagio_login", "ontagio_app"
REAL, DEMO = "ontagio", "ontagio_demo"
PORTS = range(5544, 5600)


class Cluster:
    def __init__(self, folder, fast=False):
        """fast: for the tests only; does not wait for the disk."""
        self.folder, self.data, self.log = Path(folder), Path(folder) / "pg", Path(folder) / "pg.log"
        self.fast = fast
        self.set = config.load()["database"]

    # --- programs
    def program(self, name):
        version = (self.data / "PG_VERSION").read_text().strip() if (self.data / "PG_VERSION").exists() else None
        found = sorted(glob.glob(f"/usr/lib/postgresql/{version or '*'}/bin/{name}"), key=lambda p: float(p.split("/")[4]))
        path = found[-1] if found else shutil.which(name)
        if not path:
            raise SystemExit(f"PostgreSQL {version or ''} is not installed ({name} is missing). Ubuntu/Debian: sudo apt install postgresql")
        return path

    def run(self, name, *args, **more):
        """The password goes through the environment, never on the command line, where other users could see it."""
        env = {**os.environ, "PGPASSWORD": self.set["super_password"], "LC_ALL": "C"}
        done = subprocess.run([self.program(name), *map(str, args)], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, text=True, **more)
        if done.returncode:
            raise SystemExit(f"{name} failed: {done.stderr.strip()[-800:] or 'see ' + str(self.log)}")

    # --- life of the cluster
    @contextlib.contextmanager
    def lock(self):
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.folder / "pg.lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def running(self):
        return subprocess.run([self.program("pg_ctl"), "status", "-D", self.data], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

    def start(self):
        with self.lock():
            if not (self.data / "PG_VERSION").exists():
                self.create()
            if not self.running():
                # -l and DEVNULL: the server must not keep our terminal open
                self.run("pg_ctl", "start", "-w", "-t", 60, "-D", self.data, "-l", self.log)
        return self

    def create(self):
        if self.data.exists() and any(self.data.iterdir()):
            raise SystemExit(f"{self.data} is not empty and is not a PostgreSQL cluster. Nothing was changed.")
        for port in PORTS:
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)):
                    break
        else:
            raise SystemExit("no free port for PostgreSQL")
        self.set = {"port": port} | {k: secrets.token_urlsafe(24) for k in ("super_password", "owner_password", "login_password", "app_password")}
        with tempfile.NamedTemporaryFile("w", dir=self.folder) as f:                # mode 0600, gone afterwards
            f.write(self.set["super_password"])
            f.flush()
            self.run("initdb", "-D", self.data, "-U", SUPER, "--pwfile", f.name, "--auth=scram-sha-256", "-E", "UTF8", "--locale=C.UTF-8", "-k",
                     *(["--no-sync"] if self.fast else []))
        with open(self.data / "postgresql.conf", "a", encoding="utf-8") as f:
            f.write(f"\n# Ontagio\nlisten_addresses = '127.0.0.1'\nport = {port}\nunix_socket_directories = ''\nmax_connections = 40\n"
                    "shared_buffers = 64MB\ntimezone = 'UTC'\nlog_timezone = 'UTC'\npassword_encryption = scram-sha-256\n"
                    # e-mail addresses and other values stay out of the log file
                    "log_error_verbosity = terse\nlog_min_error_statement = panic\n" +
                    ("fsync = off\nsynchronous_commit = off\nfull_page_writes = off\n" if self.fast else ""))
        (self.data / "pg_hba.conf").write_text("# Ontagio: this machine only, always with a password\nhost all all 127.0.0.1/32 scram-sha-256\n")
        config.save_group("database", self.set)
        self.run("pg_ctl", "start", "-w", "-t", 60, "-D", self.data, "-l", self.log)
        with self.connect("postgres", SUPER) as con:
            for role, key in ((OWNER, "owner_password"), (LOGIN, "login_password"), (APP, "app_password")):
                con.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(self.set[key])))

    def stop_if_idle(self):
        """Stops it cleanly, unless another Ontagio program is still connected."""
        with self.lock():
            if not self.running():
                return
            with self.connect("postgres", SUPER) as con:
                others = con.execute("SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid()").fetchone()[0]
            if not others:
                self.run("pg_ctl", "stop", "-w", "-m", "fast", "-D", self.data)

    # --- databases
    def args(self, database, role):
        key = {SUPER: "super_password", OWNER: "owner_password", LOGIN: "login_password", APP: "app_password"}[role]
        return {"host": "127.0.0.1", "port": self.set["port"], "dbname": database, "user": role, "password": self.set[key], "application_name": "ontagio"}

    def connect(self, database, role):
        return psycopg.connect(**self.args(database, role), autocommit=True)

    def exists(self, database):
        with self.connect("postgres", SUPER) as con:
            return bool(con.execute("SELECT 1 FROM pg_database WHERE datname=%s", (database,)).fetchone())

    def create_database(self, database):
        with self.connect("postgres", SUPER) as con:
            name = sql.Identifier(database)
            con.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0").format(name, sql.Identifier(OWNER)))
            con.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(name))
            con.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}").format(name, sql.Identifier(LOGIN), sql.Identifier(APP)))

    def users_of(self, database):
        with self.connect("postgres", SUPER) as con:
            return con.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=%s", (database,)).fetchone()[0]

    def prepare(self, database):
        """Makes the database if it is missing and brings its schema up to date."""
        if not self.exists(database):
            self.create_database(database)
        with self.connect(database, OWNER) as con:
            migrate(con)

    def fresh_demo(self, database=DEMO):
        """The demo database is thrown away and made again. Only for names that begin with ontagio_demo."""
        assert database.startswith(DEMO)
        if self.exists(database):
            if self.users_of(database):
                raise SystemExit("The demo is already running.")
            with self.connect("postgres", SUPER) as con:
                con.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))
        self.prepare(database)

    def counts(self, database):
        with self.connect(database, SUPER) as con:
            tables = [r[0] for r in con.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1")]
            return {t: con.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(t))).fetchone()[0] for t in tables}

    # --- backup and restore
    def backup(self, file, database=REAL):
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        part = file.with_suffix(".part")
        self.run("pg_dump", "-h", "127.0.0.1", "-p", self.set["port"], "-U", SUPER, "-Fc", "-f", part, database)
        part.chmod(0o600)
        self.run("pg_restore", "--list", part)          # a file that cannot be read is no backup
        part.rename(file)

    def restore(self, file, stamp, database=REAL):
        """Into a new database first; only if that works do the names change. The one before is kept."""
        if self.exists(database) and self.users_of(database):
            raise SystemExit("Stop Ontagio first.")
        new, before = f"{database}_new_{stamp}", f"{database}_before_{stamp}"
        self.create_database(new)
        self.run("pg_restore", "-h", "127.0.0.1", "-p", self.set["port"], "-U", SUPER, "-d", new, "--exit-on-error", "--single-transaction", file)
        with self.connect(new, OWNER) as con:
            migrate(con)
        rename = sql.SQL("ALTER DATABASE {} RENAME TO {}")
        with self.connect("postgres", SUPER) as con, con.transaction():
            if self.exists(database):
                con.execute(rename.format(sql.Identifier(database), sql.Identifier(before)))
            else:
                before = None
            con.execute(rename.format(sql.Identifier(new), sql.Identifier(database)))
        return before


def migrate(con, folder=MIGRATIONS):
    """Applies the files that are missing, in order, each in one transaction. An applied file must never change."""
    con.execute("SELECT pg_advisory_lock(7001)")
    try:
        con.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version int PRIMARY KEY, name text NOT NULL, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())")
        done = {r[0]: r[1] for r in con.execute("SELECT version,sha256 FROM schema_migrations")}
        files = sorted(folder.glob("[0-9]*.sql"))
        if set(done) - {int(f.name[:4]) for f in files}:
            raise SystemExit("The database is newer than this program.")
        for f in files:
            version, text = int(f.name[:4]), f.read_text(encoding="utf-8")
            digest = hashlib.sha256(text.encode()).hexdigest()
            if version in done:
                if done[version] != digest:
                    raise SystemExit(f"{f.name} was changed after it was applied. Add a new file instead.")
                continue
            with con.transaction():
                con.execute(text)
                con.execute("INSERT INTO schema_migrations(version,name,sha256) VALUES(%s,%s,%s)", (version, f.name, digest))
    finally:
        con.execute("SELECT pg_advisory_unlock(7001)")
