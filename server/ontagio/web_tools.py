"""What every part that answers HTTP needs."""
import json
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from aiohttp import web

from . import ingest

IP = web.RequestKey("ip", str)
USER = web.RequestKey("user", dict)             # the signed-in person: id, org_id, email, name, role, lang, has_totp, org, plan, dpo


@dataclass
class Ctx:
    """The parts of the running program."""
    db: object
    keys: object
    cfg: dict
    mailer: object
    door: object
    demo: bool = False


def _plain(v):
    if isinstance(v, datetime):
        return v.timestamp()            # the page works with seconds since 1970, UTC
    raise TypeError(type(v).__name__)


answer = partial(web.json_response, dumps=partial(json.dumps, default=_plain))


async def body_of(request):
    try:
        data = await request.json()
        # A zero character or half a character is valid JSON but cannot be stored.
        if not isinstance(data, dict) or "\\u0000" in json.dumps(data, ensure_ascii=False).encode().decode().replace("\\\\", ""):
            raise ValueError
    except (ValueError, RecursionError):
        raise ingest.Bad("bad_body") from None
    return data
