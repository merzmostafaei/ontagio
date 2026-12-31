"""The search of the new interface: tickets, cases, devices and addresses of one company. No AI, no free SQL.

It reads only, in a transaction of the person's company, and gives every role what that role already sees on its pages. What is
typed is not put into an address or a log. Apps, panels and widgets are found by the page itself: they are not data."""
import re
import time
import unicodedata

from .alerts import TITLES
from .db import ago, rows
from .errors import Refused
from .web_tools import USER, answer, body_of

DEFAULTS = {}
QUERY = 80              # characters
SHOWN = 8               # results of each kind
TICKETS, CASES, ADDRESSES = 3000, 500, 8
DAYS = 30               # how far back addresses are looked for
PER_MINUTE = 120        # searches of one person; the page asks after a short pause in the typing
ADDRESS = re.compile(r"[0-9a-f.:]{3,}")

# Other words that people use for the same thing, in both languages.
_LOGIN = "fuerza bruta brute force intento entrada inicio sesion login sign in password contraseña ataque attack"
WORDS = {
    "ssh_bruteforce": f"ssh {_LOGIN}", "sip_bruteforce": f"sip asterisk telefono phone voip {_LOGIN}", "signin_refused": f"rechazado refused {_LOGIN}",
    "ssh_success_after_failures": f"ssh intrusion {_LOGIN}", "service_errors": "errores errors servicio service", "failed_starts": "maquinas arranque machines start boot",
    "service_down": "servicio caido service down offline parado stopped", "new_port": "puerto nuevo abierto new open port",
    "disk_high": "disco lleno disk full espacio space", "file_changed": "archivo fichero sistema file system changed cambiado",
    "malware_suspected": "virus malware programa malicioso", "backup_missing": "copia de seguridad respaldo backup falta missing failed", "agent_silent": "agente sin señal silencioso silent agent offline caido",
    "bad_address": "lista negra peligrosa conocida blacklist blocklist bad ip threat amenaza",
    "signin_denied": "contraseña password ontagio", "second_factor_guessing": "codigo code 2fa segundo factor",
}


def plain(text):
    """Lower case without accents, so that "caido" finds "caído"."""
    return "".join(c for c in unicodedata.normalize("NFKD", str(text)).lower() if not unicodedata.combining(c))


def near(a, b, most):
    """Is b within `most` typing mistakes of a (a letter wrong, missing, too many, or two swapped)?"""
    if abs(len(a) - len(b)) > most:
        return False
    before, last = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            cost = min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (x != y))
            if before and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, before[j - 2] + 1)
            row.append(cost)
        if min(row) > most:
            return False
        before, last = last, row
    return last[-1] <= most


def matches(words, text):
    """Every word is in the text. A word of letters may have one typing mistake from four letters on, two from eight; numbers and
    addresses never: another number is another thing."""
    have = None
    for w in words:
        if w in text:
            continue
        if len(w) < 4 or not w.isalpha():
            return False
        have = have if have is not None else set(re.findall(r"[^\W\d_]+", text))
        most = 2 if len(w) >= 8 else 1
        if not any(near(w, t, most) or len(t) > len(w) and near(w, t[:len(w)], most) for t in have):
            return False
    return True


def about(rule):
    return " ".join((*TITLES.get(rule, ()), WORDS.get(rule, ""), rule.replace("_", " ")))


def facts(data):
    return " ".join(str(v) for v in data.values() if isinstance(v, (str, int))) if isinstance(data, dict) else ""


async def find(con, org, q):
    """q: what was typed. Gives the four kinds, each with at most SHOWN, and says which had more."""
    words = plain(q).split()
    out = {"tickets": [], "cases": [], "devices": [], "addresses": [], "more": [], "days": DAYS}
    if not words:
        return out

    def put(kind, item):
        if len(out[kind]) < SHOWN:
            out[kind].append(item)
        elif kind not in out["more"]:
            out["more"].append(kind)

    number = int(words[0][1:]) if len(words) == 1 and re.fullmatch(r"#[0-9]{1,9}", words[0]) else None
    for t in await rows(con, "SELECT t.number,t.rule,t.severity,t.stage,t.data,extract(epoch FROM t.last_ts)::float8 AS last_ts,COALESCE(a.name,'Ontagio') AS agent FROM tickets t "
                             "LEFT JOIN agents a ON a.org_id=t.org_id AND a.id=t.agent_id WHERE t.org_id=%s AND (%s::bigint IS NULL OR t.number=%s) "
                             f"ORDER BY t.stage='closed',t.last_ts DESC LIMIT {TICKETS}", (org, number, number)):
        data = t.pop("data")
        if number is not None or matches(words, plain(f"#{t['number']} ticket alerta alert {about(t['rule'])} {t['agent']} {facts(data)}")):
            put("tickets", t)
    for c in await rows(con, "SELECT i.number,i.status,t.number AS ticket,t.rule,t.data,extract(epoch FROM i.aware_at)::float8 AS aware_at FROM incidents i "
                             "JOIN tickets t ON t.org_id=i.org_id AND t.id=i.ticket_id WHERE i.org_id=%s AND (%s::bigint IS NULL OR i.number=%s) "
                             f"ORDER BY i.number DESC LIMIT {CASES}", (org, number, number)):
        rule, data = c.pop("rule"), c.pop("data")
        if number is not None or matches(words, plain(f"#{c['number']} caso case brecha breach aepd incidente incident {about(rule)} {facts(data)}")):
            put("cases", c | {"rule": rule})
    if number is None:
        for a in await rows(con, "SELECT id,name,platform FROM agents WHERE org_id=%s AND revoked IS NULL ORDER BY name", (org,)):
            if matches(words, plain(f"{a['name']} {a['platform']} equipo servidor servicio device server host")):
                put("devices", a)
    addresses = [w for w in words if ADDRESS.fullmatch(w) and ("." in w or ":" in w)]
    if len(words) == 1 and addresses:
        for r in await rows(con, "SELECT e.src_ip AS address,count(*) AS events,extract(epoch FROM max(e.ts))::float8 AS last_ts,"
                                 "(SELECT t.number FROM tickets t WHERE t.org_id=%s AND t.data->>'src_ip'=e.src_ip ORDER BY t.last_ts DESC LIMIT 1) AS ticket "
                                 "FROM events e WHERE e.org_id=%s AND e.ts>%s AND position(%s IN lower(e.src_ip))>0 GROUP BY e.src_ip ORDER BY max(e.ts) DESC LIMIT %s",
                            (org, org, ago(DAYS * 86400), addresses[0], ADDRESSES + 1)):
            put("addresses", r)
    return out


def setup(app, ctx):
    asked = {}          # person -> times of their searches in the last minute

    async def search(request):
        user, now = request[USER], time.monotonic()
        recent = [t for t in asked.pop(user["id"], ()) if t > now - 60]
        if len(recent) >= PER_MINUTE:
            asked[user["id"]] = recent
            raise Refused("too_many", 429)
        asked[user["id"]] = [*recent, now]
        q = (await body_of(request)).get("q")
        if not isinstance(q, str) or len(q) > QUERY or "\x00" in q:
            raise Refused("bad_search")
        async with ctx.db.tenant(user["org_id"]) as con:
            await con.execute("SET TRANSACTION READ ONLY")
            return answer(await find(con, user["org_id"], q))

    app.router.add_post("/api/search", search)
