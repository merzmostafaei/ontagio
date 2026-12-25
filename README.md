# Ontagio

Security operations and GDPR/AEPD compliance for products built with AI. First clients: Ximeron Lab, then Ximeron.
Plan and decisions: `docs/plan.md`. Original designs: `design/`.

## Start

```bash
./run.sh demo         # invented data, nothing is saved; prints the address and a password
./run.sh add-user     # create your company and user (asks for a password)
./run.sh              # the real console, http://localhost:8090
./run.sh test         # automatic tests
(cd web/dev && npm ci) && node web/dev/check.mjs   # check in Chrome, pictures in web/dev/shots/
```

Second step of the sign-in: without a mail account the messages are only saved, in `server/data/mail/` (demo: http://localhost:8090/demo/mail).
Other local commands: `./run.sh add-staff`, `reset-2fa`, `reset-password`, `check-log`. Settings: `config/ontagio.example.json`.
Before a commit: `./secrets-check.sh`.

The real data is one file, `server/data/ontagio.db` (not in git). It listens only on this machine.

## Connect a server

In **Agentes**, add an agent and save its `agent.json`. On the server: `chmod 600 agent.json`, look at what would be sent with
`python3 ontagio_agent.py agent.json --show`, then start it without `--show`. `agent/example-lab.json` is an example for Ximeron Lab.

The agent only reads. It sends kinds of events, times, services, remote addresses, open ports and disk/CPU/memory use;
never log lines, user names or session ids.

## Works now

Two-step sign-in (e-mail approval with a number, code, or authenticator app), remembered devices, several companies kept apart, agents, ten detection rules, tickets L1/L2/L3, breach cases with the 72 h clock,
AEPD draft with approval and PDF, the dashboard with saved layout, ES/EN, activity log.

## Not built yet

Alerts by e-mail or Telegram, AI triage, MCP, VPN, Wazuh, staff console, sign-up and payment, response console.
Not ready for the internet: it has had no outside security review, and the AEPD draft needs a review by a data protection officer.
