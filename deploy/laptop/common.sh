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

install_laptop_units() {
    for unit in "$OPT"/current/deploy/laptop/systemd/*; do install -m 644 "$unit" "$UNITS/"; done
    mkdir -p "$UNITS/ontagio.service.d"
    install -m 644 "$OPT/current/deploy/laptop/laptop.conf" "$UNITS/ontagio.service.d/laptop.conf"
    mkdir -p "$UNITS/ontagio-staff.service.d"
    install -m 644 "$OPT/current/deploy/laptop/staff.conf" "$UNITS/ontagio-staff.service.d/laptop.conf"
    systemctl daemon-reload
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
