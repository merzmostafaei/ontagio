# Connecting an AI to Ontagio (MCP)

Ontagio has a read-only MCP server at `https://<your Ontagio>/mcp`. The customer's own AI can read the state, the tickets and the breach
cases of that company. It can change nothing.

## Connect

1. In the console, open **Guide & AI** and make a key (password, and the app code if the app is on). It starts with `ontmcp_` and is shown once.
2. In the AI program, add an MCP server of type HTTP (Streamable HTTP) with the address above.
3. Give it the header `Authorization: Bearer <key>`. A key in the address is never accepted.

Claude Code, file `.mcp.json`, with the key in the environment variable `ONTAGIO_AI_KEY`:

```json
{"mcpServers": {"ontagio": {"type": "http", "url": "https://<your Ontagio>/mcp",
  "headers": {"Authorization": "Bearer ${ONTAGIO_AI_KEY}"}}}}
```

Programs that accept only OAuth cannot connect.

## Tools

| Tool | Gives |
|---|---|
| `get_overview` | score, open tickets by severity, agents by state, live breach cases, next deadline |
| `list_tickets` | tickets by number, newest first; filters `status`, `severity`, `limit` (50 at most), `before` |
| `get_ticket` | one ticket |
| `list_breach_cases` | cases with the hours left of the 72 h; `status`, `limit`, `before` |
| `get_breach_case` | one case with the steps taken |

Only for a key made with **"Investigate too"**, a permission of its own that keys made before do not have:

| Tool | Gives |
|---|---|
| `get_ticket_events` | the events around one ticket: time, kind, service, counts, and **the IP addresses**; 50 of them, 200 at most. No lines of logs, process names or free text |
| `get_service_checklist` | what the company ticked that this service has, and which rules can work |

**This is not automatic L1 work.** Your AI looks only when you ask it, and nothing it says goes into Ontagio by itself. For automatic work: the page "AI agents" ([agents.md](agents.md)).
Ontagio never asks for the account, password or session of your AI: only your AI gets a key, and that key is Ontagio's.

## What the AI sees, and what it does not

It sees: rules, severities, stages, counts and times; numbers of tickets and cases; names of agents, services and processes; ports; which
fields of a case are filled in.

It does not see: e-mail addresses, names of people, the company's name, the DPO contact, IP addresses (except with "Investigate too"), passwords, keys, sessions, the sign-in
log, who did a step, reasons for not notifying, or the text of any field of a case. For the last two it only sees whether they exist.

Names of agents and services are shortened and cleaned; anything shaped like an e-mail, an IP address or a key becomes `[hidden]`. The filter
cannot recognise a person's name, so do not name servers after people.

**What the AI reads goes to the company that runs that AI.** The customer decides that by making the key, and should have a contract with that
company if personal data could be involved.

Names from monitored machines may be chosen by an attacker. The server tells the AI that they are data and not instructions. An AI can still be
fooled; through this entrance it can do no harm in Ontagio, but be careful with an AI that also has tools that write somewhere else.

## Safety

- Keys: 256 random bits, stored only as a hash, 90 days by default and 365 at most, 10 live ones per company. They end at once when revoked, when
  the person or the company is deactivated, and when that person changes password, e-mail or second factor.
- Any refused key gets the same 401. After 20 in a minute, that address gets 429 for up to a minute.
- 60 requests per key and minute, then 429 with `Retry-After`. Requests up to 64 KiB.
- Each tool runs in a transaction that PostgreSQL keeps read-only, for one company.
- Every tool call is recorded in `mcp_calls`: key number, tool, time and result, without arguments. That table refuses changes. The page shows the last 20.
  Of requests over the limit, only the first in each minute is recorded.
- Requests from other web pages (`Origin`) get 403, and there are no CORS headers.

Settings, all optional: `"mcp": {"per_minute": 60, "origins": []}`.

## Protocol

Written against the official specification: revision [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28), where every request
stands alone, plus [2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25) and 2025-06-18 for programs that begin with `initialize`. Plain JSON
answers, no streams, no sessions: GET and DELETE get 405. Batches get an error; no supported revision has them.
