# Decisions taken without asking

Each line: what was decided, why, and how to change it. The owner asked for the safest reasonable option each time.

## Stage 2: two-step sign-in

| # | Decision | Why | To change it |
|---|---|---|---|
| 2.1 | Staff accounts (`staff`, `operator`, `admin`) use the authenticator app at every sign-in; no remembered device | They will see several companies | `login()` in `signin.py` |
| 2.2 | A staff account needs a one-time setup code, printed by the local command, to register its app | Otherwise a stolen password alone could register a thief's app | `setup()` |
| 2.3 | A customer who switches the app on can no longer use e-mail as the second step | The weaker way must not stay open beside the stronger one | `_send_ready()` |
| 2.4 | "One wrong number per approval" means: one mistake is allowed, the second cancels the sign-in | It is how the sentence reads; a typing mistake is common. Chance of guessing: 2 in 90 | `WRONG_NUMBERS = 0` cancels at the first |
| 2.5 | A code ends at its fifth wrong try; asking for a new code does not give new tries | A resend must not be a way to keep guessing | `WRONG_CODES` |
| 2.6 | At most 4 messages per sign-in (30 s apart) and 10 per account and hour | Nobody should be flooded | `SENDS`, `SEND_GAP`, `MAILS_PER_HOUR` |
| 2.7 | Asking for the code cancels the link, and the other way round | Only one open door at a time | `resend()` |
| 2.8 | "No, it's not me" opens an L3 ticket of high severity | Somebody has the password | `answer_approval()` |
| 2.9 | The link's secret is after a `#`, so it never reaches server or proxy logs | Smaller risk of leaks | `send_link()` |
| 2.10 | Staff cannot reset a password by e-mail; there is a local command | A mailbox must not open a staff account | `forgot()` |
| 2.11 | The new e-mail address must be confirmed there, and the old one is told | The address is a second factor | `change_email()` |
| 2.12 | The authenticator secret is encrypted with a key kept in `server/data/server.key` | A copy of the database alone is not enough. **Without this file nobody with an app can sign in: include it in backups** | `keys.py` |
| 2.13 | The sign-in log keeps the IP address | Needed to investigate; it is personal data, so its retention is a legal question | `authlog.py` |

Known limit: for a customer without the app, the password reset and the approval both go to the same mailbox. Whoever controls
the mailbox controls the account. The authenticator app closes this.

## S1: PostgreSQL

| # | Decision | Why | To change it |
|---|---|---|---|
| S1.1 | Four database roles. `ontagio_super` only starts, backs up and restores; `ontagio_owner` only changes the schema; `ontagio_app` works for one company; `ontagio_login` does the sign-in | Sign-in must find a person before the company is known. With its own role it needs no exception for the app, and it cannot read tickets, cases or events | `migrations/0001_first.sql`, `pg.py` |
| S1.2 | The app role cannot read passwords, app secrets, sessions or the sign-in log | It never needs them | same |
| S1.3 | Records hold the number of a person, never the name or e-mail. The page looks the name up | A person can be erased later without touching a record | `db.audit` |
| S1.4 | UPDATE, DELETE and TRUNCATE on the records are refused twice: no right, and a trigger that also stops the owner and the superuser from doing it by mistake | One slip should not be enough. Somebody with the superuser's password can still switch triggers off; `check-log` finds changes in the sign-in log | `append_only()` |
| S1.5 | Every step of a breach case is kept word for word in `incident_history` and shown in the case | It is the proof of what was known when (Art. 33(5)) | `cases._history` |
| S1.6 | The cluster listens on 127.0.0.1 only, without socket files; every connection needs a password; its log leaves out values | Other users of the machine must not get in, and e-mail addresses should not end up in a log file | `Cluster.create` |
| S1.7 | It stops with the last Ontagio program, and `./run.sh stop` stops only processes recorded by this folder, after checking that the number still means the same process | The owner asked for a clean end and no broad kills | `stop()` |
| S1.8 | Restore fills a new database first and then swaps the names; the one before is kept as `ontagio_before_<time>` | A bad backup must not cost the good data. Old ones have to be removed by hand | `Cluster.restore` |
| S1.8b | A restore ends all sessions, remembered browsers, links, setup codes and keys for an AI, and writes that to both logs. What else was withdrawn since the backup is printed as numbers, to be repeated by hand | A backup makes old access valid again. Only a person knows which state is right: after a break-in the newer one may be the attacker's | `restore.py` |
| S1.9 | The import leaves out sessions, sign-ins in progress and e-mail links: everybody signs in again. Log lines by an address that no longer belongs to anybody become "unknown" | They live for minutes or hours; the old file keeps everything | `sqlite_import.py` |
| S1.10 | Demo data is made again at every start | Nothing in it is worth keeping | `fresh_demo` |
| S1.11 | Wrong passwords count per address (8 in 10 minutes; an IPv6 /64 is one address), per IPv6 /48 (24) and, much higher, per account (100). There is no separate counter for e-mail and address together: the one per address has the same limit and always comes first | A stranger who knows only the e-mail must not lock out its owner. **What remains:** somebody with very many addresses can still reach the 100 and block an account for as long as it goes on. A customer gets in with a remembered browser; staff have none | `login()`, `NET_LIMIT`, `ACCOUNT_LIMIT` |
| S1.12 | A browser remembered for the account has its own counter (8) and is not stopped by the other limits, nor by guessed codes | It has already been approved, and it still needs the password | `login()` |
| S1.13 | Password-reset messages: 3 per account and hour, counted apart from the 10 others | Anybody can ask for them | `RESETS_PER_HOUR` |
| S1.14 | At most 30 wrong second factors per account and day, besides 10 in ten minutes. Reaching it opens one high ticket a day, `second_factor_guessing`. The count starts again with `reset-2fa`, `reset-password` and a password change; after a reset by e-mail only without an app. With an app a change does it once a day, or somebody with an open session and the password could change it again and again for new guesses | Whoever gets there has the right password. The owner can be stopped for a day in a new browser; that is better than an open door | `FAILS_PER_DAY` |
| S1.15 | The note of a wrong password is written after the answer; the counters in memory count before it | Known and unknown addresses must take the same time. A crash in that moment can lose the note, not a normal stop | `_login_failed` |
| S1.16 | The counters are in memory (at most 50000 keys, the oldest go first) and start again with the server | Simple and fast; wrong codes are counted in the database | `auth.Throttle` |
| S1.17 | `server.key` is made only for a database without users and log lines. If it is missing or does not fit (authenticator secrets; without any, the line that begins the log), the server, the local commands and a restore stop and change nothing. `check-log` still runs, to name the line. A key lost for good: `new-key`, which asks for a typed sentence, removes all apps and begins the log's chain again; `restore --key-lost` for a backup without its key | A new key would silently lock out everybody with an app and make the log unreadable as proof | `server_key()` |
| S1.18 | The import checks the old sign-in log first and refuses a changed one. `--accept-broken-log` copies it all the same, and the new log says so. Every import is a line in the new log | The new chain would otherwise make an old change look genuine | `sqlite_import.run` |
| S1.19 | References to users are not tied to the company (`user_id` → `users(id)`) | Ontagio's own staff act in the records of many companies and belong to none of them. The app role could therefore write the number of a stranger into its own records, and learn that a number exists, nothing else | composite keys, if staff ever get an account per company |
| S1.20 | Row security is there for a forgotten filter in our own code. **It does not stop somebody who can run any SQL as `ontagio_app`**: that person can set `app.org_id` | PostgreSQL has no secret the app role could not set itself. Against injection the queries use parameters only | one role per company |
| S1.21 | Programs and connections accept only SCRAM | Another program on our port must never be handed a password in clear text | `Cluster.args`, `Cluster.run` |

Order of the locks: person (`FOR NO KEY UPDATE`), then sign-ins, links and devices, then 7004 (e-mail change), then 7003 (sign-in log), last.
Never `FOR UPDATE` on `users` or `orgs`: every record refers to them. The company lock 7002 is never asked for while holding one of these;
S2 takes it before all of them.

## S2: inviting, deactivating and erasing

| # | Decision | Why | To change it |
|---|---|---|---|
| S2.1 | Deactivating sets a date. In the same transaction the sessions, remembered devices, sign-ins in progress, codes, mail links, app secret, recovery codes and setup code are deleted, AI keys end, waiting response requests become "withdrawn", and waiting alerts and a Telegram code are cancelled | Nothing from before may open the door; every record stays under the same number | `_end()` in `people.py`, `stop_waiting()` in `0012_leaving.sql` |
| S2.2 | **A linked Telegram chat is unlinked when the person who made its code is deactivated** | It is a private chat: somebody who left would go on reading the alerts. The company must link another chat | same |
| S2.3 | The sign-in role gets no rights to alerts, AI settings or responses, only to one function that stops what waits in one company | It keeps the separation of S1.1 and still needs only one transaction | `0012_leaving.sql` |
| S2.4 | There is no reactivation, for people or companies. Somebody who comes back gets a new account and a new number | Out of scope; the app and codes are gone anyway. A company that comes back also needs another name today | a new function |
| S2.5 | The last active admin of Ontagio and the last active `customer` of a company cannot be deactivated. An invitation that was not accepted does not count. The company as a whole can be | Nobody should be locked out by accident | `LAST` |
| S2.6 | Erasing is a second step, only after deactivation, only by Ontagio's admin or the local command, with a typed sentence that the function itself checks. The database refuses any later change of that row | It cannot be undone | `erase_user()`, `0002_people.sql` |
| S2.7 | The e-mail becomes `deleted-<number>`, the name "Deleted user"; the console shows "Deleted user (12)" | It has no @, so nobody can register or sign in with it. With the number, two erased people can still be told apart in an approval | `erase_user()`, `whoText()` in `app.js` |
| S2.8 | A new colleague gets a link for 24 hours and chooses the password. Until then the account gets no alerts and is no second approver. After 24 hours "I forgot my password" does the same, up to 7 days after the invitation. Then the invitation ends by itself, as a deactivation by "rules", and the address is free again | Nobody else ever knows the password, and a mistyped address gets nothing. The message names neither the company nor the inviter: that text could be misused to deceive strangers | `invite()`, `end_invitations()`, column `joined_at`, `OPEN_SECONDS` in `signin.py` |
| S2.9 | 20 invitations per company and day; refused ones count. "This e-mail cannot be used" does tell that an address has an account somewhere | The list of people would show it in any case; the limit, the password and the log make trying many addresses useless | `people.invitations_per_day` |
| S2.10 | Only role `customer` sees and manages people. **A `viewer` can now change nothing of the company** (tickets, cases, agents, settings), only the own password, devices and board | Until now viewers could; with viewers made in the console that had to end | `VIEWER` in `app.py` |
| S2.11 | **Every change by a signed-in person goes through `db.acting()`:** it takes the company's lock, the same as a deactivation, and only then looks again whether person and company are active and the role allows it. If not: "signed out", and nothing is written. Routes of the sign-in role check in their own transaction (`still()`, `locked_user()`, `_may()`). The body is read before the session is checked; agents and AI keys are checked again after it | The session is checked in one transaction and the change is made in a later one. A request that waited in between acted after the deactivation | `acting()` in `db.py`. `test_acting.py` fails when a new changing route is not listed there with a test or a reason |
| S2.12 | Password and app code are checked in a transaction that ends before the deactivation begins; who acts is checked again under the company's lock | A used code writes to the sign-in log, and after that nothing may be locked | `confirmed()`, `_may()` |
| S2.13 | Ending a company also ends its reminders of the 72 hours. The command says so, and shows before the typed sentence how many breach cases are not finished and how much of the 72 hours the oldest has left | Alerts must stop, but the clock of Art. 33 does not. **Finish those cases first** | `deactivate_org()`, function `cases_left()` in the database: one number and one time, no right to the cases |
| S2.14 | A response request that needed a second person when it was made keeps needing one, also if that person is deactivated afterwards. It can still be refused or left to expire | Otherwise somebody deactivates the only colleague who could say no and approves the own request | column `responses.needs_second`, which the console cannot change |
| S2.15 | Events of a deactivated company are still deleted after 30 days. Nothing else of it changes: no new tickets, no closing, no alerts | They hold IP addresses, and the order to keep names tickets, cases and the log, not raw events | `tick()` in `rules.py` |
| S2.16 | **One busy company cannot stop the others.** In the sign-in role only ONE connection at a time waits for a company's lock, for at most 3 seconds (a deactivation: 8), and each company has one place in the line for it, and one more for deactivations, so that invitations cannot stand before them. Behind that place each person has only one request at a time, so nobody can fill it alone, and one company never has more than two in the common line, however many of its people ask. A deactivation of a number that does not exist, or is already deactivated, is refused before that. In the console's role a company has at most 3 of the 6 connections. The turn is taken before the connection. Whoever waits too long gets "busy, nothing was done"; an agent keeps its events and sends them again; the clean-up skips that company until the next round | An agent's big message holds its company's lock for seconds. Four invitations of that company then held all connections over which everybody's session is checked | `Turns`, `tenant()`, `company_door()` in `db.py`; `test_turns.py` |
| S2.17 | A second `tenant()` of the same company inside an open one is an error, always | Three such requests would wait for each other | `tenant()` in `db.py` |
| S2.18 | **An agent cannot protect a person from being deactivated.** One message at a time per company; another one waits at most 8 seconds and then gets 503, and the agent keeps its events. A message is stored in parts of 100 events, each a transaction of its own that asks again whether agent and company are active | Somebody with an agent key and four big messages running could not be deactivated: up to three stood in line for the lock with 2 to 3 seconds each | `take()`, `PART` in `ingest.py`; `messages` in `db.py` |
| S2.19 | The tickets "somebody denied a sign-in" and "somebody guesses codes" are opened in the background. The answer comes as soon as the denial itself is saved. A busy company is tried again for about 6 minutes, and once more when the program stops | The denial was saved, then the ticket failed with "busy" and nobody ever saw one | `ticket()`, `close()`, `TICKET_GAPS` in `signin.py`. If it cannot be opened, or a stop cuts it off, a line in the program's log names company and ticket, never the person; after a crash there is not even that. The sign-in log always has the event |
| S2.20 | After the password and before the app or recovery code, the company's lock is asked for once and given back | "Busy" used up a code, and a recovery code exists only once. In the short time after that look it can still happen; the text on the page says so. A decision on a response already asks before (its first check), and payments do not need this lock | `confirmed()` in `people.py`, `proven()` in `staff.py` |
| S2.21 | **Messages of agents cannot fill the memory.** Of one company at most 12 messages are in memory (one at work, 11 waiting; unread they are small, and a company with a dozen servers must not hear "busy" when all send at once), of all companies together 60; the next one gets 503 before its body is read, and the agent keeps its events. A body has 15 seconds to arrive. It is parsed only when its turn has come, and only version, events and snapshot are kept | Parsed, 512 KiB can take 23 MiB. 40 such messages with one key took 500 MiB while they waited | `bodies`, `all_bodies` in `db.py`; `/ingest` in `app.py`; `read()`, `BODY_SECONDS` in `ingest.py` |

**What erasing empties:** `users` name, e-mail, password, board layout, language, app and setup codes; `mcp_tokens.name`; `orgs.dpo` if it holds the
person's e-mail or full name (then a new contact must be entered). `mail_links.data`, `devices`, `challenges`, `sessions` and `recovery_codes` were
deleted at the deactivation, like the Telegram chat. The local command also removes saved messages to that address in `server/data/mail/`.

**What stays, and why** (found by going through every column of every table):

| Where | What | Why it stays |
|---|---|---|
| `users` id, company, role, dates; the number in all records | A number without a name | The records would lose their meaning |
| `auth_log.ip` and `details` (browser, device) | IP address of sign-ins | Append-only and chained: changing one line breaks the proof for all later ones |
| `incidents.fields`, `dismiss_reason`; `incident_history.fields`, `note` | Free text typed into breach cases; it can name anybody | Documentation under Art. 33(5); the history cannot be changed. A person has to read an open case and correct it |
| `responses.params`, `preview` | Account names of the client's servers, IP addresses | An approval is tied to them word for word (hash) |
| `agents.name`, `platform`, `snapshot`; `agent.add` in `audit.details`; `tickets.data` with the names in it | Names of servers and services, chosen by the company | They name machines. A server called `laptop-marta` stays |
| `events.src_ip`, `tickets.data`, `tickets.dedupe` | Addresses of visitors and attackers | Not known to belong to that person; events go after 30 days |
| `orgs.name`, `slug`; `orgs.dpo` when only a first name or a phone number fits | The company's own data | For a self-employed person it can be their name: edit it in the settings |
| `ticket_comments.text` | What Ontagio's staff wrote on a ticket; it can name anybody | Append-only, the company has read it. The page asks to write no names |
| `staff_assignments` | Numbers of colleagues, and when they could look | The company must be able to know who could see its data |
| `server/data/mail/`, only when no mail account is set | Saved messages to an EARLIER address of the person | Ontagio does not keep earlier addresses anywhere, so it cannot find them. Delete the folder by hand if the person had changed the e-mail |
| Backups, the databases `ontagio_before_<time>`, old SQLite files, exported PDFs, the mail provider | Everything from before | Outside the program. **After restoring an older backup, deactivate and erase again**; the restore command says so and lists the numbers |

**Open legal questions: how long to keep.** Nothing below has a period yet, except events. To be decided with a lawyer or the data protection officer:
- tickets, breach cases and their history, response requests (Art. 33(5) names no period; think of the limitation periods for sanctions)
- `audit`, and the sign-in log with its IP addresses
- calls and keys of the customer's AI, the list of alerts, AI questions
- the numbers of deactivated people who never asked for erasure: after how long do we erase by ourselves?
- all data of a deactivated company, and who decides (contract, Art. 28(3)(g): return or delete). Only its events go, after 30 days
- name and address of somebody who never accepted an invitation: today they stay, like those of any deactivated person, until somebody erases them
- backups: 14 nightly ones stay, those made by hand for ever
- whether an erasure may be refused or limited for records needed for legal claims (Art. 17(3))

What `acting()` does not look at is the session itself. If somebody signs out, signs out everywhere, or changes or resets the password, a request that
passed the session check before that can still finish: at most the time it waits for its turn, a connection and the lock (up to 15 s each for the first two). It is still the act of an
active person with a session that was good when it was sent. If the reason was a stolen session, look at the log for that minute. To close this
too, the console's database role would need to see sessions, which S1.1 does not want.

**For another program with its own connections (staff app, S10):** run `deactivate_user`, `erase_user` and `deactivate_org` inside
`db.company_door(org)` or `door.work(company=org)`, never in plain `door()`; add `who=` (the number of the person who asks), and `ending=True` for a deactivation. For a user number ask `people.org_of()` first, in a short `door()` of its own.
`Refused("busy", 503)` means: nothing was done, try again; only a code typed in the same request may be used up. The turns count inside one program; each program has its own pool, so that is enough.
The local commands use plain `door()` and wait as long as it takes.

**What parts mean for a message:** the snapshot is stored with the first one, the last sign of life with each. If it ends in the middle (revoked, busy, the server stops),
the earlier parts stay. Sent again, their events are known by their number and count in no ticket twice; the end result is the same as in one piece. The rules
see the events in the order of their times, as before. Between two parts a person can close a ticket; the rest of the message may then open a new one, as a second message would.
One program that sends big messages without a pause makes the other agents of the SAME company wait, or takes all 12 places; they keep their events. Revoke its key.

**The most memory that messages can take:** about 130 MiB, calculated from measured sizes. 60 bodies of 512 KiB, twice while they arrive (60 MiB); one message being parsed,
never two at the same moment (23 MiB); and of up to 60 companies the cleaned events of one message each (0.7 MiB each). The small network buffers of open connections come on top.
With more than 60 messages at the same moment some agents get 503 and try again in their next round (15 seconds): raise `all_bodies` when there are that many.

Known limit: five companies that each keep 12 slow messages open hold all 60 places, and then the agents of everybody get 503 until they stop. The agents keep their events,
signing in and the pages are not affected. The program's log then says, at most once a minute, which companies hold the most places (numbers only): revoke those keys.

**No `MemoryMax` or `MemoryHigh` in `ontagio.service`:** PostgreSQL runs in the same unit. At a hard limit the kernel may kill one of its processes, and then PostgreSQL ends all
connections and recovers; its file cache counts too. `MemoryHigh` slows down everything in the unit, also a transaction that holds a lock. The program limits itself instead,
and 4 GB (`docs/deploy.md`) leave room. For a real limit PostgreSQL would first need a unit of its own.

Known limits: while one company is very busy, its own people may read "busy" when they invite or deactivate somebody; several colleagues who ask for deactivations at the same time stand one behind the other. With several very busy companies at once
an invitation or deactivation can wait up to 20 seconds in line and then also get "busy"; signing in is not affected.
A message that was already being sent at that moment still arrives; its link is dead. If somebody else typed the Telegram code for the
person who left, Ontagio cannot know it: unlink the chat by hand. Counters of wrong passwords in memory hold the e-mail address until they are replaced or the server restarts.

## S4: alerts and the mail account

| # | Decision | Why | To change it |
|---|---|---|---|
| S4.1 | Everything is off: no mail account, no bot, no operator address, and each company switches its own alerts on | Nothing may leave before the owner has contracts and accounts | `docs/alerts.md` |
| S4.2 | E-mail alerts go to every active account of the company, and to no other address. A company cannot add addresses or choose people | An address typed by hand could be wrong or belong to somebody outside | `address_to()` in `alerts.py` |
| S4.3 | One Telegram chat per company, private chats only, no groups | In a group, people who left the company or were never in it could read along | `heard()` |
| S4.4 | The code to link a chat holds the number of the company and 16 random characters; 10 minutes, once, 5 per hour and company; 5 wrong ones silence a chat for 10 minutes. Wrong codes get no answer | The bot finds the company without a right to look into others; strangers learn nothing | `CODE`, `link_code()` |
| S4.5 | Ontagio asks Telegram for new messages only for 10 minutes after a code was made or after a start. It looks for a code and keeps nothing else | It should not read what strangers write to the bot; and no public entrance is needed. Price: linking takes up to 30 seconds | `listen_until` |
| S4.6 | The number of the chat is stored encrypted with `server.key` and deleted when the chat is unlinked | It is personal data. After `new-key` it cannot be read any more: the chat is unlinked by itself and must be linked again | `seal` in `heard()`, `take()` |
| S4.7 | Titles name no product or service: "many failed sign-in attempts", not "SIP brute force on Asterisk" | The title would tell an outsider what runs there | `TITLES` |
| S4.8 | 20 alerts per company and hour: at most 14 tickets, one "N more", the rest kept free for the 72 h clock. Each goes to every receiver | A flood of tickets must not hide a deadline | `PER_HOUR`, `FOR_CASES` |
| S4.9 | What exists when alerts are switched on, or when lower severities are chosen, is not sent | Nobody wants a hundred old alerts at once | `start_from_here()` |
| S4.10 | After a pause only the latest reminder of a case is sent, not all that were missed | Three messages with the same time left help nobody | `mark_of()` |
| S4.11 | At least once: a message is marked after it is sent. If the program ends exactly between the two, it comes twice. After 7 failed tries (about 17 hours) it is given up and the page says so | Twice is better than never | `take()`, `GAPS` |
| S4.12 | Sign-in messages are tried again for up to 8 minutes and only in memory; after a restart the person asks for a new one | Their link lives 10 minutes | `GAPS`, `USEFUL` in `mail.py` |
| S4.13 | Mail only with TLS 1.2 or newer and a checked certificate; no setting switches this off | A sign-in link in clear text is an open door | `SmtpMailer` |
| S4.14 | Logs and the page show a fixed word for an error, never the answer of the other side | It may repeat an address, and the address of Telegram's API holds the token | `Failed` |
| S4.15 | The operator hears of two things: a failed backup and a restart by the health check, each at most once an hour | A command without free text cannot leak anything | `OPERATOR` |
| S4.16 | Rows about alerts are never deleted | They prevent a second alert for the same ticket; they hold no address or text | a later clean-up job |

**Legal note** (to be checked by the data protection officer, this is not legal advice). The mail provider is a processor: contract (Art. 28
GDPR), in the EU. **Telegram is an outside company outside the EU and gives no such contract for bots.** Each company decides
for itself to link a chat, and the page says so beforehand. Telegram learns the chat and its owner, the time, a ticket number,
a severity, a general title and the hours left: that this company has a possible breach is itself confidential. Companies that must
not share that should use e-mail only. The privacy notice and the contract with each client should name both ways. An alert
is a help and not a guarantee: the 72 hours of Art. 33 run whether it arrives or not.

Known limits: nothing was sent to a real provider or to the real Telegram. A backup that never starts raises no alert. After an old
backup is restored, alerts that were waiting in it may be sent again.

## S8: WireGuard (templates only)

| # | Decision | Why | To change it |
|---|---|---|---|
| 8.1 | The tunnel is optional and only templates exist; none has been run | HTTPS and the agent token already protect the path; this laptop's network must not change | `deploy/wireguard/README.md` |
| 8.2 | Ingest through the tunnel has its own port (8443); the console stays on public 443 | A firewall cannot separate `/ingest` from the console on the same port | `firewall.nft.example` and the proxy |
| 8.3 | Private keys are made and stay on their own machine; `render.py` reads only the key files that side needs, and makes none | One stolen machine must not reveal the others' keys | `render.py` |
| 8.4 | The server's own tunnel address has the network mask (/24); every AllowedIPs is /32 | A new client can be loaded without a new route or breaking other tunnels | `server_conf()` |
| 8.5 | Clients are kept apart twice: AllowedIPs on the client, and a drop rule on the server | A client can change its own file, and Docker turns forwarding on | `firewall.nft.example` |
| 8.6 | Key renewal is by hand. **The automatic renewal in the design is not built** | One address can belong to only one key, so an overlap needs a second address | README, "Renew" |
| 8.7 | IPv4 only inside the tunnel | Simpler to check; the public endpoint may be IPv6 | `check_address()` |

Known limits: while a tunnel is changed the agent keeps up to 4500 events and the rest waits in the logs. Renewing the server's own key has no overlap.

## S7: Wazuh intake

| # | Decision | Why | To change it |
|---|---|---|---|
| 7.1 | Wazuh is pinned to 4.14.12, not 5.0 | 5.0 has another rule format; this intake reads the 4.x `alerts.json` | image tag in `deploy/wazuh/docker-compose.yml`, `translate()` |
| 7.2 | Only the Wazuh manager, without indexer and dashboard | Ontagio needs only the alert file; the full set needs 8 GB of memory | the official `single-node` files |
| 7.3 | Machine names are not sent unless `send_agent_names` is true. Without names, "service is back" is not sent either | Fewer data leave; without a name, one machine would close the ticket of another | `wazuh.json` |
| 7.4 | Alerts without a translation are counted on the Wazuh server and never sent | No unknown text can leave | `TABLE` in `deploy/wazuh/ontagio_wazuh.py` |
| 7.5 | PAM and general syslog sign-in alerts are left out | sshd reports the same sign-in; it would count twice | `IGNORED` |
| 7.6 | A visitor's address is sent only for sign-in events | It is personal data and not needed elsewhere | `WITH_ADDRESS` |
| 7.7 | Ports open only on this machine or the VPN address; the management API only on this machine; no default passwords | New Wazuh agents can register without a password | `.env` |
| 7.8 | PostgreSQL "terminating connection" (rule 50520) is an error, not "service down" | It can also appear when a single connection is ended | `TABLE` |

Known limit: Wazuh was not run. The mapping was checked against the official 4.14.12 rules and invented alerts.

## S12: deployment files (never run on a real server)

| # | Decision | Why | To change it |
|---|---|---|---|
| 12.1 | Scripts work only where `/etc/ontagio-server/target` equals that machine's `/etc/machine-id`; the owner makes it by hand | They can never act on the laptop by accident | `require_target()` in `lib.sh` |
| 12.2 | Ubuntu 24.04 LTS, Intel/AMD, 4 GB | Same system and PostgreSQL 16 as the tests | `docs/deploy.md`, step 1 |
| 12.3 | An update stops Ontagio before the backup (about a minute off) | The backup is then complete, and going back loses nothing | `update.sh` |
| 12.4 | If an update fails, the earlier release returns by itself; if the new one had changed the database, the backup from a minute before is also restored | The old release refuses a newer database; the changed one is kept under another name | `go_back()` |
| 12.5 | `rollback.sh` restores a database only with `--restore-database FILE` | Later tickets and breach decisions would be missing | `rollback.sh` |
| 12.6 | Nightly backups go to `backups/daily`, and only those are pruned (14 stay) | Backups by hand or before updates are never deleted | `KEEP` in `backup.sh` |
| 12.7 | An encrypted copy off the server is built but off | The server cannot read its own copies; needs an account | `/etc/ontagio-server/offsite.env` |
| 12.8 | Caddy: `admin off`, no HTTP/3, no access log, listed paths only | Local programs cannot change the proxy; UDP 443 stays closed. Use restart, not reload | `Caddyfile` |
| 12.9 | nftables with its own table; a trial undoes itself after 3 minutes unless kept | A mistake cannot lock the owner out | `firewall.sh` |
| 12.10 | 5 failed checks in a row restart Ontagio; skipped during deployments and backups | It must not fight an update | `LIMIT` in `health.sh` |
| 12.11 | Caddy comes from its own package source | The worker judged Ubuntu's version too old; not looked up | `docs/deploy.md`, step 4 |
| 12.12 | `MemoryDenyWriteExecute` is left out of the unit | PostgreSQL's JIT needs it | `ontagio.service` |

## S12b: deployment files, second part (never run on a real server)

| # | Decision | Why | To change it |
|---|---|---|---|
| 12b.1 | Python packages are installed only with the exact versions and hashes of `requirements.txt`; pytest is in its own file and never reaches a server | A changed file on pypi.org must not get in | `docs/dependencies.md`, "How to do it again" |
| 12b.2 | One file for Python 3.11 and 3.12, Intel/AMD and Arm | The four results were the same, line by line | compile again when a package differs |
| 12b.3 | `install.sh` wants `PUBLIC_ADDRESSES`, filled in by hand, and writes them as `response.own_addresses` | Guessing could be wrong (tunnel, private network), and looking it up would ask an outside service | `server.env`; later the settings file |
| 12b.4 | The agent runs as its own user without login. Its settings with the key and its state are in `/var/lib/ontagio-agent`, 0700 and 0600 | The program looks for its state beside the settings, so nothing has to be added to the file from the console | `agent/linux/` |
| 12b.5 | Which logs the agent may read is decided by groups. For the journal that is the whole journal | Linux has no smaller right without root | `make_user()` in `agent/install.sh` |
| 12b.6 | The agent gets no right to see the names of other users' programs, so a port arrives without its program | That right would be close to root | not advised |
| 12b.7 | The WireGuard listener is settled: `deploy/server/wireguard/ingest.caddy`. Caddy 2.11.9 accepts it together with our `Caddyfile`; no certificate was ever asked for it | It is still optional | `docs/deploy.md`, "Optional: WireGuard" |
| 12b.8 | PostgreSQL must be 16.16 or newer; checked by hand once a month | Before that, row security had a hole (CVE-2026-120154) | `docs/deploy.md`, step 14 |
| 12b.9 | Secrets of the server stay in the settings file, not in environment variables | The services get no variables; one place is easier to protect | the units in `deploy/server/systemd/` |
| 12b.10 | The agent reads at most 5000 lines in a round and never more than its queue has room for, divided among the logs (also bytes and time), each round beginning with another one, so that a flood in one hides no other; with a backlog the next round comes after 1 second. A log that cannot be read three times in a row is reported as `service.down` of `log: NAME` | Reading everything at once took too long, so nothing arrived and the console showed the agent as active. The message format did not have to change | `MAX_LINES`, `watch()` in `ontagio_agent.py` |

Known limits: neither the agent's units nor the server's have run under systemd; `systemd-analyze` only read them. The sandbox may
refuse something. `web/world.json` is from Natural Earth (`docs/dependencies.md`).

## S5: AI triage (replaced in phase 2 by the agents: part "Phase 2" below)

Off until three things are true: `triage.enabled` in the settings file, a key (there as `triage.api_key` or in the variable `ONTAGIO_AI_KEY`),
and a customer user of that company has switched it on. **The real API has never been called; everything was tested with an invented server.**

| # | Decision | Why | To change it |
|---|---|---|---|
| 5.1 | Model `claude-haiku-5-5`, 0.10 USD per million tokens in and 0.50 out, checked in the Claude docs on 2026-12-25 | The cheapest current Claude model, and made for sorting | `model`, `input_price`, `output_price`, `price_checked` in group `triage`. Whole millionths of a dollar. Always change model and prices together. If the Anthropic workspace is fixed to the USA, set prices 10% higher |
| 5.2 | A direct HTTPS call with aiohttp, no SDK | One small request; no new dependency. No redirects, no proxy variables, no second try | `Triage.call()` |
| 5.3 | Sent: rule, severity, number of events, minutes, kind of service, part of the day (local time). The service name is mapped to a fixed list, otherwise "other" | No text from a client's server can reach the model, so nobody can give it orders | `facts()`, `SERVICES` |
| 5.4 | The answer has only fixed words, **no free text** | Nothing to misuse, and the page shows it in both languages | `SCHEMA`, `REASONS` |
| 5.5 | "Raise" is done at once and recorded with "AI"; "looks harmless" is only shown | More caution is allowed without a person, less is not. A raised ticket is no longer closed by the rules after 24 quiet hours: a person must close it | `RAISE` |
| 5.6 | The database refuses, in a transaction marked `app.part = 'ai'`, everything except raising a ticket's stage | A mistake in the program must not close a ticket or touch a case. It is a guard against mistakes, not against somebody who controls the program: that would need a database role of its own | `ai_limits()` in `0005_ai_triage.sql` |
| 5.7 | Limits per calendar month (UTC): 5 USD for the installation, 1 USD per company | Small and safe; one question costs well under 0.001 USD | `month_cap`, `org_month_cap` |
| 5.8 | The highest possible cost is reserved before the call. It is given back only if the real use is known, or after a 4xx answer or when no connection was made | Rather count too much than too little | `reserve()`, `call()` |
| 5.9 | One question per ticket and state, also when it failed; again at 10 times more events. Not after a person marked it as risk | Cost, and no hammering during a fault | `AGAIN` |
| 5.10 | 3 failures in a row pause all questions for 1 minute, then 2, 4 ... up to 1 hour. A refused key or "too many requests" pauses at once. The pause is forgotten at a restart | Simple; the spending limit still holds | `FAILURES`, `PAUSE` |
| 5.11 | Only role `customer` can switch it on or off, not `viewer` and not Ontagio's staff. If it is switched off while a question is on its way, the answer is thrown away | It is the company's own decision about its data | `switch()` |
| 5.12 | Switching on also asks about the L1 tickets that are open at that moment; the page says so | Otherwise nothing would be seen for days | `reserve()` |
| 5.13 | The demo invents the answer, marks it SIMULATED and never opens a connection. There too it starts switched off | It shows the real way in | `ask()` |

**Open legal points, before the first real company switches it on:**
- A data processing agreement with Anthropic must be accepted and kept.
- International transfer: on 2026-12-25 Anthropic's own API offered storage only in the USA and processing only "global" or "USA", not EU-only. The basis for the transfer has to be checked.
- Anthropic must be listed as a (sub)processor in Ontagio's contract and privacy texts, and customers told before.
- How long Anthropic keeps requests must be checked and written into the explanation on the settings page.
- Whether these facts are personal data at all: they name nobody, but together with a company and a time they might. We treat them as if they were.

Known limits: how good the suggestions are is unknown. Only `service_errors` and `disk_high` open L1 tickets today, so the AI sees only those.

## S6: MCP server for the customer's AI

What it shows, the limits and how to connect: `docs/mcp.md`.

| # | Decision | Why | To change it |
|---|---|---|---|
| 6.1 | Speaks revision 2026-07-28 and also 2025-11-25 and 2025-06-18. Not 2025-03-26 | The current revision removed `initialize`, `ping` and sessions, but many programs still use the older ones. 2025-03-26 would need batches | `MODERN`, `LEGACY` in `mcp.py` |
| 6.2 | A key made in the console, not OAuth | OAuth needs an authorization server of our own. The price: programs that accept only OAuth cannot connect | `owner()` |
| 6.3 | A key is tied to the person who made it. Every place that calls `signin.forget` ends it: new password, new e-mail, app switched on, off or reset | Whoever cleans up an account expects that nothing old still works | the last line of `forget()` |
| 6.4 | A `viewer` can neither make nor revoke keys | Sending company data to an outside AI is a decision, not a look | `may_decide()` |
| 6.5 | Left out: e-mails, names of people, IP addresses, the DPO contact, the company's name, the sign-in log, who did each step, and all text typed into a case. Only which fields are filled in | The data goes to another company (the AI's). An AI needs none of it to say what is urgent | `_ticket()`, `_case()` |
| 6.6 | Names of agents, services and processes do leave: 60 characters, no invisible characters, and anything that looks like an e-mail, an IP address or an Ontagio key becomes `[hidden]` | Without them a ticket cannot be understood. An attacker may choose some of them, so they could carry instructions to the AI | `outside()` |
| 6.7 | Tools run in a READ ONLY transaction, 5 s at most | A mistake in a tool cannot write; PostgreSQL refuses | `call()` |
| 6.8 | Calls have their own append-only table, `mcp_calls`, not `audit`. Making and revoking a key is in `audit` | An AI makes many calls; they would push what people did off the activity log | `0006_mcp.sql` |
| 6.9 | The call is recorded before the answer leaves; without a record there is no answer. Arguments are not recorded | The record must be complete, and an argument could hold personal data | `call()`, `record()` |
| 6.10 | 60 requests per key and minute; 20 refused keys per address and minute, then that address waits up to a minute, also with a good key | The wait is short because several customers can share the address of one AI provider | `per_minute` in the settings, `WRONG` |
| 6.11 | Requests with an `Origin` other than Ontagio's own address get 403 | The specification asks for it (DNS rebinding) | `mcp.origins` in the settings |

Known limits: the counters live in memory and start again with the program. `mcp_calls` is never pruned: one key in constant use at the
limit writes 86,400 rows a day. The filter in 6.6 knows shapes, not people: a server called `laptop-marta` is sent as it is.

## S9: response console (dry-run only)

| # | Decision | Why | To change it |
|---|---|---|---|
| 9.1 | Nothing is ever carried out. There is no state "executed" in the database, and the agent has no way to receive an order | Order of the owner; see the list below | not by a setting |
| 9.2 | Five fixed actions: block an address, end a user's sessions, restart a service, isolate a server, rotate a key. No free command | Free text cannot be checked | `CATALOGUE` in `response.py` and the CHECK in migration 0009 |
| 9.3 | Only role `customer` asks and approves. A viewer only looks; staff accounts cannot act for a company | Staff access is S10 and needs its own rules | `MAY` |
| 9.4 | With more than one such active account when it is asked for or when it is decided, another person must approve (S2.14). With one, the same person may, and it is marked. Taking back one's own request is always allowed | Four eyes where there are four | `check()` |
| 9.5 | Approving and refusing both need the password, and the app code if it is on | One separate step for every decision | `decision()` |
| 9.6 | An approval names the hash of the request. The preview is also built again: if the server, its services or its SSH port changed, a new request is needed | The person approves what they read, not something else | `fingerprint()`, `check()` |
| 9.7 | A request lives 30 minutes; at most 20 wait at once per company | Old requests describe an old situation | `response.minutes` in the settings, `MAX_WAITING` |
| 9.8 | Refused for blocking: loopback, private and VPN networks, Ontagio's own address, the address the person is using now, anything that is not one public address | Each would lock somebody out | `clean()` |
| 9.9 | Ontagio's own name is not looked up (that is a network call). **On a real server fill in `response.own_addresses`**; until then the preview tells the person to check | Without it Ontagio does not know its address | settings file |
| 9.10 | A service whose reported name has unusual characters is refused, not quoted | A name is chosen on the client's server and could be hostile | `_SERVICE` |
| 9.11 | Names never appear in the commands, only checked parameters; every word is quoted | A copied line must not become another command | `_cmd()`, `_printable()` |
| 9.12 | Isolation starts with a command that undoes it after 15 minutes, and keeps SSH from one address | A mistake must not lock the owner out | `preview()` |
| 9.13 | The audit has only the kind of action, not the address or account; those are in `responses`. An account name of the client's server can be personal data, and it stays there | Records hold numbers of persons, not names | `_note()` |

Known limits: the manual commands were checked as text only, never run on a server; they expect a Linux with systemd and nftables.
A wrong password is counted in memory (like the rest of the sign-in), so a restart of Ontagio forgets the count.

### Before anything may really be executed

None of this exists. All of it is needed, and it is a new project with its own review:

1. **Signed commands.** Each order signed with a key that is not on the web server, for one agent, with a number used once and a short life. The agent checks it itself.
2. **A list on the agent.** The owner of the server writes there which actions, services and addresses are allowed; empty by default. The agent takes an action name and parameters, never a command line, and checks everything again.
3. **Least rights.** A small separate helper with only the rights of those actions. Today's agent only reads and stays that way.
4. **Separate approval.** Always a second person, who was already there some time before the request: today somebody can deactivate the only colleague FIRST, then ask and approve alone (S2.14 only covers requests that already exist). So no approving of one's own request at all, or not for 24 hours after an approver was deactivated; for each action, shown the exact text; no approval by an AI, a rule or Ontagio's staff alone. An emergency stop for the company.
5. **Way back.** Every action with an automatic undo and a time limit, a check of the result, and a report that is honest about "unknown".
6. **Records** of the order, the approval, the result and the undo, also kept on the client's server.
7. **Legal and contract basis.** A contract that names the actions, who is liable for an outage, and support hours; the data processing agreement (GDPR Art. 28) and the security measures (Art. 32) extended; insurance; for financial clients the DORA duties. A lawyer has to look at it.
8. **Tests** on throw-away servers and an outside security review of the whole path.

## S10: the app of Ontagio's own staff

How to use it: `docs/staff.md`. How to put it on a server: `docs/deploy.md`, "The staff app". Off until the owner enables it.

| # | Decision | Why | To change it |
|---|---|---|---|
| 10.1 | A program, port (8091), page, pair of cookies and SignIn of its own. The app is written in each session and sign-in in progress, and a trigger refuses a row for the wrong role | A mistake in one app must not open the other | `app` in `auth.py`, `signin.py`; `right_app()` in `0010_staff.sql` |
| 10.2 | An account of the other app is treated as an address that does not exist: same work, answer and limits. The role is asked again on every request. In the log it says `login.failed` with `app` | Nobody learns that an address belongs to the staff | `ours()` in `signin.py` |
| 10.3 | Always password and authenticator app; 30 minutes without use, 8 hours at most. The page's own refresh does not count as use | It opens the data of several companies | `SECONDS`, `IDLE_SECONDS` in `auth.py` |
| 10.4 | Database role `ontagio_staff`: a list of columns, and rows only while the transaction names a person (`app.staff_id`) who may see that company now. The program checks the same again | Two locks; a test compares the rights with a fixed list | `0010_staff.sql`, `test_staff.py` |
| 10.5 | `staff` sees assigned companies, `operator` all active ones and breach cases (read only), `admin` people and companies but no tickets | Managing accounts is no reason to read what happens in a company | `staff_companies()` |
| 10.6 | An admin may assign himself. It needs password and code and leaves a line in the company's log | With one or two people there is nobody else. It cannot be done unseen | `assign()` in `people.py` |
| 10.7 | The staff may comment, raise to L3 and close a ticket. Never say that it is a risk or a breach, and never close one about which the company said so. Nothing on cases, responses, AI, plans, keys | Those are decisions of the company. **Nothing goes to the AEPD** | `ticket_action()`; `staff_limits()` in the database |
| 10.8 | The company reads the comments, from "Ontagio" and without a name | No secret notes about a customer. A second, internal kind of note would need its own rules | `overview()` in `app.py` |
| 10.9 | Each opening is written in that company's log: one line per person, company, part and hour (`staff.view`). The overview has only numbers and is not written | The company must see that Ontagio looked; a line for each click would hide it | `looking()` in `db.py` |
| 10.10 | Each change of a ticket takes the company's lock and then, shared, that of Ontagio's own company, and asks again for person, role, assignment and company | Removing the assignment, deactivating the person or closing the company takes one of the two, so the change comes before it or not at all | `acting_for()` in `db.py` |
| 10.11 | Looking never waits for a lock, and one company gets at most 2 + 1 of the 6 connections | A busy company must not stop the others | `StaffDB` |
| 10.12 | Giving and removing access need password and code; deactivating and erasing also a typed sentence. An assignment ends and is never deleted | As in S2 | `proven()` in `staff.py` |
| 10.13 | New staff accounts, setup codes and `reset-2fa` only by command on the server | A stolen session must not make accounts | |
| 10.14 | Notices for the admin: payments that do not match, are unknown or came twice (90 days), and alerts that did not arrive (7 days). No amounts, nothing to press | Somebody must notice (11.10). The money is given back by hand at the provider | `management()` |
| 10.15 | As a service it never starts or stops PostgreSQL (`--wait-for-console`); with `./run.sh staff` it does, like the console | On the server the database is a child of the console's service | `join()` in `pg.py` |
| 10.16 | The staff app uses the console's database role for one thing: the ticket when somebody guesses a colleague's codes | One path for all tickets | `_guessing()` in `signin.py` |
| 10.17 | The company can open a breach case for a closed ticket too, whoever closed it: staff, rules or itself. The ticket stays closed, with who closed it and when; only the decision changes, and the log keeps the earlier one (`closed_as`) | Closing says nothing about personal data, and a mistake of the staff must not take the decision from the company. It is not opened again, because a newer ticket of the same kind may be open | `ticket_action()` in `cases.py` |
| 10.18 | The password of `ontagio_staff` is in a file of its own, `staff.password` in the data folder. Missing or readable by others: the next start makes a new one. A new name in the settings file needs a second thought | An earlier release refuses a settings file with a name it does not know, and could not start again after a failed update | `roles()` in `pg.py` |
| 10.19 | The page of the staff app is in `web-staff/`, outside `web/` | The console gives out everything in `web/`, and a path can be written in many ways | `OWN` in `staff.py` |

Locks: 7013 (person, for the line of an opening) is taken after no other lock. 7002 of a company comes before the shared 7002 of Ontagio's own.

Known limits:
- **Same user of the system, same settings file.** The two programs share the Linux user `ontagio`, and the staff app also uses the sign-in role, which reads password hashes and changes
  people. The separate role protects against mistakes in what the staff's pages ask; it does not protect if somebody takes over the whole process.
- **The overview leaves no line in the company's log**, although it shows how many tickets are open and how serious and, to an operator, the number of breach cases and the end of the 72 hours.
- **Three busy companies hold up the staff's changes in all others**: up to 2 seconds for each lock, then the waiting ones get "busy" or their turn. With many people waiting it can be up to 10 seconds. Looking goes on.
- The breach form is on the ticket's page, and the page lists 200 tickets, 40 of them in the column "closed". Older closed tickets have no form.
- A closed ticket gets no simulated response, also when it became a breach.
- The console shows the last 30 lines of the log. Older lines that say that Ontagio looked are in the database, but the company has no page for them.
- After removing somebody's access, what is already open on that person's screen stays there until the page is left or refreshed.
- Failed sign-ins are counted by each program for itself; the wrong codes of the second step are counted together, in the database.
- The company gets no message when somebody is assigned, only the line in its log.
- The staff app has no page for the sign-in log: `ontagio check-log` on the server.

**Open legal point, before any real customer:** that Ontagio's staff can look at the customer's data must be in the data processing agreement (GDPR Art. 28): who, for what, with
which records, and that these people are bound to confidentiality. If somebody works from outside the EU, also Chapter V. The employment side of recording what colleagues
do must be checked too. A lawyer or data protection officer has to look at it.

## S11: payments (mock provider only)

**Replaced on 2026-12-30 (decided by the owner): Ontagio is free and runs locally. There are no plans, prices or payments.** The page, the pretend payment and `billing.py` are gone, every feature is open to everybody, and a `billing` group in an old settings file is ignored. The tables `billing_*` and the column `orgs.plan` stay, because no data is deleted without asking the owner; nothing reads or writes them. What follows is history.

**No real payment exists**: no provider, account, card, invoice or money.

| # | Decision | Why | To change it |
|---|---|---|---|
| 11.1 | `billing.mode` is `off`; `test` switches the mock on; `live` stops the start. Demo mode always uses the mock | Nobody should be able to buy something that does not exist. **With `test`, any customer account can switch its plan without paying: never with real customers** | group `billing` in the settings |
| 11.2 | Prices, currency, tax text and order of the plans are settings, in whole cents, checked at the start. The browser sends only the name of the plan. A running subscription keeps the price it began with | The server decides; nobody pays another price than the one they accepted | `check()`, `checkout()` in `billing.py` |
| 11.3 | The tax text says "not included" | The clients are companies. The tax adviser must confirm it | `billing.tax` |
| 11.4 | The plan changes only through a signed message that matches a checkout we started: company, plan, amount and currency. Everything else is recorded and changes nothing | A message alone proves who sent it, not that it is what the company asked for | `apply()` |
| 11.5 | A failed payment switches nothing off, for as long as it takes; the page says so. Only the provider's "ended" message ends a subscription | A security console must not go blind because of a card | `settle()` |
| 11.6 | Nothing is locked behind a plan today. `includes(plan, feature)` is the one place that knows what a plan has; DORA deadlines are marked as planned, and `includes` says no | Taking away what people use now would be a decision of the owner, not of this task | `FEATURES`, `includes()` |
| 11.7 | One subscription at a time. To change the plan: cancel, wait for the end of the period, subscribe again | Upgrades in the middle of a month need rules about money back | `already_paying` |
| 11.8 | Only role `customer` starts or cancels, with password and app code. A cancellation counts at the end of the paid period and cannot be taken back; after the end one can subscribe again | It is a decision about money | `MAY`, `confirmed()` |
| 11.17 | A cancellation is kept with its checkout, in an append-only table | Late messages can make another checkout the current one and back; the cancellation must not get lost and the company charged again | `billing_cancellations` |
| 11.18 | The pretend page takes at most 200 messages per checkout | Each one reads all the others | `MESSAGES` |
| 11.9 | Every message is kept, and state and plan are worked out again from all of them in the order of their own times. So the order of arrival does not matter. At the same moment: failed, paid, ended. An ended subscription never comes back; a new one needs a new checkout | Messages can arrive in any order; an end or a failure that comes before its payment must not be forgotten | `settle()` |
| 11.10 | An earlier checkout, left open in another window, still counts if it is paid and nothing else runs. Of two payments the one with the earlier time counts; the other changes nothing and is recorded as `second_payment` | The money was taken; hiding it would be worse. **Somebody must give it back by hand: nothing warns the staff yet** | `settle()` |
| 11.11 | `ontagio_login` writes the payment tables, `ontagio_app` can only read its own company's. Checkouts and messages are append-only | The company of a message is not known beforehand, and that role already is the only one that may change `orgs.plan`. The parts that work for a company cannot touch payments | `0011_billing.sql` |
| 11.12 | Messages of unknown kinds get 200 and are not stored; a message about an unknown checkout is stored without a company | The provider must not send them again and again; the second one is worth a look | `read()`, `apply()` |
| 11.13 | Without subscription, and after the end, the plan is called Básico | It is the lowest one and the existing default | `FREE` |
| 11.14 | The pretend payment page needs a signed-in customer of that company, and takes payments for at most a year ahead | It is part of our console; a real provider's page has its own protection | `test_choose()` |
| 11.15 | A month is counted from the first payment: 31 January, 28 February, 31 March. In UTC | The day must not move forward for ever after a short month | `next_end()` |
| 11.16 | A company that never paid keeps the plan it has, also after a failed first payment | That plan did not come from a payment | `plan_of` in `settle()` |

Lock 7011 (payments of one company) is taken after a person's row and never together with 7002, 7003 or 7004.

Known limits: a deactivated company keeps its subscription; at a real provider it would go on paying. The mock does not renew it. In `test` mode a
renewal happens by itself every month. A backup from before a payment does not know that payment.
The payment history shows what each message means today, with all the others ("came late" only while the newer message that made it so still counts itself); when a late one changes what a payment counts for, the activity log gets a line.

## S12f: decisions of people, floods at the entrance, reopening a case

| # | Decision | Why | Where to change it |
|---|---|---|---|
| S12f.1 | **What a person decided stays.** A ticket marked as breach or risk is never closed or changed by the rules, the AI or by removing the agent; it stays open until a person of the company closes it, and no second ticket is opened for the same thing meanwhile. A ticket "agent silent" that somebody raised to L3 stays open too, as "service down" already did | One message of the agent closed a ticket with an open breach case and wrote "recovered" over "breach" | `tick()` in `rules.py`, `revoke` in `app.py`, `finish()` in `triage.py` |
| S12f.2 | The database refuses it too: in the console's role only a transaction that names an active, deciding person of the company (`app.user_id`, set by `db.acting()`) may replace "breach" or "risk", or close such a ticket | A mistake in the program must not be enough | `decided_by_a_person()` in `0014_decisions.sql` |
| S12f.3 | **Invented sessions and agent keys hardly reach the database.** The console and the staff app remember, as hashes in memory, which tokens are good. Those are always looked up. All others are looked up one at a time, and after 60 wrong ones a minute from one address (IPv6: one /64) that address gets 429 for them. Without a cookie, or with an unknown one, the answer comes before the body is read. A token that was good and has ended is looked up one at a time too, but does not count as a wrong one | Each such request took one of the 4 connections over which everybody signs in | `Gate` in `auth.py`; `signed_in()` and `/ingest` in `app.py` |
| S12f.4 | `/healthz` asks the database at most once a second, and never twice at the same time | A flood could make it fail for five minutes, and then `health.sh` restarts Ontagio | `alive()` in `db.py` |
| S12f.5 | **A case dismissed by mistake can be reopened** by a deciding person of the company, with a reason of 10 letters or more. The time of awareness stays, so the 72 hours go on from the first moment, also when they are already over. The draft must be approved again; the ticket says "breach" again (a closed one stays closed); the reason for not notifying leaves the case and stays in the history. A notified case is never reopened. Viewers and Ontagio's staff cannot do it, an AI key only sees it | There is one case per ticket, so one wrong click stopped the clock for good | `reopen` in `incident_action()` in `cases.py`; `caseDialog()` in `web/app.js` |
| S12f.6 | After reopening only the reminder that is due now is sent, and none that was sent before. One that was dropped because of the dismissal goes out after all if it is still the one due | The person must be warned, but not twice | `reopen` in `cases.py`; `take()` in `alerts.py` |
| S12f.7 | **The time of awareness cannot be changed after opening a case**, also not by reopening | It decides whether the 72 hours were kept; if it could be moved, nobody could trust the record | `incident_action()` has no action for it |

Measured with 200 clients that ask every half second (on the laptop, server and clients in one process), before and now: connections used in the same time by unknown
sessions 1609 and 70, unknown keys 1616 and 70, `/healthz` 1381 and 11; the slowest answer to a signed-in person 0.23-0.63 s and 0.06-0.6 s (the larger ones with bodies of 400 KB).

Known limits: after a restart nothing is remembered. If somebody then floods from the same address as a good agent or browser, these can get 429 until the flood pauses; agents
keep their events, and signing in again works at once. A flood from thousands of different addresses can do the same (measured: with 5000 at once a good session was "busy" the first time). A flood that keeps the processor itself busy still makes everything slow: that is for the firewall or the provider.
If the time of awareness was typed wrong, do not dismiss the case: that says "no need to notify". Write the right time and what happened into the draft ("nature") and save it; the
history keeps it with name and time. The clock and the reminders keep following the first time.

## Laptop: one laptop that runs all day, and "Connect a service"

| # | Decision | Why | Where to change it |
|---|---|---|---|
| L.1 | The laptop calls the servers; servers listen on UDP 51820-51839. Addresses 10.77.0.0/20, never used twice | A laptop behind a home router cannot be reached, and no port may be needed there | `services.DEFAULTS`, `deploy/laptop/tunnel.py` |
| L.2 | Ontagio has no right over the network. It writes the wanted tunnels into a file; a small root program reads it as text from a stranger and checks every field | A mistake in the web app must not become a command of root | `clean()` in `tunnel.py` |
| L.3 | Inside the tunnel there is a second entrance with four paths only: version, program, enroll, ingest | The dashboard must not exist for a server | `make_entrance()` in `app.py` |
| L.4 | The pasted command holds the whole installer | The repositories are private, and no GitHub login may lie on a server | `Program` in `services.py` |
| L.5 | One-time token: 24 hours, stored as a hash, ends with use, with a new command, with cancel and with removal. The machine makes its own key; Ontagio keeps only the hash | A lost command must be worth nothing | `services.py`, `0016_services.sql` |
| L.6 | One tunnel for each machine, shared by its services, closed with the last one. It belongs to one company | Two tunnels with one address cannot work | `tunnels` |
| L.7 | The owner's account: a row that no role of the web programs may write; only `ontagio internal-account on` on the computer | Its company sees the backup, and nobody can give this to themselves in the browser. It decides nothing about features | `owner.py`, `0015_internal_account.sql` |
| L.8 | Mail without TLS only to 127.0.0.1 or ::1 and without password (`security: "local"`) | Mailpit on the same computer; real servers still need TLS | `mail.check()` |
| L.9 | Facts of the laptop's Wazuh come over one entrance for this computer only and are matched by tunnel address. They never count as a sign of life | Wazuh must not hide that the agent is silent | `wazuh.py` |
| L.9b | The Wazuh page shows rule, level, Wazuh's own fixed titles (rules 500 to 599), system paths and which properties changed. No log line, content, user or home folder; no AI and no rule reads it | People want to see what Wazuh sees; the promise "no text of a log" stays | `for_page()` in `ontagio_wazuh.py`, `wazuh.py`, 0033 |
| L.9c | System files are watched in real time (Linux, Windows), on a Mac every hour | Wazuh forgets its list at each start, so 12 hours found nothing on a computer that is switched off daily (seen with a real Wazuh) | `install_wazuh()` in the agent |
| L.10 | In another network the tunnels are renewed at once | wireguard-go went on sending from the old address for three minutes (measured) | `round()` in `tunnel.py` |
| L.11 | Checklist, event types, rules and their texts in one file read by server and pages | New items need no change of the program | `web/watch.json`, `watch.py` |
| L.12 | A serious event of an item that is not ticked still opens an alert, as the service's own warning | A forgotten tick must not hide it | `_optional()` in `rules.py` |
| L.13 | A program can announce which events it sends; only then a rule that has never fired is "active" | Otherwise the page would promise too much, or never say "active" | `"sends"`, `watch.view()` |
| L.14 | Type and reason of an own event are single code words without four digits in a row; checked in the agent and again here | No name, number or message can travel in them | `own_event()` |
| L.15 | An open alert becomes more serious if the same thing happens in a more serious form, never less | One alert for each thing, with the right place in the list | `raise_ticket()` |
| L.16 | One code from the device instead of a command to it and a line back. Ontagio calls the device: one signed UDP message on the port of the future tunnel, until it answers | Asked for by the owner. The device needs nothing from Ontagio before, and no port more than the tunnel's | `pairing.py`, `wait_for_call()` in the agent |
| L.17 | The code holds a one-time secret. The call holds only public things; the one-time token is made from the secret on both sides and goes only through the tunnel. Used codes are kept as hashes | Whoever reads the network learns nothing useful, and strangers get no answer from the device | `pairing.py`, `0030_one_code.sql` |
| L.18 | Ontagio calls only UDP ports 51820-51839 | A code must not make Ontagio send to any port | `pairing.PORTS` |
| L.19 | Tailscale is offered, not required, and only to devices without a public IPv4 address. Its packages come from its own signed source, and its key is checked | Two home routers cannot be crossed otherwise. It is another company: it sees which devices connect, not what they send | `install_tailscale()` in both installers |
| L.20 | The tunnel carries packets of at most 1200 bytes | They must fit inside Tailscale (1280) | `device()` in `tunnel.py` |
| L.21 | The icon opens a window that runs as the normal user; `pkexec` starts only the installer. They speak over a pipe with a few fixed words | A window with root rights would be a large thing to trust. What the window shows as a code or opens as a link is checked | `agent/linux/window.py`, `tests/test_window.py` |
| L.22 | The page may ask for the sign-in to Tailscale. The app only makes an empty file; the root service starts `tailscale up` and hands back the link of Tailscale's own page | The app keeps no rights over the network. No password, key or token of Tailscale passes through Ontagio, and the link is not stored in the database | `Tailscale` in `tunnel.py`, `tailscale_sign_in()` |
| L.23 | The page may choose the time of the daily backup and ask for one, nothing else. The app writes both down; a root service checks them | Ontagio keeps no right over backups, so whoever takes over the page cannot delete, move or put back one | `backups.py`, `deploy/laptop/backups.py`, `test_backups.py` |
| L.24 | No agent makes or judges the backup; a fixed rule opens the alert, and the SOC manager only reads the state | Whether a backup is there is a yes or no: a rule is exact and costs nothing. Decided with the owner | `Backups.watch()`, `about()` |
| L.25 | Only the internal account, or the only company, sees the backup | It holds all companies of the installation | `Backups.find_owner()` |

## Phase 2: people and AI agents

| # | Decision | Why | Where to change it |
|---|---|---|---|
| P.1 | No alert closes by itself. "Works again", "quiet for 24 h" and "looks like a false alarm" are suggestions; several can be confirmed with one click, never a serious one | Decided by the owner | `soc.py` (`SUGGESTED`), `rules.py` |
| P.2 | Every level always has a person. An agent stands beside that person and never replaces them | If an agent fails, there is nobody to look for: the person has it already | `soc_levels`, `soc_person()` |
| P.3 | An agent works once on an alert at each level; then a person has it. Only "pass up" with medium or high confidence goes on by itself, one level | It can only add caution | `Runner.finish()` |
| P.4 | An agent is a settings file and calls nothing. Its "tools" are the facts that Ontagio puts into the question | Nothing to run, nothing to misuse | `agents_format.py` |
| P.5 | Only fixed words, numbers and stand-ins leave. Who a stand-in is stays here | A log cannot give orders with words that never leave, and no personal data goes out | `event_facts()`, `Names` |
| P.6 | The highest possible cost is booked before each question, under the lock of the company. Unknown real cost: the booked one counts | The limit holds also with many alerts at once | `Runner.book()` |
| P.7 | Claude prices are in the program (`CLAUDE` in `models.py`), read from the public price page on 2026-12-26. If they change, the count is wrong until an update | The API gives no prices. The page tells people to set a limit at the provider too | `models.CLAUDE`, `PRICE_CHECKED` |
| P.8 | One file opens connections to typed addresses. The name is looked up once and exactly the checked address is used; no redirects | A typed address must not reach Ontagio itself or a cloud's metadata | `outgoing.py` |
| P.9 | A model on the laptop itself: only with `sudo ontagio allow-model on`, one exact address and port for one company | The page can never open the way to this computer | `models.allow()` |
| P.10 | Every version is one commit. The number of a version is used once. A new version must be accepted and tried again; until then a person works | A change on GitHub can never reach a user by itself | `catalog.py`, `agent_version_fixed()` |
| P.11 | Disabled by the staff: no question goes out from that moment; within 30 seconds the people see why | The check is made at every question, not only by the clock | `Runner.install()`, `stopped()` |
| P.12 | What was sent is deleted after 30 days. With a breach case the list of stand-ins stays with the case; the text goes | Decided by the owner | `KEEP_TEXT`, `forget()` |
| P.13 | "Tried" means: every sample got an answer in the right form. Whether the answers are good is shown beside what was expected, and the person decides | An automatic mark would promise too much | `try_it()`, `ours/samples.json` |
| P.14 | DORA: notes in a table of their own, no deadlines, marked "not legally checked" | Decided by the owner; no lawyer has looked at it | `case_dora`, `agents.js` |
| P.15 | `type` and `reason` go to a model only if they are in the fixed list; else `other`. The person sees the original, marked as not verified; `other` is counted per service for 30 days | A log must not be able to choose words for the model | `web/watch.json`, `for_model()` |
| P.16 | An alert sent back by a person is never touched by an agent again on that level | Otherwise the two could pass it to and fro | `soc.hand_over()` |
| P.17 | Above the limit for passing up, the alert stays open where it is, marked "the agent wanted to pass this up" | Nothing is lost or hidden | `Runner.may_pass()` |
| P.18 | The rest after 5 failures does not stop a try by hand | A person wants to see at once whether it works again | `models.resting()` |
| P.19 | A person's Claude Code is asked by a helper that runs as that person; Ontagio itself never starts `claude` | Ontagio runs as a system user and must not reach a home folder or a login | `helper/ontagio_claude.py`, `claude_code.py` |
| P.20 | The helper leaves `ANTHROPIC_API_KEY` and login tokens of the environment out | Otherwise a question could be paid by a key without the person noticing | `PASS_ON` |
| P.21 | The helper is connected with a short code that the person allows in the console; the key goes to the helper only | Copying a key by hand went wrong, and a page that shows no key cannot leak one | `Helpers.pair()`, `connect()` |
| P.22 | The computer of Ontagio can be a service itself, over 127.0.0.1 and without a tunnel or Wazuh | Decided by the owner. Whoever takes over that computer also holds Ontagio, so it does not replace a separate one | `services.py` (`here`), migration 0027 |
| P.23 | An agent looks things up only with an app that a person gave it, and names only the app and a stand-in; Ontagio asks a fixed site | An agent that may choose links or words could be made to send data out | `lookups.py`, trigger `lookup_allowed` in 0032 |
| P.24 | Of a look-up the model reads numbers and words from fixed lists; names go to the person only | The owner of an address chooses its names | `read_shodan()`, `read_owner()` |
| P.25 | One agent with several apps, not one agent for each site | Several agents would each cost a question and none would see the whole | `agent_installs.apps` |

Known limits: the count of tokens before a question is the number of its bytes, so a small limit stops earlier than it would have to. A model may still be fooled by the choice of event types and numbers that
an attacker causes; it can then only suggest something wrong. The same person can hold two staff accounts, which "two people" cannot see.
