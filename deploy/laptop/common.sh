# shellcheck shell=sh
# For the scripts of the laptop; ../server/lib.sh must be loaded before.
HERE=$(cd "$HERE/../server" && pwd)          # where lib.sh looks for ontagio.sh
KIT=$OPT/current/deploy/laptop
KEYS=$ROOT/etc/ontagio-server             # root only: backup.key, laptop.env
TUNNEL_KEY=$ROOT/etc/ontagio-tunnel/private.key
CONSOLE=http://localhost:8090

YES=
ask() {
    [ -z "$YES" ] || return 0
    printf 'ontagio: %s [y/N] ' "$1"
    read -r answer || answer=
    case "$answer" in y|Y|yes|s|S|si|sí) return 0 ;; esac
    return 1
}

# supported ID VERSION_ID, both from /etc/os-release. Parrot 7 is Debian 13 underneath.
supported() {
    case "$1" in ubuntu) least=24 ;; parrot) least=7 ;; *) return 1 ;; esac
    major=${2%%.*}
    case "$major" in ''|*[!0-9]*) return 1 ;; esac
    [ "$major" -ge "$least" ]
}

# docker_packages ID: Docker for the Wazuh manager; the last one is "docker compose". Ubuntu's docker.io brings the command "docker" along.
# In Debian and Parrot it is a package of its own, and without apparmor Docker starts no container where the kernel uses AppArmor.
docker_packages() {
    case "$1" in parrot) echo "docker.io docker-cli apparmor docker-compose" ;; *) echo "docker.io docker-compose-v2" ;; esac
}

# The page may choose the time of the backup and ask for one. After the units are there.
start_backup_wish() {
    systemctl enable -q --now ontagio-backup-wish.path
    systemctl start ontagio-backup-wish.service || say "the page Settings cannot change the backup yet. See: journalctl -u ontagio-backup-wish"
}

install_laptop_units() {
    for unit in "$OPT"/current/deploy/laptop/systemd/*; do install -m 644 "$unit" "$UNITS/"; done
    mkdir -p "$UNITS/ontagio.service.d"
    install -m 644 "$OPT/current/deploy/laptop/laptop.conf" "$UNITS/ontagio.service.d/laptop.conf"
    mkdir -p "$UNITS/ontagio-staff.service.d"
    install -m 644 "$OPT/current/deploy/laptop/staff.conf" "$UNITS/ontagio-staff.service.d/laptop.conf"
    systemctl daemon-reload
}

# Tailscale, a program of another company: with it Ontagio finds devices in other networks, also behind a router. TAILSCALE_KEY signs its packages.
TAILSCALE_KEY=3e03dacf222698c60b8e2f990b809ca1b3e104de127767864284e6c228f1fb39
install_tailscale() {       # install_tailscale ID CODENAME, from /etc/os-release
    case "$1" in parrot) place="debian trixie" ;; *) place="$1 $2" ;; esac
    t=$(mktemp)
    if ! curl -fsSL -o "$t" "https://pkgs.tailscale.com/stable/${place% *}/${place#* }.noarmor.gpg" || ! echo "$TAILSCALE_KEY  $t" | sha256sum -c --quiet > /dev/null 2>&1; then
        rm -f -- "${t:?}"
        say "the key of Tailscale could not be loaded or is another one. It was not installed."
        return 0
    fi
    install -m 644 "$t" /usr/share/keyrings/tailscale-archive-keyring.gpg
    rm -f -- "${t:?}"
    echo "deb [signed-by=/usr/share/keyrings/tailscale-archive-keyring.gpg] https://pkgs.tailscale.com/stable/${place% *} ${place#* } main" > /etc/apt/sources.list.d/tailscale.list
    if apt-get update -qq 2> /dev/null; DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get install -y -qq --no-remove tailscale > /dev/null; then return 0; fi
    rm -f -- '/etc/apt/sources.list.d/tailscale.list'
    say "Tailscale could not be installed. Ontagio works without it."
}

with_wazuh() { systemctl is-enabled ontagio-manager > /dev/null 2>&1; }

# Makes the archive from the clone in which this script lies, as the person who owns it (git refuses root there).
archive_of_clone() {
    clone=$(cd "$HERE/../.." && pwd)
    [ -e "$clone/.git" ] || die "run this in the folder that you got with git clone"
    owner=$(stat -c %U "$clone")
    out=$(mktemp -d)
    chown "$owner" "$out"
    if [ "$owner" = root ]; then ARCHIVE=$("$clone/deploy/make-release.sh" "$out"); else ARCHIVE=$(runuser -u "$owner" -- "$clone/deploy/make-release.sh" "$out"); fi || die "the release could not be packed"
    ARCHIVE_DIR=$out
}
