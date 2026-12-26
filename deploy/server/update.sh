#!/bin/sh
# update.sh /path/ontagio-VERSION.tar.gz      as root, ON THE SERVER.
# Prepares the new release, stops Ontagio, makes a backup, switches and checks. If anything fails, the earlier release
# comes back by itself. Ontagio is off for about a minute; the agents keep their events and send them later.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/lib.sh"
require_target
[ $# -eq 1 ] || die "usage: update.sh /path/ontagio-VERSION.tar.gz"
NEW=$(version_of "$1")
take_lock
OLD=$(current)
[ -n "$OLD" ] || die "nothing is installed yet. Use install.sh."
[ "$OLD" != "$NEW" ] || die "release $NEW is already in use"
# An earlier try with the same file may have left it installed but not in use.
ready "$NEW" || make_release "$1" "$NEW"

STEP=begin
BACKUP=
PARKED=
finish() {
    code=$?
    trap - EXIT
    trap '' HUP INT TERM                # do not leave the server half way
    set +e
    case "$STEP" in
        stopped) say "nothing was changed; starting $OLD again"; systemctl start ontagio ;;
        switched) go_back ;;
    esac
    [ "$STEP" = finished ] || [ "$code" -ne 0 ] || code=1
    exit "$code"
}

go_back() {
    say "release $NEW did not work. Going back to $OLD. Its messages: journalctl -u ontagio"
    systemctl stop ontagio
    if [ -n "$(unknown_migrations "$NEW" "$OLD")" ] && only_additions "$NEW" "$OLD" && set_aside "$OLD"; then
        PARKED=yes
        say "all data stays"
    fi
    switch_to "$OLD"
    # The earlier release cannot open a database that the new one has changed. The backup was made with Ontagio
    # stopped, so it is complete; "restore" also keeps the changed database under another name.
    if [ -z "$PARKED" ] && [ -n "$(unknown_migrations "$NEW" "$OLD")" ]; then
        say "putting back the database from $BACKUP"
        say "everybody will have to sign in again, and the keys for an AI are revoked"
        ontagio restore "$BACKUP" || say "THE DATABASE WAS NOT PUT BACK. See docs/deploy.md, When it fails."
    fi
    systemctl start ontagio
    if wait_healthy; then say "release $OLD works again"; else say "RELEASE $OLD DOES NOT ANSWER EITHER. See docs/deploy.md, When it fails."; fi
}
trap finish EXIT
trap 'exit 1' HUP INT TERM

STEP=stopped
systemctl stop ontagio
make_backup
echo "$BACKUP" > "$RELEASES/$NEW/.backup-before"
STEP=switched
switch_to "$NEW"
systemctl start ontagio
wait_healthy || exit 1
STEP=finished
echo "$OLD" > "$OPT/previous"
look_at_staff
say "release $NEW works. The earlier one, $OLD, stays installed for rollback.sh."
