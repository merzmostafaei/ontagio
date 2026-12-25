"""The server's own key, kept in a file beside the database, so a stolen copy of the database alone is not enough
to read authenticator secrets or to guess short codes."""
import base64
import hashlib
import hmac
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class Keys:
    def __init__(self, raw):
        if len(raw) != 32:
            raise SystemExit("the server key must have 32 bytes")
        self._mac = hmac.digest(raw, b"ontagio mac", "sha256")
        self._box = AESGCM(hmac.digest(raw, b"ontagio box", "sha256"))
        self._log = hmac.digest(raw, b"ontagio log", "sha256")

    def mac(self, purpose, value):
        return hmac.new(self._mac, f"{purpose}\0{value}".encode(), hashlib.sha256).hexdigest()

    def same(self, purpose, value, stored):
        return bool(stored) and hmac.compare_digest(self.mac(purpose, value), stored)

    def chain(self, before, text):
        return hmac.new(self._log, f"{before}\0{text}".encode(), hashlib.sha256).hexdigest()

    def seal(self, text, owner):
        nonce = secrets.token_bytes(12)
        return base64.b64encode(nonce + self._box.encrypt(nonce, text.encode(), str(owner).encode())).decode()

    def open(self, sealed, owner):
        raw = base64.b64decode(sealed)
        return self._box.decrypt(raw[:12], raw[12:], str(owner).encode()).decode()

    def opens(self, sealed, owner):
        try:
            self.open(sealed, owner)
        except (InvalidTag, ValueError):
            return False
        return True


def replace(path, stamp):
    """A new key; the file that did not fit is kept beside it. Only for the command new-key."""
    new = path.with_name("server.key.new")
    new.unlink(missing_ok=True)                 # half a file of an earlier try
    keys = load(new, may_create=True)
    if path.exists():
        path.rename(path.with_name(f"server.key.before_{stamp}"))
    new.rename(path)
    return keys


def load(path, may_create=False):
    """Makes the file only for a new, empty installation: with another key nobody could sign in with an app, and the
    sign-in log could not be checked."""
    if not may_create and not os.path.exists(path):
        raise SystemExit(f"{path} is missing, but there are already users or log lines that need it. Put server.key back (it is kept apart from the backups). Nothing was changed. "
                         "Only if it is lost for good, see \"new-key\" in README.md.")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(32))
    with open(path, "rb") as f:
        return Keys(f.read())
