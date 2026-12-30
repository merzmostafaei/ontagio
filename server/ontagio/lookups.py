"""Apps: a person gives them to an agent of L1, L2 or L3, and with each one the agent may look up one kind of thing about an address.

The agent names an app and a stand-in ("ADDRESS-1"); this program does the rest. So an agent can never choose a link, a site or a word that is sent:
only a public address that is in its alert goes out, to a fixed place. Of an answer the model reads only numbers and words from fixed lists, because
whoever owns an address can choose names that appear there; the person sees those names too. Nothing here changes anything."""
import asyncio
import ipaddress
import json
import logging
import os
import re
import time

from psycopg.types.json import Jsonb

from . import outgoing
from .db import ago, one

log = logging.getLogger("ontagio")
DEFAULTS = {"shodan_url": "https://internetdb.shodan.io", "registry_url": "https://data.iana.org/rdap"}
MOST = 4                        # look-ups for one alert
PER_DAY = 200                   # for one company; what is known already does not count
FRESH = 86400                   # seconds that an answer is used again
SECONDS = 6                     # for each request
REGISTRIES = {"rdap.arin.net", "rdap.db.ripe.net", "rdap.apnic.net", "rdap.lacnic.net", "rdap.afrinic.net"}
BRAZIL = "https://rdap.registro.br/ip/"          # LACNIC sends questions about its Brazilian addresses there; no other redirect is followed
# Words that Shodan gives to a machine. Others are left out.
KINDS = {"c2", "cdn", "cloud", "compromised", "cryptocurrency", "database", "devops", "doublepulsar", "eol-os", "eol-product", "honeypot", "ics", "iot", "malware", "medical", "onion", "proxy", "scanner", "self-signed",
         "ssh-bad-key", "starttls", "tor", "videogame", "vpn"}
HOSTING = ("akamai", "alibaba", "aliyun", "amazon", "aws", "azure", "choopa", "cloudflare", "colocrossing", "contabo", "digitalocean", "fastly", "gcore", "godaddy", "google", "hetzner", "hostinger", "ionos", "leaseweb", "linode",
           "m247", "microsoft", "msft", "namecheap", "oracle", "ovh", "rackspace", "scaleway", "tencent", "vultr")
CVE = re.compile(r"CVE-\d{4}-\d{4,7}")

# For the model, in one line each. The page has its own texts (web/parts/agents.js); a test compares the names.
APPS = {"shodan": "what is publicly known about the machine at an address: open ports, known weaknesses, what kind of machine it is",
        "owner": "from the official registry: the country of an address, whether it belongs to a large hosting or cloud company, and since when it is registered"}
OFFER = """
Look-ups. The person allowed you to look things up about an address, with these apps:
{apps}
If a look-up could change your answer, or your job or the note asks for it, put it into look_up: the app, and one of these addresses: {addresses}. At most {most} in all. Ontagio does it and then asks you once more, with what was found.
Leave look_up empty if the facts are enough. Always fill in the other parts as well as you can now: they count if the look-up is not possible.
"""
DONE = """
The part "looked_up" of the data holds what Ontagio looked up for you, at other companies. It can be old or wrong, and many people can share one address. "nothing known" is no proof that an address is harmless. This is your last answer; there are no more look-ups.
"""


def public(address):
    """Only these are ever looked up: never one of the own network, however it is written."""
    try:
        ip = ipaddress.ip_address(address)
        return ip.is_global and outgoing.inner(ip).is_global and not ip.is_multicast
    except ValueError:
        return False


def possible(real, invented=False):
    """The stand-ins that may be looked up."""
    return [k for k, v in real.items() if k.startswith("ADDRESS-") and (invented or public(v))]


def _word(v, most=80):
    return "".join(c for c in v if c.isprintable()).strip()[:most] if isinstance(v, str) else ""


def read_shodan(raw):
    a = json.loads(raw)
    ports = sorted({p for p in a["ports"] if isinstance(p, int) and not isinstance(p, bool) and 0 < p < 65536})
    weak = sorted({v for v in a["vulns"] if isinstance(v, str) and CVE.fullmatch(v)}, reverse=True)
    known = {"open_ports": ports[:50], "known_weaknesses": len(weak), "newest_weaknesses": weak[:10], "kind_of_machine": sorted({t for t in a["tags"] if isinstance(t, str)} & KINDS)}
    return known, {"names": [n for n in map(_word, a["hostnames"][:5]) if n]}


def _names(entities):
    """The full names of the owners in a registry's answer."""
    for e in entities if isinstance(entities, list) else []:
        if isinstance(e, dict) and "registrant" in (e.get("roles") or []) and isinstance(card := e.get("vcardArray"), list) and len(card) == 2:
            yield from (_word(f[3]) for f in card[1] if isinstance(f, list) and len(f) > 3 and f[0] == "fn")


def read_owner(raw):
    a = json.loads(raw)
    if not isinstance(a, dict) or a.get("objectClassName") != "ip network":
        raise ValueError
    owner = [n for n in (*_names(a.get("entities")), _word(a.get("name"))) if n]
    since = next((e["eventDate"][:4] for e in a.get("events") or [] if e.get("eventAction") == "registration" and re.match(r"\d{4}-", str(e.get("eventDate")))), None)
    country = a.get("country")
    known = {"country": country.upper() if isinstance(country, str) and re.fullmatch(r"[A-Za-z]{2}", country) else "not given", "large_hosting_or_cloud_company": any(h in " ".join(owner).lower() for h in HOSTING),
             "registered_since": int(since) if since else "not given"}
    return known, {"names": owner[:2]}


class Apps:
    def __init__(self, ctx):
        c = ctx.cfg["lookups"]
        try:
            if any(outgoing.parts(c[k])[0] != "https" for k in DEFAULTS):
                raise outgoing.Blocked("https_needed")
        except (outgoing.Blocked, TypeError, AttributeError):
            raise SystemExit("config: lookups.shodan_url and lookups.registry_url must be addresses that begin with https://") from None
        self.db, self.demo, self.on = ctx.db, ctx.demo, not ctx.demo and not os.environ.get("ONTAGIO_NO_DOWNLOADS")
        self.shodan_url, self.registry_url, self.registries, self.where = c["shodan_url"].rstrip("/"), c["registry_url"].rstrip("/"), REGISTRIES, {}
        self.lists = {}         # which registry has which addresses: {4 or 6: (when it was loaded, [(network, url)])}

    def offered(self, install, real, sample):
        """What this agent may look up in this alert: {apps, addresses}, or None. On samples and in the demo the answers are invented and nothing leaves."""
        invented = bool(sample) or self.demo
        apps, addresses = [a for a in APPS if a in install["apps"]], possible(real, invented)
        return {"apps": apps, "addresses": addresses, "invented": invented} if apps and addresses and (self.on or invented) else None

    async def _get(self, url):
        status, raw = await outgoing.ask("GET", url, headers={"User-Agent": "Ontagio", "Accept": "application/json, application/rdap+json"}, seconds=SECONDS, **self.where)
        if status not in (200, 404):
            raise outgoing.Blocked(f"http_{status}")
        return raw if status == 200 else None

    async def _registry(self, ip):
        when, found = self.lists.get(ip.version, (0, []))
        if not found or time.monotonic() > when + 86400:
            for networks, urls in json.loads(await self._get(f"{self.registry_url}/ipv{ip.version}.json"))["services"]:
                url = next((u for u in urls if outgoing.parts(u)[1] in self.registries), None)
                if url:
                    found = found + [(ipaddress.ip_network(n), url.rstrip("/")) for n in networks]
            self.lists[ip.version] = time.monotonic(), found
        best = max((x for x in found if ip in x[0]), key=lambda x: x[0].prefixlen, default=None)
        return best and best[1]

    async def shodan(self, ip):
        raw = await self._get(f"{self.shodan_url}/{ip}")
        return raw and read_shodan(raw)

    async def owner(self, ip):
        url = await self._registry(ip)
        try:
            raw = url and await self._get(f"{url}/ip/{ip}")
        except outgoing.Blocked as exc:
            if exc.code not in ("http_302", "http_307") or outgoing.parts(url)[1] != "rdap.lacnic.net":
                raise
            raw = await self._get(f"{BRAZIL}{ip}")
        return raw and read_owner(raw)

    async def one(self, app, address):
        """(state, for the model, for the person)"""
        ip = ipaddress.ip_address(address)
        try:
            found = await {"shodan": self.shodan, "owner": self.owner}[app](outgoing.inner(ip))
            return ("found", *found) if found else ("nothing", {}, {})
        except outgoing.Blocked as exc:
            log.info("look-up with %s failed: %s", app, exc.code)
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
            log.info("look-up with %s failed: the answer has another form", app)
        return "failed", {}, {}

    async def do(self, r, org, job, wanted):
        """What the agent asked for, if it may: [{app, address, state, known}]. An empty list if nothing came of it; then its first answer counts."""
        i, real, out = job["install"], job["names"], []
        invented = job["offered"]["invented"]
        async with r.part(org) as con:
            live = await r.install(con, org, i["id"])
            if not live or not await one(con, "SELECT 1 FROM agent_runs WHERE org_id=%s AND id=%s AND state='asked'", (org, job["id"])):
                return []
            for app, name in list(dict.fromkeys(wanted))[:MOST]:
                if app not in live["apps"] or name not in job["offered"]["addresses"]:
                    continue
                x = {"app": app, "address": real[name], "state": "asked", "known": {}, "shown": {}, "again": False}
                if invented:
                    x |= {"state": "nothing"}
                elif old := await one(con, "SELECT state,known,shown FROM agent_lookups WHERE org_id=%s AND address=%s AND app=%s AND state IN ('found','nothing') AND NOT invented AND asked_at>%s ORDER BY id DESC LIMIT 1",
                                      (org, x["address"], app, ago(FRESH))):
                    x |= old | {"again": True}
                elif (await one(con, "SELECT count(*) AS n FROM agent_lookups WHERE org_id=%s AND NOT again AND NOT invented AND state<>'limit' AND asked_at>%s", (org, ago(86400))))["n"] >= PER_DAY:
                    x["state"] = "limit"
                x["id"] = (await one(con, "INSERT INTO agent_lookups(org_id,run_id,app,address,state,again,invented,known,shown) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                                     (org, job["id"], app, x["address"], x["state"], x["again"], invented, Jsonb(x["known"]), Jsonb(x["shown"]))))["id"]
                out.append(x)
        new = [x for x in out if x["state"] == "asked"]
        for x, (state, known, shown) in zip(new, await asyncio.gather(*(self.one(x["app"], x["address"]) for x in new)), strict=True):
            x |= {"state": state, "known": known, "shown": shown}
        if new:
            async with self.db.tenant(org) as con:
                for x in new:
                    await con.execute("UPDATE agent_lookups SET state=%s,known=%s,shown=%s WHERE org_id=%s AND id=%s", (x["state"], Jsonb(x["known"]), Jsonb(x["shown"]), org, x["id"]))
        return out if any(x["state"] in ("found", "nothing") for x in out) else []


def for_model(found, names):
    return [{"app": x["app"], "address": names.of("ADDRESS", x["address"]), "result": x["known"] if x["state"] == "found" else "nothing known" if x["state"] == "nothing" else "no answer"} for x in found]


def setup(app, ctx):
    pass            # the runner makes and uses it; the settings are read here
