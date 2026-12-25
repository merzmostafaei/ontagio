"""Putting a backup back. The backup knows nothing of what was withdrawn after it: who was signed in, removed or replaced is as it was
then. What nobody needs back (sessions, devices, links, keys of an AI) ends here, before the data is used; the rest is a list for a
person, because only a person knows which of the two states is the right one."""
import psycopg
from psycopg.types.json import Jsonb

from . import authlog, pg
from .db import now

# What gives access or was agreed to, as (numbers to print..., value). In the backup but no longer in the data that is replaced: withdrawn since.
USER, COMPANY = "user {}", "company {}"
VALID = (
    ("Companies deactivated", "ontagio deactivate-org", COMPANY, "SELECT id FROM orgs WHERE deactivated_at IS NULL"),
    ("People deactivated", "ontagio deactivate-user", USER, "SELECT id FROM users WHERE deactivated_at IS NULL"),
    ("People erased", "ontagio erase-user, after deactivate-user", USER, "SELECT id FROM users WHERE erased_at IS NULL"),
    ("Access of Ontagio's staff ended", "staff app, the company's page", "user {} in company {}", "SELECT user_id,org_id,id FROM staff_assignments WHERE ended_at IS NULL"),
    ("Agents removed", "the company, in its console", "agent {} of company {}", "SELECT id,org_id,token FROM agents WHERE revoked IS NULL"),
    ("Passwords changed", "ontagio reset-password, or the person with \"I forgot my password\"", USER, "SELECT id,pw FROM users WHERE pw<>''"),
    ("Authenticator apps removed or replaced", "ontagio reset-2fa", USER, "SELECT id,totp FROM users WHERE totp<>''"),
    ("Recovery codes used or replaced", "the person makes new ones, or ontagio reset-2fa", USER, "SELECT user_id,code FROM recovery_codes WHERE used IS NULL"),
    ("E-mail addresses changed", "the person, in the console; until then the old address counts", USER, "SELECT id,email FROM users"),
    ("Telegram chats unlinked or replaced", "the company, in its console", COMPANY, "SELECT org_id,chat FROM alert_settings WHERE chat<>''"),
    ("Help from the AI switched off", "the company, in its console", COMPANY, "SELECT org_id FROM ai_settings WHERE enabled"),
)


def valid(con, sql):
    try:
        return set(con.execute(sql).fetchall())
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):        # an older or newer release
        return None


def withdrawn(old, new):
    """[(what, how to repeat it, [who]) ] or None if they are not the same installation. Two connections: the data that is replaced, and the backup."""
    people = "SELECT id,created FROM users"
    if not (valid(old, people) or set()) & valid(new, people):
        return None
    known, out, ended = {r[0] for r in valid(old, "SELECT id FROM users")}, [], set()
    for what, how, form, sql in VALID:
        was, still = valid(new, sql), valid(old, sql)
        if was is None or still is None:
            out.append((what, "could not be compared", []))
            continue
        gone = {r[:form.count("{}")] for r in was - still}
        if form == USER:                # once is enough: whoever is deactivated needs no new password as well
            gone = {r for r in gone if r[0] in known and (r[0] not in ended or what == "People erased")}
        if what == "People deactivated":
            ended = {r[0] for r in gone}
        if gone:
            out.append((what, how, [form.format(*r) for r in sorted(gone)]))
    return out


def end_access(con, keys):
    """con: the superuser's, so the row rules do not hide anything. The triggers stay on: nothing that is append-only is touched."""
    with con.transaction():
        n = {t: con.execute(f"DELETE FROM {t}").rowcount for t in ("sessions", "devices", "challenges", "mail_links")}
        n["ai_keys"] = con.execute("UPDATE mcp_tokens SET revoked=now() WHERE revoked IS NULL").rowcount
        con.execute("UPDATE users SET setup='',setup_until=NULL WHERE setup<>''")
        con.execute("UPDATE alert_settings SET code='',code_until=NULL,code_by=NULL WHERE code<>''")
        con.execute("INSERT INTO audit(org_id,actor,action,target,details) SELECT o.id,'local','backup.restored','database',jsonb_build_object('ai_keys_revoked',"
                    "(SELECT count(*) FROM mcp_tokens t WHERE t.org_id=o.id AND t.revoked=now())) FROM orgs o ORDER BY o.id")
        if keys:                        # without the right key the chain cannot go on; new-key begins a new one
            last = con.execute("SELECT chain FROM auth_log ORDER BY id DESC LIMIT 1").fetchone()
            row = (now(), None, None, "backup.restored", "", n)
            con.execute("INSERT INTO auth_log(ts,org_id,user_id,action,ip,details,chain) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                        (*row[:5], Jsonb(n), keys.chain(last[0] if last else "", authlog.line(*row))))


TODO = """Everybody is signed out and signs in again. All keys for an AI (MCP) are revoked, and links in e-mails and setup codes no longer work.
Everything else is as it was when the backup was made. REPEAT BY HAND what was done after it, before you start Ontagio where a command can do it:
  - people and companies: deactivate-user, erase-user, deactivate-org
  - authenticator apps that were reset or replaced, and recovery codes that were used: reset-2fa
  - passwords that were changed: the old ones work again. reset-password, or the person uses "I forgot my password"
  - e-mail addresses that were changed: the old ones count again
  - the staff's access to companies that was ended: in the staff app
  - agents that were removed, Telegram chats that were unlinked, the AI if it was switched off: the company, in its console
After a break-in none of this is enough: new passwords, authenticator apps and agent keys for EVERYBODY."""


def run(cluster, database, file, stamp, keys):
    """keys: None if server.key is lost."""
    found = None

    def ready(con):
        nonlocal found
        if keys:
            authlog.fits(con, keys)
        try:
            if cluster.exists(database):
                with cluster.connect(database, pg.SUPER) as old:
                    found = withdrawn(old, con)
        except psycopg.Error:               # the data that is replaced may be damaged; that must not stop the restore
            found = None
        end_access(con, keys)
    before = cluster.restore(file, stamp, database, check=ready)
    print(f"Restored: {sum(cluster.counts(database).values())} rows." + (f" The data from before is kept in the database {before}." if before else "")
          + ("" if keys else " The key was not checked. If it is lost, run new-key now."))
    print(TODO)
    if found:
        print("Compared with the data that was replaced, withdrawn since the backup (whoever broke in could have changed that data too):")
        for what, how, who in found:
            print(f"  - {what}: " + (f"{', '.join(who)}. Repeat: {how}." if who else f"{how}."))
    elif found is not None:
        print("Compared with the data that was replaced: nothing of this was done since the backup.")
    elif before:
        print("The data that was replaced could not be compared: it is damaged or from another installation.")
