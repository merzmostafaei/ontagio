# What a service has, and the alerts that follow

Everything is in one file: [web/watch.json](../web/watch.json). The server and the web pages read it. To add an item, an event type or a rule, change
this file, add nothing to the program, and run `./run.sh test test_watch.py`: each optional rule is tested automatically with a matching and a normal event.
A mistake in the file stops the start with the name of the rule. Texts are always `[Spanish, English]`.

- **`groups` → `items`**: the checklist. `id` (never change it later: it is stored), `name`, `why` (one line).
- **`events`**: types that a service may send itself ([docs/events.md of the agent](../agent/docs/events.md)). `suspicious`: shown in amber. `shows`: which
  items it points to, for the suggestion "this service also has…". `as`: it counts as an older kind of event.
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

## Promises, each with a test

- Ticks add rules and raise severities. They never hide or lower anything. A serious event without a tick becomes "Security warning from the service itself".
- A rule is shown as active only if its facts come: from the form of the log, from the agent itself, or because the program said so or already sent one.
- Ticks change only by a person's click. What the logs show becomes a question.
- No rule opens a breach case or starts the 72 hours.
- "False alarm" closes one alert. There is no way to silence a rule.

What people type under "Something else": `sudo ontagio other-items` on the computer of Ontagio (texts and days only, not who wrote them).
