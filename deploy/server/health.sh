#!/bin/sh
# Every minute, as root. Five failures in a row restart Ontagio.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/lib.sh"
require_target
COUNT=${RUNTIME_DIRECTORY:-$ROOT/run/ontagio-health}/failures
LIMIT=5
forget() { rm -f -- "${COUNT:?}"; }
exec 9< "$OPT/deploy.lock"
flock -n 9 || exit 0                    # a deployment or a backup is working
if [ "$(systemctl is-active ontagio || :)" != active ]; then
    forget                              # stopped on purpose, or systemd is already starting it again
    exit 0
fi
if healthy; then
    forget
    exit 0
fi
FAILED=$(($(cat "$COUNT" 2>/dev/null || echo 0) + 1))
say "no answer, $FAILED of $LIMIT"
if [ "$FAILED" -ge "$LIMIT" ]; then
    forget
    say "restarting"
    # A message that cannot leave must never stop the restart.
    systemctl start --no-block ontagio-alert@console_restarted.service 9<&- || say "no message to the operator"
    systemctl restart ontagio 9<&-
    exit 0
fi
echo "$FAILED" > "$COUNT"
