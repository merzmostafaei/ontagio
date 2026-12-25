"""Passwords, sessions and agent tokens. Tokens are stored only as hashes."""
import hashlib
import hmac
import secrets
import time

from .db import ago, one

SESSION_SECONDS = 12 * 3600
_N, _R, _P = 2**15, 8, 1


def _scrypt(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=64 * 1024 * 1024)


def hash_password(password):
    if len(password) < 12:
        raise ValueError("the password needs at least 12 characters")
    salt = secrets.token_bytes(16)
    return salt.hex() + ":" + _scrypt(password, salt).hex()


_DUMMY = "00" * 16 + ":" + "00" * 64


def check_password(password, stored):
    """stored=None takes the same time as a real check, so an unknown e-mail cannot be told apart."""
    salt, digest = (stored or _DUMMY).split(":")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), bytes.fromhex(digest)) and stored is not None and stored != ""


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


async def new_session(con, user, device_id=None):
    token = secrets.token_urlsafe(32)
    await con.execute("DELETE FROM sessions WHERE expires<now()")
    await con.execute("INSERT INTO sessions(token,org_id,user_id,expires,device_id) VALUES(%s,%s,%s,%s,%s)",
                      (token_hash(token), user["org_id"], user["id"], ago(-SESSION_SECONDS), device_id))
    return token


async def session_user(con, token):
    if not token:
        return None
    return await one(con, "SELECT u.id,u.org_id,u.email,u.name,u.layout,u.role,u.lang,u.totp<>'' AS has_totp,o.name AS org,o.plan,o.dpo "
                     "FROM sessions s JOIN users u ON u.id=s.user_id JOIN orgs o ON o.id=u.org_id "
                     "WHERE s.token=%s AND s.expires>now() AND u.deactivated_at IS NULL AND o.deactivated_at IS NULL", (token_hash(token),))


async def clean(con):
    """Expired sessions, devices and sign-ins in progress. Nothing else is ever deleted here."""
    await con.execute("DELETE FROM sessions WHERE expires<now()")
    await con.execute("DELETE FROM devices d WHERE expires<now() AND NOT EXISTS(SELECT 1 FROM sessions s WHERE s.device_id=d.id)")
    await con.execute("DELETE FROM challenges WHERE expires<now()-interval '1 day'")
    await con.execute("DELETE FROM mail_links WHERE expires<now()-interval '1 day'")


class Throttle:
    """At most `limit` failures per key in `window` seconds."""
    def __init__(self, limit=8, window=600):
        self.limit, self.window, self.seen = limit, window, {}

    def blocked(self, key):
        now = time.time()
        self.seen = {k: r for k, v in self.seen.items() if (r := [t for t in v if t > now - self.window])}
        return len(self.seen.get(key, ())) >= self.limit

    def attempt(self, key):
        """Counts it as a failure before the answer is known, so many at once cannot slip past the limit."""
        t = time.time()
        self.seen.setdefault(key, []).append(t)
        return t

    def forgive(self, key, t):
        if t in self.seen.get(key, ()):
            self.seen[key].remove(t)
