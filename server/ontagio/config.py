"""Settings. Everything optional is off until it is filled in config/ontagio.local.json (not in git)."""
import json
import os
from pathlib import Path

RETIRED = ("billing",)          # groups that old settings files may still have; they mean nothing now
ROOT = Path(__file__).resolve().parents[2]
DEFAULTS = {
    "base_url": "",                 # the address people open, for links in e-mails; empty: http://localhost:<port>
    "timezone": "Europe/Madrid",
    # Written by Ontagio itself the first time it starts its database.
    "database": {"port": 0, "super_password": "", "owner_password": "", "login_password": "", "app_password": ""},
    # Empty host: messages are only saved as files in server/data/mail/.
    "mail": {"host": "", "port": 587, "security": "starttls", "user": "", "password": "", "from": ""},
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


def defaults():
    from . import features              # here, because those modules may read settings themselves
    return DEFAULTS | features.defaults()


def where():
    return Path(os.environ.get("ONTAGIO_CONFIG") or ROOT / "config" / "ontagio.local.json")


def save_group(name, values):
    """Changes one group of the settings file and leaves the rest as the owner wrote it."""
    path = where()
    whole = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part.local.json")
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(whole | {name: values}, f, indent=2, ensure_ascii=False)
        f.write("\n")
    part.replace(path)


def load():
    return from_environment(read())


def from_environment(cfg):
    """Two secrets, and where a laptop keeps the state of its backup, may come from outside the file. Nothing here is ever written back to it."""
    for name, group, key in (("ONTAGIO_MAIL_PASSWORD", "mail", "password"), ("ONTAGIO_TELEGRAM_TOKEN", "alerts", "telegram_token"), ("ONTAGIO_BACKUP_STATE", "backups", "state")):
        if os.environ.get(name):
            cfg = cfg | {group: cfg[group] | {key: os.environ[name]}}
    return cfg


def read():
    path = where()
    if not path.exists():
        return defaults()
    if path.stat().st_mode & 0o077:
        raise SystemExit(f"{path} may hold passwords and others can read it. Run: chmod 600 {path}")
    try:
        given = json.loads(path.read_text(encoding="utf-8"))
        return merge(defaults(), {k: v for k, v in given.items() if k not in RETIRED})
    except ValueError as exc:
        raise SystemExit(f"{path} is not valid JSON: {exc}") from None
