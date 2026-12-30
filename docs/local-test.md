# Testing on another computer

For a separate computer with Ubuntu 24.04 or Parrot OS 7, or newer. Everything stays on that computer. This is the branch `soc-os`; it is not merged into `main`.

## Install

With Wazuh it needs 8 GB of memory and 40 GB free; without Wazuh 2 GB and 15 GB. Start without it.

```sh
sudo apt update && sudo apt install -y git gh
gh auth login
gh repo clone merzmostafaei/ontagio -- --recurse-submodules --branch soc-os
cd ontagio
sudo ./deploy/laptop/install.sh --without-wazuh
```

It asks before each change and ends with `READY`. Then open http://localhost:8090; the sign-in e-mail is at http://localhost:8025.

**Ontagio is already installed there** (it makes a backup first, and goes back by itself if the new version does not start):

```sh
cd ~/ontagio
git fetch && git checkout soc-os && git pull
git submodule update --init
sudo ./deploy/laptop/update.sh
```

## Try, in this order

1. **By hand, no AI.** Connect a service (Servicios). On that machine type a wrong SSH password ten times. An alert must appear. Give it a note, pass it up, close it.
2. **Restart the computer.** Ontagio must come back by itself: `sudo ontagio-laptop status`.
3. **Backup.** `sudo ontagio-laptop backup`, and copy the files to a USB disk.
4. **Claude Code, last.** Equipo → Modelo y gasto → "Claude Code, con tu propia sesión". Follow the steps on the screen. `claude` must be installed and signed in for your normal user. Then add an agent, press Probar, and give it level L1.
   Probar uses invented alerts only. After that, facts of real alerts go to Anthropic, with stand-ins for addresses and names. For invented alerts only, stop after Probar.
5. **Look at the answers.** "Ver qué se envió" shows the exact text that left. Is the answer sensible? Is anything there that should not leave?
6. **Stop the helper** (Ctrl+C) and make another alert: it must come to you at once.

## If something fails

```sh
sudo ontagio-laptop status
journalctl -u ontagio -n 50 --no-pager
```

Write down the step and the message. These lines can hold addresses: look before you share them. Back to the version before: `sudo /opt/ontagio/current/deploy/server/rollback.sh`
