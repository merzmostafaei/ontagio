#!/bin/sh
# sudo ./deploy/laptop/install.sh [--without-wazuh] [--yes]
# Installs Ontagio on a computer with Ubuntu or Parrot OS that is used only for Ontagio. It checks the hardware first and asks before each change. It can be
# run again at any time: it keeps data, keys and settings, and only repairs or adds what is missing. For a newer version: update.sh.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/../server/lib.sh"
. "$HERE/common.sh"
WAZUH=yes
while [ $# -gt 0 ]; do
    case "$1" in --without-wazuh) WAZUH= ;; --yes) YES=yes ;; *) die "usage: sudo ./deploy/laptop/install.sh [--without-wazuh] [--yes]" ;; esac
    shift
done
MAILPIT=1.35.1
AMD64=f4c0d62fcb32faa9747037990dc7667a255224055c9ed482511448fd85e94e20
ARM64=50d1fbf5d9bb63c0eb283ec6061ae3bbe22ad37ec18115687303355514730874

# --- 1. the computer. Nothing is changed here.
[ "$(id -u)" -eq 0 ] || die "run it with sudo"
. /etc/os-release
supported "${ID:-}" "${VERSION_ID:-}" || die "this needs Ubuntu 24.04 or Parrot OS 7, or newer. Here: ${PRETTY_NAME:-unknown}"
[ -d /run/systemd/system ] || die "systemd is not running here"
MACHINE=$(uname -m)
case "$MACHINE" in x86_64) ARCH=amd64 SUM=$AMD64 ;; aarch64) ARCH=arm64 SUM=$ARM64 ;; *) die "this processor ($MACHINE) is not supported" ;; esac
MEMORY=$(($(sed -n 's/^MemTotal: *\([0-9]*\).*/\1/p' /proc/meminfo) / 1024))
CORES=$(nproc)
mkdir -p /var/lib
FREE=$(($(df -Pk /var/lib | awk 'NR==2 {print $4}') / 1048576))
need_memory=1800 need_disk=15 need_cores=2
[ -z "$WAZUH" ] || { need_memory=7000 need_disk=40 need_cores=4; }
OLD=$(current)
[ -z "$OLD" ] || need_disk=5
echo
echo "  This computer: $PRETTY_NAME, $CORES processors, $MEMORY MB memory, $FREE GB free"
bad=
[ "$MEMORY" -ge "$need_memory" ] || { bad=yes; echo "  TOO LITTLE MEMORY: $need_memory MB are needed"; }
[ "$FREE" -ge "$need_disk" ] || { bad=yes; echo "  TOO LITTLE SPACE: $need_disk GB must be free"; }
[ "$CORES" -ge "$need_cores" ] || { bad=yes; echo "  TOO FEW PROCESSORS: $need_cores are needed"; }
[ -z "$bad" ] || { [ -z "$WAZUH" ] || echo "  Without Wazuh Ontagio needs much less: sudo ./deploy/laptop/install.sh --without-wazuh"; die "nothing was changed"; }
[ -z "$WAZUH" ] || [ "$MEMORY" -ge 15000 ] || echo "  It is enough. With Wazuh, 16 GB would be better."
[ ! -e "$KEYS/target" ] || cmp -s "$KEYS/target" /etc/machine-id || die "$KEYS/target belongs to another computer. This looks like a copied disk: read docs/laptop.md, part restore."

# --- 2. the packages
echo
echo "  Ontagio will use this computer only for itself. It asks before each step. A step that is done already is not asked again."
echo
PACKAGES="postgresql python3-venv curl nftables wireguard-tools age"
if [ -n "$WAZUH" ]; then           # a Docker that is here already stays, also if it did not come from the system's packages
    docker=$(docker_packages "$ID")
    { command -v docker && command -v dockerd; } > /dev/null || PACKAGES="$PACKAGES ${docker% *}"
    docker compose version > /dev/null 2>&1 || PACKAGES="$PACKAGES ${docker##* }"
fi
MISSING=
for p in $PACKAGES; do
    [ "$(dpkg-query -W -f '${Status}' "$p" 2> /dev/null)" = "install ok installed" ] || MISSING="$MISSING $p"
done
if [ -n "$MISSING" ]; then
    ask "Install these packages of $NAME:$MISSING?" || die "stopped. Nothing was changed."
    # Ontagio runs its own database. Without this, the package would also start an unused one.
    if [ ! -e /etc/postgresql-common/createcluster.conf ]; then
        mkdir -p /etc/postgresql-common
        echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.conf
    fi
    DEBIAN_FRONTEND=noninteractive apt-get update -qq
    # --no-remove: if a package would push out one that you have, it stops and changes nothing
    # shellcheck disable=SC2086
    DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get install -y -qq --no-remove --no-install-recommends $MISSING > /dev/null || die "the packages could not be installed"
fi

# --- 3. the program
if [ -z "$OLD" ] || ! id ontagio > /dev/null 2>&1; then
    ask "Create the system user \"ontagio\" and the folders /opt/ontagio (program), $DATA (data) and /etc/ontagio (settings)?" || die "stopped. Only the packages were installed."
    id ontagio > /dev/null 2>&1 || useradd --system --user-group --home-dir "$DATA" --no-create-home --shell /usr/sbin/nologin ontagio
fi
mkdir -p "$RELEASES" "$DATA" "$(dirname "$SETTINGS")" "$UNITS" "$KEYS"
chown ontagio:ontagio "$DATA" "$(dirname "$SETTINGS")"
chmod 700 "$DATA" "$(dirname "$SETTINGS")" "$KEYS"
cp /etc/machine-id "$KEYS/target"
if [ -z "$OLD" ]; then
    archive_of_clone
    VERSION=$(version_of "$ARCHIVE")
    say "installing release $VERSION (some minutes)"
    ready "$VERSION" || make_release "$ARCHIVE" "$VERSION"
    switch_to "$VERSION"
    rm -rf -- "${ARCHIVE_DIR:?}"
else
    say "release $OLD is installed and stays. For a newer one: sudo ./deploy/laptop/update.sh"
fi
ln -sfn "$OPT/current/deploy/server/ontagio.sh" /usr/local/sbin/ontagio
ln -sfn "$KIT/ontagio-laptop.sh" /usr/local/sbin/ontagio-laptop
[ -n "$WAZUH" ] || ! with_wazuh || WAZUH=yes

# --- 4. secrets of this computer, made here and nowhere else
if [ ! -e "$SETTINGS" ]; then
    (umask 077; python3 - "$SETTINGS" "$CONSOLE" << 'PY'
import json, secrets, sys
json.dump({"base_url": sys.argv[2], "mail": {"host": "127.0.0.1", "port": 1025, "security": "local", "from": "Ontagio <ontagio@laptop.local>"},
           "services": {"tunnel": True}, "wazuh": {"key": ""}}, open(sys.argv[1], "w"), indent=2)
PY
    )
    chown ontagio:ontagio "$SETTINGS"
fi
[ -s "$KEYS/backup.key" ] || (umask 077; age-keygen -o "$KEYS/backup.key" 2> /dev/null)
[ -e "$KEYS/laptop.env" ] || echo "# Folder of the daily encrypted backups. Best on another disk, for example /media/me/usb
BACKUP_FOLDER=/var/backups/ontagio" > "$KEYS/laptop.env"

if ! /opt/ontagio-mailpit/mailpit version 2> /dev/null | grep -q "v$MAILPIT"; then
    ask "Load Mailpit $MAILPIT from GitHub? It is the mailbox where you read your sign-in e-mails, only on this computer" || die "stopped. Without it nobody can sign in. Run the same command to go on."
    t=$(mktemp -d)
    curl -fsSL -o "$t/m.tar.gz" "https://github.com/axllent/mailpit/releases/download/v$MAILPIT/mailpit-linux-$ARCH.tar.gz" || die "Mailpit could not be loaded. Run the same command to go on."
    echo "$SUM  $t/m.tar.gz" | sha256sum -c --quiet || die "Mailpit has a wrong checksum. It was not installed."
    tar -xzf "$t/m.tar.gz" -C "$t" mailpit
    mkdir -p /opt/ontagio-mailpit
    install -m 755 "$t/mailpit" /opt/ontagio-mailpit/mailpit
    rm -rf -- "${t:?}"
fi

# --- 5. what starts with the computer
install_laptop_units
if command -v ufw > /dev/null && ufw status | grep -q '^Status: active' && ! ufw status | grep -q ontagio0; then
    ask "Let your connected servers reach the entrance for agents through the firewall ufw? Only inside the tunnel" || die "stopped. Without it no server can send. Run the same command to go on."
    ufw allow in on ontagio0 to any port 8092,1514,1515 proto tcp comment ontagio > /dev/null
fi
if ! systemctl is-enabled ontagio-tunnel > /dev/null 2>&1; then
    ask "Start the tunnel, the mailbox and the daily backup, now and with the computer?" || die "stopped. Run the same command to go on."
fi
systemctl enable -q ontagio ontagio-tunnel ontagio-mailpit ontagio-laptop-backup.timer
systemctl start ontagio-tunnel ontagio-mailpit ontagio-laptop-backup.timer
start_backup_wish
if ! systemctl is-enabled ontagio-awake > /dev/null 2>&1; then
    if ask "Keep the laptop awake while it is plugged in, also with the lid closed? On battery it sleeps as always"; then systemctl enable -q --now ontagio-awake
    else say "then Ontagio does not watch while the laptop sleeps. To change it: sudo systemctl enable --now ontagio-awake"; fi
fi

# --- 6. your account
if ! healthy; then             # not "is it active": without an account it starts again and again
    # server.key alone says nothing: it is there from the first try, also if that ended before there was an account.
    if [ ! -e "$DATA/server.key" ] && [ -z "$YES" ] && ask "Do you have a backup of another Ontagio laptop that should be put back here?"; then
        printf 'ontagio: full path of the file ...-data.age: '; read -r data
        printf 'ontagio: full path of the file ...-keys.age: '; read -r keys
        "$KIT/ontagio-laptop.sh" restore "$data" "$keys" || die "it was not put back. Run the same command to go on."
        touch "$KEYS/account"
    fi
    if [ ! -e "$KEYS/account" ]; then
        echo
        echo "  Now your own account. The company name, your e-mail and a password of 12 characters or more (you do not see it while you type):"
        until ontagio add-user; do { [ -z "$YES" ] && ask "No account was made. Try again?"; } || die "stopped. Run the same command to go on."; done
        touch "$KEYS/account"
        echo
        if ask "Are you the owner of this installation? Then only this account sees the backup of Ontagio"; then ontagio internal-account on || say "later: sudo ontagio internal-account on"; fi
    fi
    systemctl reset-failed ontagio 2> /dev/null || :
    systemctl restart ontagio
fi
wait_healthy || die "Ontagio does not answer. See: journalctl -u ontagio -n 50"
touch "$KEYS/account"

# Devices in other networks. Whoever says no can run the same command again later.
if ! command -v tailscale > /dev/null && [ -z "$YES" ]; then
    if ask "Install Tailscale? Only needed for devices in another network than this computer. It is a program of another company and needs a free account"; then
        install_tailscale "$ID" "${VERSION_CODENAME:-}"
        ! command -v tailscale > /dev/null || tailscale up --accept-dns=false --timeout=10m || say "it is not signed in. Later: sudo tailscale up"
    fi
fi

# --- 7. Wazuh, last: everything else works without it
if [ -n "$WAZUH" ] && ! with_wazuh; then
    if ask "Load Wazuh 4.14.12 (about 1.5 GB) and start it? It tells you when files of the system change on your servers"; then
        [ -s "$KEYS/wazuh.env" ] || (umask 077; python3 -c 'import secrets; print("WAZUH_API_USER=ontagio\nWAZUH_API_PASSWORD=" + secrets.token_urlsafe(24) + "aA1.")' > "$KEYS/wazuh.env")
        mkdir -p /var/lib/ontagio-manager/logs /var/lib/ontagio-intake
        chmod 700 /var/lib/ontagio-intake
        install -m 644 "$KIT/wazuh-manager.conf" "$KEYS/wazuh-manager.conf"
        python3 - "$SETTINGS" /var/lib/ontagio-intake/wazuh.json << 'PY'
import json, os, secrets, sys
settings, intake = sys.argv[1:]
c = json.load(open(settings))
c.setdefault("wazuh", {})["key"] = c.get("wazuh", {}).get("key") or secrets.token_urlsafe(40)
with open(settings, "r+") as f:                 # the same file, so owner and rights stay
    f.truncate()
    json.dump(c, f, indent=2)
with os.fdopen(os.open(intake, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
    json.dump({"url": "http://127.0.0.1:8090", "key": c["wazuh"]["key"], "central": True, "alerts_file": "/var/lib/ontagio-manager/logs/alerts/alerts.json"}, f)
PY
        systemctl restart ontagio
        systemctl enable -q --now ontagio-manager ontagio-intake || say "Wazuh does not start. Ontagio works without it. See: journalctl -u ontagio-manager"
        wait_healthy || die "Ontagio does not answer. See: journalctl -u ontagio -n 50"
    else
        say "without Wazuh. To add it later, run the same command again."
    fi
fi
echo
say "READY. On this computer open $CONSOLE"
say "Your sign-in e-mails: http://localhost:8025"
say "Now make the first backup, and keep it on another device: sudo ontagio-laptop backup /path/to/your/usb"
