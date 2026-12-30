"""A company's own connections to AI models: Claude with its own API key, or any address that speaks like the OpenAI API.

The key is sealed with server.key, is never given back, and is in no log and no answer. Every connection has a limit per month. Before
the first use the person sees what is sent and where, and says yes. We never ask for a Claude account, password or session."""
import json
from datetime import timedelta

from cryptography.exceptions import InvalidTag

from . import auth, ingest, outgoing, people
from .db import audit, now, one, rows
from .errors import Refused
from .web_tools import IP, USER, answer, body_of

API_VERSION = "2026-10-21"
# Millionths of a US dollar per million tokens (input, output). platform.claude.com/docs/en/about-claude/pricing, read on 2026-12-26.
PRICE_CHECKED = "2026-12-26"
CLAUDE = {"claude-haiku-5-5": (100_000, 500_000), "claude-sonnet-5-6": (2_000_000, 10_000_000), "claude-opus-5-6": (4_000_000, 20_000_000)}
MOST = 10                       # connections of one company
REST_AFTER, REST = 5, 15 * 60      # so many failures in a row, and then so many seconds without questions
MAX_MONEY, MAX_TOKENS_MONTH, MAX_PRICE = 10_000 * 10**6, 10**10, 1000 * 10**6


class Failed(Exception):
    """code: a fixed word. charged: False if it cannot have cost anything."""
    def __init__(self, code, charged=True):
        super().__init__(code)
        self.code, self.charged = code, charged


def whole(v, high):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= high


def money(c, tokens_in, tokens_out):
    return 0 if c["input_price"] is None else -(-(tokens_in * c["input_price"] + tokens_out * c["output_price"]) // 1_000_000)


class Models:
    def __init__(self, ctx):
        c = ctx.cfg["runner"]
        self.db, self.keys, self.demo, self.claude = ctx.db, ctx.keys, ctx.demo, c["anthropic_url"].rstrip("/")
        from .claude_code import Helpers            # it needs this module first
        self.helpers = Helpers()
        self.networks, self.tries = (ctx.services.network,), auth.Throttle(limit=10, window=600)
        self.from_settings = {outgoing.parts(self.claude)[1:]} if not self.claude.startswith("https://api.anthropic.com") else set()

    async def exact(self, con, org):
        return {(r["host"], r["port"]) for r in await rows(con, "SELECT host,port FROM allowed_models WHERE org_id=%s AND ended_at IS NULL", (org,))}

    def where(self, c, exact):
        """exact: from the owner of the server. The address of Claude comes from the settings file, so it needs no other check."""
        return {"exact": self.from_settings} if c["kind"] == "anthropic" else {"private": c["private_network"], "networks": self.networks, "exact": exact}

    def key(self, c):
        try:
            return self.keys.open(c["key"], f"model:{c['org_id']}:{c['id']}") if c["has_key"] else ""
        except (InvalidTag, ValueError):
            raise Failed("key_lost", charged=False) from None

    def headers(self, c, key):
        if c["kind"] == "anthropic":
            return {"x-api-key": key, "anthropic-version": API_VERSION, "Content-Type": "application/json"}
        return {"Content-Type": "application/json"} | ({"Authorization": "Bearer " + key} if key else {})

    async def test(self, c, key, exact):
        """Asks for the model only, which costs nothing. "" = found; "not_listed" = the address answers, but has no list to look in."""
        url = f"{self.claude}/v1/models/{c['model']}" if c["kind"] == "anthropic" else c["url"] + "/models"
        try:
            status, raw = await outgoing.ask("GET", url, headers=self.headers(c, key), seconds=15, limit=2 * 1024 * 1024, **self.where(c, exact))
        except outgoing.Blocked as exc:
            raise Refused(exc.code) from None
        if status in (401, 403):
            raise Refused("bad_key")
        if c["kind"] == "anthropic":
            if status != 200:
                raise Refused("model_unknown" if status == 404 else "no_connection")
            return ""
        if status in (404, 405, 501):
            return "not_listed"
        if status != 200:
            raise Refused("no_connection")
        try:
            names = [m["id"] for m in json.loads(raw)["data"]]
        except (ValueError, KeyError, TypeError, RecursionError):
            return "not_listed"
        if c["model"] not in names:
            raise Refused("model_unknown")
        return ""

    def text(self, c, system, user, schema, most):
        """The body of the question, exactly as it is sent and kept."""
        if c["kind"] == "claude_code":         # helper/ontagio_claude.py puts it into the options of the program
            return json.dumps({"model": c["model"], "system": system, "user": user, "schema": schema})
        if c["kind"] != "openai":            # the demo shows the form of Claude
            return json.dumps({"model": c["model"], "max_tokens": most, "system": system, "messages": [{"role": "user", "content": user}],
                               "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": schema}}})
        limit = "max_completion_tokens" if outgoing.parts(c["url"])[1] == "api.openai.com" else "max_tokens"
        return json.dumps({"model": c["model"], limit: most, "stream": False, "messages": [
            {"role": "system", "content": system + "\nAnswer with one JSON object of this form and nothing else: " + json.dumps(schema)}, {"role": "user", "content": user}]})

    async def ask(self, c, key, exact, text, seconds):
        """(the text of the answer, tokens in or None, tokens out or None), or Failed. Nothing from the other side goes to the log."""
        if c["kind"] == "claude_code":
            return await self.helpers.ask(c["org_id"], c["id"], text, seconds)
        url = self.claude + "/v1/messages" if c["kind"] == "anthropic" else c["url"] + "/chat/completions"
        try:
            status, raw = await outgoing.ask("POST", url, headers=self.headers(c, key), body=text.encode(), seconds=seconds, **self.where(c, exact))
        except outgoing.Blocked as exc:
            raise Failed(exc.code, charged=exc.code in ("timeout", "broken", "too_big")) from None
        if status != 200:
            raise Failed(f"http_{status}", charged=not 400 <= status < 500)
        try:
            m = json.loads(raw)
            u = m.get("usage") or {}
            if c["kind"] == "anthropic":
                used = [u.get("input_tokens"), u.get("cache_creation_input_tokens") or 0, u.get("cache_read_input_tokens") or 0], u.get("output_tokens")
            else:
                used = [u.get("prompt_tokens")], u.get("completion_tokens")
            known = all(whole(v, 10**9) for v in (*used[0], used[1])) and sum(used[0]) > 0
            tokens = (sum(used[0]), used[1]) if known else (None, None)
        except (ValueError, AttributeError, TypeError, RecursionError):
            raise Failed("bad_answer") from None
        try:
            if c["kind"] == "anthropic":
                done = m["stop_reason"] == "end_turn"
                said = [b["text"] for b in m["content"] if b["type"] == "text"][-1]
            else:
                done = m["choices"][0]["finish_reason"] == "stop"
                said = m["choices"][0]["message"]["content"]
            if not done or not isinstance(said, str):
                raise ValueError
        except (ValueError, KeyError, IndexError, TypeError):
            said = None             # the caller still has to book what it cost
        return said, *tokens


async def add(m, door, me, b, ip):
    """Checks, password, consent, a test of the connection, and only then it is saved."""
    org, kind = me["org_id"], b.get("kind")
    c = {"kind": kind, "name": ingest._text(b.get("name", ""), 60).strip(), "model": str(b.get("model", "")).strip(), "private_network": b.get("private_network") is True}
    key, limit = b.get("key", ""), b.get("limit")
    if kind not in ("anthropic", "openai", "claude_code"):
        raise Refused("bad_kind")
    if m.demo:
        raise Refused("only_demo")
    if not c["name"]:
        raise Refused("name_needed")
    if not isinstance(key, str) or len(key) > 500 or not key.isascii() or any(not 33 <= ord(x) <= 126 for x in key) or kind == "anthropic" and not key:
        raise Refused("bad_key")
    if kind == "claude_code":           # the person's own program; the limit is a number of questions a day (runner.RULES)
        if c["model"] not in CLAUDE:
            raise Refused("model_unknown")
        if key:                         # nothing of a Claude login is ever taken here
            raise Refused("account_key")
        c |= {"url": "", "input_price": None, "output_price": None, "private_network": False}
        limit = MAX_TOKENS_MONTH
    elif kind == "anthropic":
        if c["model"] not in CLAUDE:
            raise Refused("model_unknown")
        # A sign-in of a Claude account must never be used here, also not by mistake.
        if key.startswith("sk-ant-") and not key.startswith("sk-ant-api"):
            raise Refused("account_key")
        c |= {"url": m.claude, "input_price": CLAUDE[c["model"]][0], "output_price": CLAUDE[c["model"]][1], "private_network": False}
    else:
        if not 0 < len(c["model"]) <= 120 or not c["model"].isprintable():
            raise Refused("model_unknown")
        c["url"] = str(b.get("url", "")).strip().rstrip("/")
        prices = b.get("input_price"), b.get("output_price")
        if prices != (None, None) and not all(whole(p, MAX_PRICE) for p in prices):
            raise Refused("bad_price")
        c |= {"input_price": prices[0], "output_price": prices[1]}
    if not whole(limit, MAX_MONEY if c["input_price"] is not None else MAX_TOKENS_MONTH) or not limit:
        raise Refused("limit_needed")
    if kind == "claude_code":
        to = "Claude Code"
    else:
        try:
            scheme, host, port = outgoing.parts(c["url"])
        except outgoing.Blocked as exc:
            raise Refused(exc.code) from None
        host = f"[{host}]" if ":" in host else host
        to = host if (scheme, port) in (("https", 443), ("http", 80)) else f"{host}:{port}"
    if b.get("consent") != to:              # the page showed where the data goes, and the person said yes to exactly that
        raise Refused("consent_needed")
    await people.confirmed(door, me, b, ip, org)
    if m.tries.blocked(org):
        raise Refused("too_many", 429)
    m.tries.attempt(org)
    async with m.db.tenant(org) as con:
        exact = await m.exact(con, org)
    note = await m.test(c, key, exact) if kind != "claude_code" else ""
    async with m.db.acting(me) as con:
        if (await one(con, "SELECT count(*) AS n FROM model_connections WHERE org_id=%s AND removed_at IS NULL", (org,)))["n"] >= MOST:
            raise Refused("too_many_connections")
        n = (await one(con, "INSERT INTO model_connections(org_id,name,kind,url,model,input_price,output_price,month_money,month_tokens,private_network,consent_by,consent_to) "
                       "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                       (org, c["name"], kind, c["url"], c["model"], c["input_price"], c["output_price"], limit if c["input_price"] is not None else None,
                        limit if c["input_price"] is None else None, c["private_network"], me["id"], to)))["id"]
        if key:
            await con.execute("UPDATE model_connections SET key=%s,has_key=true WHERE org_id=%s AND id=%s", (m.keys.seal(key, f"model:{org}:{n}"), org, n))
        # Agents that stopped because their model was removed go on with this one. They must be tried again first (agent_untried in 0019).
        await con.execute("UPDATE agent_installs SET connection_id=%s,state='active',why='' WHERE org_id=%s AND state='paused' AND why='connection'", (n, org))
        await audit(con, org, me["id"], "ai.connection_add", f"connection:{n}", kind=kind, model=c["model"], consent_to=to, private_network=c["private_network"], limit=limit)
        more = await helper_key(con, org, n) if kind == "claude_code" else {}
    return {"id": n, "note": note} | more


async def helper_key(con, org, n):
    """A new key for the helper on the person's side. It is shown once; the one before ends."""
    from .claude_code import new_key, program
    key, kept = new_key(org, n)
    await con.execute("UPDATE model_connections SET helper=%s WHERE org_id=%s AND id=%s", (kept, org, n))
    return {"helper": key, "program": program()}


async def change(m, con, me, n, b):
    org = me["org_id"]
    c = await one(con, "SELECT kind,input_price FROM model_connections WHERE org_id=%s AND id=%s AND removed_at IS NULL", (org, n))
    if not c:
        raise LookupError
    if b.get("action") == "helper" and c["kind"] == "claude_code":
        m.helpers.forget(org, n)
        await audit(con, org, me["id"], "ai.helper_key", f"connection:{n}")
        return await helper_key(con, org, n)
    if b.get("action") == "limit" and c["kind"] != "claude_code":
        limit, column = b.get("limit"), "month_money" if c["input_price"] is not None else "month_tokens"
        if not whole(limit, MAX_MONEY if column == "month_money" else MAX_TOKENS_MONTH) or not limit:
            raise Refused("limit_needed")
        await con.execute(f"UPDATE model_connections SET {column}=%s WHERE org_id=%s AND id=%s", (limit, org, n))
        await audit(con, org, me["id"], "ai.connection_limit", f"connection:{n}", limit=limit)
    elif b.get("action") == "remove":
        # The agents that used it stop: soc_levels first, because the database refuses a level with such an agent.
        await con.execute("UPDATE soc_levels SET install_id=NULL,changed_by=%s,changed_at=now() WHERE org_id=%s AND install_id IN (SELECT id FROM agent_installs WHERE org_id=%s AND connection_id=%s)", (me["id"], org, org, n))
        await con.execute("UPDATE agent_installs SET state='paused',why='connection' WHERE org_id=%s AND connection_id=%s AND state='active'", (org, n))
        await con.execute("UPDATE model_connections SET removed_at=now(),key='',has_key=false,helper='' WHERE org_id=%s AND id=%s", (org, n))
        m.helpers.forget(org, n)
        await audit(con, org, me["id"], "ai.connection_remove", f"connection:{n}")
    else:
        raise Refused("unknown_action")
    return {}


# Every question that costs something: about alerts and samples (runner.py), and for writing an agent (builder.py).
SPENDING = ("(SELECT org_id,connection_id,month,asked_at,money,reserved_money,tokens,reserved_tokens FROM agent_runs "
            "UNION ALL SELECT org_id,connection_id,month,asked_at,money,reserved_money,tokens,reserved_tokens FROM agent_builds "
            "UNION ALL SELECT org_id,connection_id,month,asked_at,money,reserved_money,tokens,reserved_tokens FROM agent_duties "
            "UNION ALL SELECT org_id,connection_id,month,asked_at,money,reserved_money,tokens,reserved_tokens FROM widget_asks)")
USED = (f"(SELECT COALESCE(sum(COALESCE(r.money,r.reserved_money)),0)::bigint FROM {SPENDING} r WHERE r.org_id=c.org_id AND r.connection_id=c.id AND r.month=date_trunc('month',now() AT TIME ZONE 'UTC')::date) AS money,"
        f"(SELECT COALESCE(sum(COALESCE(r.tokens,r.reserved_tokens)),0)::bigint FROM {SPENDING} r WHERE r.org_id=c.org_id AND r.connection_id=c.id AND r.month=date_trunc('month',now() AT TIME ZONE 'UTC')::date) AS tokens")


async def resting(con, org, n):
    """Until when a connection rests, or None. Every failure counts, except that a person stopped the agent. One question after the rest decides again."""
    last = await rows(con, "SELECT state,finished_at FROM agent_runs WHERE org_id=%s AND connection_id=%s AND state<>'asked' AND error<>'stopped' ORDER BY id DESC LIMIT %s", (org, n, REST_AFTER))
    until = max(x["finished_at"] for x in last) + timedelta(seconds=REST) if len(last) == REST_AFTER and all(x["state"] == "failed" for x in last) else None
    return until if until and until > now() else None


async def view(con, org):
    """Without the key: only whether there is one."""
    return [c | {"resting": await resting(con, org, c["id"])} for c in await rows(con, f"SELECT c.id,c.name,c.kind,c.url,c.model,c.has_key,c.input_price,c.output_price,c.month_money,c.month_tokens,c.private_network,c.consent_to,c.consent_at,{USED} "
                      "FROM model_connections c WHERE c.org_id=%s AND c.removed_at IS NULL ORDER BY c.id", (org,))]


def allow(con, email, address, on):
    """For the local command, as the superuser of our cluster: one exact address and port inside, for one company. con: a psycopg connection."""
    host, _, port = address.rpartition(":")
    host = host.strip("[]")
    if not host or not port.isdecimal() or not 1 <= int(port) <= 65535 or not all(c.isalnum() or c in ".:-" for c in host):
        raise ValueError("write the address like 127.0.0.1:11434")
    port = int(port)
    if port in (8090, 8091, 8092, 1025, 8025, 1514, 1515, 55000) or 5544 <= port <= 5599:          # also its mailbox and Wazuh
        raise ValueError("this port belongs to Ontagio itself")
    u = con.execute("SELECT u.org_id FROM users u JOIN orgs o ON o.id=u.org_id WHERE u.email=%s AND u.role='customer' AND u.deactivated_at IS NULL AND o.deactivated_at IS NULL", (email,)).fetchone()
    if not u:
        raise ValueError("there is no active customer account with this e-mail")
    with con.transaction():
        there = con.execute("SELECT id FROM allowed_models WHERE org_id=%s AND host=%s AND port=%s AND ended_at IS NULL", (u[0], host, port)).fetchone()
        if bool(there) == on:
            raise ValueError("it is allowed already" if on else "it was not allowed")
        if on:
            con.execute("INSERT INTO allowed_models(org_id,host,port) VALUES(%s,%s,%s)", (u[0], host, port))
        else:
            con.execute("UPDATE allowed_models SET ended_at=now() WHERE id=%s", there)
        con.execute("INSERT INTO audit(org_id,actor,action,target) VALUES(%s,'local',%s,%s)", (u[0], "ai.address_on" if on else "ai.address_off", f"{host}:{port}"))


def routes(app, ctx, m):
    def look(b):
        """"pair": the code of a helper that waits for this yes."""
        if "pair" in b and not m.helpers.waits(b["pair"]):
            raise Refused("pair_gone")
        return b

    def hand(b, r):
        """After the transaction: the key goes to that helper and not to the page."""
        if "pair" in b and "helper" in r:
            m.helpers.allow(b["pair"], r["helper"])
            r = {k: x for k, x in r.items() if k not in ("helper", "program")}
        return answer(r)

    async def new(request):
        me = request[USER]
        if me["role"] != "customer":
            raise Refused("not_allowed", 403)
        b = look(await body_of(request))
        return hand(b, await add(m, ctx.door, me, b, request[IP]))

    async def edit(request):
        b, me = look(await body_of(request)), request[USER]
        async with ctx.db.acting(me) as con:
            r = await change(m, con, me, int(request.match_info["n"]), b)
        return hand(b, r)

    app.router.add_post("/api/ai/connections", new)
    app.router.add_post("/api/ai/connections/{n:[0-9]{1,9}}", edit)
