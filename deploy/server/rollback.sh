#!/bin/sh
# rollback.sh [VERSION] [--restore-database /var/lib/ontagio/backups/FILE.dump]      as root, ON THE SERVER.
# Goes back to an installed release (default: the one before). Database changes only go forward, so a release that does
# not know the newest ones cannot start with this database. If those changes only added something, they are set aside and
# nothing is lost; the newer release finds them again. If not, a backup must be put back too, and everything written
# after that backup is no longer in Ontagio. This script does that only when you ask for it.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/lib.sh"
require_target
TO='' FILE=''
while [ $# -gt 0 ]; do
    case "$1" in
        --restore-database) [ $# -ge 2 ] || die "which backup file?"; FILE=$2; shift 2 ;;
        -*) die "unknown option $1" ;;
        *) [ -z "$TO" ] || die "only one release, please"; TO=$1; shift ;;
    esac
done
if [ -n "$FILE" ]; then
    case "$FILE" in *..*) die "the backup must be a full path in $BACKUPS" ;; "$BACKUPS"/*.dump) ;; *) die "the backup must be a full path in $BACKUPS" ;; esac
    [ -f "$FILE" ] || die "there is no file $FILE"
fi
take_lock
NOW=$(current)
[ -n "$NOW" ] || die "nothing is installed"
[ -n "$TO" ] || [ ! -f "$OPT/previous" ] || TO=$(cat "$OPT/previous")
[ -n "$TO" ] || die "there is no earlier release on record. Installed: $(ls "$RELEASES" | tr '\n' ' ')"
ready "$TO" || die "release $TO is not installed. Installed: $(ls "$RELEASES" | tr '\n' ' ')"
[ "$TO" != "$NOW" ] || die "release $TO is already in use"
NEWER=$(unknown_migrations "$NOW" "$TO" | tr '\n' ' ')
PARK=
[ -z "$NEWER" ] || [ -n "$FILE" ] || ! only_additions "$NOW" "$TO" || PARK=yes
if [ -n "$NEWER" ] && [ -z "$FILE" ] && [ -z "$PARK" ]; then
    say "release $TO does not know these database changes: $NEWER"
    say "It can only start with a backup from before them. Everything written after that backup will be missing in"
    say "Ontagio (tickets, breach decisions, the log). The present database is kept under another name, not deleted."
    say "Everybody signs in again. Whoever was removed since then has access again until you repeat it: the restore"
    say "prints what to repeat."
    [ ! -f "$RELEASES/$NOW/.backup-before" ] || say "The backup made before $NOW: $(cat "$RELEASES/$NOW/.backup-before")"
    die "nothing was changed. To go on, add: --restore-database FILE"
fi

STEP=begin
finish() {
    code=$?
    trap - EXIT
    trap '' HUP INT TERM
    set +e
    case "$STEP" in
        stopped) say "going on with release $NOW; the database was not changed"; switch_to "$NOW"; systemctl start ontagio ;;
        started) say "release $TO does not answer. See journalctl -u ontagio and docs/deploy.md, When it fails." ;;
    esac
    [ "$STEP" = finished ] || [ "$code" -ne 0 ] || code=1
    exit "$code"
}
trap finish EXIT
trap 'exit 1' HUP INT TERM

STEP=stopped
systemctl stop ontagio
make_backup
if [ -n "$PARK" ]; then
    say "release $TO goes on with the same data. What only $NOW knows is kept and comes back with it."
    set_aside "$TO"
fi
switch_to "$TO"
[ -z "$FILE" ] || ontagio restore "$FILE"
STEP=started
systemctl start ontagio
wait_healthy || exit 1
STEP=finished
echo "$NOW" > "$OPT/previous"
look_at_staff
say "release $TO works"
