# What a service has, and the alerts that follow

Everything is in one file: [web/watch.json](../web/watch.json). The server and the web pages read it. To add an item, an event type or a rule, change
this file, add nothing to the program, and run `./run.sh test test_watch.py`: each optional rule is tested automatically with a matching and a normal event.
A mistake in the file stops the start with the name of the rule. Texts are always `[Spanish, English]`.

- **`groups` → `items`**: the checklist. `id` (never change it later: it is stored), `name`, `why` (one line).
- **`events`**: types that a service may send itself ([docs/events.md of the agent](../agent/docs/events.md)). `suspicious`: shown in amber. `shows`: which
  items it points to, for the suggestion "this service also has…". `as`: it counts as an older kind of event.
- **`reasons`**: the words that a service may send as `reason`, each with its name. A log can never add one.
- **`rules`**:

| Field | What it is |
|---|---|
| `kind` | the event it looks at |
| `count` | how many in ten minutes, from the same address or service for basic rules, from the whole service for the others |
| `severity` | `low`, `medium`, `high`, `critical` |
| `basic: true` | always on, for every service |
| `for` | otherwise: the items that switch it on |
| `higher` | items that raise its severity one step |
| `leak: true` | with personal, health or financial data: one step higher, and the alert asks a person to look |
| `sudden: 5` | also at least five times the usual amount of the last seven days |
| `after` | only after so many events of another kind from the same address |
| `code: true` | the rule itself is in `rules.py`; only its texts are here |
| `what`, `why`, `next` | what happened, why it matters, what to do |

## Known bad addresses

Once a day Ontagio downloads a public list and compares it here with the addresses that the services report (`server/ontagio/badlist.py`). **No address of yours is sent anywhere**, and no AI is involved.

- **It got in** (SSH or a sign-in that worked): a serious alert, "Sign-in from a known bad address". If another serious alert already speaks of that sign-in, that one gets the remark instead.
- **It only tried:** no alert of its own, because such addresses knock on every server all day. It is counted in the widget "Direcciones peligrosas", and an alert that another rule opens says that the address is listed and is at least medium.

The list is [IPsum](https://github.com/stamparm/ipsum) (public domain), addresses that stand on at least three public lists, about 20 000. It can be wrong. If a download fails, the last good list stays in use and it is tried again every hour.
Settings, in `config/ontagio.local.json`: `"badlist": {"on": true, "url": "https://…", "hours": 24}`; any `https` list with one address per line works. Only addresses, no links: Ontagio does not collect links.
What came before the address was listed is not searched again.

## Promises, each with a test

- Ticks add rules and raise severities. They never hide or lower anything. A serious event without a tick becomes "Security warning from the service itself".
- A rule is shown as active only if its facts come: from the form of the log, from the agent itself, or because the program said so or already sent one.
- Ticks change only by a person's click. What the logs show becomes a question.
- No rule opens a breach case or starts the 72 hours.
- "False alarm" closes one alert. There is no way to silence a rule.

What people type under "Something else": `sudo ontagio other-items` on the computer of Ontagio (texts and days only, not who wrote them).

## Words from a log, and what a model reads

`type` and `reason` are chosen by whoever can write to the log, so they could carry an order for a model. An AI agent, and an AI connected over MCP, therefore
gets only words from the two lists `events` and `reasons`; any other word becomes `other`. A person sees the original as plain text, marked as not verified. The page of a
service counts such words for 30 days. If your own program uses a normal word that is missing, add it to `web/watch.json`.

Reasons: `wrong_password`, `wrong_code`, `unknown_user`, `blocked_account`, `expired_session`, `too_many_attempts`, `missing_permission`, `wrong_owner`, `role_changed`, `new_country`, `new_device`, `unusual_time`, `premium_number`, `international`, `high_cost`, `long_call`, `repeated_calls`, `no_invitation`, `known_spam`, `bulk_sending`, `high_usage`, `key_public`, `high_amount`, `card_refused`, `many_refunds`, `many_records`, `full_copy`, `dangerous_type`, `malware_found`, `too_large`, `not_on_list`, `timeout`, `connection_lost`, `out_of_memory`, `disk_full`, `bad_config`, `crashed`.
