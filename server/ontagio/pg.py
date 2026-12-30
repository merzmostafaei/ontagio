"""Ontagio's own PostgreSQL: a private cluster of this user, in server/data/pg, on 127.0.0.1 only and never on port 5432.
Other clusters on the machine are not touched. Passwords live in the settings file, which is not in git."""
import contextlib
import fcntl
import glob
import hashlib
import os
import random
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import psycopg
from psycopg import sql

from . import config

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
SUPER, OWNER, LOGIN, APP, STAFF = "ontagio_super", "ontagio_owner", "ontagio_login", "ontagio_app", "ontagio_staff"
PASSWORD = {SUPER: "super_password", OWNER: "owner_password", LOGIN: "login_password", APP: "app_password"}          # in the settings file; for STAFF see roles()
REAL, DEMO = "ontagio", "ontagio_demo"
PORTS = range(5544, 5600)


def free(port):
    """Nobody answers there, and we may take it."""
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def free_port():
    ports = list(PORTS)
    random.shuffle(ports)               # two clusters made at the same moment should not choose the same one
    for port in ports:
        if free(port):
            return port
    raise SystemExit("no free port for PostgreSQL")


class Cluster:
    def __init__(self, folder, fast=False):
        """fast: for the tests only; does not wait for the disk."""
        self.folder, self.data, self.log = Path(folder), Path(folder) / "pg", Path(folder) / "pg.log"
        self.fast = fast
        self.set, self.keeper, self.staff_password = config.load()["database"], None, ""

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
        env = {**os.environ, "PGPASSWORD": self.set["super_password"], "PGREQUIREAUTH": "scram-sha-256", "LC_ALL": "C"}
        done = subprocess.run([self.program(name), *map(str, args)], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, text=True, start_new_session=True, **more)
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

    def join(self, seconds=90):
        """For a program that must never start or stop PostgreSQL itself (the staff app as a service): waits until another one has."""
        end = time.monotonic() + seconds
        while True:
            self.set = config.load()["database"]
            if self.set["super_password"] and (self.data / "PG_VERSION").exists() and self.running():
                with contextlib.suppress(psycopg.OperationalError), self.lock():          # it may still be starting
                    self.roles()
                    self.keeper = self.connect("postgres", APP)
                    return self
            if time.monotonic() > end:
                raise SystemExit("The console is not running, and this program does not start its database.")
            time.sleep(.5)

    def roles(self):
        """The caller holds lock(). The password of the staff's role has a file of its own: an earlier release refuses a settings file with
        a name that it does not know, and could not start again after a failed update. If the file is missing, it is simply made again."""
        file = self.folder / "staff.password"
        if not file.exists() or file.stat().st_mode & 0o077 or not file.read_text(encoding="utf-8").strip():
            part = file.with_name("staff.password.part")
            part.unlink(missing_ok=True)
            with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
                f.write(secrets.token_urlsafe(24) + "\n")
            part.replace(file)
        self.staff_password = file.read_text(encoding="utf-8").strip()
        with self.connect("postgres", SUPER) as con:
            there = {r[0] for r in con.execute("SELECT rolname FROM pg_roles")}
            for role in (OWNER, LOGIN, APP, STAFF):
                if role in there and role != STAFF:
                    continue
                con.execute(sql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT PASSWORD {}").format(
                    sql.SQL("ALTER" if role in there else "CREATE"), sql.Identifier(role), sql.Literal(self.password(role))))

    def start(self):
        """Starts it if nobody else did. The keeper connection tells other Ontagio programs that it is in use."""
        with self.lock():
            self.set = config.load()["database"]
            if not (self.data / "PG_VERSION").exists():
                self.create()
            if not self.set["super_password"]:
                raise SystemExit(f"{config.where()} has no database passwords, but {self.data} exists. Put that settings file back.")
            if not self.running():
                self.settle_port()
                # -l and DEVNULL: the server must not keep our terminal open
                self.run("pg_ctl", "start", "-w", "-t", 60, "-D", self.data, "-l", self.log)
            self.roles()
            self.keeper = self.connect("postgres", APP)
        return self

    def settle_port(self):
        """Another program may have taken our port while we were off."""
        if free(self.set["port"]):
            return
        self.set = self.set | {"port": free_port()}
        conf = self.data / "postgresql.conf"
        conf.write_text(re.sub(r"(?m)^port = \d+$", f"port = {self.set['port']}", conf.read_text(encoding="utf-8")), encoding="utf-8")
        config.save_group("database", self.set)

    def create(self):
        """In pg.new first; it gets its name when it is complete and its passwords are saved."""
        new = self.folder / "pg.new"
        if self.data.exists() or new.exists():
            raise SystemExit(f"{self.data if self.data.exists() else new} is there but is not a finished PostgreSQL cluster. Nothing was changed.")
        if self.set["super_password"]:
            raise SystemExit(f"{config.where()} already holds the passwords of another database than {self.data}. Nothing was changed.")
        port = free_port()
        self.set = {"port": port} | {k: secrets.token_urlsafe(24) for k in PASSWORD.values()}
        with tempfile.NamedTemporaryFile("w", dir=self.folder) as f:                # mode 0600, gone afterwards
            f.write(self.set["super_password"])
            f.flush()
            self.run("initdb", "-D", new, "-U", SUPER, "--pwfile", f.name, "--auth=scram-sha-256", "-E", "UTF8", "--locale=C.UTF-8", "-k",
                     *(["--no-sync"] if self.fast else []))
        with open(new / "postgresql.conf", "a", encoding="utf-8") as f:
            f.write(f"\n# Ontagio\nlisten_addresses = '127.0.0.1'\nport = {port}\nunix_socket_directories = ''\nmax_connections = 40\n"
                    "shared_buffers = 64MB\ntimezone = 'UTC'\nlog_timezone = 'UTC'\npassword_encryption = scram-sha-256\n"
                    # e-mail addresses and other values stay out of the log file
                    "log_error_verbosity = terse\nlog_min_error_statement = panic\n" +
                    ("fsync = off\nsynchronous_commit = off\nfull_page_writes = off\nmax_connections = 100\n" if self.fast else ""))
        (new / "pg_hba.conf").write_text("# Ontagio: this machine only, always with a password\nhost all all 127.0.0.1/32 scram-sha-256\n")
        config.save_group("database", self.set)
        new.rename(self.data)

    def leave(self):
        """After join(): PostgreSQL stays as it is."""
        if self.keeper:
            self.keeper.close()

    def stop_if_idle(self):
        """Stops it cleanly, unless another Ontagio program is still connected."""
        self.leave()
        with self.lock():
            if not self.running():
                return True
            with self.connect("postgres", SUPER) as con:
                for _ in range(20):             # our own connections need a moment to disappear
                    others = con.execute("SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid()").fetchone()[0]
                    if not others:
                        break
                    time.sleep(.05)
            if others:
                return False
            # on a slow disk, writing everything out after a restore takes more than half a minute
            self.run("pg_ctl", "stop", "-w", "-t", 100, "-m", "fast", "-D", self.data)
            return True

    # --- databases
    def password(self, role):
        return self.staff_password if role == STAFF else self.set[PASSWORD[role]]

    def args(self, database, role):
        return {"host": "127.0.0.1", "port": self.set["port"], "dbname": database, "user": role, "password": self.password(role), "application_name": "ontagio",
                "require_auth": "scram-sha-256"}           # another program on our port must not be handed the password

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
            con.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}, {}").format(name, sql.Identifier(LOGIN), sql.Identifier(APP), sql.Identifier(STAFF)))

    def users_of(self, database):
        with self.connect("postgres", SUPER) as con:
            return con.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=%s", (database,)).fetchone()[0]

    def prepare(self, database):
        """Makes the database if it is missing and brings its schema up to date."""
        with self.lock():                   # two programs may start at the same moment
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

    def restore(self, file, stamp, database=REAL, check=lambda con: None):
        """Into a new database first; only if that works, and `check` accepts it (restore.py also ends old access there), do the names change. The one before is kept."""
        if self.exists(database) and self.users_of(database):
            raise SystemExit("Stop Ontagio first.")
        new, before = f"{database}_new_{stamp}", f"{database}_before_{stamp}"
        self.create_database(new)
        try:
            self.run("pg_restore", "-h", "127.0.0.1", "-p", self.set["port"], "-U", SUPER, "-d", new, "--exit-on-error", "--single-transaction", file)
            with self.connect(new, OWNER) as con:
                migrate(con)
            with self.connect(new, SUPER) as con:
                check(con)
        except BaseException:
            with self.connect("postgres", SUPER) as con:            # only the half-filled one that we made a moment ago
                con.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(new)))
            raise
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
        # An earlier release was used in between: what this one had added is still there, only set aside by park().
        if con.execute("SELECT to_regclass('public.parked_migrations')").fetchone()[0]:
            known = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
            for name, digest in con.execute("SELECT name,sha256 FROM parked_migrations").fetchall():
                if known.get(name, digest) != digest:
                    raise SystemExit(f"The database has changes of another release ({name}), which this program does not know in this form.")
            with con.transaction():         # what this program does not know at all stays aside for the one that does
                for r in con.execute("DELETE FROM parked_migrations WHERE name=ANY(%s) RETURNING version,name,sha256,applied_at", (list(known),)).fetchall():
                    con.execute("INSERT INTO schema_migrations(version,name,sha256,applied_at) VALUES(%s,%s,%s,%s)", r)
                    done[r[0]] = r[2]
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


PARKABLE = "-- parkable"        # first line of a migration that only adds, so the release before it works with the same database


def park(con, last, folder=MIGRATIONS):
    """Before going back to an earlier release that knows the migrations up to `last`: sets the newer ones aside, without touching any data.
    That release then opens the database as its own, and migrate() of this one finds everything again. Returns the names."""
    con.execute("SELECT pg_advisory_lock(7001)")
    try:
        newer = con.execute("SELECT version,name FROM schema_migrations WHERE version>%s ORDER BY version", (last,)).fetchall()
        for _, name in newer:
            f = folder / name
            if not f.exists() or not f.read_text(encoding="utf-8").startswith(PARKABLE):
                raise SystemExit(f"{name} changed what was there. An earlier release needs a backup from before it. Nothing was changed.")
        with con.transaction():
            con.execute("CREATE TABLE IF NOT EXISTS parked_migrations(version int PRIMARY KEY, name text NOT NULL, sha256 text NOT NULL, applied_at timestamptz NOT NULL)")
            con.execute("INSERT INTO parked_migrations SELECT version,name,sha256,applied_at FROM schema_migrations WHERE version>%s", (last,))
            con.execute("DELETE FROM schema_migrations WHERE version>%s", (last,))
        return [name for _, name in newer]
    finally:
        con.execute("SELECT pg_advisory_unlock(7001)")
