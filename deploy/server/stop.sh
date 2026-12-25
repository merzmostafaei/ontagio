#!/bin/sh
# ExecStop of ontagio.service, as the user "ontagio". Also runs after a crash, when MAINPID is empty.
# The program stops its own PostgreSQL. This only makes sure that PostgreSQL has closed its files before systemd
# ends what is left with SIGKILL.
set -eu
DATA=${ONTAGIO_DATA:?}
if [ -n "${MAINPID:-}" ]; then
    kill -TERM "$MAINPID" 2>/dev/null || :
    tries=60
    while [ "$tries" -gt 0 ] && kill -0 "$MAINPID" 2>/dev/null; do tries=$((tries - 1)); sleep 1; done
fi
[ -f "$DATA/pg/postmaster.pid" ] || exit 0
PG_CTL=${ONTAGIO_PG_BIN:-/usr/lib/postgresql/$(cat "$DATA/pg/PG_VERSION")/bin}/pg_ctl
"$PG_CTL" status -D "$DATA/pg" > /dev/null || exit 0
"$PG_CTL" stop -w -t 45 -m fast -D "$DATA/pg"
