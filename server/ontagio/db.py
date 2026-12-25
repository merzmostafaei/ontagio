"""SQLite storage. Every client row carries org_id, and every query made for a client filters by it."""
import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS orgs(
  id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  dpo TEXT NOT NULL DEFAULT '', plan TEXT NOT NULL DEFAULT 'basico', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id), email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL, pw TEXT NOT NULL, layout TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS agents(
  id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id), name TEXT NOT NULL, platform TEXT NOT NULL,
  token TEXT UNIQUE NOT NULL, created REAL NOT NULL, last_seen REAL, version TEXT NOT NULL DEFAULT '',
  snapshot TEXT NOT NULL DEFAULT '{}', revoked REAL);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL, agent_id INTEGER NOT NULL REFERENCES agents(id), uid TEXT NOT NULL,
  ts REAL NOT NULL, kind TEXT NOT NULL, service TEXT NOT NULL, src_ip TEXT NOT NULL, suspicious INTEGER NOT NULL,
  data TEXT NOT NULL, UNIQUE(agent_id, uid));
CREATE INDEX IF NOT EXISTS events_org ON events(org_id, ts);
CREATE INDEX IF NOT EXISTS events_rule ON events(agent_id, kind, ts);
CREATE TABLE IF NOT EXISTS tickets(
  id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL, agent_id INTEGER NOT NULL, number INTEGER NOT NULL,
  rule TEXT NOT NULL, dedupe TEXT NOT NULL, severity TEXT NOT NULL, stage TEXT NOT NULL,
  verdict TEXT NOT NULL DEFAULT '', count INTEGER NOT NULL, first_ts REAL NOT NULL, last_ts REAL NOT NULL,
  data TEXT NOT NULL, closed_by TEXT NOT NULL DEFAULT '', closed_at REAL, UNIQUE(org_id, number));
CREATE TABLE IF NOT EXISTS incidents(
  id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL, ticket_id INTEGER UNIQUE NOT NULL REFERENCES tickets(id),
  number INTEGER NOT NULL, status TEXT NOT NULL, aware_at REAL NOT NULL, created REAL NOT NULL,
  fields TEXT NOT NULL DEFAULT '{}', approved_by TEXT NOT NULL DEFAULT '', approved_at REAL, notified_at REAL,
  dismiss_reason TEXT NOT NULL DEFAULT '', UNIQUE(org_id, number));
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL, ts REAL NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  target TEXT NOT NULL, details TEXT NOT NULL DEFAULT '{}');
"""

# Changes since the first version, one entry per step. PRAGMA user_version says how many were applied.
MIGRATIONS = ["""
ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'customer';
ALTER TABLE users ADD COLUMN lang TEXT NOT NULL DEFAULT 'es';
ALTER TABLE users ADD COLUMN totp TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN totp_new TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN totp_step INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN setup TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN setup_until REAL NOT NULL DEFAULT 0;
CREATE TABLE devices(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), token TEXT UNIQUE NOT NULL,
  browser TEXT NOT NULL, device TEXT NOT NULL, created REAL NOT NULL, last_used REAL NOT NULL, expires REAL NOT NULL);
DELETE FROM sessions;
ALTER TABLE sessions ADD COLUMN device_id INTEGER;
CREATE TABLE recovery_codes(user_id INTEGER NOT NULL REFERENCES users(id), code TEXT NOT NULL, used REAL);
CREATE TABLE challenges(
  id INTEGER PRIMARY KEY, browser_token TEXT UNIQUE NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id),
  method TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL,
  number TEXT NOT NULL DEFAULT '', link TEXT UNIQUE, code TEXT NOT NULL DEFAULT '', secret TEXT NOT NULL DEFAULT '',
  wrong INTEGER NOT NULL DEFAULT 0, sends INTEGER NOT NULL DEFAULT 0, last_send REAL NOT NULL DEFAULT 0,
  browser TEXT NOT NULL, device TEXT NOT NULL, lang TEXT NOT NULL);
CREATE TABLE mail_links(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, token TEXT UNIQUE NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id),
  data TEXT NOT NULL DEFAULT '', expires REAL NOT NULL, used REAL);
CREATE TABLE auth_log(
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, user_id INTEGER, action TEXT NOT NULL, ip TEXT NOT NULL, details TEXT NOT NULL,
  chain TEXT NOT NULL);
CREATE INDEX auth_log_user ON auth_log(user_id, action, ts);
CREATE TRIGGER auth_log_no_update BEFORE UPDATE ON auth_log BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER auth_log_no_delete BEFORE DELETE ON auth_log BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, 'append only'); END;
"""]


def migrate(con):
    done = con.execute("PRAGMA user_version").fetchone()[0]
    for n, sql in enumerate(MIGRATIONS[done:], done + 1):
        # One script, one transaction: a step is applied completely or not at all.
        try:
            con.executescript(f"BEGIN IMMEDIATE;{sql};PRAGMA user_version={n};COMMIT;")
        except sqlite3.Error:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise


def connect(path):
    con = sqlite3.connect(path, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=5000")
    con.executescript(SCHEMA)
    migrate(con)
    return con


class transaction:
    """All or nothing for a group of writes."""
    def __init__(self, con):
        self.con = con

    def __enter__(self):
        self.con.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind, *_):
        self.con.execute("COMMIT" if kind is None else "ROLLBACK")


def audit(con, org_id, actor, action, target, **details):
    con.execute("INSERT INTO audit(org_id,ts,actor,action,target,details) VALUES(?,?,?,?,?,?)",
                (org_id, time.time(), actor, action, target, json.dumps(details, ensure_ascii=False)))


def next_number(con, table, org_id):
    assert table in ("tickets", "incidents")
    return con.execute(f"SELECT COALESCE(MAX(number),0)+1 FROM {table} WHERE org_id=?", (org_id,)).fetchone()[0]
