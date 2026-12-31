<div align="center">

<img src="docs/img/mascot.svg" alt="The Ontagio mascot: a three-eyed monster with an alarm light, ringing a bell" width="640">

# Ontagio

**A web dashboard + agents for your SOC (security operations center).**<br>
A small agent on each server reports to one dashboard on your own computer.<br>
You see every alert in plain words, decide with the help of AI, and keep the 72 hours of the GDPR.

[How it works](#how-it-works) · [Try the demo](#try-it-in-two-minutes) · [Install](#install) · [Connect a server](#connect-your-first-server) · [Everyday use](#everyday-use) · [Privacy](#what-leaves-your-servers)

<img src="docs/img/desktop.png" alt="The desktop of Ontagio: agent team, alerts, tickets and a map of the network" width="900">

<sub>All pictures show the demo. Its data is invented.</sub>

</div>

> [!IMPORTANT]
> Ontagio is in a **test phase**. Use it to try things out, not yet to protect real customers. What is missing or untested is listed openly in [docs/todo.md](docs/todo.md).

## How it works

Ontagio has two parts, and optional AI:

| Part | Where it runs | What it does |
|---|---|---|
| 🖥️ **Web dashboard** | Your own computer, in the browser | Shows alerts, tickets, servers and breach cases. Here you decide |
| 📡 **Server agent** | On each server that you watch | Reads the logs you choose and reports what matters. It takes no orders |
| 🤖 **AI agents** (optional) | Inside the dashboard, with your own AI | Sort and explain alerts. They only suggest |

```mermaid
flowchart LR
  subgraph servers["Your servers"]
    A["Server agent<br>sign-ins, ports, services, disk"]
    W["Wazuh agent<br>system files"]
  end
  subgraph home["Your computer"]
    R["Rules"] --> D["Web dashboard<br>tickets L1 · L2 · L3"]
  end
  A -- "encrypted tunnel" --> R
  W -- "encrypted tunnel" --> R
  D <-- "numbers and stand-ins,<br>no names" --> M["Your AI model<br>(optional)"]
  D --> P(["A person decides"])
```

### One code connects any server

It does not matter if the server has **another IP address, another network or another country**. You always do the same: copy one code.

| Where is the server? | What you need |
|---|---|
| 🏠 **Local:** same home or office network | Only the code |
| 🌍 **External:** a rented or cloud server with a public IPv4 address | Only the code. The provider's firewall must let in **UDP 51820** (the installer shows the port) |
| 🏢 **Another network:** behind another router, without a public address | The code, and the free program [Tailscale](https://tailscale.com) on both computers |

Ontagio itself is never open to the internet: the dashboard answers only on your own computer, and servers reach it only through the tunnel.

**How the connection is made:**

1. The installer on the server shows **one code**.
2. You paste the code into the dashboard.
3. Your computer calls the server and both open an encrypted WireGuard tunnel. No port on your router has to be opened.
4. The agent reports about every 15 seconds. If your computer is off, up to 5000 events wait on the server and arrive later.

**What happens with an event:** fixed rules check it → it becomes a ticket on level L1, L2 or L3 → an AI agent may add a suggestion → a person closes it, passes it on, or opens a breach case.

## What it does

| | |
|---|---|
| 🔔 **Finds trouble** | Password guessing, a sign-in after many failures, new open ports, services that stop, full disks, changed system files |
| 💬 **Explains it** | Each alert says what happened, why it matters and what to do now |
| 🤖 **Lets AI help** | Agents sort and investigate alerts. They only suggest: **a person always decides** |
| ⏱️ **Counts the 72 hours** | If personal data got out, it keeps the clock and prepares the draft for the AEPD. It never sends it |
| 🔎 **Looks things up** | Drag an app such as Shodan onto an agent, and it may check a suspicious public address |
| 🔌 **Talks to your own AI** | Claude and other programs can read the state through [MCP](docs/mcp.md), read-only |
| 💾 **Keeps a backup** | Encrypted, every day, with an alert if one fails |

It is **free**: no plans and no prices. It speaks Spanish and English, and works without AI too. If you connect an AI model of another company, you pay for it there.

## Try it in two minutes

Nothing is installed as a service, and the data is thrown away at the next start.

```sh
sudo apt install -y git python3-venv postgresql
git clone https://github.com/merzmostafaei/ontagio.git
cd ontagio
./run.sh demo
```

It prints an address and a password. Open the address, sign in, and find the invented sign-in e-mail at `http://localhost:8090/demo/mail`.

## Install

On a computer that can stay on, with **Ubuntu 24.04** or **Parrot OS 7**, or newer.

| | With Wazuh | Without |
|---|---|---|
| Memory | 8 GB, better 16 | 2 GB |
| Free disk | 40 GB | 15 GB |
| Processor | 4 cores | 2 cores |

[Wazuh](https://wazuh.com) is a free program that notices when system files change. Everything else works without it.

```sh
git clone --recurse-submodules https://github.com/merzmostafaei/ontagio.git
cd ontagio
sudo ./deploy/laptop/install.sh          # add --without-wazuh for the small version
```

The installer asks before each change and ends with **`READY`**. If it stops halfway, run the same command again.

**Then sign in:**

1. Open **http://localhost:8090** on that computer and type your e-mail and password. You see a number.
2. Open **http://localhost:8025**, the mailbox of this computer, and click the link in the new message.
3. Type the number there. Done.

## Connect your first server

**1. On the server** (Linux), run:

```sh
git clone https://github.com/merzmostafaei/ontagio-agent.git
./ontagio-agent/install.sh
```

It ends with **one code**. The code works once; show it to nobody.

**2. In Ontagio**, open **Devices → Add a service**, paste the code and press **Connect**.

That is all, for a local or an external server. Did its IP address change later? Run `sudo ontagio-agent code` there and connect it again; its alerts and history stay.

For macOS and Windows, choose **Other ways** on the same page. Those two installers have not been tried on real computers yet.

## Everyday use

### An alert arrives

<img src="docs/img/alert.png" alt="An alert: what happened, why it matters, what to do now" width="900">

Read the green box first. Then choose: **Close: resolved**, **False alarm**, or pass it to another level. Were personal data affected? Open a breach case from the same window, and the 72-hour clock starts.

### Let AI agents help

<img src="docs/img/team.png" alt="The team: an agent with the app Shodan on level L1, people on L2 and L3" width="900">

1. Open **Team → Model and cost** and connect your own AI: Claude, another provider, or a model on your computer. Set a limit for the money.
2. Drag an agent onto a level: **L1** sorts, **L2** investigates, **L3** prepares the decision.
3. Drag an **app** onto the agent if it may look things up, for example an address in Shodan.
4. Press **✦** on any widget to ask what it means.

### See which system files changed

<img src="docs/img/wazuh.png" alt="The Wazuh page: changed files with time, service and level" width="900">

Many changes at once are normal after a system update.

### Useful commands

| On the computer of Ontagio | |
|---|---|
| `sudo ontagio-laptop status` | Is everything running? |
| `sudo ontagio-laptop stop` / `start` | Switch Ontagio off or on |
| `sudo ontagio-laptop backup /media/…/USB` | Backup to a USB stick, with the keys. **Write the password down somewhere else** |
| `sudo ontagio reset-password` | Forgot your password |

| On a connected server | |
|---|---|
| `sudo ontagio-agent status` | Is it sending? |
| `sudo ontagio-agent update` | Install the newest agent |
| `sudo ontagio-agent code` | A new code, to connect it again |

**Update Ontagio.** It makes a backup first, and goes back by itself if the new version does not start:

```sh
cd ontagio && git pull && git submodule update --init
sudo ./deploy/laptop/update.sh
```

## What leaves your servers

| Sent to your Ontagio | Never sent |
|---|---|
| Kind of event, time, name of the service | Lines or text of your logs |
| The address it came from | User names, messages, calls |
| Open ports, use of disk, memory and processor | Passwords and keys |
| Paths of changed system files, with Wazuh | What is inside those files |

- Your data stays on the computer where you installed Ontagio.
- An AI model reads only numbers, fixed words and stand-ins such as `ADDRESS-1`. An app such as Shodan gets the public address it looks up, and only after you agreed.
- Ontagio only watches. It runs no command on your servers and blocks nothing.

## Something does not work?

| | |
|---|---|
| The page looks old after an update | `Ctrl` + `Shift` + `R` |
| No sign-in e-mail | It is at http://localhost:8025, not in your normal mailbox |
| A server is silent | On that server: `sudo ontagio-agent status` |
| Wazuh shows nothing | Its page says why, and which command helps |
| Anything else | `sudo ontagio-laptop status`, then `journalctl -u ontagio -n 50` |

## Read more

[Full laptop guide](docs/laptop.md) ([فارسی](docs/fa/laptop.md)) · [AI agents](docs/agents.md) · [What is watched](docs/watch.md) · [Alerts by e-mail and Telegram](docs/alerts.md) · [On a server](docs/deploy.md) · [For developers](docs/development.md)

## License

Copyright (C) 2026 merzmostafaei

Ontagio is free software under the [GNU Affero General Public License, version 3](LICENSE) (AGPL-3.0-only). You may use, change and share it, also commercially. Whoever passes on a changed version, or lets others use one over a network, must offer them its source code under the same license. It comes without any warranty.

The parts of other people keep their own licenses: the libraries and fonts in `web/vendor/` ([texts](web/vendor/LICENSES.txt)), the Python packages ([list](docs/dependencies.md#licences)) and the map outlines (Natural Earth, public domain).
