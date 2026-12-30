#!/bin/sh
# M4 checkpoint: negative controls, compliance, checksums.
set -eu
cd "$(dirname "$0")/../.."
unset PGHOST REDIS_HOST REQUIRE_LIVE_INFRA API_BASE_URL || true
test ! -e audit/model_trial.py || { echo "fake model trial remains"; exit 1; }
test ! -e audit/model_trial_log.jsonl || { echo "fake trial log remains"; exit 1; }
test ! -e audit/model_trial_report.md || { echo "fake trial report remains"; exit 1; }
python3 audit/run_negative_controls.py | tail -1
python3 audit/compliance_scan.py | tail -1
sha256sum -c audit/SHA256SUMS >/dev/null
echo "SHA256SUMS verified"
echo "checkpoint m4 verify: PASS"
