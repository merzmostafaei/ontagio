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


def connect(path):
    con = sqlite3.connect(path, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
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
