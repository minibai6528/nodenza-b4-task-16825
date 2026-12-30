#!/bin/sh
# M2 checkpoint: nop fails, reference and alternative pass offline.
set -eu
cd "$(dirname "$0")/../.."
unset PGHOST REDIS_HOST REQUIRE_LIVE_INFRA API_BASE_URL || true
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
for state in nop reference alt; do
  mkdir "$tmp/$state"
  cp -r app tests solution "$tmp/$state/"
  find "$tmp/$state" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
done
if (cd "$tmp/nop" && python3 -m unittest discover -s tests -t . >/dev/null 2>&1); then
  echo "nop unexpectedly passed"; exit 1
fi
echo "nop fails as required"
(cd "$tmp/reference" && sh solution/solve.sh >/dev/null && \
  python3 -m unittest discover -s tests -t . >/dev/null 2>&1)
echo "reference passes"
(cd "$tmp/alt" && ALT=1 bash solution/solve.sh >/dev/null && \
  python3 -m unittest discover -s tests -t . >/dev/null 2>&1)
echo "alternative passes"
echo "checkpoint m2 verify: PASS"
