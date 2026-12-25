# Ontagio: plan

Written 2026-12-24 from `design/soc-v2/` (page and DESIGN_PROMPT.md). First clients: Ximeron Lab, then Ximeron.

## Decisions

1. **Real data only.** A number that cannot be measured is not shown. Invented data exists only in demo mode, in its own database, with a DEMO mark.
2. **Ontagio is its own server**, multi-client from the first day: every row belongs to an organisation and every query filters by it.
   Sawron stays a separate product (one company, on premises, several containers). It can become a source of alerts later.
3. **Light first:** Python (aiohttp) and SQLite, no Docker, so it runs on the development laptop.
4. **Small own agent first, Wazuh later.** The agent reads the logs on the client's server and sends only the fields it recognises. Raw log lines never leave the server.
5. **A person decides what is a breach.** The 72 h clock starts from the time a person confirms. Nothing is ever sent to the AEPD by Ontagio.
6. **Staff console is a separate app**, never in the client's menu.
7. No outside CDN: libraries and fonts are served by Ontagio.

## Stages

| Stage | Content | State |
|---|---|---|
| 1 | Server, sign-in, agent, detection rules, tickets, incidents with 72 h clock and AEPD draft, the designed console in ES/EN, demo mode | see README |
| 2 | Connect the real Ximeron Lab server; two-step sign-in; e-mail/Telegram alerts; HTTPS deployment | needs the server and a domain |
| 3 | AI for L1/L2 triage, and the MCP server (read-only) for the client's own AI | needs the choice of AI provider |
| 4 | WireGuard tunnel with key renewal; Wazuh as a source | needs the central server |
| 5 | Staff console (separate app); connect Ximeron | after Ximeron is online again |
| 6 | Plans, sign-up and payment; response console (read-only automatic, changes only with human approval); DORA | needs legal review |

## Differences from the design, on purpose

- "Threats blocked" is "suspicious events": Ontagio does not block anything yet.
- The security score is a visible formula, not a fixed 98%.
- L1/L2 are worked by fixed rules and labelled "rules", not "AI", until stage 3.
- The operator page with sample clients is left out: it names real companies that are not clients.
- The widget "embed a web page" is left out: a security console should not load outside pages.
- The world map shows destinations the client declares in the agent file, not guessed locations.

## Security score

100, minus for each open ticket: low 1, medium 5, high 15, critical 30; minus 10 for each silent agent. Never below 0. No agents: no score.
