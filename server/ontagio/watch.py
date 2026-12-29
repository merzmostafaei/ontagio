"""What a service has, and what Ontagio can therefore watch. The checklist, the event types and all rules are in one file, web/watch.json;
a new item, type or rule goes there and needs no change here. How it is written: docs/watch.md.

Two things are kept apart: a rule is WANTED (it is basic, or the person ticked something it is for) and it CAN WORK (the facts that it
needs really come from a connected log). The page never says that a rule is on when it cannot work.
Ticks only add rules and raise severities. What a service reports about itself is never dropped because a tick is missing:
it then becomes the basic alert "service_report" with the same severity."""
import json
import re
from pathlib import Path

from psycopg.types.json import Jsonb

from .db import audit, one
from .errors import Refused

FILE = Path(__file__).resolve().parents[2] / "web" / "watch.json"
SEVERITIES = ("low", "medium", "high", "critical")
DATA = json.loads(FILE.read_text(encoding="utf-8"))
ITEMS = tuple(i["id"] for g in DATA["groups"] for i in g["items"])
EVENTS = DATA["events"]
RULES = {r["id"]: r for r in DATA["rules"]}
WORDS = {"type": frozenset(EVENTS), "reason": frozenset(DATA["reasons"])}         # the only words of a log that a model may read
OTHER = "other"
OWN = "service.event"                       # a type that this file does not know
SENDS = "service.sends"                     # a program says which types it can send
DELICATE = ("personal", "sensitive")        # with these a possible leak weighs more
BY_KIND = {}
for _r in DATA["rules"]:
    if not _r.get("code"):
        BY_KIND.setdefault(_r["kind"], []).append(_r)
SLUG = re.compile(r"[a-z][a-z0-9_]{0,29}(?:\.[a-z][a-z0-9_]{0,29}){0,3}")
MANY_DIGITS = re.compile(r"\d{4}")          # a telephone number, a card or a date of birth is not a type or a reason
# What each source of logs gives. "sure": the form of the log always holds it. "maybe": only if this program writes such lines.
SOURCES = {"ssh": (("ssh.failed", "ssh.accepted"), ()), "asterisk": (("sip.failed",), ()), "web": (("signin.refused", "service.error"), ()),
           "app": ((), ("signin.refused", "service.error", "service.failed_start"))}
ALWAYS = ("service.down", "port.new", "disk.high", None)        # the agent itself looks at these; None: rules of Ontagio itself
WAZUH = ("file.changed", "malware.suspected")


def _check():
    """A mistake in the file must stop the start, not hide an alert."""
    for r in DATA["rules"]:
        if r["severity"] not in SEVERITIES or not (r.get("basic") or r.get("for")):
            raise SystemExit(f"web/watch.json: rule {r['id']}: severity, basic/for")
        if [i for i in [*r.get("for", []), *r.get("higher", [])] if i not in ITEMS]:
            raise SystemExit(f"web/watch.json: rule {r['id']}: unknown item")
        if not all(len(r[k]) == 2 and all(r[k]) for k in ("what", "why", "next")):
            raise SystemExit(f"web/watch.json: rule {r['id']}: texts")
        if not r.get("basic") and r.get("kind") not in EVENTS:
            raise SystemExit(f"web/watch.json: rule {r['id']}: unknown event type")
    for t, e in EVENTS.items():
        if not SLUG.fullmatch(t) or [i for i in e["shows"] if i not in ITEMS]:
            raise SystemExit(f"web/watch.json: event {t}")
    for r, names in DATA["reasons"].items():
        if not SLUG.fullmatch(r) or r == OTHER or len(names) != 2 or not all(names):
            raise SystemExit(f"web/watch.json: reason {r}")


_check()


def slug(v):
    v = v.strip() if isinstance(v, str) else ""
    return v if SLUG.fullmatch(v) and not MANY_DIGITS.search(v) else ""


def for_model(data):
    """{type, reason} as a model may read them: a word of our lists, or "other". Whoever can write to a log chooses the original, so only people see that."""
    return {k: data[k] if data[k] in WORDS[k] else OTHER for k in WORDS if isinstance(data.get(k), str) and data[k].strip()}


def kind_of(event_type):
    """The kind under which a type that a service sends is stored, or None if this version does not know the type."""
    e = EVENTS.get(event_type)
    return e and e.get("as", event_type)


def clean_has(has, other):
    if not isinstance(has, list) or len(has) > len(ITEMS) or [i for i in has if i not in ITEMS]:
        raise Refused("bad_items")
    if not isinstance(other, str):
        raise Refused("bad_items")
    return [i for i in ITEMS if i in has], re.sub(r"[\x00-\x1f\x7f\ud800-\udfff]", " ", other).strip()[:200]


def higher(severity, steps=1):
    return SEVERITIES[min(len(SEVERITIES) - 1, SEVERITIES.index(severity) + steps)]


def weigh(rule_id, severity, has, said=None):
    """(severity, extra facts for the ticket). Never below what it was: ticks and the service itself can only raise it."""
    r, more = RULES.get(rule_id, {}), {}
    if set(r.get("higher", [])) & set(has):
        severity = higher(severity)
    if r.get("leak") and set(DELICATE) & set(has):
        severity, more = higher(severity), {"review": True}             # a person should look whether data got out; nobody but a person decides it
    if said in SEVERITIES:
        severity = max(severity, said, key=SEVERITIES.index)
    return severity, more


def rules_for(kind, has):
    return [r for r in BY_KIND.get(kind, ()) if not r.get("basic") and set(r["for"]) & set(has)]


def view(a):
    """For the page of a service: every rule that is wanted, and whether it can work.
    state: on (the facts come) / listening (the log is read, but no such line has come yet) / needs (nothing connected gives these facts)."""
    broken = {p["log"] for p in a["problems"]}
    ssh_broken = any("ssh" in name and "/" not in name for name in broken)
    logs = [g for g in a["logs"] if g["from"] == "ssh" and not ssh_broken or g["from"] != "ssh" and g["name"] not in broken and "docker:" + g["name"] not in broken]
    sure, maybe = set(ALWAYS), set()
    for g in logs:
        s, m = SOURCES["ssh" if g["from"] == "ssh" else g["parser"]]
        sure, maybe = sure | set(s), maybe | set(m)
        if g["from"] == "ssh" and a["system"] == "windows":
            sure.add("signin.refused")
    if a["wazuh"]:
        sure |= set(WAZUH)
    if any(g["from"] != "ssh" and g["parser"] == "app" for g in logs):      # own events come only through such a log
        sure |= {k for k in a["seen"] if k in EVENTS or k in SOURCES["app"][1] or k in (OWN, "sip.failed")}
        maybe.add(OWN)
    out = []
    for r in DATA["rules"]:
        why = [i for i in ITEMS if i in r.get("for", []) and i in a["has"]]
        if not (r.get("basic") or why) or r.get("account"):
            continue
        kinds = [r.get("kind")] + ([r["after"]["kind"]] if r.get("after") else [])
        state = "on" if all(k in sure for k in kinds) else "listening" if all(k in sure | maybe for k in kinds) else "needs"
        severity, more = weigh(r["id"], r["severity"], a["has"])
        kind = r.get("kind")
        need = None if state == "on" else "wazuh" if kind in WAZUH else "ssh" if kind and kind.startswith("ssh.") else "log" if kind in ("signin.refused", "service.error", "service.failed_start") else "own"
        out.append({"rule": r["id"], "basic": bool(r.get("basic")), "by": why, "state": state, "severity": severity, "need": need,
                    "types": [t for t in EVENTS if kind_of(t) in kinds] if need == "own" else [], **more})
    return out


def suggest(a):
    """[[items]] that the facts point to and that the person did not tick and did not refuse. One tick of a group is enough. Nothing is ticked here."""
    shown = [e["shows"] for t, e in EVENTS.items() if kind_of(t) in a["seen"] and not (t == "signin.refused" and a["system"] == "windows")]
    for g in a["logs"]:
        shown += {"asterisk": [["voice", "video"]], "web": [["website", "api", "mobile"]]}.get(g.get("parser"), [])
    out = []
    for items in shown:
        related = set(items) | {i for r in DATA["rules"] if set(items) & set(r.get("for", [])) and len(items) == 1 for i in r["for"]}
        if not related & set(a["has"]) and not set(items) <= set(a["not_has"]) and items not in out and not any(set(items) & set(o) for o in out):
            out.append(items)
    return out


async def change(con, user, n, b):
    """New ticks. They count for what arrives from now on; open tickets stay as they are."""
    old = await one(con, "SELECT has,other,not_has FROM agents WHERE org_id=%s AND id=%s AND revoked IS NULL", (user["org_id"], n))
    if not old:
        raise LookupError
    if "no" in b:                                           # the answer "no" to a suggestion
        no, _ = clean_has(b["no"], "")
        await con.execute("UPDATE agents SET not_has=%s WHERE org_id=%s AND id=%s", (Jsonb([i for i in ITEMS if i in {*old["not_has"], *no}]), user["org_id"], n))
        return {}
    has, other = clean_has(b.get("has"), b.get("other", old["other"]))
    await con.execute("UPDATE agents SET has=%s,other=%s,other_at=CASE WHEN %s='' THEN NULL WHEN other=%s THEN other_at ELSE now() END WHERE org_id=%s AND id=%s",
                      (Jsonb(has), other, other, other, user["org_id"], n))
    await audit(con, user["org_id"], user["id"], "agent.has", f"agent:{n}", added=[i for i in has if i not in old["has"]], removed=[i for i in old["has"] if i not in has])
    return {}


def others(con):
    """For the owner, by a command on this computer: what people typed under "Something else", without who it was."""
    return con.execute("SELECT to_char(other_at,'YYYY-MM-DD'),other FROM agents WHERE other<>'' ORDER BY other_at DESC LIMIT 200").fetchall()
