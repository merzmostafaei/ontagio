# shellcheck shell=sh
# Shared by the scripts in this folder. Not a program.
# ONTAGIO_ROOT is only for the tests: a temporary folder that plays the part of "/", with stand-ins for system programs.

ROOT=${ONTAGIO_ROOT:-}
OPT=$ROOT/opt/ontagio
DATA=$ROOT/var/lib/ontagio
SETTINGS=$ROOT/etc/ontagio/ontagio.local.json
SERVER=$ROOT/etc/ontagio-server
UNITS=$ROOT/etc/systemd/system
BACKUPS=$DATA/backups
RELEASES=$OPT/releases
HEALTH=http://127.0.0.1:8090/healthz
STAFF_HEALTH=http://127.0.0.1:8091/healthz
umask 022

say() { echo "ontagio: $*"; }
die() { echo "ontagio: $*" >&2; exit 1; }

# These scripts must never act on another computer by accident. The owner makes the file "target" by hand, on the
# server; it holds that machine's own id, so a copy of the folder on another machine does not open the door there.
require_target() {
    if [ -n "$ROOT" ]; then
        case "$ROOT" in /?*) ;; *) die "ONTAGIO_ROOT must be a full path" ;; esac
        [ "$(id -u)" -ne 0 ] || die "ONTAGIO_ROOT is for tests, not for root"
        for program in systemctl systemd-run runuser nft caddy apt-get useradd chown curl; do
            case "$(command -v "$program")" in "$ROOT"/*) ;; *) die "test folder without its own $program" ;; esac
        done
    fi
    [ -s "$SERVER/target" ] && cmp -s "$SERVER/target" "$ROOT/etc/machine-id" ||
        die "this machine is not marked as the Ontagio server. Nothing was done. See docs/deploy.md, step 3."
    [ -n "$ROOT" ] || [ "$(id -u)" -eq 0 ] || die "run this as root on the server"
}

setting() { sed -n "s/^$1=//p" "$SERVER/server.env" | tail -n 1 | tr -d "\"'\r"; }

# "4" or "6" for one address or network; nothing for text that is none, for "everybody" and for the examples of the guide.
kind_of() {
    case "$1" in */0|192.0.2.*|198.51.100.*|203.0.113.*|2001:db8:*) return 0 ;; esac
    if printf '%s\n' "$1" | grep -Eqx '[0-9]{1,3}(\.[0-9]{1,3}){3}(/[0-9]{1,2})?'; then echo 4
    elif printf '%s\n' "$1" | grep -Eqx '[0-9a-fA-F]*:[0-9a-fA-F:]+(/[0-9]{1,3})?'; then echo 6; fi
}

# One deployment, backup or health check at a time. Programs that stay on must not inherit descriptor 9.
take_lock() {
    [ -e "$OPT/deploy.lock" ] || : > "$OPT/deploy.lock"
    exec 9< "$OPT/deploy.lock"
    flock -w "${1:-600}" 9 || die "another deployment or backup is running"
}

ontagio() { "$HERE/ontagio.sh" "$@" 9<&-; }

valid_version() { printf '%s\n' "$1" | grep -Eqx '[0-9A-Za-z][0-9A-Za-z._-]{0,40}'; }
current() { [ ! -L "$OPT/current" ] || basename "$(readlink "$OPT/current")"; }
ready() { valid_version "$1" && [ -f "$RELEASES/$1/.ready" ]; }

version_of() {
    name=$(basename "$1")
    case "$name" in ontagio-*.tar.gz) name=${name#ontagio-}; name=${name%.tar.gz} ;; *) name= ;; esac
    valid_version "$name" || die "the archive must be called ontagio-VERSION.tar.gz"
    echo "$name"
}

# make_release ARCHIVE VERSION: unpack and install the Python packages. The running release is not touched.
make_release() {
    [ -f "$1" ] || die "there is no file $1"
    list=$(tar -tzf "$1") || die "$1 is not a .tar.gz archive"
    ! printf '%s\n' "$list" | grep -Eq '^/|(^|/)\.\.(/|$)' || die "the archive has paths outside its own folder"
    for need in server/ontagio/__main__.py server/requirements.txt web/index.html web/watch.json deploy/server/lib.sh agent/ontagio_agent.py; do
        printf '%s\n' "$list" | grep -Fqx "$need" || die "the archive has no $need. Make it with deploy/make-release.sh."
    done
    dir=$RELEASES/$2
    if [ -e "$dir" ]; then
        [ ! -f "$dir/.ready" ] || die "release $2 is already installed. Give the new one another name."
        rm -rf -- "${RELEASES:?}/${2:?}"        # left by an installation that did not finish; never holds data
    fi
    mkdir -p "$dir"
    tar -xzf "$1" -C "$dir" --no-same-owner --no-same-permissions
    python3 -m venv "$dir/.venv"
    "$dir/.venv/bin/python" -m pip install --quiet --disable-pip-version-check --no-cache-dir --only-binary :all: --require-hashes \
        -r "$dir/server/requirements.txt"
    "$dir/.venv/bin/python" -m compileall -q "$dir/server/ontagio"
    : > "$dir/.ready"
}

switch_to() {
    ln -sfn "releases/$1" "$OPT/current.new"
    mv -T "$OPT/current.new" "$OPT/current"         # one step: "current" is never missing
    install_units "$1"
}

install_units() {
    for unit in "$RELEASES/$1"/deploy/server/systemd/ontagio*; do
        install -m 644 "$unit" "$UNITS/"
    done
    systemctl daemon-reload
}

healthy() { curl -fsS -m 5 "${1:-$HEALTH}" 2>/dev/null | grep -Eq '"ok": *true'; }

wait_healthy() {
    tries=${ONTAGIO_HEALTH_TRIES:-60}
    while [ "$tries" -gt 0 ]; do
        ! healthy "${1:-$HEALTH}" || return 0
        tries=$((tries - 1))
        sleep "${ONTAGIO_HEALTH_PAUSE:-2}"
    done
    return 1
}

# The staff app starts and stops with "ontagio" once it is enabled. If only that one does not answer, the release stays:
# customers and agents do not need it.
look_at_staff() {
    systemctl is-enabled ontagio-staff > /dev/null 2>&1 || return 0
    wait_healthy "$STAFF_HEALTH" || say "THE STAFF APP DOES NOT ANSWER; the console works. See journalctl -u ontagio-staff"
}

newest_backup() { ls -- "$BACKUPS" 2>/dev/null | grep -E '^ontagio-[0-9][0-9_-]*\.dump$' | sort | tail -n 1; }

# Sets BACKUP to a new file. Ontagio itself checks that PostgreSQL can read it.
make_backup() {
    before=$(newest_backup)
    ontagio backup > /dev/null || die "the backup failed"
    BACKUP=$(newest_backup)
    [ -n "$BACKUP" ] && [ "$BACKUP" != "$before" ] || die "the backup made no file"
    BACKUP=$BACKUPS/$BACKUP
    say "backup: $BACKUP"
}

# Database changes that release $1 has and release $2 does not know. Release $2 cannot open such a database.
unknown_migrations() {
    for file in "$RELEASES/$1"/server/migrations/*.sql; do
        [ ! -e "$file" ] || [ -e "$RELEASES/$2/server/migrations/$(basename "$file")" ] || basename "$file"
    done
}

# May release $2 go on with the database of release $1, and lose nothing? Only if every newer change just added something, and says so.
only_additions() {
    for name in $(unknown_migrations "$1" "$2"); do
        head -n 1 "$RELEASES/$1/server/migrations/$name" | grep -q '^-- parkable' || return 1
    done
}
# As the newer release, with Ontagio stopped.
set_aside() { ontagio park "$(ls "$RELEASES/$1/server/migrations" | grep -E '^[0-9]{4}_.*\.sql$' | sort | tail -n 1 | cut -c1-4)"; }
