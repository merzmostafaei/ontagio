#!/bin/sh
# ontagio COMMAND [FILE]: a local command of server/ontagio/__main__.py as the user "ontagio".
# install.sh links it as /usr/local/sbin/ontagio.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/lib.sh"
require_target
case "${1:-}" in
    ''|-*) die "usage: ontagio add-staff | add-user | reset-2fa | reset-password | check-log | deactivate-user | erase-user | deactivate-org | backup | restore /full/path [--key-lost] | new-key | import-sqlite /full/path [--accept-broken-log] | internal-account on|off | other-items | allow-model on|off | park NUMBER (rollback.sh does it) | alert-operator backup_failed" ;;
    serve|serve-staff|stop) die "use: systemctl start ontagio, or systemctl stop ontagio" ;;
    restore|import-sqlite) case "${2:-}" in /*) ;; *) die "give the full path of the file" ;; esac ;;
esac
cd "$OPT/current/server"
exec runuser -u ontagio -- env HOME="$DATA" ONTAGIO_DATA="$DATA" ONTAGIO_CONFIG="$SETTINGS" PYTHONDONTWRITEBYTECODE=1 \
    "$OPT/current/.venv/bin/python" -m ontagio "$@"
