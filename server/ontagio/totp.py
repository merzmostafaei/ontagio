"""Authenticator codes (RFC 6238: SHA-1, 6 digits, 30 seconds, as every authenticator app expects) and recovery codes."""
import base64
import hashlib
import hmac
import secrets
import time
import urllib.parse

import segno

STEP = 30
_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"        # no I, L, O, 0, 1


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret, step):
    digest = hmac.digest(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1)
    at = digest[-1] & 15
    return f"{(int.from_bytes(digest[at:at + 4], 'big') & 0x7fffffff) % 1000000:06d}"


def match(secret, code, last_step, now=None):
    """The time step of a right code, or None. One step of clock error is allowed; a step works only once."""
    step = int((time.time() if now is None else now) // STEP)
    found = None
    for s in (step - 1, step, step + 1):
        if hmac.compare_digest(code_at(secret, s).encode(), str(code).encode()) and s > last_step:
            found = s
    return found


def uri(secret, email):
    return f"otpauth://totp/{urllib.parse.quote(f'Ontagio:{email}')}?secret={secret}&issuer=Ontagio"


def picture(secret, email):
    return segno.make(uri(secret, email), error="m").svg_data_uri(scale=4, border=3, dark="#000", light="#fff")


def random_code(length=10):
    return "".join(secrets.choice(_LETTERS) for _ in range(length))


def show(code):
    return f"{code[:5]}-{code[5:]}"


def clean(code):
    return "".join(c for c in str(code).upper()[:40] if c in _LETTERS)
