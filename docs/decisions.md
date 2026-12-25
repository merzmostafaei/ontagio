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
Never `FOR UPDATE` on `users` or `orgs`: every record refers to them. The company lock 7002 is never taken together with these.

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

Known limits: while a tunnel is changed the agent keeps only its newest 5000 events. Renewing the server's own key has no overlap.

## S7: Wazuh intake

| # | Decision | Why | To change it |
|---|---|---|---|
| 7.1 | Wazuh is pinned to 4.14.12, not 5.0 | 5.0 has another rule format; this intake reads the 4.x `alerts.json` | image tag in `deploy/wazuh/docker-compose.yml`, `translate()` |
| 7.2 | Only the Wazuh manager, without indexer and dashboard | Ontagio needs only the alert file; the full set needs 8 GB of memory | the official `single-node` files |
| 7.3 | Machine names are not sent unless `send_agent_names` is true. Without names, "service is back" is not sent either | Fewer data leave; without a name, one machine would close the ticket of another | `wazuh.json` |
| 7.4 | Alerts without a translation are counted on the Wazuh server and never sent | No unknown text can leave | `TABLE` in `agent/ontagio_wazuh.py` |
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
