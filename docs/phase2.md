# Phase 2: who does each SOC job

**State: approved by the owner on 2026-12-26, with the answers below. Being built on the branch `phase2`; how, and what is done: [phase2-build.md](phase2-build.md).** Phase 1 (laptop kit, agent, "Connect a service", checklist and alerts) is separate and finished first.
Goal: for L1, L2 and L3 the user chooses a person or an AI agent. Everything works with no AI at all.

Words: an **alert** is a row of `tickets`. "Case" in the order means this; "case" in the program (`incidents`) is a data breach case. The pages keep "ticket" and "AEPD case".

## What exists and is reused

| Exists | Used for | What is missing |
|---|---|---|
| `tickets.stage` L1, L2, L3, closed | the three levels | who works on it; a handover with a reason |
| `triage.py`, `ai_calls`, `ai_settings` | money reserved before each call, monthly limits, pauses after failures, exact text kept, strict answers | one installation key and one provider; only fixed words, no explanation; only L1 |
| trigger `ai_limits` (0005) | the database lets an AI only raise a stage | stays as it is, for all agents |
| `keys.py` `seal()` (AES-GCM, server.key) | the user's API keys, encrypted | a table that holds them |
| `mcp.py`, `mcp_tokens`, `mcp_calls` | own AI by MCP: read-only, limited, revocable, recorded | a separate permission for investigating; events of one alert |
| `users`, invitations, roles `customer`, `viewer` | "me" and "a teammate" | assignment |
| staff app, `staff_assignments` | review of the catalog | not installed on the laptop |
| `outside()`, `facts()` | removing private data | stable stand-ins such as "address 1" |
| `watch.json`, `agents.has` | what the service has, texts of rules | goes into what an agent gets |
| `audit`, `ticket_comments` | record; notes of people | notes of agents |

## Steps

Branch `phase2`. Each step ends with its tests, the whole suite and the secrets check. After every step Ontagio still works without AI.

1. **SOC table, people only.** `soc_levels` (company, level, person or agent; default: the person who opened the account), assignee and handover history of an alert, page "SOC".
   Tests: default "me"; teammate; a deactivated person's level and alerts go back to the owner; L1→L2→L3 with a reason; other companies see nothing.
2. **Agent format and checks.** `docs/agents.md`, one example, a strict reader: name, creator, version, level, instructions, model needs, allowed tools, answer format. Size limits, unknown fields refused.
   Tests: each wrong field, too long, hidden characters, tools of another level, nothing is ever executed.
3. **Connections to models.** Key sealed, never returned or logged; monthly limit required; test of the connection; consent that names what goes where. Kinds: Anthropic, OpenAI-compatible URL.
   One place opens all outgoing connections: the address is looked up once, checked, and that same address is used; no redirects. Blocked: Ontagio itself, 127.0.0.0/8, tunnels, link-local and metadata addresses. Private network: only with an explicit yes.
   Tests with stand-in servers: name that changes its address, redirect, IPv6 forms, key never in answers, logs, audit or backup in clear; limit; other company.
4. **The runner.** Replaces `triage.py`'s single question: one queue, reserve → build → ask → check → record. Input: this alert, its events, the checklist, with stand-ins for addresses and names. Answer: result, reason, evidence (only numbers of events that were given), confidence, next step.
   Unsure, wrong format, timeout, limit, no connection: the alert goes to the person of that level at once. A clock in the database finds runs that never ended.
   Tests: every failure ends with a person; program killed in the middle; orders hidden in logs; an agent cannot close, lower, change a breach case or see another alert; the database refuses it too.
5. **Our two agents and the page "Agents".** L1 and L2 in the same format as the catalog. "Try it" on sample alerts before assignment. Pause, remove, replace. Level checked by the server and by the database.
   Tests: wrong level refused in both; assignment without a trial refused; pause in the middle of a run; cost shown = cost recorded.
6. **MCP for investigating.** A second kind of token, revocable on its own: alerts, events of one alert, checklist. Still read-only. Text: this is by hand, not automatic L1 work.
   Tests: an old token does not get the new right; only own data; revoked at once.
7. **Catalog.** Submit a GitHub link → fixed to a commit → one file is read by the GitHub API, nothing is cloned or run → automatic checks → waiting → staff approves or rejects. Install, accept a new version, report, disable for everyone.
   Tests: a changed branch changes nothing; only staff approves, never the own submission unless allowed; disabling stops running work, alerts go to people, users are told why.
8. **Drafts for AEPD and DORA.** An agent fills proposals next to the fields; a person takes them over one by one. Tests: no agent can confirm, start the clock, approve or mark as sent.
9. **Whole flow in the browser with stand-ins, own security review, documents, `todo.md`, merge and push.**

## Conflicts

1. **Agents "separate false alarms", but may only suggest.** Plan: an agent may pass an alert up by itself; "false alarm" and priority stay suggestions that a person accepts with one click.
2. **Fixed rules already do L1 work**: they set level and severity, and close quiet L1 alerts after 24 hours. Plan: keep this as "before L1", say so on the page, and never close by rule what is being worked on.
3. **"No AI" of phase 1**: detection stays rules only. Agents work after an alert exists.
4. **Today only fixed words leave; reasons and evidence need more.** Phase 2 sends more data. So new consent, stand-ins for private data, and "show exactly what was sent" as today.
5. **A local model on the laptop itself is an "internal address of Ontagio"** (for example Ollama at 127.0.0.1). Plan: refused in the web page; allowed for one exact address and port by a command on the laptop.
6. **The dashboard is not reachable from outside**: MCP works with an AI app on the laptop itself, not with claude.ai in the browser. This stays so.
7. **The staff app is not on the laptop**, but only staff may approve. Plan: the laptop kit can start it, also only on 127.0.0.1.
8. **`viewer` cannot act on alerts**, so a teammate who gets a level must be `customer`, which today also means settings and payments. Open question 2.
9. **`agents.ontagio` cannot be a public address**: `.ontagio` is no top-level domain. Later: a subdomain of a domain that the owner has.
10. **DORA is not only 72 hours**: it has its own classification and shorter first deadlines for financial entities. Drafts only, marked "to be checked by a lawyer".

## Risks

| Risk | Answer |
|---|---|
| Text in a log gives the agent orders | text marked as data, only short cleaned pieces, fixed answer form, no tool that writes. It lowers the risk; the limits must hold even if an agent obeys |
| An agent says "harmless" and is wrong | it cannot close; serious alerts always show to a person; sample checks |
| Personal data goes to another company, perhaps outside the EU | consent, stand-ins, exact text visible, local model as an option; the legal basis stays with the company |
| Cost runs away | reserved before the call, limit per connection and month, limit of runs per hour |
| Unknown price of a model | the user types the price; without a price a limit of tokens |
| A model URL is used to reach the inside | step 3 |
| A bad agent in the catalog | settings only, tools per level, fixed commit, review, disable at once. No guarantee, and the page says so |
| server.key lost | saved keys cannot be opened: the user types them again |

## Decisions of the owner (2026-12-26)

The solutions to the conflicts above are accepted.

1. **No alert closes by itself.** The owner confirms with one click. Several suggested false alarms can be selected and confirmed together, never serious alerts.
2. New role "analyst": works on alerts; no settings, keys or payments.
3. Anthropic and any OpenAI-compatible address first.
4. Agents in every plan, with the user's own key.
5. The owner may approve an own agent for now, and it is recorded. **Before the first real customer, approval must need a second person** (launch checklist in todo.md).
6. Answers in the user's own language.
7. The text sent to a model is deleted after **30 days**. Result, reason, agent version, cost and time stay in the audit log, without personal data where possible. Evidence that belongs to a case follows the case's own retention rule.
8. Public GitHub repositories only.

Also:
- Phase 1 is tagged `phase-1` in both repositories. The laptop installs that tag and moves to phase 2 only when the owner runs the update.
- The update makes a backup first. Going back to phase 1 must work without losing data. Both are tested in the container.
- DORA deadlines are clearly marked "not legally checked" until a lawyer has checked them.
- No paid AI calls. agents.ontagio is not published.
- If something in the plan must change while building: stop and ask the owner.
- At the end, a report in Persian: done, not tested, next steps.

## Phase 3 (only noted, not built)

- A Jobs tab for more roles, each done by a person or an agent: support, backup and restore, vulnerabilities and updates, alert rules, threat intelligence, compliance reports, SOC manager.
  Built since, as positions in Equipo and without a tab: compliance and SOC manager; threat intelligence as a daily list of bad addresses.
- Outside experts with checked identity, certificates, insurance and contracts, limited to one customer's cases.
