#!/bin/sh
# M1 checkpoint: contract, live platform wiring, starter engineering.
set -eu
cd "$(dirname "$0")/../.."
for f in instruction.md requirements.lock Dockerfile docker-compose.yml \
  db/init/001_legacy_schema.sql db/init/002_target_schema.sql \
  db/init/003_seed.sql fixtures/sample_records.json \
  tests/test_live_integration.py app/migrate.py; do
  test -f "$f" || { echo "missing $f"; exit 1; }
done
test ! -e db/migrations || { echo "stale db/migrations remains"; exit 1; }
test ! -e db/seed.sql || { echo "stale db/seed.sql remains"; exit 1; }
grep -q "pg8000==1.31.2" requirements.lock
grep -q "redis==5.2.1" requirements.lock
grep -q "pip install --no-cache-dir -r requirements.lock" Dockerfile
grep -q "internal: true" docker-compose.yml
grep -q "REQUIRE_LIVE_INFRA" docker-compose.yml
if grep -q "network_mode: none" docker-compose.yml; then
  echo "compose isolates a service"; exit 1
fi
python3 - <<'PY'
import ast, os, sys
mods = {f[:-3] for f in os.listdir("app")
        if f.endswith(".py") and f != "__init__.py"}
graph = {}
for m in mods:
    tree = ast.parse(open("app/%s.py" % m).read())
    deps = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.level == 1:
            if n.module:
                deps.add(n.module.split(".")[0])
            else:
                deps.update(a.name for a in n.names)
    graph[m] = deps & mods
seen, stack = set(), ["migrate"]
while stack:
    x = stack.pop()
    if x not in seen:
        seen.add(x)
        stack.extend(graph.get(x, ()))
orphans = sorted(mods - seen)
print("modules %d reachable %d orphans %s" % (len(mods), len(seen), orphans))
sys.exit(1 if orphans else 0)
PY
echo "checkpoint m1 verify: PASS"
