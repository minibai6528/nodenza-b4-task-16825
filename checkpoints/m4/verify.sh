#!/bin/sh
# M4 checkpoint: negative controls, host evidence, compliance, sums.
set -eu
cd "$(dirname "$0")/../.."
unset PGHOST REDIS_HOST REQUIRE_LIVE_INFRA API_BASE_URL || true
export PYTHONDONTWRITEBYTECODE=1
test ! -e audit/model_trial.py || { echo "fake model trial script remains"; exit 1; }
for f in milestones/trace.jsonl audit/model_trial_log.jsonl \
  audit/model_trial_report.md audit/model_trial_diff.patch \
  audit/live_compose_proof.txt; do
  test -f "$f" || { echo "missing host evidence $f"; exit 1; }
done
python3 -B - <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location(
    "verify_all", "audit/verify_all.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
problems, summary = module.evidence_integrity()
for problem in problems:
    print("EVIDENCE PROBLEM " + problem)
print("host evidence: " + summary)
sys.exit(1 if problems else 0)
PY
out=$(mktemp)
trap 'rm -f "$out"' EXIT
if ! python3 -B audit/run_negative_controls.py >"$out" 2>&1; then
  cat "$out"
  exit 1
fi
tail -n 1 "$out"
tmp_out=$(mktemp -d)
if ! python3 -B audit/compliance_scan.py --out-dir "$tmp_out" \
    >"$out" 2>&1; then
  cat "$out"
  rm -rf "$tmp_out"
  exit 1
fi
tail -n 1 "$out"
rm -rf "$tmp_out"
sha256sum -c audit/SHA256SUMS >/dev/null
echo "SHA256SUMS verified"
echo "checkpoint m4 verify: PASS"
