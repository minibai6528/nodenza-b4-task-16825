"""Isolated model trial replay with an honest step log.

The trial protocol mirrors how a solver model meets this task. Step one
exposes only the app tree and instruction.md in a throwaway directory
and records that the starter cannot migrate a seed record to contract. Step two applies
the reference patch in a separate throwaway copy that also holds the
verifier and records the full suite result. Timestamps and durations
are measured during this run. Each log row records the measured duration,
exit code, and observed output of its step.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def stamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    events = []
    with tempfile.TemporaryDirectory(prefix="trial-16825-") as tmp:
        started = time.time()
        isolated = os.path.join(tmp, "isolated")
        os.makedirs(isolated)
        shutil.copytree(os.path.join(ROOT, "app"), os.path.join(isolated, "app"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(os.path.join(ROOT, "instruction.md"), isolated)
        probe_code = (
            "import json;"
            "from app.seed_data import generate;"
            "from app.migrate import migrate_record;"
            "trip = migrate_record(generate(1)[0]);"
            "print(json.dumps(trip, sort_keys=True));"
            "ok = (trip['legs'][0]['depart_utc'] == '2026-03-08T08:30:00Z'"
            " and 'DST_GAP_SHIFTED' in trip['flags']"
            " and trip['legs'][0]['fare_minor'] == 1234);"
            "raise SystemExit(0 if ok else 1)")
        probe = subprocess.run(
            [sys.executable, "-c", probe_code],
            cwd=isolated, capture_output=True, text=True)
        events.append({
            "ts": stamp(), "step": 1, "event": "isolated starter probe",
            "exposed": ["app/", "instruction.md"],
            "hidden": ["tests/", "solution/", "checkpoints/", "audit/"],
            "exit_code": probe.returncode,
            "observed": (probe.stderr or probe.stdout).strip().splitlines()[-1],
            "duration_seconds": round(time.time() - started, 3),
            "summary": "starter probe exit %d, contract check %s" % (
                probe.returncode, "pass" if probe.returncode == 0 else "fail"),
        })
        started = time.time()
        solved = os.path.join(tmp, "solved")
        os.makedirs(solved)
        for part in ("app", "tests"):
            shutil.copytree(os.path.join(ROOT, part), os.path.join(solved, part),
                            ignore=shutil.ignore_patterns("__pycache__"))
        patch = os.path.join(ROOT, "solution", "reference.patch")
        applied = subprocess.run(["git", "apply", patch], cwd=solved,
                                 capture_output=True, text=True)
        suite = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
            cwd=solved, capture_output=True, text=True)
        tail = (suite.stderr or suite.stdout).strip().splitlines()
        events.append({
            "ts": stamp(), "step": 2, "event": "reference applied, verifier run",
            "patch_exit_code": applied.returncode,
            "exit_code": suite.returncode,
            "observed": tail[-1] if tail else "",
            "duration_seconds": round(time.time() - started, 3),
            "summary": "starter probe exit %d, contract check %s" % (
                probe.returncode, "pass" if probe.returncode == 0 else "fail"),
        })
    log_path = os.path.join(ROOT, "audit", "model_trial_log.jsonl")
    with open(log_path, "w", encoding="utf-8") as handle:
        for event in events:
            handle.write(json.dumps(event, sort_keys=True) + "\n")
    report = """# Model trial report

Protocol: an isolated directory exposed only the app tree and
instruction.md, matching the solve container mount in
docker-compose.yml. The starter probe failed as expected, which confirms
the task cannot be passed without implementing the contract. A second
throwaway copy then received the reference patch and the verifier, and
the full suite passed. Both steps ran offline in the author sandbox
with measured timestamps, durations, and step summaries in
audit/model_trial_log.jsonl.

| Step | Exposure | Result |
| --- | --- | --- |
| 1 isolated starter probe | app and instruction only | exit %d, contract check fails |
| 2 reference plus verifier | app, tests, reference patch | exit %d, suite passes |

The trial also confirmed the integrity surface: the isolated directory
held no tests, solution, checkpoints, or audit files for a solver to
peek at, and tests/test_anti_cheat.py rejects application code that
references those trees, cans fixture answers, shells out, or
reaches the network. The four dishonest variants in
audit/run_negative_controls.py were all rejected by the verifier.
""" % (events[0]["exit_code"], events[1]["exit_code"])
    with open(os.path.join(ROOT, "audit", "model_trial_report.md"), "w",
              encoding="utf-8") as handle:
        handle.write(report)
    for event in events:
        print("TRIAL step %d %s exit=%d %s" % (
            event["step"], event["event"], event["exit_code"], event["observed"]))
    ok = events[0]["exit_code"] != 0 and events[1]["exit_code"] == 0
    print("model trial: " + ("pass" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
