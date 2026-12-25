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
