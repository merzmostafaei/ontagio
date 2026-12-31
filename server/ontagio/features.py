"""The parts that can be worked on separately. Each is one module here and, if it has a page, one file in web/parts/.

A module may define:
  DEFAULTS             its settings, under its own name in the settings file
  setup(app, ctx)      adds routes. /api/... is only reached by a signed-in person (request[USER]) and, for changes, only with
                       our header; any other path must check who is asking by itself
  async tick(ctx)      every 30 seconds
  async state(ctx, con, user)   a dict for the page, S.<name>; con is the open transaction of that person's company
"""
import logging

from . import alerts, asks, backups, badlist, billing, builder, catalog, claude_code, desk, duties, export, lookups, mcp, people, response, runner, search, services, soc, triage, wazuh

log = logging.getLogger("ontagio")
ALL = {"services": services, "wazuh": wazuh, "alerts": alerts, "soc": soc, "lookups": lookups, "runner": runner, "claude_code": claude_code, "catalog": catalog, "builder": builder, "duties": duties, "asks": asks, "backups": backups, "badlist": badlist, "triage": triage, "mcp": mcp, "response": response, "billing": billing, "people": people, "desk": desk, "search": search, "export": export}


def defaults():
    return {name: m.DEFAULTS for name, m in ALL.items()}


def setup(app, ctx):
    for m in ALL.values():
        m.setup(app, ctx)


async def tick(ctx):
    for name, m in ALL.items():
        if hasattr(m, "tick"):
            try:
                await m.tick(ctx)
            except Exception:
                log.exception("%s: tick failed", name)


async def state(ctx, con, user):
    # What the agents answered comes first: one that ends while we read must not show its answer without what follows from it (soc: "suggested").
    names = sorted((n for n, m in ALL.items() if hasattr(m, "state")), key=lambda n: n != "catalog")
    return {n: await ALL[n].state(ctx, con, user) for n in names}
