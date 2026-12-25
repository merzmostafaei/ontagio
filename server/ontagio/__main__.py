"""python -m ontagio serve [--demo] | add-user | add-staff | reset-2fa | reset-password | check-log"""
import argparse
import getpass
import ipaddress
import logging
import os
import re
import secrets
import sys
import time
from pathlib import Path

from aiohttp import web

from . import auth, authlog, config, db, keys as keyfile, mail, signin
from .app import make_app
from .demo import seed

STAFF_ORG = "_ontagio"              # no company can get this short name


def add_user(con, org, email, name, password, role="customer"):
    slug = STAFF_ORG if role != "customer" else re.sub(r"[^a-z0-9]+", "-", org.lower()).strip("-")
    if not slug or not name.strip():
        raise ValueError("the company and the name are needed")
    email, pw = signin.valid_email(email), auth.hash_password(password)
    with db.transaction(con):
        con.execute("INSERT OR IGNORE INTO orgs(slug,name,created) VALUES(?,?,?)", (slug, org, time.time()))
        org_id = con.execute("SELECT id FROM orgs WHERE slug=?", (slug,)).fetchone()[0]
        con.execute("INSERT INTO users(org_id,email,name,pw,created,role) VALUES(?,?,?,?,?,?)", (org_id, email, name, pw, time.time(), role))
    return org_id


def ask_password():
    password = getpass.getpass("Password (12 or more characters): ")
    if password != getpass.getpass("Again: "):
        sys.exit("The passwords are different.")
    return password


def local_command(a, con, keys):
    if a.command == "check-log":
        n, bad = authlog.check(con, keys)
        sys.exit(f"The sign-in log was changed at line {bad}." if bad else f"The sign-in log is intact ({n} lines).")
    if a.command in ("add-user", "add-staff"):
        staff = a.command == "add-staff"
        org = "Ontagio" if staff else input("Company: ").strip()
        email, name = input("E-mail: ").strip(), input("Name: ").strip()
        role = input("Role (staff, operator or admin): ").strip() if staff else "customer"
        if staff and role not in signin.STAFF:
            sys.exit("Unknown role.")
        try:
            add_user(con, org, email, name, ask_password(), role)
        except Exception as exc:
            sys.exit(f"Not created: {exc}")
        print("Created.")
    else:
        email = input("E-mail: ").strip().lower()
    u = con.execute("SELECT * FROM users WHERE email=?", (email.lower(),)).fetchone()
    if not u:
        sys.exit("There is no such user.")
    if a.command == "reset-password":
        pw = auth.hash_password(ask_password())
        with db.transaction(con):
            con.execute("UPDATE users SET pw=? WHERE id=?", (pw, u["id"]))
            signin.forget(con, u["id"])
            authlog.write(con, keys, u["id"], "password.local")
        print("Changed. The second step stays as it was.")
    if a.command == "reset-2fa":
        with db.transaction(con):
            signin.reset_second_factor(con, keys, u)
        print("Second step reset; all sessions and devices are signed out.")
    if u["role"] in signin.STAFF and a.command != "reset-password":
        print(f"Setup code for the authenticator app, good for 24 hours and shown only now: {signin.setup_code(con, keys, u['id'])}")


def main():
    p = argparse.ArgumentParser(prog="ontagio")
    p.add_argument("command", choices=["serve", "add-user", "add-staff", "reset-2fa", "reset-password", "check-log"])
    p.add_argument("--demo", action="store_true", help="invented data in memory, nothing is saved")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--behind-https", action="store_true", help="a proxy on this machine serves HTTPS")
    a = p.parse_args()
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    if a.demo:
        cfg, con, keys, mailer = config.merge(config.DEFAULTS, {}), db.connect(":memory:"), keyfile.Keys(secrets.token_bytes(32)), mail.MemoryMailer()
        password = secrets.token_urlsafe(12)
        seed(con, add_user(con, "Demo S.L.", "demo@example.com", "Demo", password))
        print(f"\nDEMO, invented data.  http://localhost:{a.port}   demo@example.com   {password}"
              f"\nIts invented mailbox:  http://localhost:{a.port}/demo/mail\n", flush=True)
    else:
        cfg = config.load()
        folder = Path(os.environ.get("ONTAGIO_DATA", Path(__file__).resolve().parents[2] / "data"))
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        con, keys = db.connect(folder / "ontagio.db"), keyfile.load(folder / "server.key")
        mailer = mail.FileMailer(folder / "mail")
    if a.command != "serve":
        return local_command(a, con, keys)
    if not ipaddress.ip_address(a.host).is_loopback:
        sys.exit("Ontagio only listens on this machine. For the network, put an HTTPS proxy in front (--behind-https).")
    if not a.demo and not con.execute("SELECT 1 FROM users").fetchone():
        sys.exit("No user yet. Run: ./run.sh add-user")
    if a.behind_https and not cfg["base_url"].startswith("https://"):
        sys.exit("config: base_url must be the https:// address that people open.")
    if not a.demo:
        print(f"http://localhost:{a.port}   No mail account yet: messages are saved in {folder / 'mail'}", flush=True)
    door = signin.SignIn(con, keys, mailer, cfg["base_url"] or f"http://localhost:{a.port}", cfg["timezone"])
    web.run_app(make_app(con, door, demo=a.demo, secure_cookie=a.behind_https), host=a.host, port=a.port, print=None)


if __name__ == "__main__":
    main()
