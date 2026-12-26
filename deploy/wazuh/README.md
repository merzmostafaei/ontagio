# Wazuh for Ontagio (optional)

Wazuh collects logs from many machines and raises alerts. `ontagio_wazuh.py` in this folder reads those alerts and sends the few facts
Ontagio understands. For one or two servers the small Ontagio agent is enough and Wazuh is not needed.

**State: these files were checked with `docker compose config` only. They have never been started.** Try them on a test server first.

## What it needs

- A separate server, not the Ontagio server and not the development laptop.
- Memory: 4 GB for this manager (Wazuh's own minimum is 2 GB and 2 cores; it recommends 4 GB and 8 cores).
  The full Wazuh with its search engine and web pages needs 8 GB and 4 cores; it is not included, because Ontagio does not use it.
- Docker with Compose, and a VPN between this server and the machines it watches.

Version: 4.14.12. **Do not move to Wazuh 5.0**: it has a new rule format and moved detection into the indexer, so this
intake would not understand it.

## Start

1. Copy this folder to the server, then `cp .env.example .env && chmod 600 .env` and fill it in.
   `WAZUH_BIND` is the VPN address of this server. New Wazuh agents can register without a password, so ports 1514 and 1515 must
   never be reachable from the internet.
2. `docker compose config --quiet` must print nothing.
3. `docker compose up -d`, then `docker compose ps` and `docker compose logs --tail 50`.
4. After the first alert, `logs/alerts/alerts.json` exists.

The image also contains Filebeat and a vulnerability scanner that look for an indexer at `wazuh.indexer`. There is none here, so
messages that it cannot be reached are expected. To switch the scanner off, set `<enabled>no</enabled>` in the blocks
`<vulnerability-detection>` and `<indexer>` of `/var/ossec/etc/ossec.conf` (volume `etc`) and restart. If the container keeps
stopping, look for "Filebeat exited" in its log: the image stops when Filebeat stops.

Stop: `docker compose down`. This keeps the volumes and `logs/`.

## Connect the intake

This is for a customer who already has a Wazuh of their own. (The Wazuh of an Ontagio laptop is set up by `deploy/laptop/install.sh`.)

1. In Ontagio, **Servicios**, add a service for the server where Wazuh runs, and run its command there. This makes a key: `key` in
   `/var/lib/ontagio-agent/ID/agent.json`. Stop that agent (`systemctl disable --now ontagio-agent@ID`): one key, one program.
2. As root on that server:
   ```
   useradd --system --user-group --no-create-home --shell /usr/sbin/nologin ontagio-wazuh
   install -d /opt/ontagio-wazuh
   install -m 644 ontagio_wazuh.py /opt/ontagio-agent/current/ontagio_agent.py /opt/ontagio-wazuh/
   install -d -m 700 -o ontagio-wazuh -g ontagio-wazuh /var/lib/ontagio-wazuh
   install -m 600 -o ontagio-wazuh -g ontagio-wazuh example-wazuh.json /var/lib/ontagio-wazuh/wazuh.json
   install -m 644 ontagio-wazuh.service /etc/systemd/system/ && systemctl daemon-reload
   ```
   In `/var/lib/ontagio-wazuh/wazuh.json` set `url`, `key`, `bind` (if there is a tunnel) and `alerts_file` (here: the full path of
   `logs/alerts/alerts.json`, which the user `ontagio-wazuh` must be allowed to read).
3. `--show` prints what the last alerts would send, and sends nothing. Then `systemctl enable --now ontagio-wazuh`.

`"send_agent_names": false` (the default) sends no machine names. All machines then look like one in Ontagio, and a "service is
down" ticket is closed by a person, not by the "service is back" event. With `true` the service is shown as `ssh@web-01`.

Do not run the Ontagio agent and a Wazuh agent on the same machine for the same logs: every failed sign-in would count twice.

## What is translated

| Wazuh | Ontagio |
|---|---|
| sshd sign-in failed / accepted | `ssh.failed` / `ssh.accepted` |
| Asterisk registration failed | `sip.failed` |
| failed sign-in of any other program | `signin.refused` |
| Wazuh agent disconnected or stopped / started | `service.down` / `service.up` |
| MySQL, PostgreSQL, Postfix or DNS stopped; MySQL started | `service.down`; `service.up` |
| systemd unit failed | `service.failed_start` |
| program errors, HTTP 500 | `service.error` |
| new port in the list of open ports | `port.new` (one per alert, the lowest number) |
| disk full | `disk.high` |

Everything else stays on this server. Once an hour, and after `--show`, the intake prints how many alerts of which group and rule
number were not sent. Limits: Wazuh's own rules know the old Asterisk message ("Registration from ... failed for"), not the PJSIP
one; and PAM alerts are left out because sshd reports the same sign-in.

## Another product instead of Wazuh

Only `translate()` knows Wazuh. If the other product writes one JSON object per line, this is a complete intake:

```python
import time
import ontagio_wazuh

def translate(alert):
    if alert.get("type") != "login_failed":
        return None                         # only counted
    return {"kind": "signin.refused", "service": "shop", "ts": time.time(),
            "src_ip": ontagio_wazuh.address(alert.get("ip")), "data": {}}

ontagio_wazuh.main(translate)
```

The allowed kinds are in `server/ontagio/rules.py` (`KINDS`). Never put log text in `service` or `data`.
