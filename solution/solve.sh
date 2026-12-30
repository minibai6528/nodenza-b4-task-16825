#!/bin/sh
# Apply a solution to the multi-module starter tree.
# Default applies the reference repair across the domain modules.
# ALT=1 applies the alternative self-contained engine instead.
# Idempotent: a second run detects the applied state and exits cleanly.
set -eu
cd "$(dirname "$0")/.."
if [ "${ALT:-0}" = "1" ]; then
  if grep -q "Alternative migration engine" app/migrate.py; then
    echo "alternative already applied"
    exit 0
  fi
  if grep -q "Reference implementation" app/migrate.py; then
    echo "reference already applied; start from a clean tree for ALT=1" >&2
    exit 1
  fi
  git apply solution/alt_impl.patch 2>/dev/null || patch -p1 < solution/alt_impl.patch
  echo "alternative applied"
  exit 0
fi
if grep -q "Reference implementation" app/migrate.py; then
  echo "reference already applied"
  exit 0
fi
if grep -q "Alternative migration engine" app/migrate.py; then
  echo "alternative already applied; start from a clean tree for reference" >&2
  exit 1
fi
git apply solution/reference.patch 2>/dev/null || patch -p1 < solution/reference.patch
echo "reference applied"
