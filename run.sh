#!/bin/sh
# ./run.sh            the console, http://localhost:8090
# ./run.sh demo       invented data, nothing is saved
# ./run.sh add-user   create a company and its user
# ./run.sh add-staff | reset-2fa | reset-password | check-log   other local commands
# ./run.sh test       automatic tests
set -e
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { uv venv -q .venv; uv pip install -q --python .venv/bin/python -r server/requirements.txt; }
PY="$PWD/.venv/bin/python"; cd server
case "${1:-serve}" in
  serve) exec "$PY" -m ontagio serve ;;
  demo) exec "$PY" -m ontagio serve --demo ;;
  add-user|add-staff|reset-2fa|reset-password|check-log) exec "$PY" -m ontagio "$1" ;;
  test)     # the files are independent and light, so they run side by side
    "$PY" -m pytest -q tests/test_agent.py & one=$!
    "$PY" -m pytest -q tests/test_server.py & two=$!
    "$PY" -m pytest -q tests/test_signin.py & three=$!
    bad=0; wait $one || bad=1; wait $two || bad=1; wait $three || bad=1; exit $bad ;;
  *) sed -n '2,6p' ../run.sh; exit 2 ;;
esac
