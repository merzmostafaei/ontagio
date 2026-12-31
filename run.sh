#!/bin/sh
# ./run.sh            the console, http://localhost:8090
# ./run.sh demo       invented data, thrown away at the next start
# ./run.sh staff      the app of Ontagio's own people, http://localhost:8091 ; staff-demo: with invented data
# ./run.sh stop       stop everything that this folder started
# ./run.sh add-user   create a company and its user
# ./run.sh add-staff | reset-2fa | reset-password | check-log   other local commands
# ./run.sh deactivate-user | erase-user | deactivate-org   each asks for a typed confirmation
# ./run.sh backup | restore FILE | import-sqlite FILE | new-key (only if server.key is lost for good)
# ./run.sh internal-account on|off   the account of the owner of this installation: it sees the backup
# ./run.sh alert-operator backup_failed   e-mail to the operator in the settings
# ./run.sh test       automatic tests
# The database (PostgreSQL, only for Ontagio) starts by itself and stops with the last program that uses it.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
case "${2:-}" in ''|/*|-*) FILE=${2:-} ;; *) FILE="$PWD/$2" ;; esac
cd "$HERE"
if [ ! -x .venv/bin/python ]; then
  if command -v uv > /dev/null; then uv venv -q .venv; uv pip install -q --python .venv/bin/python --require-hashes -r server/requirements-test.txt
  else python3 -m venv .venv; .venv/bin/pip install -q --disable-pip-version-check --require-hashes -r server/requirements-test.txt; fi
fi
PY="$HERE/.venv/bin/python"; cd server
case "${1:-serve}" in
  serve) exec "$PY" -m ontagio serve ;;
  demo) exec "$PY" -m ontagio serve --demo ;;
  staff) exec "$PY" -m ontagio serve-staff ;;
  staff-demo) exec "$PY" -m ontagio serve-staff --demo ;;
  stop|add-user|add-staff|reset-2fa|reset-password|check-log|deactivate-user|erase-user|deactivate-org|backup|new-key) exec "$PY" -m ontagio "$1" ;;
  restore|import-sqlite) exec "$PY" -m ontagio "$1" "$FILE" ${3:+"$3"} ;;
  alert-operator|internal-account) exec "$PY" -m ontagio "$1" "${2:-}" ;;
  test) shift; exec "$PY" tests/run_all.py "$@" ;;
  *) sed -n '2,12p' ../run.sh; exit 2 ;;
esac
