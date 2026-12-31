#!/bin/sh
# sudo ontagio-laptop status                       what runs, and is anything wrong
# sudo ontagio-laptop stop | start                 everything of Ontagio on this computer
# sudo ontagio-laptop staff on | off               the page where Ontagio's staff reviews agents, only on this computer
# sudo ontagio-laptop backup [FOLDER]              data and keys, in two encrypted files. The second asks for a password
# sudo ontagio-laptop restore DATA [KEYS]          puts a backup back. KEYS: only on another computer than the one that made it
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/../server/lib.sh"
. "$HERE/common.sh"
require_target
umask 077
TEMP=
clean() { [ -z "$TEMP" ] || rm -rf -- "${TEMP:?}"; }
trap clean EXIT
trap 'exit 130' INT TERM HUP
temp() { TEMP=$(mktemp -d /dev/shm/ontagio-XXXXXX); }           # memory, not the disk

# For the page Settings. That it cannot be written must not spoil a good backup.
tell() { python3 -IB "$HERE/backups.py" "$@" || say "the page will not show this backup"; }
WHY=failed
daily_end() {
    code=$?
    clean
    [ "$code" -eq 0 ] || tell failed "$WHY"
    exit "$code"
}

folder() { sed -n 's/^BACKUP_FOLDER=//p' "$KEYS/laptop.env" | tail -n 1; }
encrypted_data() {      # sets FILE
    mkdir -p "$1"
    make_backup
    FILE=$1/ontagio-$(date +%Y%m%d-%H%M%S)-data.age
    age -r "$(age-keygen -y "$KEYS/backup.key")" -o "$FILE.part" "$BACKUP" && mv "$FILE.part" "$FILE"
    rm -f -- "${BACKUP:?}"
    [ "$(age -d -i "$KEYS/backup.key" "$FILE" 2> /dev/null | head -c 5)" = PGDMP ] || die "the encrypted backup cannot be read back"
    say "saved $FILE"
}

case "${1:-}" in
    status)
        bad=0
        for u in ontagio ontagio-staff ontagio-tunnel ontagio-mailpit ontagio-awake ontagio-laptop-backup.timer ontagio-backup-wish.path ontagio-manager ontagio-intake; do
            systemctl is-enabled "$u" > /dev/null 2>&1 || { echo "$u: not used"; continue; }
            state=$(systemctl is-active "$u" || :)
            [ "$state" = active ] || bad=1
            echo "$u: $state"
        done
        if healthy; then echo "console: $CONSOLE answers"; else echo "console: DOES NOT ANSWER (journalctl -u ontagio -n 50)"; bad=1; fi
        last=$(ls -t "$(folder)"/ontagio-*-data.age 2> /dev/null | head -n 1)
        echo "last backup: ${last:-none yet}"
        free=$(df -Pk "$DATA" | awk 'NR==2 {print int($4 / 1048576)}')
        echo "free space: $free GB"
        [ "$free" -ge 5 ] || { echo "THE DISK IS ALMOST FULL"; bad=1; }
        exit $bad ;;
    stop)
        systemctl stop ontagio-intake ontagio-manager 2> /dev/null || :
        systemctl stop ontagio-laptop-backup.timer ontagio-awake ontagio ontagio-tunnel ontagio-mailpit
        say "stopped. Your servers keep their events and send them later. It starts again with: sudo ontagio-laptop start, or when the computer starts" ;;
    start)
        systemctl start ontagio-tunnel ontagio-mailpit ontagio ontagio-laptop-backup.timer
        for u in ontagio-awake ontagio-manager ontagio-intake; do ! systemctl is-enabled "$u" > /dev/null 2>&1 || systemctl start "$u" || say "$u did not start"; done
        wait_healthy || die "Ontagio does not answer. See: journalctl -u ontagio -n 50"
        say "it runs: $CONSOLE" ;;
    staff)
        case "${2:-}" in
            on)
                since=$(date '+%Y-%m-%d %H:%M:%S')
                systemctl enable -q --now ontagio-staff
                for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
                    ! healthy "$STAFF_HEALTH" || break
                    if journalctl -u ontagio-staff --since "$since" --no-pager 2> /dev/null | grep -q "Nobody of the staff yet"; then
                        systemctl disable -q --now ontagio-staff
                        die "first make an account with the role admin: sudo ontagio add-staff   Then run this again."
                    fi
                    sleep 2
                done
                healthy "$STAFF_HEALTH" || die "it does not answer. See: journalctl -u ontagio-staff -n 50"
                say "it runs, only on this computer: http://localhost:8091" ;;
            off) systemctl disable -q --now ontagio-staff; say "it is off" ;;
            *) die "usage: ontagio-laptop staff on | off" ;;
        esac ;;
    backup-daily)
        trap daily_end EXIT
        tell start
        take_lock
        to=$(folder)
        # A disk that is not plugged in must not turn into a folder on this one.
        case "$to" in /media/*|/mnt/*|/run/media/*) [ -d "$to" ] || { WHY=no_disk; die "$to is not there. Is the disk plugged in? No backup was made."; } ;; esac
        encrypted_data "$to"
        tell ok "$FILE"
        ls -- "$to" | grep -E '^ontagio-[0-9]{8}-[0-9]{6}-data\.age$' | sort -r | tail -n +15 | while read -r old; do rm -f -- "${to:?}/${old:?}"; done ;;
    backup)
        take_lock
        to=${2:-$(folder)}
        case "$to" in /*) ;; *) die "give the full path of the folder" ;; esac
        encrypted_data "$to"
        tell ok "$FILE"
        file=$to/ontagio-$(date +%Y%m%d-%H%M%S)-keys.age
        temp
        mkdir "$TEMP/keys"
        cp "$DATA/server.key" "$TEMP/keys/server.key"
        cp "$TUNNEL_KEY" "$TEMP/keys/tunnel.key"
        cp "$KEYS/backup.key" "$TEMP/keys/backup.key"
        cp "$SETTINGS" "$TEMP/keys/settings.json"
        tar -cf "$TEMP/keys.tar" -C "$TEMP/keys" .
        say "now a password for the file with the keys. Without it no backup can be used on another computer. Write it down, away from this laptop."
        age -p -o "$file.part" "$TEMP/keys.tar"
        mv "$file.part" "$file"
        [ -z "${SUDO_UID:-}" ] || case "$to" in /var/*) ;; *) chown "$SUDO_UID:${SUDO_GID:-$SUDO_UID}" "$file" "$FILE" 2> /dev/null || : ;; esac
        say "saved $file"
        say "Keep both files on another device, and best not together: with both and the password somebody has everything." ;;
    restore)
        [ $# -ge 2 ] || die "usage: sudo ontagio-laptop restore /path/…-data.age [/path/…-keys.age]"
        data=$2 keys=${3:-}
        [ -f "$data" ] || die "there is no file $data"
        [ -z "$keys" ] || [ -f "$keys" ] || die "there is no file $keys"
        temp
        mkdir "$TEMP/keys"
        if [ -n "$keys" ]; then
            say "the password of the file with the keys:"
            age -d -o "$TEMP/keys.tar" "$keys" || die "the file could not be opened. Nothing was changed."
            tar -xf "$TEMP/keys.tar" -C "$TEMP/keys" --no-same-owner ./server.key ./tunnel.key ./backup.key ./settings.json || die "the file with the keys is not complete. Nothing was changed."
        else cp "$KEYS/backup.key" "$TEMP/keys/backup.key"; fi
        # The database program reads it as the user "ontagio", so it lies in its folder for a moment.
        plain=$BACKUPS/restore-$$.dump
        mkdir -p "$BACKUPS"
        chown ontagio:ontagio "$BACKUPS"
        trap 'rm -f -- "${plain:?}"; clean' EXIT
        age -d -i "$TEMP/keys/backup.key" -o "$plain" "$data" 2> /dev/null || die "the backup cannot be opened with this key. On another computer, give the file with the keys too. Nothing was changed."
        chown ontagio:ontagio "$plain"
        echo
        echo "  Ontagio goes back to the state of this backup. What it holds now is kept in the database under another name, not deleted."
        [ -z "$keys" ] || echo "  THE OLD LAPTOP MUST STAY OFF from now on: this one takes over its keys, and two with the same keys disturb each other."
        echo
        ask "Go on?" || die "nothing was changed"
        take_lock
        systemctl stop ontagio
        if [ -n "$keys" ]; then
            now=$(date +%Y%m%d-%H%M%S)
            [ ! -e "$DATA/server.key" ] || mv "$DATA/server.key" "$DATA/server.key.before-$now"
            install -m 600 -o ontagio -g ontagio "$TEMP/keys/server.key" "$DATA/server.key"
        fi
        if ! ontagio restore "$plain"; then
            [ -z "$keys" ] || [ ! -e "$DATA/server.key.before-$now" ] || mv "$DATA/server.key.before-$now" "$DATA/server.key"
            systemctl start ontagio || :
            die "the backup could not be put back. Everything is as it was before."
        fi
        if [ -n "$keys" ]; then
            [ ! -e "$TUNNEL_KEY" ] || mv "$TUNNEL_KEY" "$TUNNEL_KEY.before-$now"
            mkdir -p "$(dirname "$TUNNEL_KEY")"
            install -m 600 "$TEMP/keys/tunnel.key" "$TUNNEL_KEY"
            mv "$KEYS/backup.key" "$KEYS/backup.key.before-$now"
            install -m 600 "$TEMP/keys/backup.key" "$KEYS/backup.key"
            # The old settings, but the database and the Wazuh of this computer.
            python3 - "$SETTINGS" "$TEMP/keys/settings.json" << 'PY'
import json, sys
here, old = (json.load(open(p)) for p in sys.argv[1:])
keep = {k: here[k] for k in ("database", "wazuh") if k in here}
with open(sys.argv[1], "r+") as f:
    f.truncate()
    json.dump({**old, **keep}, f, indent=2)
PY
        fi
        systemctl restart ontagio-tunnel
        systemctl start ontagio
        wait_healthy || die "Ontagio does not answer. See: journalctl -u ontagio -n 50"
        say "restored: $CONSOLE. Everybody signs in again. Your servers connect by themselves within some minutes." ;;
    *) sed -n '2,6p' "$0"; exit 2 ;;
esac
