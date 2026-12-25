"""python -m ontagio serve [--demo] | add-user"""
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

from . import auth, db
from .app import make_app
from .demo import seed


def add_user(con, org, email, name, password):
    slug = re.sub(r"[^a-z0-9]+", "-", org.lower()).strip("-")
    pw = auth.hash_password(password)
    with db.transaction(con):
        con.execute("INSERT OR IGNORE INTO orgs(slug,name,created) VALUES(?,?,?)", (slug, org, time.time()))
        org_id = con.execute("SELECT id FROM orgs WHERE slug=?", (slug,)).fetchone()[0]
        con.execute("INSERT INTO users(org_id,email,name,pw,created) VALUES(?,?,?,?,?)", (org_id, email.strip().lower(), name, pw, time.time()))
    return org_id


def main():
    p = argparse.ArgumentParser(prog="ontagio")
    p.add_argument("command", choices=["serve", "add-user"])
    p.add_argument("--demo", action="store_true", help="invented data in memory, nothing is saved")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--behind-https", action="store_true", help="a proxy on this machine serves HTTPS")
    a = p.parse_args()
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    if a.demo:
        con = db.connect(":memory:")
        password = secrets.token_urlsafe(12)
        seed(con, add_user(con, "Demo S.L.", "demo@ontagio.local", "Demo", password))
        print(f"\nDEMO, invented data.  http://localhost:{a.port}   demo@ontagio.local   {password}\n", flush=True)
    else:
        folder = Path(os.environ.get("ONTAGIO_DATA", Path(__file__).resolve().parents[2] / "data"))
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        con = db.connect(folder / "ontagio.db")
    if a.command == "add-user":
        org, email, name = input("Company: ").strip(), input("E-mail: ").strip(), input("Name: ").strip()
        password = getpass.getpass("Password (12 or more characters): ")
        if password != getpass.getpass("Again: "):
            sys.exit("The passwords are different.")
        try:
            add_user(con, org, email, name, password)
        except Exception as exc:
            sys.exit(f"Not created: {exc}")
        print("Created.")
        return
    if not ipaddress.ip_address(a.host).is_loopback:
        sys.exit("Ontagio only listens on this machine. For the network, put an HTTPS proxy in front (--behind-https).")
    if not a.demo and not con.execute("SELECT 1 FROM users").fetchone():
        sys.exit("No user yet. Run: ./run.sh add-user")
    web.run_app(make_app(con, demo=a.demo, secure_cookie=a.behind_https), host=a.host, port=a.port, print=None)


main()
