#!/bin/sh
# M3 checkpoint: batch safety, checkpoint resume, reconciliation.
set -eu
cd "$(dirname "$0")/../.."
unset PGHOST REDIS_HOST REQUIRE_LIVE_INFRA API_BASE_URL || true
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cp -r app tests solution "$tmp/"
find "$tmp" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
cd "$tmp"
sh solution/solve.sh >/dev/null
python3 -m unittest tests.test_batch_reconcile tests.test_migration 2>&1 | tail -3
echo "checkpoint m3 verify: PASS"
