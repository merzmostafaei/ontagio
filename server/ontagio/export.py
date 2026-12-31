"""A whole panel as a report: what each of its widgets shows, for a time range that the person picks.

One answer is made here and the page draws the PDF and the PNG from it; the CSV files are made here from the same rows, so the three
agree. The company and role checks are the screen's own: what stands now comes from the same function as /api/state, what is of the
time range is asked for the person's company alone. No key or password is read. Every export is written into the audit log."""
import base64
import csv
import io
import ipaddress
import json
import re
import time
import zipfile
from datetime import datetime, timezone

from . import badlist
from .db import EVERYBODY, ago, audit, one, rows
from .watch import RULES
from .errors import Refused
from .web_tools import USER, answer, body_of

DEFAULTS = {}
RANGES = {"24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400, "90d": 90 * 86400}
FORMATS = ("pdf", "png", "zip")
ROWS = 5000                 # of one widget; more are cut, and the report says so
SIZE = 8 * 1024 * 1024      # bytes of the data of one export
EXPORTS, PER = 10, 600      # of one person in so many seconds

# The names of the rules as the page shows them (web/words.js; a test compares them). The others are named in web/watch.json.
NAMES = {
    "ssh_bruteforce": ("Fuerza bruta SSH", "SSH brute force"), "sip_bruteforce": ("Fuerza bruta SIP en Asterisk", "SIP brute force on Asterisk"),
    "signin_refused": ("Muchos inicios de sesión rechazados", "Many refused sign-ins"), "ssh_success_after_failures": ("Entrada por SSH tras varios fallos", "SSH sign-in after several failures"),
    "service_errors": ("Errores repetidos del servicio", "Repeated service errors"), "failed_starts": ("Máquinas que no arrancan", "Machines that fail to start"),
    "service_down": ("Servicio caído", "Service down"), "new_port": ("Nuevo puerto abierto", "New open port"), "disk_high": ("Disco casi lleno", "Disk almost full"),
    "agent_silent": ("Agente sin señal", "Silent agent"), "backup_missing": ("Falta la copia de seguridad", "The backup is missing"), "file_changed": ("Archivo del sistema cambiado", "System file changed"),
    "malware_suspected": ("Posible programa malicioso", "Possible malicious program"),
    "signin_denied": ("Alguien conoce una contraseña de Ontagio", "Somebody knows an Ontagio password"),
    "second_factor_guessing": ("Alguien prueba códigos con una contraseña correcta", "Somebody with the right password is guessing codes"),
}
SEVERITY = {"low": ("bajo", "low"), "medium": ("medio", "medium"), "high": ("alto", "high"), "critical": ("crítico", "critical")}
CASE = {"open": ("en curso", "in progress"), "approved": ("aprobado, sin notificar", "approved, not notified"), "notified": ("notificado", "notified"), "dismissed": ("no se notifica", "not notifiable")}
STATUS = {"active": ("activo", "active"), "silent": ("sin señal", "silent"), "waiting": ("esperando", "waiting")}


# --- hiding personal data
_EMAIL = re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+@[\w.-]+\.\w+|[\w.+-]+@[\w-]+")
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w]|\.\d)")
_IPV6 = re.compile(r"(?<![\w:.])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?:\.\d{1,3}){0,3}(?![\w:])")
_HOME = re.compile(r"(?i)((?:/home/|/Users/|[A-Za-z]:\\Users\\))([^/\\\s\"']+)")


class Hider:
    """The same thing gets the same label everywhere in one export (IP-1, IP-2, …), so that the report can still be followed.
    Addresses and e-mails are found by their form; user names are those that Ontagio knows, and the folders of /home. keep: names
    of servers, which stay whole also when a person's name is inside one ("web-demo" and a person called Demo)."""
    def __init__(self, lang, known, keep=()):
        self.seen, self.word = {}, {"ip": "IP", "email": "EMAIL", "user": "USUARIO" if lang == "es" else "USER"}
        names = {n.strip() for k in known for n in (k, *k.split()) if len(n.strip()) >= 3}
        self.keep = {k.lower() for k in keep} - {n.lower() for n in names}
        either = sorted(map(re.escape, names | self.keep if names else ()), key=len, reverse=True)        # the longest first: the server before the name in it
        self.names = re.compile(r"(?i)(?<!\w)(?:%s)(?!\w)" % "|".join(either)) if either else None

    def label(self, kind, value):
        same = self.seen.setdefault(kind, {})
        return f"{self.word[kind]}-{same.setdefault(value.lower(), len(same) + 1)}"

    def address(self, m):
        try:
            ipaddress.ip_address(m.group(0))
        except ValueError:
            return m.group(0)
        return self.label("ip", m.group(0))

    def __call__(self, text):
        text = _EMAIL.sub(lambda m: self.label("email", m.group(0)), text)
        text = _IPV6.sub(self.address, text)
        text = _IPV4.sub(self.address, text)
        text = _HOME.sub(lambda m: m.group(1) + self.label("user", m.group(2)), text)
        return self.names.sub(lambda m: m.group(0) if m.group(0).lower() in self.keep else self.label("user", m.group(0)), text) if self.names else text


# --- the CSV
_FORMULA = "=+-@＝＋－＠"          # also the wide forms, which some spreadsheets read the same
# Where a program that splits at another sign than the comma (a Spanish Excel: at ";") would begin a new cell inside our text.
_INSIDE = re.compile(r"([;\t\r\n][\s\"']*)(?=[%s])" % re.escape(_FORMULA))


def cell(v):
    """A text that a spreadsheet would read as a formula gets an apostrophe in front of it, at its start and after every place where
    a spreadsheet might cut it into two cells."""
    if not isinstance(v, str):
        return "" if v is None else v
    v = _INSIDE.sub(r"\1'", v)
    return "'" + v if v[:1] and (v[0] in "\t\r\n" or v.lstrip()[:1] in tuple(_FORMULA)) else v


def as_csv(columns, lines):
    out = io.StringIO()
    w = csv.writer(out, quoting=csv.QUOTE_ALL)
    w.writerow([cell(c) for c in columns])
    w.writerows([[cell(v) for v in line] for line in lines])
    return ("\ufeff" + out.getvalue()).encode("utf-8", "replace")


def stamp(t):
    """Always UTC, written the same everywhere."""
    if t is None:
        return ""
    t = datetime.fromtimestamp(t, timezone.utc) if isinstance(t, (int, float)) else t.astimezone(timezone.utc)
    return t.strftime("%Y-%m-%d %H:%M:%SZ")


class Report:
    def __init__(self, lang):
        self.lang, self.sections = lang, []

    def L(self, es, en):
        return es if self.lang == "es" else en

    def word(self, table, key):
        return self.L(*table[key]) if key in table else str(key)

    def add(self, id, title, columns, lines, scope="now", total=None, note=""):
        """columns: [(name, what it means)]. scope: "range" (of the chosen time) or "now"."""
        lines = list(lines)
        total = len(lines) if total is None else total
        lines = lines[:ROWS]
        self.sections.append({"id": id, "title": title, "scope": scope, "columns": [self.L(*c[0]) for c in columns], "explain": [self.L(*c[1]) for c in columns],
                              "rows": lines, "total": total, "cut": total > len(lines), "note": note})


NUMBER = (("número", "number"), ("Número del ticket", "Number of the ticket"))
RULE = (("alerta", "alert"), ("Regla que la abrió", "Rule that opened it"))
SEV = (("gravedad", "severity"), ("bajo, medio, alto o crítico", "low, medium, high or critical"))
LEVEL = (("nivel", "level"), ("L1, L2, L3 o closed (cerrado)", "L1, L2, L3 or closed"))
SERVER = (("servidor", "server"), ("Servidor que lo vio", "Server that saw it"))
SOURCE = (("origen", "source"), ("Dirección de la que vino, si la hay", "Address it came from, if any"))
FIRST, LAST = (("primera vez (UTC)", "first (UTC)"), ("Primera vez", "First time")), (("última vez (UTC)", "last (UTC)"), ("Última vez", "Last time"))
COUNT = (("veces", "times"), ("Cuántas veces ha pasado", "How many times it happened"))


async def gather(ctx, con, user, widgets, since, lang):
    """The sections of the report, one for each widget of the panel that this person may see. overview(): what the screen gets."""
    from .app import overview            # here: app.py imports the features, and this is one
    org, r = user["org_id"], Report(lang)
    L, s = r.L, await overview(ctx, con, user)
    rules = {k: tuple(x["name"]) for k, x in RULES.items() if x.get("name")} | NAMES
    rule = lambda k: r.word(rules, k)
    people = {p["id"]: f"{p['name']} <{p['email']}>" for p in s["soc"]["people"]}
    agents = {a["id"]: a for a in s["agents"]}
    open_ = [t for t in s["tickets"] if t["stage"] != "closed"]
    rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    open_.sort(key=lambda t: (rank[t["severity"]], -t["last_ts"].timestamp()))
    facts = lambda t: (t["data"].get("src_ip") or "")

    def tickets(id, title, list_, note=""):
        r.add(id, title, [NUMBER, RULE, SEV, LEVEL, SERVER, SOURCE, LAST], [[t["number"], rule(t["rule"]), r.word(SEVERITY, t["severity"]), t["stage"], t["agent"], facts(t), stamp(t["last_ts"])] for t in list_], note=note)

    async def ranged(sql, *args):
        """Rows of the time range, and how many there were before the limit."""
        found = await rows(con, f"SELECT *,count(*) OVER() AS all_rows FROM ({sql}) x LIMIT {ROWS}", args)
        return found, found[0]["all_rows"] if found else 0

    install = {i["id"]: i for i in s["catalog"]["installs"]}
    version = s["catalog"]["versions"]
    agent_at = {level: version[install[n]["version_id"]]["name"] for level, n in s["catalog"]["assigned"].items() if n in install}
    states = lambda id, title: r.add(id, title, [LEVEL, (("persona", "person"), ("Quien responde de este nivel", "Who answers for this level")), (("agente", "agent"), ("Agente de IA del nivel, si hay", "AI agent of the level, if any")), (("abiertas", "open"), ("Alertas abiertas en el nivel", "Open alerts at the level"))],
                                     [[x["level"], people.get(x["person"], ""), agent_at.get(x["level"], ""), x["open"]] for x in s["soc"]["levels"]])
    cases_cols = [(("caso", "case"), ("Número del caso", "Number of the case")), (("estado", "state"), ("Estado del caso", "State of the case")), RULE,
                  (("conocido (UTC)", "known since (UTC)"), ("Cuándo se supo", "When it became known")), (("fin de 72 h (UTC)", "end of 72 h (UTC)"), ("Fin del plazo de la AEPD", "End of the AEPD deadline")),
                  (("datos que faltan", "missing facts"), ("Cuántos datos del borrador faltan", "How many facts of the draft are missing"))]

    async def cases(id, title):
        since_ = [i for i in s["incidents"] if i["status"] in ("open", "approved") or i["aware_at"] >= since]
        r.add(id, title, cases_cols, [[i["number"], r.word(CASE, i["status"]), rule(i["rule"]), stamp(i["aware_at"]), stamp(i["deadline"]), len(i["missing"])] for i in since_], "range",
              note=L("Los casos abiertos salen siempre, también los anteriores.", "Open cases are always listed, also earlier ones."))

    for w in widgets:
        k = w["id"]
        if k in ("squad", "queue"):
            states(k, L("Equipo de agentes", "Agent team") if k == "squad" else L("Mesa SOC", "SOC desk"))
        elif k == "feed":
            runs = s["catalog"]["runs"]
            out = []
            for t in open_:
                said = [x for x in runs.get(t["number"], []) if x["state"] == "answered"]
                x = said[-1] if said else None
                names = (x or {}).get("names") or {}
                reason = re.sub(r"\b(?:ADDRESS|SERVICE|PROGRAM|DISK)-\d{1,3}\b", lambda m: str(names.get(m.group(0), m.group(0))), x["reason"]) if x else ""
                out.append([t["number"], rule(t["rule"]), r.word(SEVERITY, t["severity"]), t["agent"], version[x["version_id"]]["name"] if x else "",
                            (L("INVENTADA (demostración): ", "INVENTED (demo): ") if x["simulated"] else "") + reason if x else ""])
            r.add(k, L("Trabajo de los agentes", "Work of the agents"), [NUMBER, RULE, SEV, SERVER, (("agente", "agent"), ("Agente de IA que respondió", "AI agent that answered")),
                  (("respuesta", "answer"), ("Lo que propone; no decide nada", "What it proposes; it decides nothing"))], out)
        elif k == "tk":
            found, total = await ranged("SELECT t.number,t.rule,t.severity,t.stage,t.data,t.first_ts,t.last_ts,t.count,COALESCE(a.name,'Ontagio') AS agent FROM tickets t LEFT JOIN agents a ON a.org_id=t.org_id AND a.id=t.agent_id "
                                        "WHERE t.org_id=%s AND t.last_ts>=%s ORDER BY t.last_ts DESC,t.number DESC", org, since)
            r.add(k, "Tickets", [NUMBER, RULE, SEV, LEVEL, SERVER, SOURCE, FIRST, LAST, COUNT],
                  [[t["number"], rule(t["rule"]), r.word(SEVERITY, t["severity"]), t["stage"], t["agent"], facts(t), stamp(t["first_ts"]), stamp(t["last_ts"]), t["count"]] for t in found], "range", total)
        elif k == "crit":
            tickets(k, L("Alertas graves", "Serious alerts"), [t for t in open_ if rank[t["severity"]] < 2])
        elif k == "bulk":
            tickets(k, L("Listas para cerrar", "Ready to close"), [t for t in open_ if t["number"] in s["soc"]["suggested"]])
        elif k == "aepd":
            await cases(k, L("Plazo AEPD", "AEPD deadline"))
        elif k == "threat":
            await cases(k, L("Amenazas / AEPD", "Threats / AEPD"))
        elif k == "stats":
            n = await one(con, "SELECT count(*) AS n,COALESCE(sum(suspicious::int),0)::bigint AS s FROM events WHERE org_id=%s AND ts>=%s", (org, since))
            r.add(k, L("Métricas", "Metrics"), [(("dato", "fact"), ("Qué se cuenta", "What is counted")), (("valor", "value"), ("Cuánto", "How much"))], [
                [L("Puntuación por reglas (ahora, de 100)", "Score by rules (now, of 100)"), "" if s["score"] is None else s["score"]],
                [L("Eventos en el periodo", "Events in the range"), n["n"]], [L("Eventos sospechosos en el periodo", "Suspicious events in the range"), n["s"]],
                [L("Servidores", "Servers"), len(agents)], [L("Casos abiertos (ahora)", "Open cases (now)"), sum(i["status"] in ("open", "approved") for i in s["incidents"])]], "range",
                note=L(f"La puntuación empieza en 100, resta por cada alerta abierta según su gravedad ({', '.join(str(v) for v in s['score_rules'].values() if v)}: baja, media, alta, crítica y servidor sin señal) y no la calcula ninguna IA.",
                       f"The score starts at 100, takes away for each open alert by severity and for each silent server ({', '.join(str(v) for v in s['score_rules'].values() if v)}: low, medium, high, critical, silent) and no AI computes it."))
        elif k == "analytics":
            step = 3600 if time.time() - since.timestamp() <= 7 * 86400 + 60 else 86400
            found = await rows(con, "SELECT floor(extract(epoch FROM ts)/%s)::bigint*%s AS t,count(*) AS n,sum(suspicious::int)::bigint AS s FROM events WHERE org_id=%s AND ts>=%s GROUP BY 1 ORDER BY 1", (step, step, org, since))
            r.add(k, L("Análisis de datos", "Data analysis"), [(("desde (UTC)", "from (UTC)"), ("Comienzo de la hora o del día", "Start of the hour or the day")), (("eventos", "events"), ("Eventos en ese rato", "Events in that time")),
                  (("sospechosos", "suspicious"), ("De ellos, sospechosos", "Of those, suspicious"))], [[stamp(x["t"]), x["n"], x["s"]] for x in found], "range",
                  note=L("Por horas hasta 7 días, por días si es más. Los ratos sin eventos no salen.", "By the hour up to 7 days, by the day above that. Times without events are not listed."))
        elif k == "detect":
            by = {}
            for t in open_:
                by[t["rule"]] = by.get(t["rule"], 0) + 1
            r.add(k, L("Detección (reglas)", "Detection (rules)"), [RULE, (("abiertas", "open"), ("Alertas abiertas de esta regla", "Open alerts of this rule"))], [[rule(x), n] for x, n in sorted(by.items(), key=lambda x: -x[1])])
        elif k == "logs":
            found, total = await ranged("SELECT e.ts,e.kind,e.service,e.src_ip,e.suspicious,e.data,a.name AS agent FROM events e JOIN agents a ON a.org_id=e.org_id AND a.id=e.agent_id WHERE e.org_id=%s AND e.ts>=%s ORDER BY e.ts DESC,e.id DESC", org, since)
            r.add(k, L("Flujo de logs", "Log stream"), [(("hora (UTC)", "time (UTC)"), ("Cuándo", "When")), SERVER, (("tipo", "kind"), ("Tipo de evento reconocido", "Kind of event recognised")),
                  (("servicio", "service"), ("Servicio", "Service")), SOURCE, (("sospechoso", "suspicious"), ("sí o no", "yes or no")), (("datos", "facts"), ("Datos reconocidos; nunca la línea del registro", "Recognised facts; never the line of the log"))],
                  [[stamp(e["ts"]), e["agent"], e["kind"], e["service"], e["src_ip"], L("sí", "yes") if e["suspicious"] else "no", ", ".join(f"{a}={b}" for a, b in e["data"].items() if isinstance(b, (str, int, float)))] for e in found], "range", total)
        elif k == "net":
            found, total = await ranged("SELECT a.name AS agent,e.service,count(*) AS n,sum(e.suspicious::int)::bigint AS s FROM events e JOIN agents a ON a.org_id=e.org_id AND a.id=e.agent_id "
                                        "WHERE e.org_id=%s AND e.ts>=%s AND a.revoked IS NULL GROUP BY a.name,e.service ORDER BY a.name,e.service", org, since)
            r.add(k, L("Red interna", "Internal network"), [SERVER, (("servicio", "service"), ("Servicio que envía registros", "Service that sends records")), (("eventos", "events"), ("Eventos en el periodo", "Events in the range")),
                  (("sospechosos", "suspicious"), ("De ellos, sospechosos", "Of those, suspicious"))], [[x["agent"], x["service"], x["n"], x["s"]] for x in found], "range", total)
        elif k == "tree":
            out = []
            for a in s["agents"]:
                snap = a["snapshot"]
                out.append([a["name"], L("estado", "state"), r.word(STATUS, a["status"]), ""])
                out += [[a["name"], L("servicio", "service"), x["name"], "" if x.get("up") is None else L("en marcha", "up") if x["up"] else L("parado", "down")] for x in snap.get("services", [])]
                out += [[a["name"], L("puerto", "port"), f"{p['port']}/{p['proto']} {p['process']}", L("público", "public") if p["public"] else L("local", "local")] for p in snap.get("ports", [])]
                out += [[a["name"], L("disco", "drive"), d["mount"], f"{d['percent']}%"] for d in snap.get("disks", [])]
            r.add(k, L("Árbol de activos", "Asset tree"), [SERVER, (("qué", "what"), ("Estado, servicio, puerto o disco", "State, service, port or drive")), (("nombre", "name"), ("Cuál", "Which")), (("detalle", "detail"), ("Cómo está", "How it is"))], out)
        elif k == "find":
            out = []
            if open_:
                t = open_[0]
                out = [[L("Ticket", "Ticket"), f"#{t['number']} {rule(t['rule'])}"], [L("Servidor", "Server"), t["agent"]], [L("Gravedad", "Severity"), r.word(SEVERITY, t["severity"])]]
                out += [[a, b] for a, b in t["data"].items() if isinstance(b, (str, int, float)) and b != ""]
            r.add(k, L("Informe · hallazgos", "Report · findings"), [(("dato", "fact"), ("Dato del ticket abierto más grave", "Fact of the most serious open ticket")), (("valor", "value"), ("Valor", "Value"))], out)
        elif k == "ai":
            money = lambda n: f"{n / 1e6:.2f} USD"
            r.add(k, L("IA", "AI"), [(("modelo", "model"), ("Nombre que le disteis", "The name you gave it")), (("gastado este mes", "spent this month"), ("Gasto del mes", "Spend of the month")), (("límite del mes", "cap of the month"), ("Lo más que puede gastar", "The most it may spend"))],
                  [[m["name"], money(m["money"]), money(m["month_money"])] if m["month_money"] is not None else [m["name"], f"{m['tokens']} tokens", f"{m['month_tokens']} tokens"] for m in s["catalog"]["connections"]])
        elif k == "vpn":
            each = s["services"]["each"]
            out = [[a["name"], L("abierto", "open") if each.get(a["id"], {}).get("tunnel") else L("sin respuesta", "no answer"), ", ".join(each.get(a["id"], {}).get("endpoints") or [])] for a in s["agents"] if not each.get(a["id"], {}).get("here")] if s["services"]["tunnel"] else []
            r.add(k, L("Túneles VPN", "VPN tunnels"), [SERVER, (("túnel", "tunnel"), ("abierto o sin respuesta", "open or no answer")), (("direcciones", "addresses"), ("Dónde escucha este equipo", "Where this computer listens"))], out,
                  note="" if s["services"]["tunnel"] else L("En esta instalación no hay túnel.", "There is no tunnel in this installation."))
        elif k == "badip":
            found = await badlist.seen(con, org, since)
            yes = L("sí", "yes")
            r.add(k, L("Direcciones peligrosas", "Bad addresses"), [SERVER, SOURCE, (("entró", "got in"), ("Si llegó a entrar", "Whether it got in")), COUNT, FIRST, LAST, NUMBER],
                  [[x["agent"], x["address"], yes if x["entered"] else "no", x["n"], stamp(x["first_ts"]), stamp(x["last_ts"]), x["ticket"] or ""] for x in found], "range", found[0]["total"] if found else 0,
                  note=L("Direcciones de los eventos que están en una lista pública. La lista puede equivocarse.", "Addresses in the events that are on a public list. The list can be wrong."))
        elif k in ("comply", "lead"):
            p = next(x for x in s["duties"]["positions"] if x["level"] == ("AEPD" if k == "comply" else "LEAD"))
            r.add(k, L("Cumplimiento / AEPD", "Compliance / AEPD") if k == "comply" else L("Responsable del SOC", "SOC manager"),
                  [(("dato", "fact"), ("De qué se trata", "What it is about")), (("valor", "value"), ("Cómo está", "How it is"))], [
                  [L("Responsable", "Person in charge"), people.get(p["person"], "")],
                  *([[L("Caso", "Case") + f" #{i['number']}", L("faltan", "missing") + f": {len(i['missing'])} · {stamp(i['deadline'])}"] for i in s["incidents"] if i["status"] in ("open", "approved")] if k == "comply" else
                    [[L("Alertas que esperan demasiado", "Alerts that wait too long"), " ".join(f"#{n}" for n in s["duties"]["slow"])], *([L("Regla con muchas falsas alarmas", "Rule with many false alarms"), rule(x["rule"])] for x in s["duties"]["noisy"])]),
                  *([(L("INVENTADA (demostración): ", "INVENTED (demo): ") if x["simulated"] else "") + L("Agente", "Agent") + f" {x['name']}",
                     re.sub(r"\b(?:ADDRESS|SERVICE|PROGRAM|DISK)-\d{1,3}\b", lambda m: str(x["names"].get(m.group(0), m.group(0))), " · ".join([x["answer"]["summary"], *(q["text"] for q in x["answer"]["points"])]))] for x in p["last"] if x["state"] == "answered")])
        elif k == "note":
            r.add(k, L("Nota", "Note"), [(("texto", "text"), ("Lo que escribiste", "What you wrote"))], [[w.get("text", "")]] if w.get("text") else [])
    return r.sections, s


NOTICE = ("Aviso: puede que queden nombres en texto libre. Revisa el archivo antes de compartirlo.", "Notice: some names in free text may remain. Review the file before sharing it.")


def readme(report, files):
    L = (lambda es, en: es) if report["lang"] == "es" else (lambda es, en: en)
    out = ([L("DEMO: todos los datos son inventados.", "DEMO: all the data is invented."), ""] if report["demo"] else []) + [t for w in (report["notice"], report["short"]) if w for t in (w, "")] + [
        f"Ontagio · {report['title']} · {report['org']}", L(f"Hecho: {report['made']}", f"Made: {report['made']}"),
        L(f"Periodo: de {report['from']} a {report['to']} (horas en UTC)", f"Time range: {report['from']} to {report['to']} (times in UTC)"),
        L("Datos personales: ocultos. Se tapan direcciones, correos, los nombres de usuario que Ontagio conoce y las carpetas de usuario; las notas no salen. Un nombre escrito en otro texto que Ontagio no conoce puede quedar.",
          "Personal data: hidden. Addresses, e-mails, the user names that Ontagio knows and user folders are masked; notes are left out. A name typed into another text that Ontagio does not know may remain.")
        if report["hide"] else L("Datos personales: incluidos.", "Personal data: included."),
        L(f"Los eventos se guardan {report['kept']} días: antes no hay nada que contar.", f"Events are kept {report['kept']} days: there is nothing to count before that."),
        L(f"Límite: {ROWS} filas por archivo.", f"Limit: {ROWS} rows a file."), ""]
    for name, s in files:
        out.append(f"{name} — {s['title']}")
        out.append("  " + (L("Del periodo elegido.", "Of the chosen time range.") if s["scope"] == "range" else L("Como está ahora; el periodo no cambia esto.", "As it is now; the time range does not change this.")))
        out.append("  " + (L(f"CORTADO: {len(s['rows'])} filas de {s['total']}.", f"CUT: {len(s['rows'])} rows of {s['total']}.") if s["cut"] else L(f"Filas: {len(s['rows'])}.", f"Rows: {len(s['rows'])}.")))
        out += [f"  {c}: {e}" for c, e in zip(s["columns"], s["explain"])] + ([f"  {s['note']}"] if s["note"] else []) + [""]
    return "\r\n".join(out).encode("utf-8", "replace")


def pack(report):
    files = [(f"{n:02}-{s['id']}.csv", s) for n, s in enumerate(report["sections"], 1)]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("LEEME.txt" if report["lang"] == "es" else "README.txt", readme(report, files))
        if report["notice"]:
            z.writestr("AVISO.txt" if report["lang"] == "es" else "NOTICE.txt", (report["notice"] + "\r\n").encode())
        for name, s in files:
            z.writestr(name, as_csv(s["columns"], s["rows"]))
    return out.getvalue()


def hide(report, hider):
    """Every text of the report goes through the hider; a note is free text, so it does not leave at all."""
    report["title"] = hider(report["title"])
    for s in report["sections"]:
        if s["id"] == "note":
            s["rows"] = [[report["hidden"]] for _ in s["rows"]]
        else:
            s["rows"] = [[hider(v) if isinstance(v, str) else v for v in line] for line in s["rows"]]


def short(lang, span, kept):
    """Said when the chosen range is longer than what is kept."""
    if RANGES[span] <= kept * 86400:
        return ""
    days = RANGES[span] // 86400
    return (f"Los eventos se guardan solo {kept} días: el periodo de {days} días no tiene eventos más antiguos." if lang == "es"
            else f"Events are kept for only {kept} days: the range of {days} days has no older events.")


async def state(ctx, con, user):
    return {"kept": ctx.retention_days}


def setup(app, ctx):
    made = {}               # person -> times of their exports

    async def export(request):
        user, body, now = request[USER], await body_of(request), time.monotonic()
        panel, span, fmt, lang, hidden = body.get("panel"), body.get("range"), body.get("format"), body.get("lang"), body.get("hide")
        if not isinstance(panel, int) or isinstance(panel, bool) or not 0 < panel < 2**62 or span not in RANGES or fmt not in FORMATS or lang not in ("es", "en") or not isinstance(hidden, bool):
            raise Refused("bad_export")
        recent = [t for t in made.pop(user["id"], ()) if t > now - PER]
        made[user["id"]] = recent if len(recent) >= EXPORTS else [*recent, now]
        if len(recent) >= EXPORTS:
            raise Refused("too_many_exports", 429)
        org, since = user["org_id"], ago(RANGES[span])
        async with ctx.db.tenant(org) as con:
            p = await one(con, "SELECT name,w FROM panels WHERE org_id=%s AND user_id=%s AND id=%s AND deleted_at IS NULL", (org, user["id"], panel))
            if not p:
                raise Refused("not_found", 404)
            widgets = [w for w in p["w"] if w["id"] != "ai" or user["role"] != "analyst"]           # as on the screen
            sections, s = await gather(ctx, con, user, widgets, since, lang)
            known = [x for u in await rows(con, "SELECT name,email FROM users WHERE org_id=%s", (org,)) for x in (u["name"], u["email"]) if x]
        report = {"lang": lang, "title": p["name"] or "Panel", "org": s["org"]["name"], "made": stamp(time.time()), "from": stamp(since), "to": stamp(time.time()), "range": span,
                  "hide": hidden, "demo": ctx.demo, "kept": ctx.retention_days, "hidden": "(oculto)" if lang == "es" else "(hidden)", "rows_limit": ROWS, "sections": sections,
                  "notice": NOTICE[lang != "es"] if hidden else "", "short": short(lang, span, ctx.retention_days)}
        if hidden:
            hide(report, Hider(lang, known, [a["name"] for a in s["agents"]]))
        count = sum(len(x["rows"]) for x in report["sections"])
        if len(json.dumps(report["sections"], default=str)) > SIZE:
            raise Refused("export_too_big")
        out = {"name": f"ontagio-panel-{panel}-{span}", "zip": base64.b64encode(pack(report)).decode()} if fmt == "zip" else {"name": f"ontagio-panel-{panel}-{span}", "report": report}
        async with ctx.db.acting(user, EVERYBODY) as con:              # written down before anything leaves; nothing leaves without it
            await audit(con, org, user["id"], "panel.export", f"panel:{panel}", format=fmt, range=span, hidden=hidden, rows=count)
        return answer(out)

    app.router.add_post("/api/export", export)
