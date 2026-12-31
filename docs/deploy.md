# Putting Ontagio on a server

> **Not in use.** Decided by the owner on 2026-12-30: Ontagio runs locally and is never open to the public internet. Use [laptop.md](laptop.md). This older way puts the sign-in page on the internet behind HTTPS; it stays here only as a record.

**State on 2026-12-25: prepared, never run on a real server.** The scripts were tested in a temporary folder with stand-ins
for systemd, Caddy and the firewall. Do the whole guide once with invented data before a real client uses it.

One separate server, only for Ontagio: Caddy (HTTPS) → Ontagio on 127.0.0.1:8090 → its own PostgreSQL on 127.0.0.1.
All commands are for a root shell **on the server** (`sudo -i`), unless it says "your computer".
`ontagio.example` and `203.0.113.10` are examples: put your own name and address.

## 1. Before you start

You decide or buy:

| What | Notes |
|---|---|
| Server | Hetzner Cloud **CX23** (2 vCPU, 4 GB, 40 GB), **Ubuntu 24.04 LTS**, in Nuremberg or Helsinki |
| Domain | Any registrar. One name for the console, for example `console.your-domain.es` |
| Your fixed address | SSH is open only to it. Without a fixed address, use the Hetzner web console or your provider's range |
| Mail account (SMTP) | Customers confirm a new device by e-mail. How to choose it and what to fill in: `docs/alerts.md`. Without it messages are only saved as files on the server, and only people with an authenticator app can sign in without your help |
| Uptime monitor | Something outside the server that opens `/healthz` and warns about the end of the certificate. In the EU if possible |
| Password manager | For the server key, the backup key and the recovery codes |

**Data protection.** Ontagio holds IP addresses, names and breach cases. Before real data:
- Choose an EU location. Hetzner says data of servers in EU locations stays in the EU.
- Accept the data processing agreement (DPA) in the Hetzner account: <https://accounts.hetzner.com/account/dpa>. The same for the mail provider.
- You also process data for your clients: you need a contract with each one, and Hetzner is your sub-processor. Ask your data
  protection officer or lawyer, also how long the logs and backups may be kept.

### Why this size

Rough expectation, not measured on such a server: system 300-400 MB, Ontagio 100-200 MB, PostgreSQL 100-300 MB, Caddy about
50 MB: under 1 GB. With 4 GB there is room for the backup, an update and growth. 2 GB would probably work, but it is not cheaper
here. Take Intel/AMD, as in the tests; Arm (CAX11) was not tried. Watch the disk: events are kept 30 days.

**Wazuh does not fit here.** It needs its own, bigger server (8 GB or more).

### Cost for one month

Hetzner prices read on its site on 2026-12-25, in euros, IPv4 included. VAT here is 21 % (Spain, private person or without
a VAT number for EU trade).

| | Without VAT | With 21 % VAT |
|---|---|---|
| CX23 with IPv4 | 5.99 | 7.25 |
| Hetzner backups, 7 daily copies (20 % of 5.49, the server's price without IPv4) | 1.10 | 1.33 |
| Domain, about 12 a year (**estimate**; it depends on the ending and the registrar) | 1.00 | 1.21 |
| **Total** | **8.09** | **9.79** |
| Optional: Storage Box BX11, 1 TB, for the encrypted copy | 3.20 | 3.87 |
| **Total with it** | **11.29** | **13.66** |

- **On that day the pages showed every CX, CAX and CPX plan as "currently unavailable".** Look in the Hetzner Console what you
  can really order. The next choice, CPX22 (2 vCPU, 4 GB, 80 GB), costs 19.99 in Nuremberg or 16.99 in Helsinki, without VAT.
- Not included: mail account, uptime monitor, your time.
- Sources: [CX and CAX](https://www.hetzner.com/cloud/cost-optimized/), [CPX and backups](https://www.hetzner.com/cloud/regular-performance/),
  [Storage Box](https://www.hetzner.com/storage/storage-box/). The page gives "from 1.098" for backups; that it is 20 % comes from
  a search result for Hetzner's cloud page, and it fits: 20 % of 5.49. **Not confirmed:** the price in the order form, the 0.50 for
  IPv4 alone, a set-up fee for the Storage Box (its page has such a line, without an amount), and when a plan can be ordered again. A .es name at INWX was listed at about 6.50 dollars a year by [domainoffer.net](https://domainoffer.net/tld/es/inwx),
  not by INWX itself.

## 2. Create the server, DNS and the outer firewall

1. Your computer: `ssh-keygen -t ed25519` if you have no key. Give the public key to Hetzner when you create the server.
2. Create a **Cloud Firewall** (free) and attach it. Incoming rules; everything else is blocked:

| Protocol | Port | From |
|---|---|---|
| TCP | 22 | only your address, for example `203.0.113.10/32` |
| TCP | 80, 443 | any IPv4, any IPv6 |
| ICMP | | any |
| UDP | 51820 | any; **only if** you use WireGuard |

   No outgoing rules (all outgoing traffic allowed). If you lock yourself out, change these rules on the website.
3. At the registrar: an `A` record to the IPv4 address and an `AAAA` record to the IPv6 address. Leave out `AAAA` if you do not
   use IPv6; a wrong one breaks the certificate. No CDN or proxy in front (Cloudflare: "DNS only"), because Ontagio must see
   the client's real address.
4. Your computer: `dig +short console.your-domain.es` must show the server's address before step 5.

## 3. First connection and the marker

Compare the host key with the one in the Hetzner web console. Then, on the server:

```sh
apt update && apt full-upgrade
[ ! -e /var/run/reboot-required ] || reboot    # then connect again
hostname; ip -br address                       # really the new server?
timedatectl                                    # "System clock synchronized: yes": the codes of the apps need the right time
install -d -m 755 /etc/ontagio-server
cp /etc/machine-id /etc/ontagio-server/target  # "this machine is the Ontagio server"
```

Without this marker all the scripts refuse to work. **Never make it on your own computer.**

### SSH and automatic updates (by hand; no script changes them)

Keep one SSH window open while you do this, and test in a second one.

```sh
cat > /etc/ssh/sshd_config.d/10-ontagio.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
X11Forwarding no
EOF
sshd -t && systemctl reload ssh                # sshd -t must print nothing
apt install unattended-upgrades
dpkg-reconfigure -plow unattended-upgrades     # answer Yes
cat > /etc/apt/apt.conf.d/52ontagio <<'EOF'
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
EOF
unattended-upgrade --dry-run                   # must end without an error
```

Security updates of Ubuntu now come by themselves, and the server restarts at 04:30 when one needs it (the server's own time,
see `timedatectl`; the backup is at 02:30). What they do not cover is in step 14, "Once a month".

## 4. Install Caddy

From Caddy's own package source, because the version in Ubuntu is old. Compare with <https://caddyserver.com/docs/install>:

```sh
apt install -y debian-keyring debian-archive-keyring apt-transport-https curl gnupg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg /etc/apt/sources.list.d/caddy-stable.list
apt update && apt install caddy
```

Automatic updates do not cover this source by default: step 14, "Once a month".
Our `Caddyfile` was checked with Caddy 2.11.9 on 2026-12-25: `caddy validate`, and served on one machine without certificates (a test does it wherever `caddy` is installed).

## 5. Install Ontagio

Your computer, in the Ontagio folder, everything committed. Nothing goes to GitHub:

```sh
./run.sh test && ./secrets-check.sh
F=$(deploy/make-release.sh .)                  # with the agent; prints ontagio-VERSION.tar.gz
sha256sum $F
scp $F root@console.your-domain.es:/root/
```

On the server:

```sh
cd /root && sha256sum ontagio-VERSION.tar.gz     # the same number?
mkdir unpacked && tar -xzf ontagio-VERSION.tar.gz -C unpacked
cp unpacked/deploy/server/server.env.example /etc/ontagio-server/server.env
ip -br address show scope global               # which public addresses has this server?
nano /etc/ontagio-server/server.env            # DOMAIN, PUBLIC_ADDRESSES and ADMIN_ADDRESSES
unpacked/deploy/server/install.sh /root/ontagio-VERSION.tar.gz
```

**`PUBLIC_ADDRESSES`**: the IPv4 address, and for IPv6 the network: from `2a01:…:1::1/64` write `2a01:…:1::/64`. Compare them with
the Hetzner Console. Without them somebody could ask in the response console to block Ontagio itself. Leave out `127.…`, `10.…` and
`fe80:…`.

`install.sh` installs PostgreSQL and the Python packages, makes the user `ontagio`, and puts everything in place. It starts
nothing. The Python packages come from pypi.org, only in the versions and with the hashes of `server/requirements.txt`; one
different file stops the installation. Tests and their packages are not installed.

| Where | What |
|---|---|
| `/opt/ontagio/releases/VERSION`, `/opt/ontagio/current` | the program |
| `/etc/ontagio/ontagio.local.json` | settings, with database passwords. Only for `ontagio` |
| `/etc/ontagio-server/` | settings of this server, marker, firewall |
| `/var/lib/ontagio/` | database (`pg`), `server.key`, `backups`, saved `mail` |

### The settings

`nano /etc/ontagio/ontagio.local.json`. `install.sh` has written `base_url` and `response`; Ontagio adds its `database` part at the first
start: **never change or lose that part.** All others are in `config/ontagio.example.json`, and everything is off until you fill it in:

| Group | What to do now | More |
|---|---|---|
| `response` | `own_addresses` must be there. When the server's address changes, change it here | `docs/decisions.md`, S9 |
| `mail` | `host`, `port`, `security`, `user`, `password`, `from`. Port 587 with `starttls`: Hetzner blocks 465 for new accounts | `docs/alerts.md`, 1 |
| `alerts` | `operator_email`: your address, for failed backups and restarts. `telegram_token` only if you want Telegram | `docs/alerts.md`, 2 and 3 |
| `runner`, `catalog` | Nothing. Every company adds its own model on the page. `catalog.second_approval` must be `true` before the first real customer. **Release phase-1 does not know these two names: take them out before going back to it** | `docs/agents.md` |
| `triage` | Does nothing any more; the name is still accepted | `docs/decisions.md`, S5 |
| `mcp` | Nothing. `origins` only for a web page that asks by itself | `docs/mcp.md` |

Keep passwords in this file and not in environment variables: the services here do not get any. After each change:

```sh
python3 -m json.tool /etc/ontagio/ontagio.local.json > /dev/null && echo good
ls -l /etc/ontagio/ontagio.local.json          # -rw------- ontagio ontagio
systemctl restart ontagio                      # only once it is running (step 6)
journalctl -u ontagio -n 20                    # a wrong setting stops the start and says which one
```

## 6. First users

```sh
ontagio add-staff        # you: role admin. Write down the setup code; it is shown once and lasts 24 hours
ontagio add-user         # the first company and its user
```

Then start:

```sh
systemctl enable --now ontagio ontagio-health.timer ontagio-backup.timer
curl -s http://127.0.0.1:8090/healthz          # {"ok": true}
systemctl restart caddy
```

Staff accounts work only in the staff app, never in the console. There you register your authenticator app: go to "The staff app"
near the end of this page. You have 24 hours; `ontagio reset-2fa` gives a new setup code. If you do not need the staff app yet, leave it off:
everything else works without it. A customer's first sign-in is confirmed by e-mail; without a mail account
in the settings, the message is in `/var/lib/ontagio/mail/` and only root can read it. Do not send it on by an insecure way.

## 7. Firewall on the server

The Hetzner firewall already works. This is the second lock.

```sh
cd /opt/ontagio/current/deploy/server
./firewall.sh show       # read it: is your address there?
./firewall.sh try        # loads it for 3 minutes
```

Keep this window. Open a **new** SSH connection. If it works, run there `firewall.sh keep` (same folder). If not, do nothing:
after 3 minutes the rules go away by themselves. When your address changes: edit `server.env`, `try`, `keep`.
Do not use `ufw` at the same time.

## 8. Save the keys

```sh
sha256sum /var/lib/ontagio/server.key
```

Copy `/var/lib/ontagio/server.key` with `scp` to an encrypted place that is **not** the place of the backups. It is not in the
backup. Without it nobody with an authenticator app can sign in; together with a backup it opens them.

## 9. Connect the first agent

1. In the console: **Servicios** → "Añade tu primer servicio", and follow the page. It shows one command for the client's server, valid once and for a limited time.
2. Paste it there. It shows what it will change and asks first. The server needs no access to our repositories.
3. The page says "Conectado" when the test event has arrived.

On a server with a public address no tunnel is needed (`services.tunnel` is false). How to check, update and remove the agent: `agent/README.md`.

The agent also works without the WireGuard tunnel. For the tunnel see the end of this page.

## 10. Checks after deployment

| Check | Good result |
|---|---|
| `systemctl status ontagio caddy` | active |
| only with the staff app: `systemctl status ontagio-staff`, `curl -s http://127.0.0.1:8091/healthz` | active, `{"ok": true}` |
| only with the staff app, from another network (a phone without Wi-Fi): `https://staff.NAME/` | no answer at all |
| your computer: `curl -s -o /dev/null -w '%{http_code}\n' https://NAME/static/staff.js` | 404 |
| `systemctl list-timers 'ontagio*'` | health and backup |
| `ss -ltnp` | outside 127.0.0.1 only 22, 80, 443. 8090, 8091 and PostgreSQL (55xx) only on 127.0.0.1; nothing on 5432 |
| your computer: `curl -sI https://NAME/` | `strict-transport-security` is there |
| your computer: `curl -s -o /dev/null -w '%{http_code}\n' -X POST https://NAME/ingest` | 401 |
| your computer: `curl -s -o /dev/null -w '%{http_code}\n' https://NAME/demo/mail` | 404 |
| your computer: `curl -m 5 http://ADDRESS:8090` | fails |
| Address cannot be faked. Server: `tcpdump -l -A -i lo 'tcp port 8090' \| grep -i x-forwarded-for` (`apt install tcpdump`). Your computer: `curl -s -H 'X-Forwarded-For: 1.2.3.4' https://NAME/healthz` | one address, yours; never 1.2.3.4. Stop it with Ctrl+C and save nothing |
| `systemctl restart ontagio`, then `journalctl -u ontagio -n 30` and `tail /var/lib/ontagio/pg.log` | "database system is shut down", no recovery |
| `systemctl start ontagio-backup && ls -l /var/lib/ontagio/backups/daily` | a new file |
| `ontagio check-log` | intact |
| `grep -A3 own_addresses /etc/ontagio/ontagio.local.json` | this server's public addresses |
| `ontagio alert-operator backup_failed` | an e-mail arrives; "off" means no address or no mail account |
| your computer: the command for the certificate in step 14 | a date weeks ahead |
| `reboot`, wait 2 minutes | everything is back, `nft list table inet ontagio_fw` too |

## 11. Backup and a restore exercise

Every night at about 02:30: one file in `/var/lib/ontagio/backups/daily`, checked, the newest 14 stay. Files made by hand
(`ontagio backup`) and before updates are in the folder above and are never deleted for you. A backup is personal data too.

Those files are on the same disk. Switch on **Hetzner backups** (whole server, 7 days), and better, also the encrypted copy:

**Encrypted copy on another machine (off until you fill it in).**
1. Your computer: `age-keygen -o ontagio-backup.key`. Keep this file safe. The server gets only the public key, so a thief on the
   server cannot read the copies. If you lose it, nobody can.
2. Order a Storage Box in the EU, or another SFTP account. Switch on SSH access, and its snapshots: the server can delete files there.
3. Server: `apt install age openssh-client`, then
   `runuser -u ontagio -- ssh-keygen -t ed25519 -N '' -f /etc/ontagio/offsite_key`. Give `offsite_key.pub` to the Storage Box.
4. Server: `ssh-keyscan -p 23 HOST > /etc/ontagio/offsite_key.known_hosts`, and compare it with the fingerprint that Hetzner
   publishes. Then `chown ontagio:ontagio /etc/ontagio/offsite_key.known_hosts`.
5. Fill in `/etc/ontagio-server/offsite.env`. Run `systemctl start ontagio-backup` and `journalctl -u ontagio-backup -n 20`.

It never deletes old copies there. Do that by hand, as your retention rule says.

**Exercise: do it before the first client, then every three months.** On a **second** server (rent it for an hour; it has real
data, so also in the EU, and delete it afterwards), not on the real one:
1. Steps 3 to 5 there, with another name. Do not start Ontagio.
2. Copy a backup and `server.key`: `install -o ontagio -g ontagio -m 600 server.key /var/lib/ontagio/server.key`, and
   `install -D -o ontagio -g ontagio -m 600 FILE /var/lib/ontagio/backups/FILE`. An encrypted copy first:
   `age -d -i ontagio-backup.key -o FILE FILE.age` on your computer. Then `chown ontagio:ontagio /var/lib/ontagio/backups`.
3. `ontagio restore /var/lib/ontagio/backups/FILE`, then `systemctl start ontagio`.
4. Sign in with your authenticator app through an SSH tunnel or that other name. Compare the newest tickets. `ontagio check-log`.
5. Write down the date and how long it took.

On the real server, a restore is: `systemctl stop ontagio`, `ontagio restore FILE`, `systemctl start ontagio`. `server.key` must
be the one of that backup; if not, the restore stops and nothing changes.

**After a restore old access is valid again**, because the backup does not know what you withdrew later. The restore itself signs everybody
out, forgets all browsers, revokes all keys for an AI, and makes links in e-mails and setup codes useless; each company sees a line in its log.
It compares the backup with the data it replaces and prints numbers of what was withdrawn since. Repeat all of this, best before the start:

| Done after the backup | Repeat it with |
|---|---|
| Person or company deactivated, person erased | `ontagio deactivate-user`, `erase-user`, `deactivate-org` |
| Authenticator app reset or replaced, recovery codes used | `ontagio reset-2fa`; the person sets the app up again |
| Password changed (the old one works again) | `ontagio reset-password`, or the person uses "I forgot my password" |
| E-mail address changed (the old one counts again) | the person, in the console |
| Access of Ontagio's staff to a company ended | staff app, the company's page |
| Agent removed, Telegram chat unlinked, AI switched off | the company, in its console: tell it |

If the replaced data is damaged or on another server, there is no list: use your own notes. **After a break-in** the list is not enough, and
whoever got in could have changed it: new passwords, authenticator apps and agent keys for everybody.

The database from before is kept inside PostgreSQL as `ontagio_before_DATE_TIME`. It needs disk space and holds personal data, so remove it when you are
sure that you do not need it. This cannot be undone:

```sh
cd / && set -- $(python3 -c 'import json; d = json.load(open("/etc/ontagio/ontagio.local.json"))["database"]; print(d["port"], d["super_password"])')
PGPASSWORD=$2 psql -h 127.0.0.1 -p $1 -U ontagio_super -d postgres -l                    # look: which ones are there?
PGPASSWORD=$2 psql -h 127.0.0.1 -p $1 -U ontagio_super -d postgres -c 'DROP DATABASE ontagio_before_DATE_TIME'
set --
```

Never remove `ontagio` itself. Ontagio must be running for this.

A restore that was killed in the middle (power cut, `kill -9`) changes nothing, but leaves a half-filled database `ontagio_new_DATE_TIME`, also with
personal data. After such an accident look at the list above and, when no restore is running, remove it in the same way with its own name.

## 12. Update

Your computer: make a new archive with a new name (step 5) and copy it. Server:

```sh
/opt/ontagio/current/deploy/server/update.sh /root/ontagio-1.1.0.tar.gz
```

It installs the new release beside the old one, stops Ontagio, makes a backup, switches and waits for `/healthz`. Ontagio is off
for about a minute; browsers get an error, agents send their events later. If the check fails, the old release comes back by
itself. If the new release had changed the database, the backup from a minute before comes back with it; then everybody signs in again and
the keys for an AI must be made again.

Changes in `Caddyfile` are **not** copied, because you may have edited yours. Compare:
`diff /etc/caddy/Caddyfile /opt/ontagio/current/deploy/server/Caddyfile`.
Old releases stay. Delete very old folders in `/opt/ontagio/releases` by hand, never the one in use or the one before.

## 13. Rollback

You find a problem hours after an update:

```sh
/opt/ontagio/current/deploy/server/rollback.sh             # to the release before
/opt/ontagio/current/deploy/server/rollback.sh VERSION     # or to this one
```

**When the database must go back too.** Changes of the database only go forward. If the newer release changed it, the older one
cannot open it. The script then says so and does nothing. You choose:
- better: correct the problem in a new release and update; nothing is lost;
- or `rollback.sh --restore-database /var/lib/ontagio/backups/FILE.dump` with the backup from before the update (the script names
  it). **Everything written since then is missing in Ontagio:** tickets, breach decisions, the 72 h clock, the log. Write down the
  open cases first. Access withdrawn since then is valid again: see "After a restore" in step 11.

Since phase 2: if the newer database changes only added something, no backup is needed and nothing is lost. What only the newer release knows
(agents, their runs, who has a level) is kept aside in the same database and is there again after the next update. The script says so.

## 14. Watching it and keeping it up to date

**By itself:** a check every minute; five failures in a row restart Ontagio. A crash is restarted after 10 seconds. With a mail account and
`alerts.operator_email`, a failed backup and a restart by the check send you an e-mail.

**From outside: the server cannot tell you that it is dead.** Let the uptime monitor open `https://NAME/healthz`, look for `"ok": true`,
and warn when the certificate has less than 14 days left.

**The certificate** comes from Let's Encrypt, and Caddy renews it by itself, long before the end. Certificates last 90 days today; Let's Encrypt has
announced 64 days from 10 February 2027 and 45 days from 16 February 2028
([source](https://letsencrypt.org/2025/12/02/from-90-to-45), read on 2026-12-25). So a renewal that fails leaves you less and less
time. Renewal needs port 80 or 443 open and the DNS record in place. Look at the date, from your computer:

```sh
echo | openssl s_client -connect NAME:443 -servername NAME 2>/dev/null | openssl x509 -noout -enddate
```

**Once a week:** `systemctl --failed`, `df -h /`, `ls -l /var/lib/ontagio/backups/daily | tail -3`,
`journalctl -u ontagio-health --since -7d | grep -c restarting`. A backup that never starts sends nothing, so look.

**Once a month**, after a look at the last backup:

```sh
apt update && apt upgrade                      # also Caddy, which the automatic updates leave out
systemctl restart ontagio                      # a new PostgreSQL works only after this
grep 'starting PostgreSQL' /var/lib/ontagio/pg.log | tail -1
[ ! -e /var/run/reboot-required ] || reboot
```

The version in the last line must be **16.16 or newer**: 16.16 closed a hole in PostgreSQL's row security, which keeps the companies apart here
(CVE-2026-120154). Ubuntu 24.04 has had it since 7 December 2026.

**Also once a month, on your computer:** look for new security notices about our packages, as `docs/dependencies.md` says. New Python packages
reach the server only with a new release (step 12).

## 15. When it fails

| What you see | What to do |
|---|---|
| Browser: 502 | `systemctl status ontagio`, `journalctl -u ontagio -n 50` |
| "No user yet", "Nobody of the staff yet" | Step 6 |
| The staff app does not answer | `journalctl -u ontagio-staff -n 50`. The console does not need it |
| "others can read it" | `chmod 600 /etc/ontagio/ontagio.local.json` and `chown ontagio:ontagio` |
| Database does not start | `tail -50 /var/lib/ontagio/pg.log`; `df -h /`. Never delete anything in `/var/lib/ontagio/pg` |
| "The database is newer than this program" | An old release with a new database: `update.sh` with the newer one, or step 13 |
| Neither release answers after an update | `systemctl stop ontagio`; `ontagio restore` with the backup named in the messages; `systemctl start ontagio` |
| No certificate | `journalctl -u caddy -n 50`; DNS, port 80 and 443 in both firewalls. Do not retry again and again: Let's Encrypt has limits |
| "server.key does not fit this data", or it is missing | Put back the copy from step 8 (owner `ontagio`, mode 600). Only if every copy is lost: `systemctl stop ontagio`, `ontagio new-key`, `ontagio reset-2fa` for each person of the staff, `systemctl start ontagio`, step 8 again. For a backup without its key: `ontagio restore FILE --key-lost`, then the same |
| No SSH | Hetzner web console; Cloud Firewall; `firewall.sh off` |
| "not marked as the Ontagio server" | Wrong machine, or step 3 is missing |
| Server lost | New server, steps 2 to 5, then `server.key` and the newest backup as in the exercise, DNS to the new address |
| **You think somebody got in** | Do not reinstall. Close 80 and 443 in the Cloud Firewall, take a Hetzner snapshot, write down the time, call your data protection officer: the 72 h of the law may have begun |

## 16. Remove it

First export what the law or a contract obliges you to keep. Tell the clients, and stop the agents.

```sh
systemctl disable --now ontagio-staff ontagio ontagio-health.timer ontagio-backup.timer caddy
```

Now it is off and nothing is lost; you can start it again. To end it for good, delete the server, its Hetzner backups and
snapshots, the Storage Box and the DNS records on their websites. This cannot be undone. No script does it.

## Optional: WireGuard

Follow `deploy/wireguard/README.md` first. Then on this server:

1. Public DNS: `ingest.your-domain.es` → the server's **public** address. Let's Encrypt checks the name there, on 80 and 443. Only
   the clients' `/etc/hosts` says `10.77.0.1`. `caddy validate` accepts the listener together with our `Caddyfile`, and Caddy's
   documentation says that port 80 or 443 must be open from outside, which they are. It does not speak of a site bound to another
   address, so **try the certificate on a test server first.**
2. `server.env`: `WIREGUARD=yes`; then `firewall.sh try` and `keep`; UDP 51820 in the Cloud Firewall. Load `firewall.nft.example` of the
   WireGuard folder too: it keeps clients apart. The two tables work together.
3. Copy `wireguard/ingest.caddy` to `/etc/caddy/ontagio.d/` with your name in it, and `wireguard/caddy-after-tunnel.conf` to
   `/etc/systemd/system/caddy.service.d/ontagio-tunnel.conf`. `systemctl daemon-reload && systemctl restart caddy`.

Caddy must start after the tunnel: it cannot open `10.77.0.1` before that address exists, and then the public console does not
start either. The second file sets the order and tries again every 5 seconds. **If the tunnel is broken, the console is down too;**
remove `ingest.caddy` and restart Caddy to bring it back.

## The staff app

A second program for Ontagio's own people (`docs/staff.md`), on 127.0.0.1:8091. **It is installed but off.** Before you open it for real
customers, the data processing agreement must say that Ontagio's staff can look (`docs/decisions.md`, S10).

1. `ontagio add-staff`, if you did not do it in step 6. The setup code works for 24 hours.
2. `systemctl enable --now ontagio-staff`, then `curl -s http://127.0.0.1:8091/healthz`.
3. Safest is not to publish it. On your computer: `ssh -L 8091:127.0.0.1:8091 root@SERVER`, then open `http://localhost:8091` in Chrome or Firefox.
   (Its cookies are only for HTTPS; these two make an exception for `localhost`, Safari does not.)
4. Or with its own name: a DNS record `staff.console.your-domain.es`; in `/etc/caddy/Caddyfile` remove the `#` in front of the block at the end and put
   **your own fixed address** in `remote_ip` (several, with spaces). `caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile && systemctl restart caddy`.
   Everybody else gets no answer. The certificate still comes: Caddy answers Let's Encrypt itself, before the filter. The filter was tried with a real Caddy 2.11.9 on one machine, **not on a real server**: do the check from another network in step 10.
   **If you opened this block before 2026-12-26, correct it now.** It had `abort @outside` in a line of its own, and that stopped nobody: Caddy
   sorts directives by kind and ran it after `handle`. Updates do not change your `/etc/caddy/Caddyfile`. Copy the new block, in which `route`
   keeps the order, put in your name and address, validate and restart as above. The app also asks for a password and a code, so
   the page was open to everybody, but not the data.
5. Sign in, type the setup code, scan the picture, keep the recovery codes in the password manager. Then the checks of step 10.

| What | How it behaves |
|---|---|
| Start and stop | PostgreSQL belongs to `ontagio`. The staff app starts after it, ends before it and restarts with it. `systemctl stop ontagio-staff` stops only this one |
| `update.sh`, `rollback.sh` | It goes along. If only the staff app does not answer afterwards, they say so and the new release stays |
| `ontagio restore` | First `systemctl stop ontagio`: it stops both |
| Health check | Five failures in a row restart only the staff app |
| Settings | None of its own. The password of its database role is in `/var/lib/ontagio/staff.password`. It needs no backup: if the file is missing, the next start of `ontagio` makes a new one |
| Off again | `systemctl disable --now ontagio-staff`, put the `#` back, `systemctl restart caddy`, delete the DNS record |

## Caddy facts we rely on

Checked in its documentation on 2026-12-25: without `trusted_proxies` it ignores the client's `X-Forwarded-For` and writes the
connection's address ([reverse_proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)); a body over `max_size` gets 413
([request_body](https://caddyserver.com/docs/caddyfile/directives/request_body)); `admin off` also switches off `reload`
([options](https://caddyserver.com/docs/caddyfile/options)).
