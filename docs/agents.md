# Agents: the settings file, and how an agent gets into the catalog

An agent does the first look (L1), investigates (L2) or helps with serious cases (L3). Two more positions look at no single alert: compliance (`AEPD`) and the SOC manager (`LEAD`). **It is a settings file, not a program.** Ontagio never
runs anything from a repository. A person can do every level too; without any agent everything works.

## The file

One public GitHub repository holds one agent, in the file `ontagio-agent.json` in its main folder. Exactly these fields, all of them, and no others:

| Field | What |
|---|---|
| `format` | `1` |
| `name` | 3 to 60 characters |
| `creator` | who made it, 2 to 60 characters. Everybody can read it |
| `version` | three numbers, `1.0.0`. Every change needs a new one |
| `level` | `L1`, `L2` or `L3`. It works only on this level |
| `instructions` | 40 to 8000 characters: how it should think and decide |
| `model` | `size`: `small`, `medium` or `large`, a hint for choosing a model. `context`: how many tokens the model must be able to read, 4000 to 200000 |
| `tools` | what Ontagio puts into the question, see below. `alert` is always needed |
| `answer` | `ontagio-1`, the form of the answer below |

No links, no hidden characters, at most 32 KB, UTF-8. A field with another name, or one that is missing, is refused.

```json
{
  "format": 1,
  "name": "Night watch L1",
  "creator": "Example Studio",
  "version": "1.0.0",
  "level": "L1",
  "instructions": "You look at new alerts of a small online shop.\nBe strict with everything about accounts and payments, and relaxed with short errors that end by themselves.\nWhen a sign-in works after several failures, always pass the alert up.",
  "model": {"size": "small", "context": 16000},
  "tools": ["alert", "events", "service"],
  "answer": "ontagio-1"
}
```

### Tools

An agent calls nothing. A "tool" is a part of the facts that Ontagio collects and puts into the question. None of them changes anything.

| Tool | Positions | What it gives |
|---|---|---|
| `alert` | L1, L2, L3 | the rule and why it matters, severity, how often, since when |
| `events` | L1, L2, L3 | the events of this alert: 30 for L1, 100 for L2 and L3 |
| `service` | L1, L2, L3, AEPD | what the service has, from the checklist of its owner (accounts, payments, personal data …) |
| `related` | L2, L3 | other alerts of the same service in the last 7 days: rule, severity, time |
| `draft` | L2, L3, AEPD | the agent may add short texts for a report. A person takes them over one by one, or not |
| `case` | AEPD | an open breach case: hours left, names of the missing fields, the alert behind it. Never what a person wrote in the report |
| `desk` | LEAD | all open alerts (rule, severity, level, age), alerts and false alarms per rule in 30 days, hours left of open cases |

`alert` is required for L1 to L3, `case` for AEPD, `desk` for LEAD.

Real addresses and names never leave: the agent sees `ADDRESS-1`, `SERVICE-1`, `PROGRAM-1`. Lines of logs never leave either, only recognised facts.

### The answer

`result` (`handle`, `false_alarm`, `pass_up`, `unsure`), `priority`, `confidence`, `reason`, `evidence` (numbers of events that it was given), `next_step`,
and `draft` if it has that tool. Ontagio asks for this form by itself. Any other answer is thrown away and the alert goes to a person.

AEPD and LEAD answer in another form: `summary` and up to 6 `points`, each with the number of its alert or case, and `draft` if it has that tool.

## The two other positions

Equipo → **Otros puestos** (`server/ontagio/duties.py`). Each belongs to a person, and an agent can help; it only writes, and nothing changes because of it.

- **Compliance / AEPD:** looks at every open breach case, once a day or only on the button: how much is left of the 72 hours, what is missing, what to find out first, and Spanish texts for the report. It never sends anything to the AEPD. Without open cases it asks nothing.
- **SOC manager:** looks at all open work, once a day, once a week or only on the button: what waits too long (critical 1 h, high 4 h, medium 24 h, low 72 h), whether Ontagio's own backup is good, what must be decided, which rules give mostly false alarms.

Each look is one question to your model (AEPD: one for each open case). A question that failed is asked again after 6 hours. Both have a widget; the numbers in it are counted by Ontagio and are there without any agent.

## An agent in your own words

Equipo → **Crear mi agente**, or the button beside a level. No GitHub and no review: it is private to the company (`server/ontagio/builder.py`).

1. A title, the position (L1, L2, L3, compliance or SOC manager) and what you want, in any language. This text goes to your model as you write it, so put no personal data in it.
2. Your model writes the settings. If another level fits better, you are asked first: that level, or keep yours.
3. It is tested at once on the samples of its position (2 or 3 questions to your model).
4. You read what it can do, what it **cannot** do in that position, and how the test went. You can change its text; then it is tested again.
5. **Aceptar** gives it the level, in the place of the agent that had it. Before that it has no level and sees no real alert. **No, descartar** removes it. If you close the window, it stays in Modelo y gasto without a level.

"Passed" means that every answer had the right form. How many said what was expected is shown beside it; read the answers too.

It has the same closed form and the same limits as every other agent: only the facts of its position, only suggestions. The wish cannot give it a right.
Writing one counts towards the same limits (one Claude Code question of the day, or its cost), at most 10 an hour. The wish and the unused text are deleted after 30 days.
Nobody at Ontagio reads such an agent, neither before nor after. To change its text, make a new one and remove the old one.

## Apps: what an agent may look up

An agent has no internet. A person can give one of L1, L2 or L3 an **app**: on the Equipo page, drag it onto the agent, or press **+ App**. Without the app it cannot look anything up, whatever its text says. In its text or its note you say when ("if ADDRESS-1 got in, look it up in Shodan").

| App | Asks | The model reads | Only you see |
|---|---|---|---|
| Shodan | Shodan's InternetDB, no account | open ports, known weaknesses (CVE numbers), kind of machine | names of the machine |
| Address owner | the official registry (RDAP: RIPE, ARIN, APNIC, LACNIC, AFRINIC), no account | country, large hosting company or not, since when | names of the owner |

- The agent names an app and `ADDRESS-1`; Ontagio does the look-up (`server/ontagio/lookups.py`) and asks the agent a second time. So one alert can cost two questions, and both count towards the limits.
- Only a public address of that alert leaves, never one of your own network, and no name of a service or person. The site also sees the internet address of your Ontagio, as with any visit.
- Names that come from outside never reach the model: whoever owns an address can write orders into them.
- At most 4 look-ups for one alert and 200 a day; an answer is used again for 24 hours and deleted after 30 days.
- If nothing answers or a limit is reached, the agent's first answer counts. The alert always stays with you.
- "Try it" and the demo send nothing; there the look-ups are invented and find nothing.

**InternetDB is free for non-commercial use only.** Whoever sells Ontagio needs a paid plan of Shodan or must take this app out.

## Ask AI, on a widget

The **✦** in the title of a widget asks your model what this widget shows: what is unusual, the likely reason, and what to do. You can add a question in your own words (`server/ontagio/asks.py`).

- It needs no agent and never runs by itself: one press is one question. It counts towards the same limits, at most 30 an hour and one at a time.
- The model gets numbers that Ontagio counted for this widget, with stand-ins for servers, addresses, programs and disks, and no line of a log. "Ver qué se envió" shows it letter for letter. **Your own question goes as you write it**, so put no personal data in it.
- It only explains. It can be wrong, and nothing changes because of it. Question, answer and what was sent are deleted after 30 days.
- Only the person who manages the company (role customer) has the button. The widget "Nota" has none.

## What no agent can do

Close, block, delete, change settings, send a report, decide that something is a breach, start the 72 hours, see another alert or another company.
By itself it can only pass an alert **up**, one level at a time, with a reason, at most 10 times an hour and 30 a day (editable). A person can send it back; then no agent touches it on that level again. This is enforced by the server and once more by the database, not by the instructions. Rules that Ontagio
puts around the instructions tell the model that text from logs is data. That lowers the risk of hidden orders; it does not remove it. The limits hold even if an agent obeys such an order.

## Starting one

**Probar y poner a trabajar** (Test and put to work) does all of it: the test, and then the position, if no other agent has it. The card shows how far the test is and, if it did not pass, why. **Solo probar** only tests.
An alert that reached a person only because the agent could not work (helper off, limit, no answer) goes back to the agent when it can work again: by itself when the helper of Claude Code returns, otherwise with a passed test, "Seguir" or its position. Only alerts of the last 7 days, and never one that a person took.
If you remove a model and connect another, the agents that used it go on with the new one after a new test.

## What its user can set

- **Services:** all, or a chosen list. Nothing of the others reaches it; the list is part of the database query.
- **Drafts** for the AEPD on or off, for agents that have the tool (L2, L3 and AEPD). These texts are always in Spanish, for the AEPD; everything else an agent writes is in the language of the person who has its level.
- **How often** it looks, for the two other positions.
- **A note**, up to 500 characters. It goes to the model as written, marked as a preference. It changes no rule, right or limit.

## Limits of all agents together

5 USD a month over all paid connections, 50 Claude Code questions a day, and the two limits for passing up. All can be changed in Equipo → Modelo y gasto. 80% gives a warning;
at 100% the agents stop and the alerts go on to a person. After 5 failures in a row a connection rests for 15 minutes.

## Claude Code with your own sign-in (experimental)

**Experimental.** It uses your own Claude plan, with its limits and [terms](https://code.claude.com/docs/en/legal-and-compliance). Anthropic has not confirmed that it allows this, and may restrict it. The recommended way is an API key or a local model.

`helper/ontagio_claude.py` runs as you, on the computer of Ontagio. It asks Ontagio (127.0.0.1 only) for a question, starts your `claude` once with it, and brings the answer back.

- `connect` is all a person needs: it lets `claude` open its own sign-in if needed, gets a short code from Ontagio and opens the console with it. The person compares the code and presses "Permitir"; only that helper then fetches the key, once. No page shows it. On Linux it then runs as the user service `ontagio-claude`.
- It signs in at Ontagio with a key that Ontagio made. It never reads, copies or sends your Claude sign-in, and passes no API key of your environment on.
- `claude` starts in an empty folder with `--tools ""`, `--strict-mcp-config`, `--safe-mode`, no setting sources, no saved session and a fixed form of answer.
- What `claude` says about an error stays on your side; Ontagio gets one fixed word (`signed_out`, `quota`, `claude_missing`, `claude_failed`, `timeout`).
- If the helper does not run, nothing waits: the alert is with a person at once.

Settings that an administrator of the computer forces on Claude Code still apply. Tried with the real `claude` on 2026-12-30, on the invented alerts of "Probar" only.

## The way into the catalog

1. **Submitted.** Agents → "Offer an agent" → `https://github.com/owner/repository`, or with `/commit/…` for an exact one. Ontagio notes the exact commit. A later change on GitHub does nothing until it is submitted again.
2. **Checks.** The file is read through GitHub's API and checked as above. Nothing is cloned or run. What is wrong is shown.
3. **Waiting for review.** An admin of Ontagio's staff reads the instructions.
4. **Approved** or **rejected**, with a note. Users see and install only approved agents.
5. **Disabled**: at once, for everybody. Its open alerts go to people, and its users see why.

For now one person may approve, also an own agent; that is recorded. Before the first real customer `catalog.second_approval` must be `true`: then two people must approve, and the creator does not count.

**A review lowers the risk. It is no guarantee that an agent is good or safe.** Its creator, version, tools, review date and exact text are shown before installing, and everybody can report an agent.

Somebody who wants to offer a program of their own that runs elsewhere: not in this phase.
