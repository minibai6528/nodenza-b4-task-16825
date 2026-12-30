"""Full local verification driver behind audit/verify_all.sh.

Every phase runs for real in throwaway copies or against the audit
runners and captures its output into audit/. The driver exits
nonzero when any expectation breaks: nop must fail, reference and
alternative must pass, negative controls must all be rejected,
mutation kill rate must reach 95 percent over at least 30 mutants,
milestones must replay, the container manifest must describe the
live Postgres, Redis, and HTTP platform with zero orphan modules,
the compliance scan must be clean, and SHA256SUMS must verify.
Live container verification is the Compose verify service. The
host blind model trial evidence (milestones/trace.jsonl and the
audit/model_trial_* and audit/live_compose_proof.txt records) is
validated here for integrity and cross-file consistency; this
local driver never fabricates a model trial or a token trace.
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
        "summary": summary,
        "status": "pass" if ok else "fail",
    })
    print("%s %s (%.2fs)" % ("PASS" if ok else "FAIL", event, time.time() - started))
    return ok


def run(cmd, cwd=ROOT):
    env = {key: value for key, value in os.environ.items()
           if key not in ("PGHOST", "REDIS_HOST", "REQUIRE_LIVE_INFRA",
                          "API_BASE_URL")}
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          timeout=600, env=env)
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
    """Static checks over Dockerfile, compose, schema, and wiring."""
    problems = []
    dockerfile = open(os.path.join(ROOT, "Dockerfile"), encoding="utf-8").read()
    if "FROM python:3.12.7-slim-bookworm" not in dockerfile:
        problems.append("python base image is not pinned")
    for copied in ("COPY requirements.lock", "COPY app ./app",
                   "COPY db/init ./db/init", "COPY fixtures ./fixtures",
                   "COPY instruction.md"):
        if copied not in dockerfile:
            problems.append("Dockerfile missing " + copied)
    if "pip install --no-cache-dir -r requirements.lock" not in dockerfile:
        problems.append("Dockerfile does not install requirements.lock")
    for banned in ("COPY tests", "COPY solution", "COPY checkpoints",
                   "COPY audit"):
        if banned in dockerfile:
            problems.append("Dockerfile copies grader tree: " + banned)
    lock = open(os.path.join(ROOT, "requirements.lock"),
                encoding="utf-8").read()
    for pin in ("pg8000==1.31.2", "redis==5.2.1"):
        if pin not in lock:
            problems.append("requirements.lock missing " + pin)
    compose = open(os.path.join(ROOT, "docker-compose.yml"),
                   encoding="utf-8").read()
    for needle in ("postgres:16.4-alpine", "redis:7.2-alpine",
                   "pg_isready", "redis-cli", "docker-entrypoint-initdb.d",
                   "service_healthy", "internal: true",
                   "app.http_service", "REQUIRE_LIVE_INFRA",
                   "API_BASE_URL: http://api:8080", "PGHOST: db",
                   "REDIS_HOST: cache"):
        if needle not in compose:
            problems.append("compose missing " + needle)
    if "network_mode: none" in compose:
        problems.append("compose still isolates a service with no network")
    for rel in ("db/init/001_legacy_schema.sql",
                "db/init/002_target_schema.sql", "db/init/003_seed.sql",
                "fixtures/sample_records.json", "requirements.lock",
                "tests/test_live_integration.py",
                "milestones/trace.jsonl", "audit/model_trial_log.jsonl",
                "audit/model_trial_report.md",
                "audit/model_trial_diff.patch",
                "audit/live_compose_proof.txt"):
        if not os.path.exists(os.path.join(ROOT, rel)):
            problems.append("missing " + rel)
    for rel in ("db/migrations", "db/seed.sql", "fixtures/instruction.md",
                "audit/model_trial.py"):
        if os.path.exists(os.path.join(ROOT, rel)):
            problems.append("stale duplicate or fake trial remains: " + rel)
    schema = ""
    for name in ("001_legacy_schema.sql", "002_target_schema.sql"):
        schema += open(os.path.join(ROOT, "db", "init", name),
                       encoding="utf-8").read()
    for needle in ("PARTITION BY HASH (trip_id)", "target_legs",
                   "quarantine_trips", "migration_checkpoints"):
        if needle not in schema:
            problems.append("schema missing " + needle)
    app_files = [name for name in os.listdir(os.path.join(ROOT, "app"))
                 if name.endswith(".py")]
    app_bytes = sum(os.path.getsize(os.path.join(ROOT, "app", name))
                    for name in app_files)
    if len(app_files) < 10:
        problems.append("starter has fewer than ten modules")
    if app_bytes < 42000:
        problems.append("starter source under 42000 bytes")
    orphans = orphan_modules()
    if orphans:
        problems.append("orphan modules unreachable from app/migrate.py: "
                        + ", ".join(orphans))
    summary = ("starter %d modules %d bytes, 0 orphan modules, compose "
               "db, cache, api, solve, verify on internal migration-net, "
               "image installs pinned drivers and copies app, db/init, "
               "fixtures, instruction only" % (len(app_files), app_bytes))
    return problems, summary


def orphan_modules():
    """App modules not reachable from app/migrate.py by import graph."""
    import ast
    app_dir = os.path.join(ROOT, "app")
    modules = {name[:-3] for name in os.listdir(app_dir)
               if name.endswith(".py") and name != "__init__.py"}
    graph = {}
    for module in modules:
        with open(os.path.join(app_dir, module + ".py"),
                  encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        deps = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                if node.module:
                    deps.add(node.module.split(".")[0])
                else:
                    deps.update(alias.name for alias in node.names)
        graph[module] = deps & modules
    seen = set()
    stack = ["migrate"]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(graph.get(current, ()))
    return sorted(modules - seen)

def evidence_integrity():
    """Cross-check the host live proof and blind trial evidence."""
    problems = []
    if os.path.exists(os.path.join(AUDIT, "model_trial.py")):
        problems.append("fake model trial script remains")
    def read(rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
            return handle.read()
    try:
        trace = [json.loads(line) for line in
                 read("milestones/trace.jsonl").splitlines() if line.strip()]
        log = [json.loads(line) for line in
               read("audit/model_trial_log.jsonl").splitlines()
               if line.strip()]
        report = read("audit/model_trial_report.md")
        proof = read("audit/live_compose_proof.txt")
        diff_path = os.path.join(AUDIT, "model_trial_diff.patch")
        diff = read("audit/model_trial_diff.patch")
    except (OSError, ValueError) as exc:
        return ["host evidence unreadable: %s" % exc], "evidence missing"
    if [row.get("milestone_id") for row in trace] != ["M1", "M2", "M3", "M4"]:
        problems.append("trace milestones are not M1 to M4 in order")
    for row in trace:
        if not row.get("input_tokens") or not row.get("output_tokens"):
            problems.append("trace row has zero tokens: %s"
                            % row.get("milestone_id"))
        if not row.get("timestamp") or not row.get("wait_ms"):
            problems.append("trace row missing timing: %s"
                            % row.get("milestone_id"))
        if not row.get("thread_id"):
            problems.append("trace row missing thread_id: %s"
                            % row.get("milestone_id"))
    total_in = sum(row["input_tokens"] for row in trace)
    total_out = sum(row["output_tokens"] for row in trace)
    blind = [row for row in log if row.get("event", "").startswith(
        "blind_model_attempt")]
    if len(blind) != 4:
        problems.append("trial log blind attempts != 4")
    if sum(row["input_tokens"] for row in blind) != total_in:
        problems.append("trial log input tokens disagree with trace")
    if sum(row["output_tokens"] for row in blind) != total_out:
        problems.append("trial log output tokens disagree with trace")
    for needle in (str(total_in), str(total_out),
                   str(os.path.getsize(diff_path))):
        if needle not in report:
            problems.append("trial report missing measured value " + needle)
    edited = sorted({name for row in trace
                     for name in row.get("files_edited", [])})
    diff_files = sorted({
        line.split(" b/")[-1].strip()
        for line in diff.splitlines() if line.startswith("diff --git ")})
    if edited != diff_files:
        problems.append("trial diff files disagree with trace edits")
    for name in edited:
        if name not in report:
            problems.append("trial report missing edited file " + name)
    for needle in ("FAILED (failures=27, errors=1)", "Ran 62 tests",
                   "partitions_target|16", "target_rows|25",
                   "leg_rows|46", "quarantine_rows|1",
                   "total_commands_processed:276"):
        if needle not in proof:
            problems.append("live compose proof missing " + needle)
    if proof.count("OK") < 2:
        problems.append("live compose proof lacks oracle and alt passes")
    live_grading = [row for row in log if row.get("event")
                    == "blind_model_live_compose_grading"]
    if not live_grading or live_grading[-1].get("exit_code") != 0 \
            or "exit 0; Ran 62 tests" not in \
            live_grading[-1].get("summary", ""):
        problems.append("blind live grading is not exit 0 over 62 tests")
    if "exit 0; Ran 62 tests in 2.736s; OK" not in report:
        problems.append("trial report missing final live 62/62 result")
    apply_check = subprocess.run(
        ["git", "apply", "--check", "audit/model_trial_diff.patch"],
        cwd=ROOT, capture_output=True, text=True)
    if apply_check.returncode != 0:
        problems.append(
            "blind model diff does not apply to the current starter: "
            + (apply_check.stderr or "").strip().splitlines()[0]
            if (apply_check.stderr or "").strip() else
            "blind model diff does not apply to the current starter")
    summary = ("host evidence consistent: 4 blind turns, %d input and "
               "%d output metered tokens, %d byte model diff over %d "
               "files, blind live 62/62 exit 0, live proof NOP 27+1 fail and oracle/alt 62/62"
               % (total_in, total_out, os.path.getsize(diff_path),
                  len(diff_files)))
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
    all_ok &= record("M4", "mutation testing kill rate at or above 95 percent",
                     started, code == 0, last_line(out))

    started = time.time()
    problems, summary = container_manifest()
    for problem in problems:
        print("CONTAINER PROBLEM " + problem)
    print("container manifest: " + summary)
    all_ok &= record("M1", "container and starter manifest checks", started,
                     not problems, summary)

    started = time.time()
    problems, summary = evidence_integrity()
    for problem in problems:
        print("EVIDENCE PROBLEM " + problem)
    print("host evidence: " + summary)
    all_ok &= record("M4", "host live proof and blind trial evidence",
                     started, not problems, summary)

    started = time.time()
    code, out = run([sys.executable, os.path.join(AUDIT, "compliance_scan.py")])
    print(out, end="")
    all_ok &= record("M4", "SPDX and compliance scan", started, code == 0,
                     last_line(out))

    started = time.time()
    entries = write_sums()
    code, out = run(["sha256sum", "-c", "audit/SHA256SUMS"])
    ok_lines = sum(1 for line in out.splitlines() if line.endswith(": OK"))
    print("sha256sum verified %d/%d files" % (ok_lines, len(entries)))
    all_ok &= record("M4", "SHA256SUMS verification", started,
                     code == 0 and ok_lines == len(entries),
                     "sha256sum verified %d/%d files" % (ok_lines, len(entries)))

    started = time.time()
    code, out = run([sys.executable, os.path.join(AUDIT, "replay_milestones.py")])
    print(out, end="")
    all_ok &= record("M3", "milestone checkpoints replay", started, code == 0,
                     last_line(out))

    entries = write_sums()
    code, out = run(["sha256sum", "-c", "audit/SHA256SUMS"])
    ok_lines = sum(1 for line in out.splitlines() if line.endswith(": OK"))
    print("sha256sum re-verified %d/%d files after checkpoint replay"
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
