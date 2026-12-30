#!/bin/sh
# Full verification. Local mode needs no Docker and no network.
# Container mode runs the verify service on the internal
# migration-net with live Postgres, Redis, and api services. The
# solve service mounts only app, so tests, solution, checkpoints,
# and audit stay invisible to a solver.
set -eu
cd "$(dirname "$0")/.."
if [ "${1:-}" = "docker" ]; then
  exec docker compose run --rm verify
fi
exec python3 audit/verify_all.py
