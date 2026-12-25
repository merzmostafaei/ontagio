# The agent on a client's server

**State on 2026-12-25: prepared, never run under systemd.** The two units were read by `systemd-analyze` only. Try them on a test
server first, and look at the journal: the sandbox may refuse something we did not foresee.

The agent (`ontagio_agent.py`) reads logs and the state of the server and sends only the facts it recognises. It cannot change
anything and takes no orders. It needs Linux with systemd and Python 3.9 or newer, no packages, and outgoing HTTPS to the console.
`ontagio_wazuh.py` is only for a server with Wazuh: see the end of this page.

All commands are for a root shell (`sudo -i`) **on the client's server**.

| Where | What | Who |
|---|---|---|
| `/opt/ontagio-agent/` | the program | root writes, everybody may read |
| `/var/lib/ontagio-agent/agent.json` | settings with the key (token) | only `ontagio-agent`, 0600 |
| `/var/lib/ontagio-agent/agent.state.local.json` | what was read already, and events that still wait | only `ontagio-agent` |
| `/etc/systemd/system/ontagio-agent.service` | the unit | root |

## 1. Prepare `agent.json`

In the console: **Agentes** → add → save `agent.json`. Its key is shown once. Copy the file, `ontagio_agent.py` (same page) and
`ontagio-agent.service` (this folder) with `scp` to `/root/` on the client's server; not by e-mail or chat. Then edit `agent.json`:

- `logs`: which logs. `{"journal": "ssh.service", ...}` for systemd, `{"file": "/var/log/asterisk/messages", ...}` for a file. The
  parsers are `ssh`, `asterisk` and `lab`. On Debian and Ubuntu the ssh unit is `ssh.service`, on others often `sshd.service`.
- `services`: each with `unit` (asks systemd) or `url` (asks an address, for example `http://127.0.0.1:8080/healthz`).
- `disks`, `location`, `destinations`: see `agent/example-lab.json`.

## 2. Install

```sh
useradd --system --user-group --home-dir /var/lib/ontagio-agent --no-create-home --shell /usr/sbin/nologin ontagio-agent
install -d -m 755 /opt/ontagio-agent
install -m 644 /root/ontagio_agent.py /opt/ontagio-agent/
install -d -o ontagio-agent -g ontagio-agent -m 700 /var/lib/ontagio-agent
install -o ontagio-agent -g ontagio-agent -m 600 /root/agent.json /var/lib/ontagio-agent/agent.json
rm /root/agent.json                            # the only copy with the key is now the one above
install -m 644 /root/ontagio-agent.service /etc/systemd/system/
```

**Which logs it may read.** Give only what `agent.json` names:

| Log | Command |
|---|---|
| `"journal"` | `usermod -aG systemd-journal ontagio-agent`. Linux has no smaller right: the user can then read the whole journal. The program asks only for the units you name |
| `"file"` | the group of that file: `stat -c '%G %a' /var/log/asterisk/messages`, then for example `usermod -aG asterisk ontagio-agent`. Never the group `sudo`, `docker` or `root` |

## 3. Look before anything is sent

```sh
runuser -u ontagio-agent -- python3 -B /opt/ontagio-agent/ontagio_agent.py /var/lib/ontagio-agent/agent.json --show
```

This prints one message and sends nothing. "cannot read ..." means that a group is missing. The list of events is empty at first: it begins
with what happens from now on. `process` is empty for programs of other users, because only root may see their names;
the port itself is there. Giving the agent root for that is not worth it.

## 4. Start and check

```sh
systemctl daemon-reload
systemctl enable --now ontagio-agent
systemctl status ontagio-agent
journalctl -u ontagio-agent -n 20              # silence is good; "cannot send" and "cannot read" say why
```

| Check | Good result |
|---|---|
| The console, **Agentes** | active in about 30 seconds |
| `ls -l /var/lib/ontagio-agent` | both files `-rw-------`, owner `ontagio-agent` |
| `journalctl -u ontagio-agent \| grep -i -e denied -e 'not permitted'` | nothing |
| One wrong password by SSH from your computer | the console counts it within a minute |
| `systemd-analyze security ontagio-agent` | about 1.3 ("OK") |

If you watch a separate disk under `/home`, the sandbox hides it. Then `systemctl edit ontagio-agent` and write `[Service]` and
`ProtectHome=read-only`.

It starts again 30 seconds after any end, also after a restart of the server. While Ontagio does not answer, it keeps
up to 4500 events and then stops reading. Afterwards it goes on where it stopped, at most 5000 lines at a time, divided among the logs, as long as
the logs still have those lines. Ontagio refuses events older than 7 days. Lines of a *file* get the time at which they are read.

After a rotation it first finishes the old file, but only under the name `FILE.1` and not compressed. **If a file is rotated twice, or compressed
at once, while the agent is behind, the rest of those lines is lost and nobody is told.** In logrotate use `delaycompress`, and do not rotate by
size too often. The systemd journal does not have this problem as long as it is large enough.

**A log that cannot be read:** the third time in a row Ontagio opens the ticket "Service down" with the service `log: NAME`, and closes it when
all logs of that service can be read again. The reason is only on this server: `journalctl -u ontagio-agent`, "cannot read ...". With "Failed to
seek to cursor" the journal was replaced or damaged: stop the agent, delete `agent.state.local.json` (events that still wait are lost), start it. A log that can be read
but has nothing in it looks like a quiet server: do the check with one wrong password below step 4 after each change.

Version 0.1.0 (the console shows the number) could stop reporting after a long backlog and still look active. Update it: step 5.

## 5. Update

```sh
cp -p /opt/ontagio-agent/ontagio_agent.py /root/ontagio_agent.py.before
install -m 644 /root/ontagio_agent.py /opt/ontagio-agent/      # the new file from the console
# step 3 again, then:
systemctl restart ontagio-agent && journalctl -u ontagio-agent -n 20
```

To go back, install the `.before` file and restart. Settings and waiting events stay. After a change in `agent.json`: only
`systemctl restart ontagio-agent`. **New key:** add a new agent in the console, put its key into `agent.json`, restart, check, and remove
the old agent in the console.

## 6. Remove

```sh
systemctl disable --now ontagio-agent
rm /etc/systemd/system/ontagio-agent.service && systemctl daemon-reload
rm -r /opt/ontagio-agent /var/lib/ontagio-agent
userdel ontagio-agent
```

Then remove the agent in the console: that ends its key. Do this first if you think that somebody has the key.

## With Wazuh (optional)

On the server with the Wazuh manager, `deploy/wazuh/README.md`. The same steps with these names:

- User and folder `ontagio-wazuh`, `/var/lib/ontagio-wazuh/wazuh.json` (from `agent/example-wazuh.json`), unit `ontagio-wazuh.service`.
- Both programs go to `/opt/ontagio-agent/`: `ontagio_wazuh.py` uses `ontagio_agent.py`. The console offers only the second one; take
  the first from the `agent` folder of the release.
- Rights, Wazuh installed from packages: `usermod -aG wazuh ontagio-wazuh`. That group can also read Wazuh's settings.
- Rights, Wazuh in Docker: `stat -c %g logs/alerts` gives a number, often 999. `systemctl edit ontagio-wazuh`, and write `[Service]` and
  `SupplementaryGroups=999` with your number. The number may belong to another group of this machine: look with `getent group 999`.
  The folder with the alerts must not be under `/root` or `/home`: the sandbox hides them.
- Look first: the command of step 3 with `ontagio_wazuh.py` and `wazuh.json`. With Docker add the group: `runuser -u ontagio-wazuh -G 999 -- ...`
  (`-G` needs the name or number of a group that exists here).

Do not run the agent and Wazuh for the same logs of the same machine: each failed sign-in would count twice.
