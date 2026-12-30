# Testing on another computer

For a separate computer with Ubuntu 24.04 or Parrot OS 7, or newer. Everything stays on that computer. This is the branch `main`.

## Install

Full install, with Wazuh: 8 GB of memory (16 is better), 4 processor cores, 40 GB free.

```sh
sudo apt update && sudo apt install -y git gh
gh auth login
gh repo clone merzmostafaei/ontagio -- --recurse-submodules
cd ontagio
sudo ./deploy/laptop/install.sh
```

It asks before each change. Answer `y` to "Load Wazuh 4.14.12 (about 1.5 GB) and start it?"; that is the **Wazuh manager**, in Docker, reachable only inside the tunnel.
It ends with `READY`. (Without Wazuh, 2 GB, 2 cores and 15 GB are enough: add `--without-wazuh`. Running the installer again without it adds Wazuh later and keeps all data.)
 Then open http://localhost:8090; the sign-in e-mail is at http://localhost:8025.

**Ontagio is already installed there** (it makes a backup first, and goes back by itself if the new version does not start):

```sh
cd ~/ontagio
git fetch && git checkout main && git pull
git submodule update --init
sudo ./deploy/laptop/update.sh
```

If Wazuh is not there yet, run `sudo ./deploy/laptop/install.sh` afterwards.

## Connect a device

On the device (Ubuntu, Debian or Parrot; sign in to GitHub once with `gh auth login`):

```sh
gh repo clone merzmostafaei/ontagio-agent
./ontagio-agent/install.sh
```

It installs everything together: the Ontagio agent, WireGuard, the Wazuh agent, and Tailscale if the device has no public address. On a computer with a desktop all this happens in a window, which at the end shows **one code** with a button to copy it. Without a desktop, or with `sudo`, it happens in the terminal.
Afterwards the icon **Connect to Ontagio** (desktop and app menu) shows whether the device is connected, and makes a new code.
In Ontagio: Services → Add a service → paste the code → Connect. Nothing else. Leave the window of the device open until it says Connected (in the terminal: `DONE`).

- **Another network?** Both computers need Tailscale with the same account. The device's installer asks for it. On the computer of Ontagio, `sudo ./deploy/laptop/install.sh` installs it, and the page "Add a device" has a button to sign in. Once on each computer; never again after a restart.
- **The code** works once and for 24 hours, while the window is open. Until it is used, whoever has it could connect that device to their own Ontagio. A new one: the icon, or `sudo ontagio-agent code`
- **Wazuh came to Ontagio later?** Run `sudo ontagio-agent code` on the device again; it keeps its number, its history and its logs.
- **More logs:** on the page of the device "Connect again", choose them, and paste the command on the device.
- **Mac, Windows, or the computer of Ontagio itself:** "Other ways" below the code.

## Try, in this order

1. **By hand, no AI.** Connect a service (Servicios). On that machine type a wrong SSH password ten times. An alert must appear. Give it a note, pass it up, close it.
2. **Wazuh.** On the computer of Ontagio `sudo ontagio-laptop status` must show `ontagio-manager: active` and `ontagio-intake: active`; on the other machine `systemctl is-active wazuh-agent`.
   Wait about 15 minutes for its first look at all files. Then on the other machine: `sudo touch /etc/ontagio-test.conf && sudo systemctl restart wazuh-agent`.
   Within some minutes the alert "A system file of the server changed" should appear. Without the restart it looks only every 12 hours. Remove the file afterwards.
3. **Restart the computer.** Ontagio must come back by itself: `sudo ontagio-laptop status`.
4. **Backup.** `sudo ontagio-laptop backup`, and copy the files to a USB disk.
5. **Claude Code, last.** Equipo → Modelo y gasto → "Claude Code, con tu propia sesión". Follow the steps on the screen. `claude` must be installed and signed in for your normal user. Then add an agent, press Probar, and give it level L1.
   Probar uses invented alerts only. After that, facts of real alerts go to Anthropic, with stand-ins for addresses and names. For invented alerts only, stop after Probar.
6. **Look at the answers.** "Ver qué se envió" shows the exact text that left. Is the answer sensible? Is anything there that should not leave?
7. **Stop the helper** (`systemctl --user stop ontagio-claude`) and make another alert: it must come to you at once.

## If something fails

```sh
sudo ontagio-laptop status
journalctl -u ontagio -n 50 --no-pager
journalctl -u ontagio-manager -u ontagio-intake -n 80 --no-pager      # Wazuh
```

Write down the step and the message. These lines can hold addresses: look before you share them. Back to the version before: `sudo /opt/ontagio/current/deploy/server/rollback.sh`

The Wazuh part has never run for real; only its files were checked. If it fails, the rest of Ontagio goes on.
