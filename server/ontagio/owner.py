"""The account of whoever runs this installation. It decides nothing about features, everybody has them all: only the owner's company sees
the backup, because that holds every company (backups.py). Only the local command `ontagio internal-account` writes this table;
no role that the web app or the staff app uses can (0015_internal_account.sql)."""


def set_owner(con, email, on):
    """As the superuser of our cluster. con: a psycopg connection."""
    with con.transaction():
        con.execute("LOCK TABLE internal_account IN EXCLUSIVE MODE")
        u = con.execute("SELECT id,org_id,role FROM users WHERE email=%s AND deactivated_at IS NULL", (email,)).fetchone()
        now_ = con.execute("SELECT id,org_id,user_id FROM internal_account WHERE ended_at IS NULL").fetchone()
        if not u or u[2] != "customer":
            raise ValueError("there is no active customer account with this e-mail")
        if on and now_:
            raise ValueError("it is this account already" if now_[2] == u[0] else "another account is the internal one. Switch that off first")
        if not on and (not now_ or now_[2] != u[0]):
            raise ValueError("this is not the internal account")
        if on:
            con.execute("INSERT INTO internal_account(org_id,user_id) VALUES(%s,%s)", (u[1], u[0]))
        else:
            con.execute("UPDATE internal_account SET ended_at=now() WHERE id=%s", (now_[0],))
        con.execute("INSERT INTO audit(org_id,actor,action,target) VALUES(%s,'local',%s,%s)", (u[1], "owner.on" if on else "owner.off", f"user:{u[0]}"))
