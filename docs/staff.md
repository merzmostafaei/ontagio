# The staff app

A separate app for the people of Ontagio. Customers never see it, and their accounts do not work in it. Staff accounts do not work in the
customers' console.

```bash
./run.sh staff-demo     # invented companies; prints a password and three setup codes. http://localhost:8091
./run.sh add-staff      # a real account: e-mail, name, role, password. Shows the setup code once
./run.sh staff          # the real app
```

On a server: `docs/deploy.md`, "The staff app". It is off until you enable it.

## First sign-in

1. E-mail and password.
2. The setup code from `add-staff`. It works for 24 hours. A new one: `./run.sh reset-2fa`.
3. Scan the picture with an authenticator app and type its 6-digit code.
4. Keep the ten recovery codes in a password manager.

After that: password and a code from the app, every time. You are signed out after 30 minutes without use, and after 8 hours at most.

## Who can do what

| | staff (L1/L2) | operator | admin |
|---|---|---|---|
| Companies | only those assigned | all active ones | the list of all; inside, only those assigned |
| Tickets, agents, events | yes | yes | only if also assigned |
| Comment, raise to L3, close a ticket | yes | yes | only if also assigned |
| Breach cases and the 72 h clock | no | read only | no |
| Give and remove access to a company | no | no | yes |
| Deactivate or erase a person, deactivate a company | no | no | yes |
| Notices about payments and lost alerts | no | no | yes, read only |

Nobody here can say that something is a breach, change, approve or send a case, approve a response, switch the AI, change a plan or see
passwords and keys. **The company decides about a breach,** also after you closed the ticket. A ticket that it marked as a risk or a
breach can only be closed by the company. **Nothing is sent to the AEPD.** If you see a running clock, call the company.

## Good to know

- The company sees in its log that Ontagio looked and what Ontagio changed. It sees "Ontagio", not your name.
- **The company reads your comments.** Write no names and no personal data. A comment cannot be changed or deleted.
- Changes by an admin need password and code. A code works once: for the next change, wait for the next code.
- An admin also reviews what is offered in the catalog of agents ([agents.md](agents.md)): approve, reject, or disable for everybody. Each decision needs password, code and a reason, and is kept for ever. Who uses an agent is not shown.
- Deactivating somebody ends all assignments at once. The last active admin cannot be deactivated.
- Deactivating a company shows its open breach cases first. Finish them with the company before.
