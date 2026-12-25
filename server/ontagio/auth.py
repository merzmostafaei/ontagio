"""Passwords, sessions and agent tokens. Tokens are stored only as hashes."""
import hashlib
import hmac
import ipaddress
import secrets
import time

from .db import Turns, ago, one
from .errors import Refused

STAFF = ("staff", "operator", "admin")
SECONDS = {"console": 12 * 3600, "staff": 8 * 3600}         # how long a session of each app lasts at most
IDLE_SECONDS = 1800             # and in the staff app only while the person does something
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


async def new_session(con, user, device_id=None, app="console"):
    token = secrets.token_urlsafe(32)
    await con.execute("INSERT INTO sessions(token,org_id,user_id,expires,device_id,app) VALUES(%s,%s,%s,%s,%s,%s)",
                      (token_hash(token), user["org_id"], user["id"], ago(-SECONDS[app]), device_id, app))
    return token


async def session_user(con, token, app="console", awake=False):
    """The person of this session, if it belongs to this app and the role does too. awake: the person did something, so the 30 minutes
    of a staff session begin again."""
    if not token:
        return None
    if app == "staff" and awake:
        await con.execute("UPDATE sessions SET seen=now() WHERE token=%s AND app='staff' AND seen BETWEEN %s AND %s", (token_hash(token), ago(IDLE_SECONDS), ago(30)))
    return await one(con, "SELECT u.id,u.org_id,u.email,u.name,u.layout,u.role,u.lang,u.totp<>'' AS has_totp,o.name AS org,o.plan,o.dpo "
                     "FROM sessions s JOIN users u ON u.id=s.user_id JOIN orgs o ON o.id=u.org_id "
                     "WHERE s.token=%s AND s.expires>now() AND u.deactivated_at IS NULL AND o.deactivated_at IS NULL "
                     "AND s.app=%s AND (u.role=ANY(%s))=(s.app='staff') AND (s.app='console' OR s.seen>%s)", (token_hash(token), app, list(STAFF), ago(IDLE_SECONDS)))


async def clean(db):
    """Expired sessions, devices and sign-ins in progress. Nothing else is ever deleted here.
    Rows that somebody is using are left for the next time: this waits for nobody, so it cannot be part of a deadlock.
    Devices get an hour more, for a sign-in that began while they were still good."""
    for table, key, old in (("sessions", "token", f"(x.expires<now() OR x.app='staff' AND x.seen<now()-interval '{IDLE_SECONDS} seconds')"),
                            ("devices", "id", "x.expires<now()-interval '1 hour' AND NOT EXISTS(SELECT 1 FROM sessions s WHERE s.device_id=x.id)"),
                            ("challenges", "id", "x.expires<now()-interval '1 day'"), ("mail_links", "id", "x.expires<now()-interval '1 day'")):
        async with db.door() as con:
            await con.execute(f"DELETE FROM {table} WHERE {key} IN (SELECT {key} FROM {table} x WHERE {old} FOR UPDATE SKIP LOCKED)")


def network(ip, bits=64):
    """What counts as one address. With IPv6 one home or server has a whole /64."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if a.version == 6 and a.ipv4_mapped:
        return str(a.ipv4_mapped)
    return str(a) if a.version == 4 else str(ipaddress.ip_network((a, bits), strict=False))


class Throttle:
    """At most `limit` failures per key in `window` seconds. It remembers at most `most` keys; the oldest go first."""
    def __init__(self, limit=8, window=600, most=50000):
        self.limit, self.window, self.most, self.seen = limit, window, most, {}        # seen: in order of the last failure

    def blocked(self, key, limit=None):
        fresh = [t for t in self.seen.get(key, ()) if t > time.time() - self.window]
        if key in self.seen:
            self.seen[key] = fresh
        return len(fresh) >= (limit or self.limit)

    def attempt(self, key):
        """Counts it as a failure before the answer is known, so many at once cannot slip past the limit."""
        t = time.time()
        self.seen[key] = [*self.seen.pop(key, ()), t]
        while (first := next(iter(self.seen))) != key and (len(self.seen) > self.most or not self.seen[first] or self.seen[first][-1] < t - self.window):
            del self.seen[first]
        return t

    def forgive(self, key, t):
        if t in self.seen.get(key, ()):
            self.seen[key].remove(t)


class Gate:
    """Before the database is asked about a session or an agent's key. Tokens that were good are remembered (as hashes) and always looked up;
    all others only one at a time, and not at all after `limit` wrong ones a minute from the same address. So a flood with invented tokens
    costs one connection at most, and those who are already in do not notice it, also behind the same address."""
    def __init__(self, limit=60, most=50000):
        self.wrong, self.most, self.seen = Throttle(limit, 60), most, {}        # seen: hash -> still good? A token that has ended never comes back.
        self.turn = Turns(1, 5)

    def known(self, token):
        """True, False when it has ended, None when it was never seen."""
        return self.seen.get(token_hash(token))

    def remember(self, token, good=True):
        key = token_hash(token)
        self.seen.pop(key, None)
        self.seen[key] = good
        if len(self.seen) > self.most:
            del self.seen[next(iter(self.seen))]

    async def look(self, ip, token, find):
        """What find() gives for this token, or None. It asks the database; Refused("too_many", 429): not now."""
        known = self.known(token) if token else False
        if known is False:
            return None
        if known:
            found = await find()
        else:
            ip = network(ip)
            if self.wrong.blocked(ip):          # before standing in line, and again after it
                raise Refused("too_many", 429)
            async with self.turn.take(None):
                if self.wrong.blocked(ip):
                    raise Refused("too_many", 429)
                found = await find()
                if not found:
                    self.wrong.attempt(ip)
        if found or known:
            self.remember(token, bool(found))
        return found
