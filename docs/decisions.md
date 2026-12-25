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
