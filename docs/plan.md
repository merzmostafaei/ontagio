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

Work order given by the owner on 2026-12-25: all stages in sequence, each on its own branch with tests, merged into `main` locally and tagged.
Decisions on the way: `docs/decisions.md`. Nothing is pushed, deployed or sent.

| Stage | Content | State |
|---|---|---|
| 1 | Server, sign-in, agent, detection rules, tickets, breach cases, console in ES/EN, demo mode | done, `stage-1` |
| 2 | Two-step sign-in: authenticator app; "Is this you?" by e-mail with a number; code by e-mail; remembered devices; password reset; append-only log | done, `stage-2` |
| 2-pg | PostgreSQL instead of SQLite: own cluster, Row-Level Security, migrations, backup and restore; deactivate instead of delete, erase personal data | next |
| 3 | Alerts: Telegram, then e-mail | |
| 4 | AI triage (Claude API), off by default, spending cap | |
| 5 | MCP server, read-only | |
| 6 | Wazuh intake adapter, Docker files (not run here) | |
| 7 | WireGuard templates and docs only | |
| 8 | Response console, dry-run only | |
| 9 | Staff app: roles, least privilege | |
| 10 | Payments: mock or test mode only | |
| 11 | Security review, deployment files for a separate server with HTTPS | |

## Differences from the design, on purpose

- "Threats blocked" is "suspicious events": Ontagio does not block anything yet.
- The security score is a visible formula, not a fixed 98%.
- L1/L2 are worked by fixed rules and labelled "rules", not "AI", until stage 3.
- The operator page with sample clients is left out: it names real companies that are not clients.
- The widget "embed a web page" is left out: a security console should not load outside pages.
- The world map shows destinations the client declares in the agent file, not guessed locations.

## Security score

100, minus for each open ticket: low 1, medium 5, high 15, critical 30; minus 10 for each silent agent. Never below 0. No agents: no score.
