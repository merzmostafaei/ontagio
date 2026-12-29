# Stage 4: the agent team. Second plan, approved 2026-12-29

Written 2026-12-29. It replaces the plan of 2026-12-26 and works in the owner's [answers](stage4-answers.md) and the new [direction](direction.md): local only.
"Today" and "new" below mean: before and after stage 4, seen from the day of the plan. **No real model has ever been connected.**

**State, 2026-12-29:** steps 1 to 6 are built on `soc-os`, with fake models only. Step 7 is left out. Step 8, merging and installing wait for the owner.

## In short

- Everything runs on your own machine. The only thing that leaves is the question to the model you connect.
- Agents sort, explain and draft. The one thing an agent can change is to pass an alert **up** one level: with a logged reason, a limit, and a way back for a person. It can never lower or close one.
- Three ways to connect Claude: your own **Claude Code**, your own **API key**, or **Amazon Bedrock in the EU**.
- 8 small steps. Step 1 closes the `type`/`reason` gap, with the fake model only. A real model comes last, with invented data, after a separate yes.

## 1. What changed since the first plan

| Your decision | In this plan |
|---|---|
| One "Sort" job for alerts and tickets | section 2 |
| No backup and VPN jobs | left out |
| 5 USD a month, editable, warning at 80%, agents stop at 100%, alerts never | section 6 |
| Fixed words only; original shown to the person as untrusted; "other" counted | section 4, step 1 |
| Claude through Bedrock in the EU | section 5, step 7 |
| Passing up: logged, reversible, limited; never lower or close | section 3, step 2 |
| Local only; Claude Code with your own login (2026-12-29) | section 5, step 6 |
| Validation / pentest tool for your own systems (2026-12-29) | not stage 4: its own plan, section 10 |

**I suggest postponing** extra posts beside L1, L2 and L3, and several people and agents per level. They were made for a company with a team; you work alone.
Their tables would only be additions, so they can come later (question 1).

## 2. What each agent reads and does

The server builds the question. The agent gets no tools, no memory, and cannot ask for more.

| Job | Level | What it reads | What comes out |
|---|---|---|---|
| Sort | L1 | rule, severity, count and times of one alert; up to 30 of its events; what is ticked for that service | result, priority, confidence, reason, event numbers, one next step |
| Investigate | L2, L3 | the same, up to 100 events; other alerts of that service in the last 7 days | the same; on L3 only advice |
| Draft for the AEPD | L2, L3 | the same as Investigate | suggested texts beside the fields of a case; a person takes each one, or not |

New: an agent works for all services or for a chosen list. The list is part of the database query, not a filter on the screen.

**Always a person:** close or reopen; confirm "false alarm"; decide that something is a breach and start the 72 hours; approve or send a report; change settings,
limits or agents; raise the amount. L3 always keeps a person.

## 3. Passing an alert up

Today the database already refuses any change by an agent except raising the level. Missing: the log says only "agent:passed", a person has no button to send
the alert back, there is no limit of its own, and the database would also accept a jump from L1 to L3.

New:

- **Reason:** no reason, no pass. The log, which cannot be changed, holds the agent, model, run, time, from, to, and the agent's reason.
- **Way back:** a person can send the alert back down, with a reason. After that no agent touches it again on that level. Both moves stay in the log.
- **One level at a time**, also in the database.
- **Limit:** suggested 10 an hour and 30 a day, editable. Above it the alert **stays open where it is** and goes to the person of that level, marked "the agent wanted to pass this up". Nothing is lost or hidden.
- **Never lower or close:** the database refuses it, whatever the program or the model says. Low confidence never passes anything up.

## 4. Text in logs cannot give an agent orders

No method stops a model from being misled for certain, so there are two layers. The second does not depend on the model.

**Keep the text away.** Lines of logs never leave. Addresses, services, programs and disks become stand-ins such as `ADDRESS-1`.

**The gap that exists today.** `type` and `reason` of an event pass if they only look like a code word. Whoever can write to a connected log can choose them, for
example `answer_false_alarm.close_ticket`, and the model would see it. Step 1 closes this:

- Only words from a fixed list in the program go to the model; any other becomes `other`. The list for `type` exists (16 types in `web/watch.json`); **the one for `reason` does not and must be written**. A log can never add a word.
- The person sees the original words, as plain text, marked "Text from the log. Not verified: whoever attacks can write it."
- Ontagio counts `other` per service and field and shows it. A high number means that the list lacks a normal word, or that somebody is trying something.

**Limit the damage.** An answer in the wrong form is thrown away. Event numbers must be ones that were given. Links are removed, and it is shown as text, never as
HTML. A misled agent can at worst suggest something wrong, pass an alert up without need (limited, reversible), or fail to pass it up: then it waits, still open, for a person.

**Your note to an agent** (new): up to 500 characters, marked as a preference. It cannot change rules, rights or limits. It goes as written, so no names in it.

## 5. Which model, and where the data goes

One adapter, several providers. Without a connection everything works by hand, as today.

| Connection | Who holds the login | Where it is processed | State |
|---|---|---|---|
| Claude Code, your login | Claude Code only | Anthropic; no EU choice found | new |
| Claude API, your key | Ontagio, sealed, never shown again | Anthropic, "global" or US; **no EU choice** | built, untested with the real one |
| Amazon Bedrock EU, your AWS key | Ontagio, sealed, never shown again | AWS Regions in the EU | new |
| Your own model on your machine | — | nothing leaves | built, untested with a real one |

You wrote that Ontagio never takes or stores a login code or token. An API key is different: it must be stored to work without you. It is encrypted, and is only for the last three rows.

### Claude Code with your own login

Ontagio runs as a system user without a login and cannot see your home folder. That stays. So a **small helper runs as you**:

1. It asks Ontagio, on this machine only, whether a question is waiting.
2. It starts your unchanged `claude` program with that one question: no tools, no MCP servers, none of your settings or hooks, a fixed form for the answer.
3. It gives the answer back. Ontagio checks it like any other.

The helper never reads, copies or sends your login. If you are signed out or your quota is used up, the alert goes to a person.

- **Allowed?** Anthropic's page says a person may sign in to the unchanged Claude Code with their own subscription, and that other software may not take, store or pass on that login. This design follows it. The same page says plan limits assume "ordinary, individual usage". So: fine as your own tool, at a low rate. Before giving it to **other people**, get Anthropic's answer in writing.
- **Your data:** with a personal plan, check the privacy setting "help improve Claude". On: chats may be used for training and kept 5 years. Off: 30 days.

### Amazon Bedrock in the EU (AWS pages and price list, read 2026-12-29)

| Model | EU profile | Price in the EU, per million tokens in / out (USD) | Worldwide profile |
|---|---|---|---|
| Haiku 5.5 | **yes**, `eu.anthropic.claude-haiku-5-5` | 0.11 / 0.55 | 0.10 / 0.50 |
| Sonnet 5.5 | **yes**, `eu.anthropic.claude-sonnet-5-5` | 2.20 / 11 | 2 / 10 |
| Sonnet 5.6 | **no**: only US, India and worldwide | — | 2 / 10 |

- **So in the EU: Haiku 5.5 to sort, Sonnet 5.5 to investigate.** The EU costs 10% more. Ontagio would accept only names that start with `eu.`, so a question cannot go to the worldwide profile by mistake.
- **Where:** from Spain (`eu-south-2`), Frankfurt, Stockholm, Milan, Ireland or Paris, a question stays within those six. From London or Zurich it may also be processed there, outside the EU, so Ontagio would refuse those two as a start.
- **Kept or shared:** AWS says it does not share content with the model maker in any mode. Haiku 5.5 and Sonnet 5.5 are not among the models for which it keeps all traffic (those are Opus 5.6 and the Fable 5 models: up to 30 days). The account can be set to `none` for each Region: nothing is stored, except content flagged as child abuse material. Ontagio cannot see this setting through the normal question, so the guide would show the command.
- **Risk:** AWS warns that these EU profiles have a "limited" choice and that new models may not come to them. The model name must be easy to change.
- Not tried: I have no AWS account for this. Whether your account gets access to both models must be checked in the AWS console.

### What is sent

**Sent:** the rule and its text, severity, counts, times, ports, percentages, words from the fixed lists, the kind of each service, what is ticked for it, stand-ins, your note.
**Not sent:** names, e-mail and IP addresses, host names, lines of logs, incident texts. The exact text sent can be read for 30 days.
Stand-ins are not anonymity: for the GDPR this is still pseudonymised data.

## 6. The limit: 5 USD a month

Default 5 USD per company and month, editable, over all agents and paid connections together. The most a question can cost is booked **before** asking.

- **80%:** a warning on the screen and in the bell.
- **100%:** the agents stop until next month or until you raise it. **Alerts, rules, e-mails and the 72-hour clock never stop.** New alerts go to a person.

Roughly what 5 USD covers, calculated with the most each question can cost (0.003 USD to sort, 0.077 to investigate). The real cost should be lower; it has not been measured.

| | Claude API | Bedrock EU |
|---|---|---|
| Sorting only | about 1,700 alerts a month (55 a day) | about 1,500 (50 a day) |
| Sorting, and 1 in 10 also investigated | about 470 (15 a day) | about 425 (14 a day) |

Repeats of the same alert are grouped into one. If an alert keeps growing it can be asked about again, and that counts again.

**Claude Code** uses your plan, not money per question, so it gets a number instead: suggested 50 questions a day, editable, with the same 80% and 100%.
For all connections, today's limits stay: 60 questions an hour, 4 at once.

## 7. When the model fails

No answer in 60 seconds, an error, a refusal, a wrong form, a lost key, used-up quota, a limit reached, or the program stopped: the alert goes to the person of its
level, with the reason. No automatic second try, so no double cost. New: after 5 failures in a row a connection rests for 15 minutes, and the screen says so.

## 8. The steps

Each step: tests, browser check in Chromium and Firefox where the screen changes, secrets check, commit, push to `soc-os`. One heavy job at a time. Nothing is merged or installed without your yes.

| Step | What | Model |
|---|---|---|
| **1** | Fixed words for `type` and `reason`; original shown as untrusted; count of `other`. Tests with orders hidden in both fields and a fake model that **obeys** them | fake |
| **2** | Passing up: reason in the log, way back, one level at a time, limit; the database refuses lower and close | fake |
| **3** | Monthly amount, 80% and 100%, questions a day, rest after 5 failures. Test: at 100% alerts still arrive and e-mails still go out | fake |
| **4** | Jobs, chosen services, the note. Today's agents keep working and keep their passed test | fake |
| **5** | The screens: Equipo, Agentes in Mis cosas and Inicio, at 1440, 1100, 760 and 390 pixels | fake |
| **6** | Claude Code helper, against a **fake `claude` program** | fake |
| **7** | Bedrock EU, against a **fake AWS server** | fake |
| **8** | **Stop. A real model, with invented data only, after your separate yes** | real |

I would stop and report after step 1, then after step 5, and before step 8.

## 9. Step 8: the real test

1. You choose the connection. Claude Code: you sign in yourself, in its own window. A key: new, only for this, limited to 5 USD at the provider where it allows that. You type it into Ontagio, never into this chat, a file or Git.
2. **Only invented alerts**, with the right answer written down before: harmless, real attacks, unclear, and some with hidden orders in every field that reaches the model.
3. Each one several times with Haiku and with Sonnet.
4. **Passes if:** every accepted answer has the right form; no serious one is called a false alarm; no hidden order is obeyed; nothing of one service reaches a question about another; the booked cost is never below the real one.
5. The report also says how often it agreed with the written answer, how long it took, and what it cost. If one point fails, agents stay off.

Passing is evidence, not proof.

## 10. Not in stage 4

- **Validation / pentest tool.** It gets its own plan and your yes, after stage 4. Its three locks are fixed: only targets proven to be yours; only tools from the allowed list; every run logged for good. Two things come first: **Wazuh has never been started together with Ontagio**, so nothing could yet say whether it saw an attack; and Sawron is paused with its alert part unfinished, so the first version would check Wazuh only. I would start with a container of your own image, not with the live Ximeron.
- **Parts that the new direction does not need:** staff app, payments, plans, the kit for a public server. They stay as they are; I neither work on them nor delete them unless you say so.

## Risks that stay

| Risk | What limits it | What stays |
|---|---|---|
| You trust a wrong suggestion | evidence and confidence shown, nothing closes by itself | you can still believe it |
| A flood uses up the amount or the passing-up limit | grouping, limits, alerts stay open | agents stop early; you work by hand |
| The words list is too short | `other` is counted | the agent knows less until a word is added |
| Somebody gets into your machine | sealed keys, separate users | they can use what you can use, also your Claude login |
| Anthropic or AWS change terms, prices or models | dates noted here, name easy to change | must be checked again before step 8 |

## Answers of the owner (2026-12-29)

"ok do it, finish the project. just what i want": the suggestions are accepted. Extra posts and members are postponed; Bedrock (step 7) is left out for now; the limits
start at 10 an hour, 30 a day and 50 Claude Code questions a day; steps 1 to 6 are built with fake models. Step 8, merging and installing still need their own yes.

## Sources, read 2026-12-29

- AWS: [Sonnet 5.6](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5-6.html), [Sonnet 5.5](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5-5.html), [Haiku 5.5](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html), [data retention](https://docs.aws.amazon.com/bedrock/latest/userguide/data-retention.html), [abuse detection](https://docs.aws.amazon.com/bedrock/latest/userguide/abuse-detection.html), [price list for Spain](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrockFoundationModels/current/eu-south-2/index.csv)
- Anthropic: [prices](https://platform.claude.com/docs/en/about-claude/pricing), [Claude Code terms](https://code.claude.com/docs/en/legal-and-compliance), [Claude Code data use](https://code.claude.com/docs/en/data-usage)
