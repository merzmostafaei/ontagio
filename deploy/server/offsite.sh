#!/bin/sh
# After the nightly backup, as the user "ontagio": sends the newest one, encrypted, to another machine.
# OFF while OFFSITE_RECIPIENT and OFFSITE_TARGET are empty. It never deletes anything on the other machine.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/lib.sh"
umask 077
TO=${OFFSITE_RECIPIENT:-} TARGET=${OFFSITE_TARGET:-} PORT=${OFFSITE_PORT:-23}
if [ -z "$TO$TARGET" ]; then say "copy to another machine: off"; exit 0; fi
printf '%s\n' "$TO" | grep -Eqx 'age1[0-9a-z]{20,}' || die "offsite.env: OFFSITE_RECIPIENT is not an age public key"
printf '%s\n' "$TARGET" | grep -Eqx '[A-Za-z0-9][A-Za-z0-9._-]*@[A-Za-z0-9][A-Za-z0-9.-]*' || die "offsite.env: OFFSITE_TARGET must be user@host"
printf '%s\n' "$PORT" | grep -Eqx '[0-9]{1,5}' || die "offsite.env: OFFSITE_PORT is not a number"
KEY=$(dirname "$SETTINGS")/offsite_key
[ -f "$KEY" ] && [ -f "$KEY.known_hosts" ] || die "$KEY or $KEY.known_hosts is missing"
FILE=$(ls -- "$BACKUPS/daily" | grep -E '^ontagio-[0-9][0-9_-]*\.dump$' | sort | tail -n 1)
[ -n "$FILE" ] || die "there is no backup to send"
WORK=$(mktemp -d)
trap 'rm -r -- "${WORK:?}"' EXIT
age -r "$TO" -o "$WORK/$FILE.age" "$BACKUPS/daily/$FILE"
# The name changes only when the file is complete. "-" before mkdir: the folder may already be there.
printf '%s\n' "-mkdir ontagio-backups" "put $WORK/$FILE.age ontagio-backups/$FILE.age.part" \
    "rename ontagio-backups/$FILE.age.part ontagio-backups/$FILE.age" > "$WORK/steps"
sftp -b "$WORK/steps" -P "$PORT" -i "$KEY" -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$KEY.known_hosts" "$TARGET"
say "sent $FILE.age"
