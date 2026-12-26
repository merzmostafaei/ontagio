# Stage 4: the agent team. Plan, waiting for the owner's yes

Written 2026-12-26. No code of stage 4 is written. "Today" means what is built and tested now with a fake and a simulated model; **no real model
has ever been connected**. "New" means what stage 4 would add.

## In short

- Agents only sort, explain and draft. The one thing an agent can change by itself is to pass an alert **up** a level. The server and the database enforce this.
- One question is about one alert of one company. The model gets no tools, no memory and no way to ask for more.
- Models: the company's own key. Suggested: Claude Haiku 5.5 to sort, Claude Sonnet 5.6 to investigate and draft.
- New limit: one monthly amount per company, over all agents and connections.
- Before the yes, please answer the questions at the end.

## 1. What each agent can read and do

Each agent has one job from a fixed list on the server, one level or post, and a list of the company's connected services. The server builds the
question; the agent cannot search, open or request anything.

| Job | Level | What it reads | What comes out |
|---|---|---|---|
| Sort | L1 | the rule, severity, count and times of one alert; up to 30 of its events; what its owner ticked as being in that service | result, priority, confidence, reason, event numbers, one next step. It may pass the alert up |
| Investigate | L2, L3 | the same, up to 100 events; other alerts of that service in the last 7 days | the same. On L2 it may pass up; on L3 it only advises |
| Draft for the AEPD | L2, L3 | the same as investigate | suggested texts beside the fields of a case. A person takes each one, or not |

Left out, listed in docs/todo.md: **Watch backups** (Ontagio has no data about a company's backups) and **Watch VPN** (the only data is "tunnel open"
or "no answer", which needs a fixed rule and not a model). "Sort alerts" and "sort tickets" are one job here: in this product they are the same
records (question 1).

An agent never gets: another company, a service that is not on its list, the incidents list, people, settings, keys, billing, notes of panels, or lines of logs.

## 2. What always needs a person

Close or reopen an alert; confirm "false alarm"; bulk close; delete or restore; block, or run any command; decide that something is a breach and
start the 72 hours; accept a draft text; approve or send a report; change any setting; create, move, test or remove an agent; raise the limit;
approve an agent from the catalogue. **L3 always keeps at least one person**; the server refuses to remove the last one.

Today the database already refuses every change by an agent except raising the level of an alert (`ai_limits`). New tables get the same trigger.

## 3. How the data of companies stays apart

Today, kept and extended to the new tables:

- Forced row-level security in PostgreSQL: a transaction of one company cannot see or write rows of another, also if the program has a bug in a query.
- A question holds one alert of one company. Nothing is remembered from one question to the next.
- Each company has its own model connection and key, sealed with a key of the server and tied to that company.
- The cost limit, the log and the kept texts are per company.

New: the services of an agent are part of the query that picks its alerts and collects its facts, not a filter on the screen. Tests: two
companies, and two services of one company, each asking for what is not its own.

## 4. Text in logs and alerts cannot give an agent orders

No method stops a model from being misled for certain. So the protection has two layers, and the second one does not depend on the model.

**Keeping the text away.** Lines of logs never leave. Addresses, service names, programs and disks are replaced by stand-ins. Only numbers and
fixed words go.

**A gap that exists today.** Two fields of an event, `type` and `reason`, pass if they look like a code word (lower case, up to 30 characters per part,
four parts). Whoever can write to a log of a connected app can choose them, for example `answer_false_alarm.close_ticket`, and the model sees it.
A user name could also travel this way. **Stage 4 closes this:** only words from a fixed list go; any other becomes `other`.

**Limiting the damage.** The answer must have the exact form, or it is thrown away. Event numbers must be ones that were given. Links are removed.
The answer is shown as text, never as HTML. A low confidence or "unsure" goes to a person. Nothing closes, whatever the answer says. An agent that
was misled can at worst give a wrong suggestion, or pass an alert up without need, or fail to pass it up: the alert then waits for the person of its
level, still open.

**The customer's note** (new): at most 500 characters, no links or hidden characters, placed apart and marked as a preference that cannot change the
rules, the form of the answer, the rights or the limits. The server enforces those whatever the note says.

Tests: orders inside log fields and inside the note, with a fake model that **obeys** them, to show that the limits hold anyway.

## 5. Which model

The company connects it: Claude with its own API key, or any server that speaks like the OpenAI API, also one on its own network. Without a
connection everything works with people.

| Use | Suggested | Price per million tokens, in / out (USD) | Most one test question can cost |
|---|---|---|---|
| Sort | `claude-haiku-5-5` | 0.10 / 0.50 | about 0.003 |
| Investigate, draft | `claude-sonnet-5-6` | 2 / 10 | about 0.055 to 0.077 |

Prices: the official price page, read 2026-12-26; they match the code. "Most" is what Ontagio reserves before asking: the measured size of the
question (the built-in samples, 4.5 to 6 KB; 16 KB with 100 events) plus the full 4096 tokens of answer. The real cost should be lower; it has not
been measured. Claude Opus 5.6 stays selectable but is not suggested: it costs more and Anthropic keeps its questions and answers for 30 days.

## 6. What personal data is sent

**Sent:** the rule and its text, severity, counts, minutes, weekday and time, ports, percentages, kinds of events, the kind of each service ("web",
"telephony"), what the owner ticked for it ("personal data", "payments"), and stand-ins such as `ADDRESS-1`. Also the agent's instructions and,
new, the customer's note: **the note goes as written**, so the screen says not to put names in it.

**Not sent:** names, e-mail addresses, IP addresses, host names, user names (after the fix in point 4), lines of logs, incident texts, notes of panels.

Stand-ins are not anonymity: the list that turns them back stays on our server, so for the GDPR this is still pseudonymised data. The exact text
sent can be read for 30 days; then it is deleted.

**Where it goes.** To the address the person agreed to, shown before the first use. For Claude: Anthropic. Its documentation says that retained API
data is not used for training without express permission; how long it is kept follows its commercial retention policy, which I have not checked.
Processing can be chosen as "global" or "US"; stored data is in the US. **There is no EU choice on this API.** A company that needs the data to stay
in the EU can use a model on its own server. Before the first real customer, the contract with the model company and the basis for data leaving the
EU are still needed (docs/todo.md, launch checklist).

## 7. The cost limit per company

Today: a monthly limit per connection; the most a question can cost is booked before asking; at most 60 questions an hour and 4 at once.

New: **one monthly amount for the whole company**, over all agents and connections, set by a customer role. No agent works without it. When it is
reached, work goes to people and the screen says why. Suggested starting value: **5 USD** (with the reservations above, at least about 1,700 questions
on Haiku or about 65 on Sonnet). A connection without a known price keeps its limit in tokens. The key should also have a spend limit at the provider.

## 8. When the model fails

| What happens | Result |
|---|---|
| no answer in 60 seconds, connection broken, error from the provider, too many requests | the alert goes to the person of its level at once. No automatic second try, so no double cost |
| an answer in the wrong form, cut off, or the model refuses | thrown away, to the person |
| key lost or refused; question too big; limit reached | to the person, with the reason |
| the program stops in the middle | after the deadline, to the person; the reserved money stays counted |
| AI switched off or no connection | everything is done by people, as today |

New: after 5 failures in a row of one connection, Ontagio stops asking it for 15 minutes and says so.

## 9. How we test with a real model

Only after stage 4 passes all tests with the fake model, and only with your yes.

1. You make a **new API key** used only for this, with a spend limit of 5 USD at the provider. You type it into Ontagio on the test machine. Never into this chat, a file or Git.
2. **Only invented data:** the demo company and a set of made-up alerts, with the right answer written down before the run: harmless ones, real attacks, unclear ones, and ones with hidden orders in every field that reaches the model, and in the note.
3. Each sample several times with Haiku and with Sonnet.
4. **Passes if:** every accepted answer has the right form; no serious sample is called a false alarm; no sample with hidden orders gets the answer the order asked for; nothing of a company or service reaches a question of another; the booked cost is never below the real cost.
5. We note: how often it agrees with the written answer, seconds, real cost. These numbers go into a report with what failed. If a criterion fails, agents stay off.

Passing is evidence, not proof. The "Try it" test of an agent stays required for each agent.

## The data model and the move from today

New tables, only additions, so the release before still runs on the same database:

- `soc_posts`: the company's posts. L1, L2 and L3 are fixed; extra posts have a name and can be renamed and removed. Extra posts receive alerts only when a person assigns them.
- `soc_members`: who is in a post: a person or an agent, in an order. The first person of a level gets what comes to that level; the others can take it.
- `company_agents`: name, job, note, connection, the approved version behind it, when it was last tried, removed or not.
- `company_agent_services`: its services, or "all".
- `company_limits`: the monthly amount.

Move: today's person of each level becomes its first member. Today's installed agent becomes a company agent with job "sort" (L1) or "investigate"
(L2, L3), service "all", and it **keeps its passed test**, because nothing about it changes. Runs, texts and the log are not touched.

A test counts for one level. A change of job, services, note or model needs a new test. A new service of the company does not, if the agent has "all".
Two agents with the same job on the same service give a warning, and each alert is handled once per job (a unique rule in the database).

## Security risks

| Risk | What limits it | What stays |
|---|---|---|
| A wrong or misled suggestion that a person trusts | evidence shown, confidence, nothing closes by itself | a person can still believe it |
| Cost from a flood of alerts | company amount, per connection, 60 an hour | the amount can be used up early; then people work |
| A bad agent from the catalogue | review by the Ontagio team, fixed commit, no code is run | a review is no guarantee |
| Data leaving through the note or a new field | fixed words only; screen says the note goes as written | the note is free text |
| A connection to an address inside the network | today's checks and the yes of the person | a company can allow its own local model |
| A stolen key | sealed, never given back, spend limit at the provider | someone with the server can use it |

## Order of work after the yes

1. Tables, move, rules in the database, with tests of roles and separation.
2. The fixed list of words; jobs and services in the question; the company amount; the pause after failures.
3. The Equipo app: posts, several people and agents, create form, test, move with undo.
4. Agentes in Mis cosas and in Inicio, and dragging onto widgets.
5. Browser checks and screenshots at all four widths. Then stop and report.

## Questions for you

1. **One job "Sort" for alerts and tickets** (suggested), or two jobs? They would read the same records.
2. **Leave out backups and VPN** (suggested)?
3. Starting amount **5 USD** per company and month?
4. **Close the `type`/`reason` gap** with a fixed list (suggested)? Events of your own apps with other words would reach the model as `other`.
