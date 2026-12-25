"""Response console, DRY-RUN ONLY.

A person asks for an action on a ticket; Ontagio writes down exactly what would be done; a person approves or refuses it in a
second step with password and app code. An approved request becomes "simulated" and that is the end: nothing in this module runs
a command, opens a connection or writes anything that an agent could read. The commands are text for a person to read.
"""
import hashlib
import ipaddress
import json
import re
import shlex
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb

from .db import ago, audit, lock_org, now, one, rows
from .errors import Refused
from .web_tools import IP, USER, answer, body_of

# own_addresses: the public addresses or networks of Ontagio itself, which nobody may ask to block. The name in base_url is
# not looked up (that would be a network call), so on a real server fill this in.
DEFAULTS = {"own_addresses": [], "minutes": 30}
MAY = ("customer",)             # who may ask and approve; a viewer only looks, and Ontagio's staff does not act for a company
MAX_WAITING = 20                # per company

# action: its parameters, and in both languages name, effect, risk and how to undo it.
CATALOGUE = {
    "block_address": {"params": ("address",),
        "es": {"name": "Bloquear una dirección", "effect": "El servidor deja de aceptar cualquier conexión de esa dirección.",
               "risk": "Detrás de una dirección puede haber mucha gente (una oficina, un operador móvil) que también se quedará fuera. El bloqueo se pierde al reiniciar el servidor.",
               "undo": "Borra la tabla del cortafuegos que crearon las órdenes. No toca tus otras reglas."},
        "en": {"name": "Block an address", "effect": "The server stops accepting any connection from that address.",
               "risk": "Many people can share one address (an office, a mobile operator), and they are shut out too. The block is lost when the server restarts.",
               "undo": "Delete the firewall table that the commands created. Your other rules are not touched."}},
    "end_sessions": {"params": ("user",),
        "es": {"name": "Cerrar las sesiones de un usuario", "effect": "Se cierran todas las sesiones de esa cuenta del servidor y se paran sus programas.",
               "risk": "Se pierde el trabajo sin guardar y se paran los programas que esa cuenta tenga en marcha. Si es tu propia cuenta, te quedas fuera. Quien sepa la contraseña o tenga la clave puede volver a entrar: cámbialas también.",
               "undo": "No se puede deshacer. La persona vuelve a iniciar sesión."},
        "en": {"name": "End a user's sessions", "effect": "All sessions of that account on the server end and its programs stop.",
               "risk": "Unsaved work is lost, and programs that this account runs stop. If it is your own account, you are signed out. Somebody who has the password or the key can sign in again: change them too.",
               "undo": "It cannot be undone. The person signs in again."}},
    "restart_service": {"params": ("service",),
        "es": {"name": "Reiniciar un servicio", "effect": "El servicio se para y vuelve a arrancar.",
               "risk": "Se cortan las conexiones y llamadas en curso. Si su configuración tiene un error, puede no arrancar. Un reinicio no echa a un atacante y puede borrar pistas de la memoria.",
               "undo": "No se puede deshacer. Si no arranca, mira su registro, corrige el error y arráncalo otra vez."},
        "en": {"name": "Restart a service", "effect": "The service stops and starts again.",
               "risk": "Connections and calls in progress are cut. If its settings have a mistake it may not start. A restart does not remove an attacker and can erase traces in memory.",
               "undo": "It cannot be undone. If it does not start, read its log, correct the mistake and start it again."}},
    "isolate_server": {"params": ("keep",),
        "es": {"name": "Aislar un servidor", "effect": "El servidor queda sin red, salvo SSH desde la dirección que indicas.",
               "risk": "Todos sus servicios dejan de funcionar para todo el mundo, y su agente deja de enviar a Ontagio. Si la dirección no es la tuya, te quedas fuera: por eso la primera orden lo deshace sola a los 15 minutos.",
               "undo": "Borra la tabla del cortafuegos que crearon las órdenes, o espera a los 15 minutos. Tus otras reglas no cambian."},
        "en": {"name": "Isolate a server", "effect": "The server has no network, except SSH from the address you give.",
               "risk": "All its services stop working for everybody, and its agent stops sending to Ontagio. If the address is not yours, you are locked out: that is why the first command undoes it by itself after 15 minutes.",
               "undo": "Delete the firewall table that the commands created, or wait for the 15 minutes. Your other rules do not change."}},
    "rotate_key": {"params": ("key",),
        "es": {"name": "Cambiar una clave", "effect": "Se crea una clave nueva y la anterior deja de valer.",
               "risk": "Lo que siga usando la clave anterior deja de conectar hasta que lo cambies.",
               "undo": "Una clave que quizá conoce otra persona no debe volver a usarse. Vuelve atrás solo si estás seguro de que no salió del servidor."},
        "en": {"name": "Rotate a key", "effect": "A new key is made and the old one stops working.",
               "risk": "Whatever still uses the old key cannot connect until you change it.",
               "undo": "A key that somebody else may know should not be used again. Go back only if you are sure that it never left the server."}},
}
KEYS = ("agent", "ssh_host")

_nets = lambda *a: [ipaddress.ip_network(x) for x in a]             # noqa: E731
LOOPBACK = _nets("127.0.0.0/8", "0.0.0.0/8", "::1/128", "::/128")
PRIVATE = _nets("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16", "fc00::/7", "fe80::/10")
LINK_LOCAL = _nets("169.254.0.0/16", "fe80::/10")
# Not the address of one computer, or another address in disguise (Teredo, 6to4).
ODD = _nets("224.0.0.0/3", "2001::/32", "2002::/16")
_V6 = ipaddress.ip_network("2000::/3")
_USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
_SERVICE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@:-]{0,59}")


def _in(ip, networks):
    return any(ip.version == n.version and ip in n for n in networks)


def _ip(v):
    # ip_address() also takes whole numbers, and any text after a "%"
    if not isinstance(v, str) or len(v) > 50 or "%" in v:
        raise Refused("address_bad")
    try:
        ip = ipaddress.ip_address(v.strip())
    except ValueError:
        raise Refused("address_bad") from None
    return getattr(ip, "ipv4_mapped", None) or ip


def _same(ip, text):
    try:
        return ip == _ip(text)
    except Refused:
        return False


def own_networks(cfg, base_url):
    try:
        out = [ipaddress.ip_network(a) for a in cfg["own_addresses"]]
    except (ValueError, TypeError):
        raise SystemExit("config: response.own_addresses must be a list of addresses or networks") from None
    try:
        return out + [ipaddress.ip_network(urlsplit(base_url).hostname or "")]
    except ValueError:
        return out              # a name, not an address


def clean(action, given, agent, own, viewer_ip):
    """The parameters, checked. Only what this returns ever gets into a command."""
    if action not in CATALOGUE:
        raise Refused("unknown_action")
    if not isinstance(given, dict) or set(given) != set(CATALOGUE[action]["params"]) or not all(isinstance(v, str) for v in given.values()):
        raise Refused("bad_params")
    if action == "block_address":
        ip = _ip(given["address"])
        if _in(ip, LOOPBACK):
            raise Refused("address_loopback")
        if _in(ip, own):
            raise Refused("address_ontagio")
        if _in(ip, PRIVATE):
            raise Refused("address_private")
        if _in(ip, ODD) or ip.version == 6 and ip not in _V6:
            raise Refused("address_bad")
        if _same(ip, viewer_ip):
            raise Refused("address_yours")
        return {"address": str(ip)}
    if action == "isolate_server":              # a private address is fine here: it is the one that keeps its access
        ip = _ip(given["keep"])
        if _in(ip, LOOPBACK + LINK_LOCAL + ODD) or ip.version == 6 and ip not in _V6 and not _in(ip, PRIVATE):
            raise Refused("address_bad")
        return {"keep": str(ip)}
    if action == "end_sessions":
        if not _USER.fullmatch(given["user"]):
            raise Refused("user_bad")
        if given["user"] == "root":
            raise Refused("user_root")
        return {"user": given["user"]}
    if action == "restart_service":
        if given["service"] not in [s["name"] for s in agent["snapshot"].get("services", [])]:
            raise Refused("service_unknown")
        if not _SERVICE.fullmatch(given["service"]):            # an agent can report any text as a name
            raise Refused("service_unsafe")
        return {"service": given["service"]}
    if given["key"] not in KEYS:
        raise Refused("bad_params")
    return {"key": given["key"]}


def _cmd(*words):
    return " ".join(shlex.quote(str(w)) for w in words)


def _nft(*words):
    return _cmd("sudo", "nft", *words)


def _printable(text):
    """For sentences only. Names never get into a command: a line break in one would start a new line there."""
    return "".join(c if c.isprintable() else " " for c in text)


def preview(action, params, number, agent, own):
    """What would be done, as text. The same input always gives the same text: approving compares it word for word."""
    server, number, own_known = _printable(agent["name"]), int(number), bool(own)
    commands, undo, steps = [], [], {"es": [], "en": []}
    if action == "block_address":
        a, table = params["address"], f"ontagio_block_{number}"
        what = {"es": f"En el servidor «{server}» se bloquearía todo lo que llega de {a}.", "en": f"On the server “{server}”, everything that comes from {a} would be blocked."}
        commands = [_nft("add", "table", "inet", table), _nft("add", "chain", "inet", table, "incoming", "{ type filter hook prerouting priority -300; policy accept; }"),
                    _nft("add", "rule", "inet", table, "incoming", "ip6" if ":" in a else "ip", "saddr", a, "drop")]
        undo = [_nft("delete", "table", "inet", table)]
        if not own_known:
            steps = {"es": ["Comprueba antes que esa no es la dirección de Ontagio: esta instalación no la conoce."],
                     "en": ["First check that this is not the address of Ontagio: this installation does not know its own."]}
    elif action == "end_sessions":
        u = params["user"]
        what = {"es": f"En el servidor «{server}» se cerrarían todas las sesiones de la cuenta {u}.", "en": f"On the server “{server}”, all sessions of the account {u} would end."}
        commands = [_cmd("loginctl", "list-sessions", "--no-pager"), _cmd("sudo", "loginctl", "terminate-user", u)]
        steps = {"es": ["Mira en la primera lista que no sea la cuenta con la que has entrado tú."], "en": ["Check in the first list that it is not the account you are using yourself."]}
    elif action == "restart_service":
        s = params["service"]
        what = {"es": f"En el servidor «{server}» se reiniciaría el servicio {s}.", "en": f"On the server “{server}”, the service {s} would be restarted."}
        commands = [_cmd("sudo", "systemctl", "restart", "--", s), _cmd("systemctl", "status", "--no-pager", "--", s)]
        undo = [_cmd("sudo", "journalctl", "--no-pager", "-n", "50", "-u", s)]
        steps = {"es": ["El nombre es el que puso el agente. Si systemd usa otro, cámbialo en las órdenes."], "en": ["The name is the one the agent uses. If systemd has another one, change it in the commands."]}
    elif action == "isolate_server":
        a, table = params["keep"], f"ontagio_isolation_{number}"
        port = next((int(p["port"]) for p in agent["snapshot"].get("ports", []) if p["process"] == "sshd" and p["proto"] == "tcp"), 22)
        what = {"es": f"El servidor «{server}» quedaría sin red, salvo SSH (puerto {port}) desde {a}.", "en": f"The server “{server}” would have no network, except SSH (port {port}) from {a}."}
        family, chain = "ip6" if ":" in a else "ip", lambda name, hook: _nft("add", "chain", "inet", table, name, f"{{ type filter hook {hook} priority -300; policy accept; }}")
        rule = lambda *w: _nft("add", "rule", "inet", table, *w)            # noqa: E731
        neighbours = ("icmpv6", "type", "{ nd-neighbor-solicit, nd-neighbor-advert, nd-router-solicit, nd-router-advert }", "accept")
        commands = [_cmd("sudo", "systemd-run", "--on-active=15min", f"--unit={table}", "nft", "delete", "table", "inet", table), _nft("add", "table", "inet", table),
                    chain("incoming", "input"), chain("outgoing", "output"), chain("through", "forward"),
                    rule("incoming", "iif", "lo", "accept"), rule("outgoing", "oif", "lo", "accept"),
                    rule("incoming", family, "saddr", a, "tcp", "dport", port, "accept"), rule("outgoing", family, "daddr", a, "tcp", "sport", port, "accept"),
                    *([rule("incoming", *neighbours), rule("outgoing", *neighbours)] if family == "ip6" else []),         # IPv6 does not work without them
                    rule("through", "drop"), rule("outgoing", "drop"), rule("incoming", "drop")]
        undo = [_nft("delete", "table", "inet", table), _cmd("sudo", "systemctl", "stop", f"{table}.timer")]
        steps = {"es": [f"Entra por SSH desde {a} y comprueba que la dirección es esa.", "Ejecuta las órdenes en este orden.",
                        f"Si todo va bien y quieres más de 15 minutos: {_cmd('sudo', 'systemctl', 'stop', table + '.timer')}"],
                 "en": [f"Sign in by SSH from {a} and check that this is the address.", "Run the commands in this order.",
                        f"If all is well and you want more than 15 minutes: {_cmd('sudo', 'systemctl', 'stop', table + '.timer')}"]}
    elif params["key"] == "agent":
        what = {"es": f"Se cambiaría la clave con la que el agente de «{server}» envía a Ontagio.", "en": f"The key that the agent of “{server}” uses to send to Ontagio would be changed."}
        steps = {"es": ["En la página Agentes, añade un agente nuevo para ese servidor y guarda su archivo.", "En el servidor, cambia agent.json por el archivo nuevo y reinicia el agente.",
                        "Cuando el agente nuevo aparezca como activo, quita el anterior en la página Agentes. Su clave deja de valer en ese momento."],
                 "en": ["On the Agents page, add a new agent for that server and keep its file.", "On the server, replace agent.json with the new file and restart the agent.",
                        "When the new agent shows as active, remove the old one on the Agents page. Its key stops working at that moment."]}
    else:
        what = {"es": f"Se cambiarían las claves con las que el servidor «{server}» se identifica por SSH.", "en": f"The keys that identify the server “{server}” over SSH would be changed."}
        kept = f"/root/ssh-host-keys-{number}"
        commands = [_cmd("sudo", "mkdir", "-m", "700", kept), _cmd("sudo", "sh", "-c", f"mv /etc/ssh/ssh_host_* {kept}/"), _cmd("sudo", "ssh-keygen", "-A"),
                    _cmd("sudo", "sshd", "-t"), _cmd("sudo", "systemctl", "restart", "ssh")]
        undo = [_cmd("sudo", "sh", "-c", f"cp -p {kept}/ssh_host_* /etc/ssh/"), _cmd("sudo", "systemctl", "restart", "ssh")]
        steps = {"es": ["No cierres tu sesión hasta comprobar en otra ventana que puedes entrar. Si una orden da un error, para ahí.", "En algunos sistemas el servicio se llama sshd, no ssh.",
                        "Avisa a quien entra por SSH: su programa le dirá que la clave ha cambiado."],
                 "en": ["Keep your session open until another window can sign in. If a command gives an error, stop there.", "On some systems the service is called sshd, not ssh.",
                        "Tell those who sign in by SSH: their program will say that the key changed."]}
    return {"commands": commands, "undo_commands": undo} | {
        lang: {k: CATALOGUE[action][lang][k] for k in ("effect", "risk", "undo")} | {"what": what[lang], "steps": steps[lang]} for lang in ("es", "en")}


def fingerprint(r):
    """Ties an approval to one request, word for word."""
    parts = {k: r[k] for k in ("org_id", "number", "ticket_id", "agent_id", "action", "params", "preview", "requested_by")} | {"expires": r["expires"].timestamp()}
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


async def approvers(con, org):
    return [r["id"] for r in await rows(con, "SELECT id FROM users WHERE org_id=%s AND deactivated_at IS NULL AND joined_at IS NOT NULL AND role = ANY(%s)", (org, list(MAY)))]


async def agent_of(con, org, agent_id):
    a = await one(con, "SELECT id,name,snapshot FROM agents WHERE org_id=%s AND id=%s AND revoked IS NULL", (org, agent_id))
    if not a:
        raise Refused("server_unknown")
    return a


async def _note(con, r, who, step):
    await con.execute("INSERT INTO response_history(org_id,response_id,user_id,step,hash) VALUES(%s,%s,%s,%s,%s)", (r["org_id"], r["id"], who, step, r["hash"]))
    await audit(con, r["org_id"], who or "rules", f"response.{step}", f"response:{r['number']}", kind=r["action"], dry_run=True)


async def expire(con, org):
    """The caller holds lock_org."""
    for r in await rows(con, "UPDATE responses SET status='expired' WHERE org_id=%s AND status='waiting' AND expires<=now() RETURNING *", (org,)):
        await _note(con, r, None, "expire")


async def request_action(con, user, ticket, body, *, own, minutes, ip):
    org, me, agent_id = user["org_id"], user["id"], body.get("agent")
    await lock_org(con, org)
    may = await approvers(con, org)
    if me not in may:
        raise Refused("not_allowed", 403)
    t = await one(con, "SELECT id,stage FROM tickets WHERE org_id=%s AND number=%s", (org, ticket))
    if not t:
        raise LookupError
    if t["stage"] == "closed":
        raise Refused("ticket_closed")
    if isinstance(agent_id, bool) or not isinstance(agent_id, int) or not 0 < agent_id < 2**63:
        raise Refused("server_unknown")
    agent, action = await agent_of(con, org, agent_id), str(body.get("action"))
    params = clean(action, body.get("params"), agent, own, ip)
    await expire(con, org)
    n = await one(con, "SELECT COALESCE(MAX(number),0)+1 AS next,COUNT(*) FILTER (WHERE status='waiting') AS waiting FROM responses WHERE org_id=%s", (org,))
    if n["waiting"] >= MAX_WAITING:
        raise Refused("too_many_waiting")
    r = {"org_id": org, "number": n["next"], "ticket_id": t["id"], "agent_id": agent_id, "action": action, "params": params,
         "preview": preview(action, params, n["next"], agent, own), "requested_by": me, "expires": ago(-60 * minutes)}
    r["hash"] = fingerprint(r)
    r = await one(con, "INSERT INTO responses(org_id,number,ticket_id,agent_id,action,params,preview,hash,requested_by,expires,needs_second) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                  (org, r["number"], r["ticket_id"], agent_id, action, Jsonb(params), Jsonb(r["preview"]), r["hash"], me, r["expires"], len(may) > 1))
    await _note(con, r, me, "request")
    return {"number": r["number"]}


async def check(con, user, number, body, *, own, ip):
    """Everything about a decision except the password: once before asking for it and again, under the lock, when it counts."""
    org, me, approve = user["org_id"], user["id"], body.get("decision") == "approve"
    if not approve and body.get("decision") != "refuse":
        raise Refused("unknown_action")
    await lock_org(con, org)
    may = await approvers(con, org)
    if me not in may:
        raise Refused("not_allowed", 403)
    r = await one(con, "SELECT * FROM responses WHERE org_id=%s AND number=%s", (org, number))
    if not r:
        raise LookupError
    if r["status"] == "waiting" and r["expires"] <= now():
        await expire(con, org)
        raise Refused("request_expired", keep=True)
    if r["status"] != "waiting":
        raise Refused({"expired": "request_expired", "withdrawn": "request_withdrawn"}.get(r["status"], "already_decided"))
    if body.get("hash") != r["hash"] or fingerprint(r) != r["hash"]:
        raise Refused("request_changed")
    if approve:
        # needs_second: there was somebody else when it was made. Deactivating that person does not open the way to approving one's own.
        if r["requested_by"] == me and (r["needs_second"] or len(may) > 1):
            raise Refused("own_request", 403)
        if (await one(con, "SELECT stage FROM tickets WHERE org_id=%s AND id=%s", (org, r["ticket_id"])))["stage"] == "closed":
            raise Refused("ticket_closed")
        # The server may have changed since: what is approved must be what would be done now.
        agent = await agent_of(con, org, r["agent_id"])
        if clean(r["action"], r["params"], agent, own, ip) != r["params"] or preview(r["action"], r["params"], number, agent, own) != r["preview"]:
            raise Refused("request_changed")
    return r, approve


async def decide(con, user, number, body, *, own, ip):
    r, approve = await check(con, user, number, body, own=own, ip=ip)
    me, status = user["id"], "simulated" if approve else "refused"
    await con.execute("UPDATE responses SET status=%s,decided_by=%s,decided_at=now(),self_approved=%s WHERE org_id=%s AND id=%s",
                      (status, me, approve and me == r["requested_by"], user["org_id"], r["id"]))
    await _note(con, r, me, "approve" if approve else "refuse")
    return {"status": status}


# How a request is shown. Somebody of the staff is not visible to this company.
_LIST = ("SELECT r.number,t.number AS ticket,r.agent_id,a.name AS server,r.action,r.params,r.created,r.expires,r.decided_at,r.self_approved,r.needs_second,r.requested_by=%s AS mine,"
         "CASE WHEN r.status='waiting' AND r.expires<=now() THEN 'expired' ELSE r.status END AS status,"
         "COALESCE((SELECT u.email FROM users u WHERE u.id=r.requested_by),'Ontagio') AS requester,"
         "CASE WHEN r.decided_by IS NOT NULL THEN COALESCE((SELECT u.email FROM users u WHERE u.id=r.decided_by),'Ontagio') END AS decider{more} "
         "FROM responses r JOIN tickets t ON t.org_id=r.org_id AND t.id=r.ticket_id JOIN agents a ON a.org_id=r.org_id AND a.id=r.agent_id WHERE r.org_id=%s ")


async def state(ctx, con, user):
    org, may = user["org_id"], await approvers(con, user["org_id"])
    return {"may": user["id"] in may, "alone": len(may) < 2, "minutes": ctx.cfg["response"]["minutes"],
            "requests": await rows(con, _LIST.format(more="") + "ORDER BY r.number DESC LIMIT 50", (user["id"], org))}


async def tick(ctx):
    async with ctx.db.door() as con:
        orgs = [r["id"] for r in await rows(con, "SELECT id FROM orgs WHERE deactivated_at IS NULL")]
    for org in orgs:
        try:
            async with ctx.db.tenant(org) as con:
                await lock_org(con, org)
                await expire(con, org)
        except Refused:                     # busy: the next round comes in 30 seconds
            pass


def setup(app, ctx):
    cfg = ctx.cfg["response"]
    own, minutes = own_networks(cfg, ctx.door.base), cfg["minutes"]
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not 1 <= minutes <= 1440:
        raise SystemExit("config: response.minutes must be a number from 1 to 1440")

    async def catalogue(request):
        return answer(CATALOGUE)

    async def ask(request):
        b, u = await body_of(request), request[USER]
        async with ctx.db.acting(u) as con:
            return answer(await request_action(con, u, int(request.match_info["n"]), b, own=own, minutes=minutes, ip=request[IP]))

    async def show(request):
        u, n = request[USER], int(request.match_info["n"])
        async with ctx.db.tenant(u["org_id"]) as con:
            r = await one(con, _LIST.format(more=",r.preview,r.hash") + "AND r.number=%s", (u["id"], u["org_id"], n))
        if not r:
            raise LookupError
        return answer(r)

    async def decision(request):
        b, u, n, ip = await body_of(request), request[USER], int(request.match_info["n"]), request[IP]
        async with ctx.db.acting(u) as con:
            await check(con, u, n, b, own=own, ip=ip)
        pw = await ctx.door.confirm(u, b, ip)
        # Sign-in and the company's work are two database roles, so this is a transaction of its own. It ends first: an app code
        # is then used up even if the decision below comes too late.
        async with ctx.door.work() as con:
            person = await ctx.door.still(con, u, pw)
            if person["totp"]:
                await ctx.door.confirm_code(con, person, b, ip)
        async with ctx.db.acting(u) as con:
            return answer(await decide(con, u, n, b, own=own, ip=ip))

    app.router.add_get("/api/responses/catalogue", catalogue)
    app.router.add_post("/api/tickets/{n:[0-9]{1,9}}/responses", ask)
    app.router.add_get("/api/responses/{n:[0-9]{1,9}}", show)
    app.router.add_post("/api/responses/{n:[0-9]{1,9}}", decision)
