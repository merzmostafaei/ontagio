#!/bin/sh
# Every night, as the user "ontagio": one checked backup in backups/daily; the newest 14 stay.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/lib.sh"
umask 077
KEEP=14
DAILY=$BACKUPS/daily
PYTHON=$OPT/current/.venv/bin/python
exec 9< "$OPT/deploy.lock"
flock -w 900 9 || die "a deployment is running; no backup was made"
# If Ontagio were off, the backup would start PostgreSQL inside this short job, and systemd would end it with the job.
wait_healthy || die "Ontagio does not answer; no backup was made"
mkdir -p "$DAILY"
before=$(newest_backup)
(cd "$OPT/current/server" && "$PYTHON" -m ontagio backup > /dev/null 9<&-) || die "the backup failed"
FILE=$(newest_backup)
[ -n "$FILE" ] && [ "$FILE" != "$before" ] || die "the backup made no file"
"${ONTAGIO_PG_BIN:-/usr/lib/postgresql/$(cat "$DATA/pg/PG_VERSION")/bin}/pg_restore" --list "$BACKUPS/$FILE" > /dev/null || die "$BACKUPS/$FILE cannot be read. Nothing old was deleted."
mv "$BACKUPS/$FILE" "$DAILY/$FILE"
say "saved $DAILY/$FILE"

# Only this folder and only names that this job makes. Backups made by hand or by update.sh are never deleted.
ls -- "$DAILY" | grep -E '^ontagio-[0-9][0-9_-]*\.dump$' | sort -r | tail -n +$((KEEP + 1)) | while read -r old; do
    [ ! -f "$DAILY/$old" ] || [ -L "$DAILY/$old" ] || rm -- "${DAILY:?}/${old:?}"
done
