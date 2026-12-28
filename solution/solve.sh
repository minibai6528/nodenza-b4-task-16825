#!/bin/sh
# Apply the reference implementation to the starter stub.
# Idempotent: a second run detects the applied state and exits cleanly.
set -eu
cd "$(dirname "$0")/.."
if grep -q "Reference implementation" app/migrate.py; then
  echo "reference already applied"
  exit 0
fi
git apply solution/reference.patch 2>/dev/null || patch -p1 < solution/reference.patch
echo "reference applied"
