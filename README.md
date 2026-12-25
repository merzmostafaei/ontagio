# Ontagio

Security operations and GDPR/AEPD compliance for products built with AI. First clients: Ximeron Lab, then Ximeron.
Plan and decisions: `docs/plan.md`. Original designs: `design/`.

## Start

```bash
./run.sh demo         # invented data, thrown away at the next start; prints the address and a password
./run.sh add-user     # create your company and user (asks for a password)
./run.sh              # the real console, http://localhost:8090     (Ctrl+C ends it)
./run.sh staff        # the app of Ontagio's own staff, http://localhost:8091 (first: ./run.sh add-staff); staff-demo: with invented data
./run.sh stop         # stops everything that this folder started, also the database
./run.sh backup       # one file in server/data/backups/;  ./run.sh restore FILE  brings it back and keeps what was there
./run.sh test         # automatic tests, on a throw-away database
(cd web/dev && npm ci) && node web/dev/check.mjs   # check in Chrome, pictures in web/dev/shots/
```

It needs the PostgreSQL package of the system (Ubuntu/Debian: `sudo apt install postgresql`), but not its running server: Ontagio
makes a private cluster in `server/data/pg`, only on 127.0.0.1, on a free port from 5544 up. Its passwords are written to
`config/ontagio.local.json` (not in git). **Keep `server/data/`, `server/data/server.key` and that settings file together.**
If `server.key` is missing or is not the one of this data, Ontagio stops and asks for the right one; a restore changes nothing then.
**Only if it is lost for good:** `./run.sh new-key` makes a new one. It removes everybody's authenticator app and recovery codes;
then run `./run.sh reset-2fa` for each person of the staff. The old lines of the sign-in log can no longer be checked. To bring
back a backup without its key: `./run.sh restore FILE --key-lost`, then `new-key`.
Data of the first versions (SQLite): put its `server.key` into `server/data/`, then `./run.sh import-sqlite FILE`.

Second step of the sign-in: without a mail account the messages are only saved, in `server/data/mail/` (demo: http://localhost:8090/demo/mail).
Other local commands: `./run.sh add-staff`, `reset-2fa`, `reset-password`, `check-log`, `deactivate-user`, `erase-user`, `deactivate-org`. Settings: `config/ontagio.example.json`.
Before a commit: `./secrets-check.sh`.

It listens only on this machine. How the parts fit together: `server/ontagio/features.py` and `web/parts/README.md`.

## Connect a server

In **Agentes**, add an agent and save its `agent.json`. On the server: `chmod 600 agent.json`, look at what would be sent with
`python3 ontagio_agent.py agent.json --show`, then start it without `--show`. `agent/example-lab.json` is an example for Ximeron Lab.

The agent only reads. It sends kinds of events, times, services, remote addresses, open ports and disk/CPU/memory use;
never log lines, user names or session ids.

## Works now

Two-step sign-in (e-mail approval with a number, code, or authenticator app), remembered devices, several companies kept apart, agents, ten detection rules, tickets L1/L2/L3, breach cases with the 72 h clock,
the separate app for Ontagio's own staff (`docs/staff.md`), alerts by e-mail and Telegram (off until you give them an account: `docs/alerts.md`), AEPD draft with approval and PDF, the dashboard with saved layout, ES/EN, activity log.

Also built, but tried only with stand-ins (`docs/report.md`): AI triage, the MCP server, the Wazuh intake, WireGuard templates, the response
console (simulation only), plans with a mock payment provider, and the files for a server (`docs/deploy.md`). AI, alerts and payments are off until you turn them on.

## Not done

No real payment provider, no sign-up by strangers, no command is ever carried out on a client's server.
Not ready for real customers: it has never run on a real server, no person from outside has reviewed its security, and the AEPD draft needs a review by a data protection officer.
