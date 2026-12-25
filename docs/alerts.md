# E-mail and Telegram: what the owner has to set up

**State on 2026-12-25: built and tested with stand-ins only. No message has gone to a real provider or to Telegram.** Everything is off
until you fill it in. The settings file is `config/ontagio.local.json`; on the server `/etc/ontagio/ontagio.local.json`. It must stay
private (`chmod 600`), and Ontagio must be restarted after a change. A wrong or half-filled setting stops the start and says why.

## What an alert says

Ticket number, severity, a general title from a fixed list, for a breach case the time left of the 72 hours, and the address of the
console. Nothing else: no IP address, server, service, person, company name, log text or anything that somebody typed.

```
Ticket #12
Gravedad: alta
Caso de brecha abierto
Quedan 23 h 40 min de las 72 horas

https://console.your-domain.es/
```

Sent for: a new ticket of the chosen severity or higher (at first "high"), a ticket raised to L3, and an open breach case at 48, 24, 6 and 1
hours left and when the time is over (a case that is reopened goes on with these, none twice). At most 20 alerts per company and hour; the rest arrive together as "N more alerts".

## 1. The mail account

It sends the sign-in messages **and** the alerts. Without it, sign-in messages are only saved as files, and customers without an
authenticator app cannot enter without your help.

1. Choose a provider in the EU that offers SMTP for messages sent by programs, and accept its data processing agreement.
2. Use your own domain, for example `avisos@your-domain.es`. Make an account or SMTP key only for Ontagio, so that you can block it alone.
3. Ask the provider for these DNS records and put them where your domain is managed:

| Record | What for |
|---|---|
| SPF (`TXT` on the domain) | which servers may send for your domain. Only one SPF record per domain: add to it, do not make a second |
| DKIM (`TXT` or `CNAME`, name from the provider) | signs each message |
| DMARC (`TXT` on `_dmarc`) | what to do with messages that fail. Begin with `v=DMARC1; p=none; rua=mailto:you@your-domain.es`, read the reports, then `p=quarantine` |

   Without them many messages end in the spam folder.
4. Fill in:

```json
"base_url": "https://console.your-domain.es",
"mail": {
  "host": "smtp.provider.example",
  "port": 587,
  "security": "starttls",
  "user": "the user name from the provider",
  "password": "",
  "from": "Ontagio <avisos@your-domain.es>"
}
```

   Port 587 goes with `starttls`, port 465 with `tls`. There is no way without TLS, and a wrong certificate means nothing is sent.
   Put the password in this private file, or in the environment as `ONTAGIO_MAIL_PASSWORD`. Never in git or in a chat.
5. Restart. The start says "E-mail goes out through ...". Then sign in once with a customer account, and in **Ajustes → Avisos** switch
   e-mail on and press "Enviar una prueba". Look at the message's details: SPF, DKIM and DMARC should say "pass".

Alerts go to all active accounts of a company and to no other address.

## 2. The Telegram bot (optional)

**Telegram is an outside company, outside the EU.** It sees the few facts above, the time, and which Telegram account receives them.
It never gets addresses, names or logs from Ontagio. Bot messages are not end-to-end encrypted. If a client may not share that
much, use e-mail only.

1. In Telegram, open **@BotFather**, send `/newbot`, choose a name and a user name. Switch groups off with `/setjoingroups`.
2. Put the token in `"alerts": {"telegram_token": ""}` or in the environment as `ONTAGIO_TELEGRAM_TOKEN`. Whoever has it can write as your bot;
   `/revoke` in BotFather makes a new one. One bot serves the whole installation. Do not set a webhook for it.
3. Restart. The server needs to reach `api.telegram.org` on port 443; nothing has to come in.
4. Each client links a chat alone: **Ajustes → Avisos → Vincular un chat** shows a message such as `/start 12-…`; the client sends it to the
   bot. It works for 10 minutes and once. "Desvincular" stops it at once.

## 3. Messages to you, the operator

```json
"alerts": {"operator_email": "you@your-domain.es"}
```

You get an e-mail when the nightly backup or its copy fails, and when the health check restarts the console; at most one per hour of
each kind. It works without the database. It needs the mail account above. Try it on the server:

```sh
ontagio alert-operator backup_failed
```

The server cannot write to you when it is dead, and a backup that never starts raises no alert. Keep the uptime monitor and the weekly
look of `docs/deploy.md`, step 14. Better use an address that does not depend on this server.

## When something does not arrive

**Ajustes → Avisos** shows the last messages and why one failed. The server's log has the same words, never an address or a password.

| Word in the log | Meaning |
|---|---|
| `connection` | no answer: name, port, or an outgoing firewall. Hetzner blocks ports 25 and 465 for new accounts: use 587 |
| `certificate` | the server's certificate does not fit its name or is not trusted. Nothing was sent |
| `no_tls` | the server offers no TLS on this port. Nothing was sent |
| `login` | user, password or bot token not accepted |
| `address` | the receiver does not exist, or the person blocked the bot. Not tried again |
| `busy`, `refused` | the provider said "later" or "no"; often a limit, or a sender address that it does not allow |

A failed alert is tried again after 1, 5, 15 and 60 minutes, 4 hours and 12 hours, then given up. A message can arrive twice if the
program ends in the very moment of sending.
