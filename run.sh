#!/usr/bin/env bash
# Watchpost entry point. Judges run exactly this (see README quickstart).
#   ./run.sh            — one watch cycle (mock mode by default, MOCK_MODE=1)
#   ./run.sh --live     — one watch cycle against real public pages
#   ./run.sh stop       — one-action kill switch (writes the STOP file)
#   ./run.sh traps      — run the Trap Pack harness (needs traps/manifest.json)
#   ./run.sh test       — run the test suite (needs pytest)
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"

if [ -f .env ]; then
  set -a; . ./.env; set +a
fi

case "${1:-run}" in
  stop)
    exec python3 -m watchpost.runner kill
    ;;
  traps)
    shift
    exec python3 -m watchpost.trap_run "$@"
    ;;
  test)
    exec python3 -m pytest tests/ -q
    ;;
  *)
    exec python3 -m watchpost.runner run "$@"
    ;;
esac
