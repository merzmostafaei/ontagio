"""Passwords, sessions and agent tokens. Tokens are stored only as hashes."""
import hashlib
import hmac
import secrets
import time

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
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), bytes.fromhex(digest)) and stored is not None


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(con, user_id, device_id=None):
    token = secrets.token_urlsafe(32)
    con.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
    con.execute("INSERT INTO sessions(token,user_id,expires,device_id) VALUES(?,?,?,?)", (token_hash(token), user_id, time.time() + SESSION_SECONDS, device_id))
    return token


def session_user(con, token):
    if not token:
        return None
    return con.execute(
        "SELECT u.id,u.org_id,u.email,u.name,u.layout,u.role,u.lang,u.totp<>'' AS has_totp,o.name AS org,o.plan,o.dpo FROM sessions s "
        "JOIN users u ON u.id=s.user_id JOIN orgs o ON o.id=u.org_id WHERE s.token=? AND s.expires>?",
        (token_hash(token), time.time())).fetchone()


class Throttle:
    """At most `limit` failures per key in `window` seconds."""
    def __init__(self, limit=8, window=600):
        self.limit, self.window, self.seen = limit, window, {}

    def blocked(self, key):
        now = time.time()
        self.seen = {k: r for k, v in self.seen.items() if (r := [t for t in v if t > now - self.window])}
        return len(self.seen.get(key, ())) >= self.limit

    def fail(self, key):
        self.seen.setdefault(key, []).append(time.time())
