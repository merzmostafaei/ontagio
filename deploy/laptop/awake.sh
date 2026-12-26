#!/bin/sh
# ontagio-awake.service: while the laptop is plugged in, it does not sleep, also with the lid closed. On battery it sleeps as always.
# This only holds a lock that ends with this program; no setting of the system is changed.
set -eu
POWER=${ONTAGIO_POWER:-/sys/class/power_supply}
plugged() {
    seen=
    for p in "$POWER"/*; do
        [ -r "$p/type" ] && [ -r "$p/online" ] || continue
        case "$(cat "$p/type")" in Mains|USB*) seen=yes; [ "$(cat "$p/online")" != 1 ] || return 0 ;; esac
    done
    [ -z "$seen" ]          # a computer that knows nothing about its power supply has no battery
}
[ "${1:-}" != plugged ] || { plugged; exit; }
LOCK=
drop() { [ -z "$LOCK" ] || kill "$LOCK" 2> /dev/null || :; LOCK=; }
trap 'drop; exit 0' TERM INT
while :; do
    if plugged; then
        if [ -z "$LOCK" ] || ! kill -0 "$LOCK" 2> /dev/null; then
            systemd-inhibit --what=sleep:idle:handle-lid-switch --who=Ontagio --why="Ontagio watches your services" --mode=block sleep infinity &
            LOCK=$!
            echo "plugged in: the laptop stays awake"
        fi
    elif [ -n "$LOCK" ]; then
        drop
        echo "on battery: the laptop may sleep"
    fi
    sleep 15 & wait $!
done
