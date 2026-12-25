#!/bin/sh
# ontagio COMMAND [FILE]: a local command (add-user, add-staff, backup, restore, ...) as the user "ontagio".
# install.sh links it as /usr/local/sbin/ontagio.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/lib.sh"
require_target
case "${1:-}" in
    ''|-*) die "usage: ontagio add-staff | add-user | reset-2fa | reset-password | check-log | deactivate-user | erase-user | deactivate-org | backup | restore /full/path | new-key | alert-operator backup_failed" ;;
    serve|stop) die "use: systemctl start ontagio, or systemctl stop ontagio" ;;
    restore) case "${2:-}" in /*) ;; *) die "give the full path of the backup" ;; esac ;;
esac
cd "$OPT/current/server"
exec runuser -u ontagio -- env ONTAGIO_DATA="$DATA" ONTAGIO_CONFIG="$SETTINGS" PYTHONDONTWRITEBYTECODE=1 \
    "$OPT/current/.venv/bin/python" -m ontagio "$@"
