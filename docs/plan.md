# Ontagio: plan

Written 2026-12-24 from `design/soc-v2/` (page and DESIGN_PROMPT.md). First clients: Ximeron Lab, then Ximeron.

## Decisions

1. **Real data only.** A number that cannot be measured is not shown. Invented data exists only in demo mode, in its own database, with a DEMO mark.
2. **Ontagio is its own server**, multi-client from the first day: every row belongs to an organisation and every query filters by it.
   Sawron stays a separate product (one company, on premises, several containers). It can become a source of alerts later.
3. **Light first:** Python (aiohttp) and a private PostgreSQL cluster of the same user, no Docker, so it runs on the development laptop.
4. **Small own agent first, Wazuh later.** The agent reads the logs on the client's server and sends only the fields it recognises. Raw log lines never leave the server.
5. **A person decides what is a breach.** The 72 h clock starts from the time a person confirms. Nothing is ever sent to the AEPD by Ontagio.
6. **Staff console is a separate app**, never in the client's menu.
7. No outside CDN: libraries and fonts are served by Ontagio.

## Stages

Work order of the owner, 2026-12-25: finish up to "ready to deploy". A boss session plans, reviews and merges; workers write the code,
each in its own branch and worktree (`.worktrees/<task>`). Nothing is pushed, deployed or sent. Decisions: `docs/decisions.md`.

The numbers below are the owner's final numbers. The older tags `stage-1` (first console) and `stage-2` (two-step sign-in) came before them;
from here on the tags are `s01-postgresql`, `s02-deletion`, ...

| Task | Content | Done when these pass | State |
|---|---|---|---|
| S1 | PostgreSQL instead of SQLite; private cluster; migrations; forced RLS; backup and restore; import from SQLite; `run.sh stop` | all old tests on PostgreSQL; app and sign-in roles are not owner/superuser/BYPASSRLS; no company set = no rows; a connection given back keeps no company; one company cannot read or change another's rows by SQL; audit, sign-in log and case history refuse UPDATE/DELETE/TRUNCATE; applied migration files cannot change; real restore gives equal counts and content; import from both old SQLite versions gives equal counts and keeps the file; Ctrl+C and `stop` leave no process | done, `s01-postgresql`. Sent back twice after security reviews (10 and 4 corrections) |
| S2 | Deactivate instead of delete; erase personal data | schema test: every foreign key RESTRICT; no DELETE right on orgs, users, tickets, incidents; tickets, cases, audit stay after deactivation and erasure; cannot sign in; sessions, devices, codes, 2FA secrets gone; last active admin refused; same e-mail registers again as a new user without the old data | done, `s02-deletion`. Sent back twice after security reviews (7 and 3 corrections); the last ones were checked by the lead only: include in the final review |
| S3 | Two-step sign-in | built before this order (tag `stage-2`, 32 tests); verify on PostgreSQL, review by another worker | done, `s03-signin`: verified on PostgreSQL and reviewed together with S1 |
| S4 | Telegram and e-mail alerts | the message has only ticket ID, severity, generic title, time left; no IP, name, host or log text can appear; fake receivers only; repeated and failed sends limited | done, `s04-alerts`. Only stand-ins, no real mail server or Telegram |
| S5 | AI triage (Claude API) | off by default; only listed fields leave; cap stops spending before the call; every error falls back to rules; no path from AI to breach, approval or L3 closing; prompt injection in fields changes nothing; fake API only | done, `s05-triage`. The real API was never called |
| S6 | MCP server, read-only | no token = 401; one company only; no write tool exists; every call logged; tokens hashed, revocable | done, `s06-mcp`. No real AI program has connected yet |
| S7 | Wazuh intake adapter | sample alerts become the right events; unknown and broken alerts are counted, not sent; no raw text leaves; Docker files checked by `docker compose config`, not run | done, `s07-wazuh`. Wazuh itself never run |
| S8 | WireGuard templates and docs | templates parse; no real key in them; nothing on this laptop's network changes | done, `s08-wireguard`. Never run on a real machine. S12 must add the proxy listener for it |
| S9 | Response console, dry-run | no code path runs a command; approval by a second step; every request, approval and refusal logged | done, `s09-response`. Simulation only |
| S10 | Staff app: roles, least privilege | separate app and cookie; each role sees only what it may; access tests between companies; customers refused, staff refused in the customer console | built and committed (171641d, `s10-staff`), read by the lead; NOT merged: waits for the security review and the lead's full test run |
| S11 | Payments, mock provider | prices in the settings; signed test webhooks, replay refused; plan changes only from a verified event; no real provider call | done, `s11-payments`. Mock only, off by default. Sent back twice after security reviews (5 and 5 corrections); the last ones were checked by the lead only: include in the final review |
| S12 | Security, secrets, dependency review; browser check ES and EN; deployment files, `docs/deploy.md` | review findings fixed or listed; all checks pass; deployment files checked without running them here | S12a and S12b (`s12b-deploy`) merged; the final reviews come last |

Handed on to later tasks:
- Every task with a new public path adds it to `@console` in `deploy/server/Caddyfile` (S6 MCP, S11 payment webhook).
- S10: systemd unit for the staff app on 8091.
- S12b: requirements with hashes and without pytest; systemd unit for the agent; check the scripts against the real S1 commands (backup names, migrations folder); reviews; browser check ES and EN.

- S2: erasure must also blank `mcp_tokens.name` (needs a grant) and consider account names in `responses.params`; deactivation ends MCP keys.
- S10: if a role may act for a company, add it to `MAY` in `response.py`.
- S12b: `response.own_addresses` in `install.sh` and `docs/deploy.md`; try the manual commands of S9 on a throw-away machine; new settings groups in the example file.

- S10: warn the staff about `mismatch`, `unknown_checkout` and `second_payment` of S11.
- S12: full licence texts in `web/vendor/LICENSES.txt`.

### To resume (2026-12-25, 15:30)

Pushed to GitHub (private): main 248c7a4 with 13 tags, and the branches `s10-staff` (171641d) and `s12c-fixes` (a7d846e). The owner's rule since then: every finished part is committed, checked for secrets and pushed at once;
unfinished work only on its own branch; never by force.

1. S10: the lead's full run passed (650 passed, 1 skipped, 83 browser checks, secrets clean). The security review is done: 7 findings, sent back to the worker (one commit each).
   HIGH: the new role's password in the settings file stops a rollback; the staff could close a ticket so that the company can no longer call it a breach.
   LOW: old MCP keys of staff accounts, lock before right in `acting_for()`, a 500, `staff.js` served by the console, three busy companies. Then read the diff, run all again, merge; tag `s10-staff-app`; push.
2. S12c (`s12c-fixes`, a7d846e, pushed): all four corrections done; 657 passed, 1 skipped, 83 browser checks (worker's run); read by the lead; second review by another worker goes on.
   Merge after S10 (join the corrected `s10-staff` first), all tests again, tag, push.
3. S12: last look at the whole, licence texts, browser check ES and EN, the two mail and proxy notes under "Handed on".
4. `docs/report.md` in simple Persian, shown to the owner; remove clean worktrees; nothing left running.

### After S10 is committed: corrections from the last review of S2 (branch `s12c-fixes`)

They touch `db.py`, `app.py`, `signin.py` and `people.py`, which S10 is editing, so they wait. Proofs: the reviewer's `test_round3.py`.

1. **MEDIUM.** Somebody who floods Ontagio with big messages from an agent key cannot be deactivated from the console: 12 of 12 tries in 40 s got "busy".
   `/ingest` gets its own turn (one per company, taken before the others); a big message is stored in parts of about 100 events, and `revoked` is checked in each;
   a deactivation waits longer for the lock (about 8 s) than an invitation. Test: it succeeds within a few seconds during the flood, also from the staff app.
2. **LOW.** "No, it's not me" can lose its ticket when the company is busy. Answer first; raise the ticket in the background and try again for some minutes. The same for `_guessing()`.
3. **LOW.** "Busy, nothing was done" is not true for an app or recovery code: it is already used up. Ask for the company's turn once before `confirmed()`, and correct the text.

4. **LOW**, from the last review of S11 (money, plan and rights were found sound): the payment history can call the payment that counted "late, no effect", when messages arrive in the order
   t3, t1, ended t2. `state()` in `billing.py`: show "old" only while a newer applied message still makes it so. Test with this example; `test_random_stories` must compare "old" itself.
   Before a real provider: load only the newest part of the history.

Rules for every task: own ports and own PostgreSQL test cluster; a time limit on every test run; what a run starts, it stops, also after a failure;
browser checks one at a time (shared lock); no test is skipped or weakened. Migration numbers: S1 0001, S2 0002, S4 0004, S5 0005, S6 0006, S9 0009, S10 0010, S11 0011.

## Differences from the design, on purpose

- "Threats blocked" is "suspicious events": Ontagio does not block anything yet.
- The security score is a visible formula, not a fixed 98%.
- L1/L2 are worked by fixed rules and labelled "rules", not "AI", until stage 3.
- The operator page with sample clients is left out: it names real companies that are not clients.
- The widget "embed a web page" is left out: a security console should not load outside pages.
- The world map shows destinations the client declares in the agent file, not guessed locations.

## Security score

100, minus for each open ticket: low 1, medium 5, high 15, critical 30; minus 10 for each silent agent. Never below 0. No agents: no score.
