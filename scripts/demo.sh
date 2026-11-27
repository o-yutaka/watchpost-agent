#!/usr/bin/env bash
# Demo: one full unattended cycle with a real change in the middle.
#   1. price page at v1 ($49.99) -> baseline run, digest "no changes"
#   2. flip the fixture to v2 ($39.99) -> run detects, verifies, reports
#   3. restore v1
# The flip is a local fixture swap (the demo's stand-in for a real page
# changing); nothing here touches the network.
set -euo pipefail
cd "$(dirname "$0")/.."
cp fixtures/price-v1.html fixtures/price-current.html
echo "== run 1: baseline =="
./run.sh --config watchlist-demo.toml --no-status
echo "== flip: price \$49.99 -> \$39.99 =="
cp fixtures/price-v2.html fixtures/price-current.html
echo "== run 2: change expected =="
./run.sh --config watchlist-demo.toml --no-status
cp fixtures/price-v1.html fixtures/price-current.html
echo "== demo done: see digests/ for the confirmed-change report =="
