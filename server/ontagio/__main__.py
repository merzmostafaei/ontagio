"""python -m ontagio serve [--demo] | serve-staff [--demo] | stop | add-user | add-staff | reset-2fa | reset-password | check-log |
deactivate-user | erase-user | deactivate-org | backup | restore FILE [--key-lost] | new-key | import-sqlite FILE | alert-operator WORD |
internal-account on|off | other-items"""
import argparse
import asyncio
import getpass
import ipaddress
import json
import logging
import os
import re
import secrets
import signal
import socket
import sys
import time
from pathlib import Path

import psycopg
from aiohttp import web

from . import alerts, auth, authlog, billing, catalog, config, keys as keyfile, mail, models, people, pg, restore, signin, sqlite_import, staff, watch
from .app import make_app, make_entrance
from .cases import AEPD_SECONDS
from .db import DB, StaffDB, lock_org, now, one, rows
from .demo import seed, seed_agents, seed_staff
from .errors import Refused
from .people import STAFF_ORG
from .web_tools import Ctx

COMMANDS = ("serve", "serve-staff", "stop", "add-user", "add-staff", "reset-2fa", "reset-password", "check-log",
            "deactivate-user", "erase-user", "deactivate-org", "backup", "restore", "new-key", "import-sqlite", "alert-operator", "internal-account", "other-items", "park", "allow-model")


async def add_user(db, org, email, name, password, role="customer"):
    slug = STAFF_ORG if role in signin.STAFF else re.sub(r"[^a-z0-9]+", "-", org.lower()).strip("-")
    if not slug or not name.strip():
        raise ValueError("the company and the name are needed")
    email, pw = signin.valid_email(email), auth.hash_password(password)
    async with db.door() as con:
        await con.execute("INSERT INTO orgs(slug,name) VALUES(%s,%s) ON CONFLICT (slug) DO NOTHING", (slug, org))
        await lock_org(con, (await one(con, "SELECT id FROM orgs WHERE slug=%s", (slug,)))["id"])          # it may be deactivated at this moment
        o = await one(con, "SELECT id,deactivated_at FROM orgs WHERE slug=%s", (slug,))
        if o["deactivated_at"]:
            raise ValueError("this company is deactivated")
        if await one(con, "SELECT 1 FROM users WHERE email=%s AND deactivated_at IS NULL", (email,)):
            raise ValueError("this e-mail already has an account")
        return await one(con, "INSERT INTO users(org_id,email,name,pw,role) VALUES(%s,%s,%s,%s,%s) RETURNING *", (o["id"], email, name, pw, role))


def ask_password():
    password = getpass.getpass("Password (12 or more characters): ")
    if password != getpass.getpass("Again: "):
        sys.exit("The passwords are different.")
    return password


async def local_command(a, cluster, database, keys):
    db = await DB(cluster, database).open()
    try:
        if a.command == "check-log":
            async with db.door() as con:
                n, bad = await authlog.check(con, keys)
                older = (await one(con, "SELECT COUNT(*) AS n FROM auth_log"))["n"] - n
            if bad:
                sys.exit(f"The sign-in log was changed at line {bad}, or server.key is not the one of this data.")
            return print(f"The sign-in log is intact ({n} lines)." + (f" {older} older lines cannot be checked: their key was lost." if older else ""))
        if a.command == "new-key":
            async with db.door() as con:
                people = await rows(con, "SELECT u.* FROM users u WHERE totp<>'' OR totp_new<>'' OR setup<>'' OR EXISTS(SELECT 1 FROM recovery_codes r WHERE r.user_id=u.id) "
                                    "ORDER BY id FOR NO KEY UPDATE OF u")
                await authlog.write(con, keys, None, "key.new")             # the chain begins again here
                for u in people:
                    await signin.reset_second_factor(con, keys, u)
            return print(f"There is a new server.key. Save it now, apart from the backups. The authenticator app was removed for {len(people)} people.\n"
                         "Customers sign in with e-mail again. For everybody of the staff run reset-2fa: it prints a new setup code.")
        if a.command in ("deactivate-user", "erase-user", "deactivate-org"):
            return await leaving(db, keys, a.command, cluster.folder / "mail")
        if a.command in ("add-user", "add-staff"):
            staff = a.command == "add-staff"
            org = "Ontagio" if staff else input("Company: ").strip()
            email, name = input("E-mail: ").strip(), input("Name: ").strip()
            role = input("Role (staff, operator or admin): ").strip() if staff else "customer"
            if staff and role not in signin.STAFF:
                sys.exit("Unknown role.")
            try:
                await add_user(db, org, email, name, ask_password(), role)
            except ValueError as exc:
                sys.exit(f"Not created: {exc}")
            print("Created.")
        else:
            email = input("E-mail: ").strip()
        async with db.door() as con:
            u = await signin.user_by_email(con, email.strip().lower())
        if not u:
            sys.exit("There is no such active user.")
        if a.command == "reset-password":
            pw = auth.hash_password(ask_password())
            async with db.door() as con:
                await signin.locked_user(con, u["id"])
                await con.execute("UPDATE users SET pw=%s,joined_at=COALESCE(joined_at,now()) WHERE id=%s", (pw, u["id"]))
                await signin.forget(con, u["id"])
                await authlog.write(con, keys, u, "password.local")
            print("Changed. The second step stays as it was.")
        if a.command == "reset-2fa":
            async with db.door() as con:
                await signin.locked_user(con, u["id"])
                await signin.reset_second_factor(con, keys, u)
            print("Second step reset; all sessions and devices are signed out.")
        if u["role"] in signin.STAFF and a.command != "reset-password":
            async with db.door() as con:
                code = await signin.setup_code(con, keys, u)
            print(f"Setup code for the authenticator app, good for 24 hours and shown only now: {code}\nIt is asked for at the first sign-in in the staff app.")
    finally:
        await db.close()


NO = {"last_admin": "this is the last active admin of Ontagio. Create another one first (add-staff).",
      "last_customer": "this is the last person of the company who may decide. Add another one first, or use deactivate-org for the whole company.",
      "staff_company": "this is Ontagio itself.", "already_deactivated": "it is already deactivated.", "confirmation_needed": "the sentence was not typed exactly like that."}


def clocks(c):
    if not c["n"]:
        return "no open breach cases"
    left = int((c["aware_at"] - now()).total_seconds()) + AEPD_SECONDS
    h, m = abs(left) // 3600, abs(left) % 3600 // 60
    return f"BREACH CASES NOT FINISHED: {c['n']}. " + (f"Of the 72 hours of the oldest {h} h {m} min are left" if left > 0 else f"The 72 hours of the oldest ended {h} h {m} min ago")


async def leaving(db, keys, command, letters):
    """deactivate-user, erase-user, deactivate-org: shows who it is, asks for a typed sentence, and only then does it."""
    try:
        if command == "deactivate-org":
            asked = input("Company (its name or short name): ").strip()
            async with db.door() as con:
                found = await rows(con, "SELECT o.id,o.slug,o.name,(SELECT count(*) FROM users u WHERE u.org_id=o.id AND u.deactivated_at IS NULL) AS n FROM orgs o "
                                   "WHERE (o.slug=%s OR o.name=%s) AND o.deactivated_at IS NULL ORDER BY o.id", (asked, asked))
                cases = {o["id"]: await people.cases_left(con, o["id"]) for o in found}
            if not found:
                sys.exit("There is no such active company.")
            for o in found:
                print(f"{o['slug']}: {o['name']}, {o['n']} active people, {clocks(cases[o['id']])}")
            print("All its people are signed out for good, the keys of its agents and of its AI stop working, and its alerts stop, also the reminders of the 72 hours.\n"
                  "Tickets, cases and records stay. There is no command to undo it.")
            typed = input("Type: " + " or: ".join(people.deactivate_sentence(o["slug"]) for o in found) + "\n").strip()
            org = next((o["id"] for o in found if typed == people.deactivate_sentence(o["slug"])), None)
            if not org:
                raise Refused("confirmation_needed")
            async with db.door() as con:
                n = await people.deactivate_org(con, keys, org, "local", typed)
            return print(f"Deactivated: {n['people']} people, {n['agents']} agents. Breach cases not finished: {n['cases']}.")
        email, erase = input("E-mail: ").strip().lower(), command == "erase-user"
        async with db.door() as con:
            found = await rows(con, "SELECT u.id,u.name,u.role,u.created,u.deactivated_at,o.name AS org FROM users u JOIN orgs o ON o.id=u.org_id WHERE u.email=%s AND u.erased_at IS NULL "
                               f"AND u.deactivated_at IS {'NOT ' if erase else ''}NULL ORDER BY u.id", (email,))
        if not found:
            sys.exit("There is no such deactivated user. Deactivate the person first." if erase else "There is no such active user.")
        for u in found:
            print(f"user {u['id']}: {u['name']}, {u['org']}, {u['role']}, since {u['created']:%Y-%m-%d}" + (f", deactivated {u['deactivated_at']:%Y-%m-%d}" if erase else ""))
        say = people.erase_sentence if erase else people.end_sentence
        print("Name and e-mail are erased FOR EVER. The number and all records stay." if erase else "The person is signed out at once and cannot sign in again. All records stay. There is no command to undo it.")
        typed = input("Type: " + " or: ".join(say(u["id"]) for u in found) + "\n").strip()
        who = next((u["id"] for u in found if typed == say(u["id"])), None)
        if not who:
            raise Refused("confirmation_needed")
        async with db.door() as con:
            await (people.erase_user(con, keys, who, "local", typed) if erase else people.deactivate_user(con, keys, who, "local"))
        if not erase:
            return print("Deactivated.")
        n = await people.drop_letters(db, letters, email)
        print(f"Erased. Messages saved in {letters}: {n} removed.\nBackups made before now still have the name and the e-mail. After restoring one of them, do this again.")
    except Refused as exc:
        sys.exit(f"Nothing was changed: {NO.get(str(exc), exc)}")


# --- the process on record, so that `stop` stops this one and nothing else
def born(pid):
    """When the process began, in the kernel's own count. The same number later means the same process."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
        return None if stat[0] == "Z" else stat[19]         # Z: it has ended, its parent has not noticed yet
    except (OSError, IndexError):
        return None


def let_go(cluster):
    """At the end of a command. The work is done by now: a database that is slow to stop must not turn it into a failure,
    or ontagio-laptop.sh puts the old keys back beside restored data and says that nothing changed."""
    try:
        cluster.stop_if_idle()
    except (SystemExit, psycopg.Error) as exc:
        print(f"The database did not stop yet: {exc}", file=sys.stderr)


def stop(folder):
    for f in sorted(folder.glob("server-*.pid")):
        try:
            r = json.loads(f.read_text())
        except ValueError:
            r = {}
        pid = r.get("pid")
        if pid and r.get("born") and born(pid) == r["born"]:
            os.kill(pid, signal.SIGTERM)
            for _ in range(100):
                if born(pid) != r["born"]:
                    break
                time.sleep(.1)
            else:
                os.kill(pid, signal.SIGKILL)
                print(f"The server {pid} did not stop in 10 seconds and was ended.")
            print(f"Stopped the server on port {r.get('port')}.")
        f.unlink(missing_ok=True)


def server_key(cluster, database, folder, needed=False, check=True):
    """The key, if it fits. A new one only for an empty database; needed: the old data that is about to come in was written with one."""
    with cluster.connect(database, pg.SUPER) as con:
        used = con.execute("SELECT EXISTS(SELECT 1 FROM users) OR EXISTS(SELECT 1 FROM auth_log)").fetchone()[0]
        keys = keyfile.load(folder / "server.key", may_create=not used and not needed)
        if used and check:
            authlog.fits(con, keys)
    return keys


def new_key(cluster, database, folder, stamp):
    """The way out when server.key is lost for good. What it had sealed is lost too."""
    if cluster.users_of(database):
        sys.exit("Stop Ontagio first.")
    try:
        server_key(cluster, database, folder)
    except SystemExit:
        pass
    else:
        sys.exit("server.key fits this data. Nothing was changed.")
    print("server.key is missing or does not fit. A new key removes the authenticator app and the recovery codes of EVERYBODY, and the old lines of the\n"
          "sign-in log can no longer be checked. If you may still find the old file, look for it first.")
    if input("Type: the key is lost\n").strip() != "the key is lost":
        sys.exit("Nothing was changed.")
    return keyfile.replace(folder / "server.key", stamp)


async def tunnel_entrance(ctx):
    """The second address, for agents only, inside the tunnel. IP_FREEBIND: it may be opened before the tunnel exists and while it is away."""
    runner = web.AppRunner(make_entrance(ctx), access_log=None)
    await runner.setup()
    try:
        while True:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.setsockopt(socket.IPPROTO_IP, getattr(socket, "IP_FREEBIND", 15), 1)
                s.bind((ctx.services.own, ctx.services.cfg["port"]))
                await web.SockSite(runner, s).start()
                break
            except OSError as exc:
                s.close()
                logging.getLogger("ontagio").error("the entrance for agents cannot open: %s. Trying again in 30 seconds", exc.strerror)
                await asyncio.sleep(30)
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


def serve(a, cluster, database, folder):
    if not ipaddress.ip_address(a.host).is_loopback:
        sys.exit("Ontagio only listens on this machine. For the network, put an HTTPS proxy in front (--behind-https).")
    inside = a.command == "serve-staff"         # the app of Ontagio's own people, a program of its own
    if a.demo:
        cluster.fresh_demo(database)
        cfg, keys, mailer = config.defaults(), keyfile.Keys(secrets.token_bytes(32)), mail.MemoryMailer()
    else:
        cluster.prepare(database)
        with cluster.connect(database, pg.LOGIN) as con:
            if not con.execute("SELECT 1 FROM users WHERE deactivated_at IS NULL" + (" AND role IN ('staff','operator','admin')" if inside else "")).fetchone():
                sys.exit("Nobody of the staff yet. Run: ./run.sh add-staff" if inside else "No user yet. Run: ./run.sh add-user")
        cfg, keys = config.load(), server_key(cluster, database, folder)
        mailer = mail.choose(cfg["mail"], folder / "mail")
        if a.behind_https and not inside and not cfg["base_url"].startswith("https://"):
            sys.exit("config: base_url must be the https:// address that people open.")
    with cluster.connect(database, pg.SUPER) as con:
        catalog.put_ours(con)
    here = f"http://localhost:{a.port}"
    db = (StaffDB if inside else DB)(cluster, database)
    door = signin.SignIn(db, keys, mailer, here if inside else cfg["base_url"] or here, cfg["timezone"], "staff" if inside else "console")
    ctx = Ctx(db, keys, cfg, mailer, door, a.demo)
    app = staff.make_app(ctx, secure_cookie=a.behind_https, letters=folder / "mail") if inside else make_app(ctx, secure_cookie=a.behind_https)

    async def life(app):
        await db.open()
        if a.demo and inside:
            password = secrets.token_urlsafe(12)
            codes = await seed_staff(db, keys, add_user, password)
            print(f"\nDEMO of the staff app, invented data.  {here}   password for all three: {password}\nSetup codes for the authenticator app:\n"
                  + "\n".join(f"  {email}   {code}" for email, code in codes) + "\n", flush=True)
        elif a.demo:
            password = secrets.token_urlsafe(12)
            user = await add_user(db, "Demo S.L.", "demo@example.com", "Demo", password)
            await seed(db, user)
            await seed_agents(db, user)
            print(f"\nDEMO, invented data.  {here}   demo@example.com   {password}\nIts invented mailbox:  {here}/demo/mail\n", flush=True)
        elif inside:
            print(f"{here}   the app of Ontagio's own staff.", flush=True)
        else:
            print(f"{here}   " + (f"E-mail goes out through {cfg['mail']['host']}." if mailer.real else
                                 f"No mail account yet: messages are NOT sent, only saved in {folder / 'mail'}"), flush=True)
        inner = asyncio.create_task(tunnel_entrance(ctx)) if not a.demo and not inside and ctx.services.tunnel else None
        yield
        if inner:
            inner.cancel()
            await asyncio.gather(inner, return_exceptions=True)
        await door.close()
        await asyncio.to_thread(mailer.close)
        await db.close()
    app.cleanup_ctx.insert(0, life)
    record = folder / f"server-{a.port}.pid"
    record.write_text(json.dumps({"pid": os.getpid(), "born": born(os.getpid()), "port": a.port}))
    try:
        web.run_app(app, host=a.host, port=a.port, print=None, shutdown_timeout=5)
    finally:
        record.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(prog="ontagio")
    p.add_argument("command", choices=COMMANDS)
    p.add_argument("file", nargs="?", type=Path)
    p.add_argument("--demo", action="store_true", help="invented data, thrown away at the next start")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, help="8090; the staff app 8091")
    p.add_argument("--behind-https", action="store_true", help="a proxy on this machine serves HTTPS")
    p.add_argument("--wait-for-console", action="store_true", help="serve-staff as a service: never start or stop the database, wait until the console has")
    p.add_argument("--accept-broken-log", action="store_true", help="import-sqlite: also if the old sign-in log was changed; the new log says so")
    p.add_argument("--key-lost", action="store_true", help="restore: also without the right server.key; new-key must follow")
    a = p.parse_args()
    a.port = a.port or (8091 if a.command == "serve-staff" else 8090)
    if a.wait_for_console and a.command != "serve-staff":
        sys.exit("--wait-for-console is only for serve-staff.")
    folder = Path(os.environ.get("ONTAGIO_DATA", Path(__file__).resolve().parents[1] / "data")).resolve()
    if a.command == "alert-operator":           # before anything that needs the database
        return alerts.tell_operator(str(a.file or ""), folder)
    if a.command not in ("internal-account", "park", "allow-model") and ((a.command in ("restore", "import-sqlite")) != bool(a.file) or a.file and not a.file.is_file()):
        sys.exit(f"{a.command}: a file is needed" if a.command in ("restore", "import-sqlite") else "No file is expected here.")
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    database = os.environ.get("ONTAGIO_DB") or (pg.DEMO + ("_staff" if a.command == "serve-staff" else "") if a.demo else pg.REAL)
    if a.demo != database.startswith(pg.DEMO):
        sys.exit("ONTAGIO_DB: demo databases, and only those, begin with ontagio_demo.")
    cluster = pg.Cluster(folder, fast=os.environ.get("ONTAGIO_PG_FAST") == "1")
    if a.command == "stop":
        stop(folder)
        if (folder / "pg" / "PG_VERSION").exists():
            print("The database is stopped." if cluster.stop_if_idle() else "The database stays on: another Ontagio program is using it.")
        return
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))         # so that `finally` also runs when we are told to stop early
    try:
        cluster.join() if a.wait_for_console else cluster.start()
        stamp = time.strftime("%Y%m%d_%H%M%S")
        if a.command in ("serve", "serve-staff"):
            serve(a, cluster, database, folder)
        elif a.command == "backup":
            file = folder / "backups" / f"ontagio-{stamp}.dump"
            cluster.backup(file, database)
            print(f"Saved {file}\nKeep a copy on another machine. Keep {folder / 'server.key'} as well, in a DIFFERENT place: "
                  "without it the authenticator apps stop working, and together with the backup it opens them.")
        elif a.command == "restore":
            restore.run(cluster, database, a.file, stamp, None if a.key_lost else keyfile.load(folder / "server.key"))
        elif a.command == "park":                   # rollback.sh and update.sh: before an earlier release starts with this database
            if not re.fullmatch(r"[0-9]{4}", str(a.file)):
                sys.exit("park NUMBER: the last migration that the earlier release knows, for example 0017")
            if cluster.users_of(database):
                sys.exit("Stop Ontagio first.")
            with cluster.connect(database, pg.OWNER) as con:
                names = pg.park(con, int(str(a.file)))
            print("Set aside, with all data: " + (", ".join(names) or "nothing"))
        elif a.command == "other-items":            # what people typed under "Something else": which items to add to web/watch.json
            cluster.prepare(database)
            with cluster.connect(database, pg.SUPER) as con:
                print("\n".join(f"{day}  {text}" for day, text in watch.others(con)) or "Nobody has typed anything yet.")
        elif a.command == "allow-model":            # a model on this computer or another address that the page refuses
            if str(a.file) not in ("on", "off"):
                sys.exit("allow-model on, or allow-model off")
            cluster.prepare(database)
            with cluster.connect(database, pg.SUPER) as con:
                try:
                    models.allow(con, input("E-mail of the account: ").strip().lower(), input("Address and port of the model, for example 127.0.0.1:11434: ").strip().lower(), str(a.file) == "on")
                except ValueError as exc:
                    sys.exit(f"Nothing was changed: {exc}.")
            print("Done. It is in the activity log of the company.")
        elif a.command == "internal-account":
            if str(a.file) not in ("on", "off"):
                sys.exit("internal-account on, or internal-account off")
            cluster.prepare(database)
            with cluster.connect(database, pg.SUPER) as con:
                try:
                    billing.set_internal(con, input("E-mail of the account: ").strip().lower(), str(a.file) == "on")
                except ValueError as exc:
                    sys.exit(f"Nothing was changed: {exc}.")
            print("Done. It is in the activity log of the company.")
        else:
            cluster.prepare(database)
            old = a.command == "import-sqlite"
            if a.command == "new-key":
                keys = new_key(cluster, database, folder, stamp)
            else:                           # check-log says itself which line does not fit
                keys = server_key(cluster, database, folder, needed=old and sqlite_import.needs_key(a.file), check=a.command != "check-log")
            if old:
                sqlite_import.run(cluster, database, a.file, folder / "backups", keys, stamp, accept_broken_log=a.accept_broken_log)
            else:
                asyncio.run(local_command(a, cluster, database, keys))
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        cluster.leave() if a.wait_for_console else let_go(cluster)


if __name__ == "__main__":
    main()
