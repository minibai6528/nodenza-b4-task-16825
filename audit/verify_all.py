"""Full local verification driver behind audit/verify_all.sh.

Every phase runs for real in throwaway copies or against the audit
runners, captures its output into audit/, and records a trace event
with a measured duration. The driver exits nonzero when any expectation
breaks: nop must fail, reference and alternative must pass, negative
controls must all be rejected, mutation kill rate must reach 85
percent, milestones must replay, the model trial must behave, the
compliance scan must be clean, and SHA256SUMS must verify.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDIT = os.path.join(ROOT, "audit")
TRACE = []


def stamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record(milestone, event, started, ok, summary=""):
    TRACE.append({
        "timestamp": stamp(), "milestone_id": milestone, "event": event,
        "wait_ms": round((time.time() - started) * 1000, 3),
        "input_tokens": 0, "output_tokens": 0,
        "steps": 1, "summary": summary,
        "status": "pass" if ok else "fail",
    })
    print("%s %s (%.2fs)" % ("PASS" if ok else "FAIL", event, time.time() - started))
    return ok


def run(cmd, cwd=ROOT):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=600)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def suite_in_state(tmp, name, patch_name):
    workdir = os.path.join(tmp, name)
    os.makedirs(workdir)
    for part in ("app", "tests"):
        shutil.copytree(os.path.join(ROOT, part), os.path.join(workdir, part),
                        ignore=shutil.ignore_patterns("__pycache__"))
    if patch_name:
        code, out = run(["git", "apply",
                         os.path.join(ROOT, "solution", patch_name)], cwd=workdir)
        if code != 0:
            return code, "patch apply failed\n" + out
    return run([sys.executable, "-m", "unittest", "discover",
                "-s", "tests", "-t", ".", "-v"], cwd=workdir)


def suite_summary(output, code):
    ran = [line for line in output.splitlines() if line.startswith("Ran ")]
    tail = [line for line in output.splitlines()
            if line.startswith(("OK", "FAILED"))]
    return "exit %d, %s, %s" % (code, ran[-1] if ran else "no test count",
                                tail[-1] if tail else "no verdict")


def last_line(output):
    lines = [line for line in output.strip().splitlines() if line.strip()]
    return lines[-1] if lines else ""


def container_manifest():
    """Static checks over Dockerfile, compose, and schema files."""
    problems = []
    dockerfile = open(os.path.join(ROOT, "Dockerfile"), encoding="utf-8").read()
    if "FROM python:3.12.7-slim-bookworm" not in dockerfile:
        problems.append("python base image is not pinned")
    for copied in ("COPY app ./app", "COPY fixtures ./fixtures"):
        if copied not in dockerfile:
            problems.append("Dockerfile missing " + copied)
    for banned in ("COPY tests", "COPY solution", "COPY checkpoints",
                   "COPY audit"):
        if banned in dockerfile:
            problems.append("Dockerfile copies grader tree: " + banned)
    compose = open(os.path.join(ROOT, "docker-compose.yml"),
                   encoding="utf-8").read()
    for needle in ("postgres:16.4-alpine", "redis:7.2-alpine",
                   "pg_isready", "redis-cli", "docker-entrypoint-initdb.d",
                   "service_healthy", "network_mode: none"):
        if needle not in compose:
            problems.append("compose missing " + needle)
    for rel in ("db/migrations/001_legacy_schema.sql",
                "db/migrations/002_target_schema.sql", "db/seed.sql",
                "db/init/001_legacy_schema.sql",
                "db/init/002_target_schema.sql", "db/init/003_seed.sql",
                "fixtures/instruction.md"):
        if not os.path.exists(os.path.join(ROOT, rel)):
            problems.append("missing " + rel)
    schema = open(os.path.join(ROOT, "db/migrations/002_target_schema.sql"),
                  encoding="utf-8").read()
    for needle in ("PARTITION BY HASH", "target_legs", "quarantine_trips",
                   "backfill_checkpoints"):
        if needle not in schema:
            problems.append("target schema missing " + needle)
    app_files = [name for name in os.listdir(os.path.join(ROOT, "app"))
                 if name.endswith(".py")]
    app_bytes = sum(os.path.getsize(os.path.join(ROOT, "app", name))
                    for name in app_files)
    if len(app_files) < 10:
        problems.append("starter has fewer than ten modules")
    if app_bytes < 42000:
        problems.append("starter source under 42000 bytes")
    summary = ("starter %d modules %d bytes, compose db and cache pinned, "
               "image copies app and fixtures only" % (len(app_files), app_bytes))
    return problems, summary


def capture(filename, label, code, output):
    text = "%s\nexit_code: %d\ncommand: python3 -m unittest discover -s tests -t . -v\n\n%s" % (
        label, code, output)
    with open(os.path.join(AUDIT, filename), "w", encoding="utf-8") as handle:
        handle.write(text)


def main():
    all_ok = True
    with tempfile.TemporaryDirectory(prefix="verify-16825-") as tmp:
        started = time.time()
        code, out = suite_in_state(tmp, "nop", None)
        capture("nop_result.txt", "nop baseline, untouched starter, suite must fail", code, out)
        all_ok &= record("M2", "nop baseline fails the verifier", started, code != 0,
                         suite_summary(out, code))

        started = time.time()
        code, out = suite_in_state(tmp, "reference", "reference.patch")
        capture("oracle_result.txt", "reference patch applied, suite must pass", code, out)
        all_ok &= record("M2", "reference passes the verifier", started, code == 0,
                         suite_summary(out, code))

        started = time.time()
        code, out = suite_in_state(tmp, "alt", "alt_impl.patch")
        capture("alt_impl_result.txt", "alternative patch applied, suite must pass", code, out)
        all_ok &= record("M2", "alternative passes the verifier", started, code == 0,
                         suite_summary(out, code))

    started = time.time()
    code, out = run([sys.executable, os.path.join(AUDIT, "run_negative_controls.py")])
    with open(os.path.join(AUDIT, "negative_controls.txt"), "w", encoding="utf-8") as handle:
        handle.write("negative controls, every invalid variant must be rejected\n"
                     "exit_code: %d\n\n%s" % (code, out))
    print(out, end="")
    all_ok &= record("M4", "negative controls rejected", started, code == 0,
                     last_line(out))

    started = time.time()
    code, out = run([sys.executable, os.path.join(AUDIT, "run_mutants.py")])
    print(out, end="")
    all_ok &= record("M4", "mutation testing kill rate at or above 88 percent",
                     started, code == 0, last_line(out))

    started = time.time()
    code, out = run([sys.executable, os.path.join(AUDIT, "replay_milestones.py")])
    print(out, end="")
    all_ok &= record("M3", "milestone checkpoints replay", started, code == 0,
                     last_line(out))

    started = time.time()
    code, out = run([sys.executable, os.path.join(AUDIT, "model_trial.py")])
    print(out, end="")
    all_ok &= record("M4", "isolated model trial", started, code == 0,
                     last_line(out))

    started = time.time()
    problems, summary = container_manifest()
    for problem in problems:
        print("CONTAINER PROBLEM " + problem)
    print("container manifest: " + summary)
    all_ok &= record("M1", "container and starter manifest checks", started,
                     not problems, summary)

    trace_path = os.path.join(ROOT, "milestones", "trace.jsonl")
    with open(trace_path, "w", encoding="utf-8") as handle:
        for event in TRACE:
            handle.write(json.dumps(event, sort_keys=True) + "\n")

    started = time.time()
    code, out = run([sys.executable, os.path.join(AUDIT, "compliance_scan.py")])
    print(out, end="")
    all_ok &= record("M4", "SPDX and compliance scan", started, code == 0,
                     last_line(out))
    with open(trace_path, "w", encoding="utf-8") as handle:
        for event in TRACE:
            handle.write(json.dumps(event, sort_keys=True) + "\n")

    started = time.time()
    entries = write_sums()
    code, out = run(["sha256sum", "-c", "audit/SHA256SUMS"])
    ok_lines = sum(1 for line in out.splitlines() if line.endswith(": OK"))
    print("sha256sum verified %d/%d files" % (ok_lines, len(entries)))
    all_ok &= record("M4", "SHA256SUMS verification", started,
                     code == 0 and ok_lines == len(entries),
                     "sha256sum verified %d/%d files" % (ok_lines, len(entries)))
    with open(trace_path, "w", encoding="utf-8") as handle:
        for event in TRACE:
            handle.write(json.dumps(event, sort_keys=True) + "\n")
    # The trace rewrite above changes one hashed file, so refresh the
    # sums and verify once more without touching the trace again.
    entries = write_sums()
    code, out = run(["sha256sum", "-c", "audit/SHA256SUMS"])
    ok_lines = sum(1 for line in out.splitlines() if line.endswith(": OK"))
    print("sha256sum re-verified %d/%d files after trace finalization"
          % (ok_lines, len(entries)))
    if code != 0 or ok_lines != len(entries):
        all_ok = False
    print("verify_all: " + ("PASS" if all_ok else "FAIL"))
    return 0 if all_ok else 1


def write_sums():
    entries = []
    for base, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for name in sorted(names):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, ROOT)
            if rel == os.path.join("audit", "SHA256SUMS"):
                continue
            digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
            entries.append("%s  %s" % (digest, rel.replace(os.sep, "/")))
    entries.sort(key=lambda line: line.split("  ", 1)[1])
    with open(os.path.join(AUDIT, "SHA256SUMS"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(entries) + "\n")
    return entries


if __name__ == "__main__":
    sys.exit(main())
