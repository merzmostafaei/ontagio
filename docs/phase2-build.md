# Phase 2: how it is built, and where the work stands

For whoever continues. The order and the decisions: [phase2.md](phase2.md).

## State (2026-12-26)

- Done: tag `phase-1` in both repositories, pushed. docs/laptop.md installs that tag and updates by `git fetch --tags; git checkout phase-2; git submodule update --init; sudo ./deploy/laptop/update.sh`. Branch `phase2` made from it.
- **No code of phase 2 exists yet.** All code was read; the design below is decided but not written or tested.
- Next: step 0, then the nine steps of phase2.md in order, each with its tests. At the end tag `phase-2` in both repositories.

## Step 0: going back without losing data

Today rollback.sh past a database change needs an old backup, and loses what came after. Instead:
- Migrations of phase 2 only add (tables, columns with a default, wider checks). A file that phase 1 can live with begins with `-- parkable`.
- `ontagio park N` (run with the NEW program while Ontagio is stopped) moves the rows above N from `schema_migrations` to `parked_migrations`. Phase 1 then opens the same database with all its data.
  `migrate()` of the new program puts them back if the hash fits, so a later update finds the phase 2 data again.
- rollback.sh: if every newer migration is parkable, stop, backup, park, switch, start. Without `--restore-database`. update.sh `go_back()` tries the same first, and the backup only if that fails.
- Never write a new setting name into the settings file by program: phase 1 refuses a file with unknown names. Database triggers must not forbid what phase 1 does (its rules close quiet alerts by themselves).
- Tests: test_deploy.py, and in the container phase-1 -> phase 2 -> new alerts -> back to phase-1 (all alerts there) -> phase 2 again (agents, runs there).

## Database (one file, 0018_soc.sql)

- `users.role` also `analyst`. `decided_by_a_person()`: an analyst may close "risk", never change "breach".
- `soc_levels(org, level, user_id, install_id NULL)`: a person always, and an agent if wanted. No row = the first active customer of the company. Somebody inactive = the same person. Trigger: agent of the same level, active, tried, approved.
- `ticket_work(org, ticket, user_id NULL, reason)`: a person has it, no agent runs on it. `handovers` (append only): from/to level, person or agent, reason.
- `tickets.hint` ('' or 'recovered'), cleared when it happens again. "Quiet" is calculated. Nothing is closed by rules any more: service.up, agent back and quiet for 24 h only become suggestions.
- Catalog, for all companies: `agent_definitions`, `agent_versions` (commit, content, sha256, state submitted/checking/waiting/approved/rejected/disabled, who and why), `agent_approvals` (staff person, "I am also the creator" yes/no), `agent_reports`.
- `agent_installs` (company, version accepted, connection, active/paused/removed, tried at), `model_connections` (kind anthropic/openai, url, model, key sealed with keys.seal and the owner "model:ORG:ID", prices, monthly limit, private network allowed, consent who and when), `allowed_models` (exact address and port for one company, only by a local command).
- `agent_runs` (reservation, cost, result, reason, evidence, confidence, next step, deadline) and `agent_texts` (exact text and the list of stand-ins; deleted after 30 days; also clear `ai_calls.sent` after 30 days).
- `case_proposals` (field, text, run) and `case_dora` (own table: phase 1 would drop unknown fields of `incidents.fields`).
- `mcp_tokens.investigate` false by default. `ai_limits` also on the new tables that an AI must not touch.

## Program

- `outgoing.py`: the only place that opens connections to addresses that people type. Looks the name up once, checks every address, connects to that one, no redirects, no proxy, size and time limits. Never: loopback, link-local, metadata, multicast, 10.77.0.0/20, own addresses (bind() succeeds), IPv4 inside IPv6. Private networks only with permission; http only there.
- `agents_format.py`: strict reader of `ontagio-agent.json`. Tools are only which facts Ontagio puts into the question (alert, events, service, related, draft); an agent never calls anything.
- `runner.py` instead of `triage.py` (tables stay for phase 1; a `triage` group in the settings must still be accepted): reserve, build, ask, check, record. Only fixed words and stand-ins leave ("address 1", "service 2"). Answer: result (handle, false_alarm, pass_up, unsure), reason, evidence (only numbers that were given), confidence, next_step, priority. Links are removed. pass_up raises the level (allowed by the database), all else waits for a person. Unsure, low confidence, wrong format, timeout, limit, switched off: `ticket_work` to the person. The tick finds runs past their deadline. Anthropic: output_config with a JSON schema as in triage.py; others: JSON asked for in the text, read strictly.
- Prices of the offered Claude models must be looked up in the Claude docs before writing them down (triage.py: claude-haiku-5-5, 0.10/0.50 USD per million, 2026-12-25).
- Closing several: `POST /api/tickets/close`, all or nothing; only low and medium, L1 or L2, no verdict, no `review`, and with a suggestion.
- Catalog: GitHub API only (repository public, commit, one file at that commit, 32 KB), no clone, no redirects. Our two agents are files in the repository, put in as approved at the start.
- Staff app: page of the catalog; approving and disabling with password and app code. Laptop kit: may start the staff app on 127.0.0.1:8091.
- Setting `second_approval` (default false) in the group of the catalog, for the launch checklist.
- Pages: `web/parts/soc.js`, `web/parts/agents.js`; `ai.js` goes. New routes must be added to tests/test_acting.py; new roles to `VIEWER`/`EVERYBODY`, alerts.py, people.js.
- An analyst: take, hand over, close, "false alarm", "risk". Not: breach, approval of a report, settings, keys, services, agents, payments, people.
