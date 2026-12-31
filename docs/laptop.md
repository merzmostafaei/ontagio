# Ontagio on a laptop

For a separate laptop that is used only for Ontagio and always plugged in. Type the commands in its terminal. [این راهنما به فارسی](fa/laptop.md)

> This is a test setup, not yet for real customers. What is missing or untested: [todo.md](todo.md).

## 1. Which laptop

| | With Wazuh | Without |
|---|---|---|
| System | Ubuntu 24.04 or Parrot OS 7, or newer | the same |
| Memory | 8 GB, better 16 | 2 GB |
| Free disk | 40 GB | 15 GB |
| Processor | 4 cores | 2 cores |

Wazuh tells you when system files of your servers change. Everything else works without it. The installer checks the hardware first and changes nothing if it is too small.

## 2. Install

```sh
sudo apt update && sudo apt install -y git
git clone --recurse-submodules https://github.com/merzmostafaei/ontagio.git
cd ontagio
sudo ./deploy/laptop/install.sh          # add --without-wazuh for the small version
```

It asks before each change: `y` and Enter means yes, only Enter means no.

- `Do you have a backup of another Ontagio laptop`: no, for a new installation.
- `Install Tailscale`: only needed for devices in another network.
- `Load Wazuh`: yes, if you want it (about 1.5 GB).
- Your account: company, e-mail, name and a password of 12 characters or more. You do not see it while you type.
- `Are you the owner of this installation?`: yes, if this is your own installation. Then your account sees the backup of Ontagio. Every account has every feature.

At the end it says `READY`. If it stopped halfway, run the same command again; it goes on from there and leaves data, keys and settings alone.

## 3. Sign in

1. On that laptop open `http://localhost:8090`.
2. Type your e-mail and password. You see a number.
3. In another tab open `http://localhost:8025`. It is the mailbox of this laptop; no e-mail leaves it.
4. Open the new e-mail, click the link, type the number and confirm.

Both pages open only on this laptop. Forgot the password? `sudo ontagio reset-password`

## 4. Connect a device

**Linux, the easy way.** On the device:

```sh
git clone https://github.com/merzmostafaei/ontagio-agent.git
./ontagio-agent/install.sh
```

It installs the agent, WireGuard, the Wazuh agent and, if needed, Tailscale, and shows **one code**. In Ontagio: Devices → Add a service → paste the code → Connect.
Leave the window on the device open until it says `DONE`. The code works once; show it to nobody. A new one: the icon "Connect to Ontagio", or `sudo ontagio-agent code`

Is the device in another network? Then **both** computers need Tailscale with the same account.

**macOS, Windows, or to choose the logs yourself:** Devices → Add a service → Other ways. The page leads you step by step.

The laptop calls the device, so open no port on your router.

## 5. Everyday use

| | |
|---|---|
| How is everything? | `sudo ontagio-laptop status` |
| Switch Ontagio off | `sudo ontagio-laptop stop` |
| Switch it on again | `sudo ontagio-laptop start` |
| What did people write under "something else"? | `sudo ontagio other-items` |
| The page where Ontagio's staff reviews agents | `sudo ontagio-laptop staff on` / `off` |
| Allow an AI model on this laptop | `sudo ontagio allow-model on` / `off` |
| The owner's account (sees the backup) | `sudo ontagio internal-account on` / `off` |

Everything starts with the laptop, and starts again if it crashes. If you agreed in the installer, the laptop does not sleep while it is plugged in, even with the lid closed. On battery it sleeps as always.

When Ontagio is off, your services go on as usual. Events wait on the device (up to 5000) and are sent later. If there were more, the page of that service shows how many were lost.

## 6. Update

```sh
cd ~/ontagio
git checkout main && git pull
git submodule update --init
sudo ./deploy/laptop/update.sh
```

It makes a backup first. If the new version does not work, the old one comes back by itself. Then on each device: `sudo ontagio-agent update`

**Back to the version before:** `sudo /opt/ontagio/current/deploy/server/rollback.sh`

### Watch this laptop too

Devices → Add a service → tick "It is this same computer" and paste the command in its terminal. It needs no tunnel, and Wazuh is not installed for it. Whoever breaks into this computer also reaches Ontagio, so keep Ontagio away from important servers.

### AI agents

Everything works without AI. To use it: **Team → Model and cost**, connect a model with your own key and a monthly limit, test an agent, and give it a level under **Posts**. More: [agents.md](agents.md).

**A model on this laptop** (for example Ollama): first `sudo ontagio allow-model on` and type `127.0.0.1:11434`; then use the address `http://127.0.0.1:11434/v1` on the page.

**Your own Claude Code, without an API key (experimental):** choose it under Model and cost, then run this as your normal user, **without sudo**:

```sh
python3 -B /opt/ontagio/current/helper/ontagio_claude.py connect
```

The browser opens; allow it in Ontagio. From then on the helper starts when you sign in to the computer. To switch it off: `systemctl --user disable --now ontagio-claude`.
It uses your own Claude plan, with its limits and [terms](https://code.claude.com/docs/en/legal-and-compliance). Anthropic has not confirmed that it allows this, and may restrict it. The recommended way is an API key or a local model.
Your Claude login stays inside Claude Code. Ontagio neither asks for it nor sees it. When the helper is off, alerts go straight to you.

**To review agents of the catalog:** run `sudo ontagio add-staff` once (role `admin`, with another e-mail than your own account) and keep the setup code. Then `sudo ontagio-laptop staff on` and open `http://localhost:8091`.

## 7. Backup

Plug in a USB disk and use its path:

```sh
sudo ontagio-laptop backup /media/$USER/MYUSB
```

It makes two encrypted files:

- `…-data.age`: the data
- `…-keys.age`: the keys and settings, locked with a password that it asks for

**Write that password on paper and keep it somewhere else.** Without it the backup cannot be opened on another laptop, and there is no other way.

Every night an encrypted backup of the data also goes to `/var/backups/ontagio`; the last 14 stay. They are on the disk of this laptop and are lost with it. To send them to a USB disk, change `BACKUP_FOLDER=` in `/etc/ontagio-server/laptop.env`.

In Ontagio, **Settings → Backup** shows when the last one was made and where it is. There you can change the time or make one now. If a backup fails or is missing for two days, an alert opens. Deleting and putting back is possible only with the commands of this guide.

## 8. Put a backup back

**On the same laptop** (only the data file is needed):

```sh
sudo ontagio-laptop restore /full/path/ontagio-…-data.age
```

**On a new laptop:**

1. Switch the old laptop off and keep it off. Two laptops with the same keys disturb each other.
2. Install as in part 2. At `Do you have a backup of another Ontagio laptop` answer `y` and give the full paths of both files, then the password of the keys.
3. The devices connect again by themselves within some minutes.

The data from before is not deleted; it stays in the database under another name.

## 9. If the network blocks UDP

The tunnel (WireGuard) uses UDP: the laptop sends to a port from 51820 to 51839 of the device. Some networks (hotels, universities, companies) block that. The sign: the page says that the server does not answer, although the web works.

1. Connect the laptop to a mobile hotspot for a few minutes. If it works there, the network is the reason.
2. Use another network, or ask its administrator to allow **outgoing** UDP to the address of your server. No incoming port is needed.
3. If the hotspot does not help, look at the firewall of the server: in the panel of its provider the UDP port from the command (usually 51820) must be open.

After sleep or a change of wifi, the tunnel connects again by itself.

## 10. If something does not work

| Problem | What to do |
|---|---|
| The page does not open | `sudo ontagio-laptop status`, then `journalctl -u ontagio -n 50` |
| No sign-in e-mail | `systemctl status ontagio-mailpit` |
| "The tunnel is not running" | `systemctl status ontagio-tunnel` |
| The new version has a problem | `sudo /opt/ontagio/current/deploy/server/rollback.sh` |

The installer does not encrypt the disk. If yours is not encrypted, whoever holds the laptop can read the data: keep it in a safe place.
