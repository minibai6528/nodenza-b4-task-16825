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
out="$tmp/unittest.out"
if ! PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest \
    tests.test_batch_reconcile tests.test_migration >"$out" 2>&1; then
  cat "$out"
  exit 1
fi
tail -n 3 "$out"
echo "checkpoint m3 verify: PASS"
