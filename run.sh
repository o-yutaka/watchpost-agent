#!/usr/bin/env bash
# Entry point stub — wire the real agent entrypoint here during the build
# window. Judges run exactly this (see README quickstart).
set -euo pipefail
cd "$(dirname "$0")"
echo "TODO: agent entrypoint not wired yet (build-window task)."
echo "Mock mode: MOCK_MODE=${MOCK_MODE:-unset} — see .env.example"
exit 0
