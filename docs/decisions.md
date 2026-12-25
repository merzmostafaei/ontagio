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
