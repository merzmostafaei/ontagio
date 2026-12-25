"""Settings. Everything optional is off until it is filled in config/ontagio.local.json (not in git)."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULTS = {
    "base_url": "",                 # the address people open, for links in e-mails; empty: http://localhost:<port>
    "timezone": "Europe/Madrid",
    # Empty host: messages are only saved as files in server/data/mail/.
    "mail": {"host": "", "port": 587, "user": "", "password": "", "from": ""},
}


def merge(base, given, where=""):
    out = dict(base)
    for k, v in given.items():
        if k.startswith("_"):
            continue                # a comment
        if k not in base:
            raise SystemExit(f"config: unknown setting {where}{k}")
        if isinstance(base[k], dict) and base[k]:
            if not isinstance(v, dict):
                raise SystemExit(f"config: {where}{k} must be a group")
            out[k] = merge(base[k], v, f"{where}{k}.")
        else:
            out[k] = v
    return out


def load(path=None):
    path = Path(path or os.environ.get("ONTAGIO_CONFIG") or ROOT / "config" / "ontagio.local.json")
    if not path.exists():
        return merge(DEFAULTS, {})
    if path.stat().st_mode & 0o077:
        raise SystemExit(f"{path} may hold passwords and others can read it. Run: chmod 600 {path}")
    try:
        return merge(DEFAULTS, json.loads(path.read_text(encoding="utf-8")))
    except ValueError as exc:
        raise SystemExit(f"{path} is not valid JSON: {exc}") from None
