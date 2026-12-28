"""Real mutation testing against the reference implementation.

Each mutant is a single semantic edit to app/migrate.py after the
reference patch is applied in a throwaway copy of the repository. The
full verifier suite runs against every mutant. A mutant is killed when
the suite fails, and survives when the suite still passes. The report
lands in audit/mutation_report.json with per-mutant outcomes and the
overall kill rate. Nothing here is simulated: every row is a real test
run in this sandbox.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MUTANTS = [
    ("earth-radius-swapped", "EARTH_RADIUS_M = 6371008.8", "EARTH_RADIUS_M = 6378137.0"),
    ("haversine-truncates", "return round(2 * EARTH_RADIUS_M", "return int(2 * EARTH_RADIUS_M"),
    ("fare-rounds-half-up", 'scaled.quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)',
     'scaled.quantize(Decimal("1"), rounding="ROUND_HALF_UP")'),
    ("jpy-exponent-two", '"JPY": 0', '"JPY": 2'),
    ("negative-fare-allowed", "if amount < 0:", "if amount < -100:"),
    ("latitude-bound-widened", "_valid_e6(leg.get(\"from_lat_e6\"), 90000000)",
     "_valid_e6(leg.get(\"from_lat_e6\"), 99000000)"),
    ("longitude-bound-widened", "_valid_e6(leg.get(\"from_lon_e6\"), 180000000)",
     "_valid_e6(leg.get(\"from_lon_e6\"), 190000000)"),
    ("dst-gap-not-shifted", "wall = wall + timedelta(hours=1)",
     "wall = wall + timedelta(hours=0)"),
    ("dst-fold-takes-later", 'flags.append("DST_FOLD_EARLIER")\n        offset = dst_off',
     'flags.append("DST_FOLD_EARLIER")\n        offset = std_off'),
    ("us-dst-starts-first-sunday", "_nth_sunday(year, 3, 2)", "_nth_sunday(year, 3, 1)"),
    ("uk-dst-starts-first-sunday", "_last_sunday(year, 3)", "_nth_sunday(year, 3, 1)"),
    ("chicago-standard-offset-off", '"America/Chicago": (-6, -5, "us")',
     '"America/Chicago": (-5, -5, "us")'),
    ("shanghai-offset-off", '"Asia/Shanghai": (8, None, "fixed")',
     '"Asia/Shanghai": (9, None, "fixed")'),
    ("dedupe-disabled", "if key in seen:", "if False:"),
    ("legs-sorted-descending", "unique.sort(key=", "unique.sort(reverse=True, key="),
    ("fare-total-overwrites",
     'fare_totals[leg["currency"]] = fare_totals.get(leg["currency"], 0) + leg["fare_minor"]',
     'fare_totals[leg["currency"]] = leg["fare_minor"]'),
    ("distance-total-first-leg",
     '"total_distance_m": sum(leg["distance_m"] for leg in unique)',
     '"total_distance_m": unique[0]["distance_m"]'),
    ("reasons-sorted-descending", '"reasons": sorted(set(reasons))',
     '"reasons": sorted(set(reasons), reverse=True)'),
    ("idempotency-removed", 'if record.get("schema_version") == SCHEMA_VERSION:',
     'if record.get("schema_version") == 999:'),
    ("checkpoint-fingerprint-ignored", 'if state.get("fingerprint") != fingerprint:',
     "if False:"),
    ("hash-chain-ignores-status",
     'payload = chain + str(trip.get("trip_id") or "") + str(trip.get("status") or "")',
     'payload = chain + str(trip.get("trip_id") or "")'),
    ("reconcile-missing-extra-swapped",
     '"missing_in_v2": sorted(set(expected) - set(stored))',
     '"missing_in_v2": sorted(set(stored) - set(expected))'),
    ("rollback-checksum-reversed",
     "checksum = hashlib.sha256(canonical_json(ordered).encode(\"utf-8\")).hexdigest()",
     "checksum = hashlib.sha256(canonical_json(list(reversed(ordered))).encode(\"utf-8\")).hexdigest()"),
    ("mile-factor-rounded", '"mi": Decimal("1609.344")', '"mi": Decimal("1600")'),
    ("mismatch-metre-threshold-raised", "if diff > 500 and", "if diff > 50000 and"),
    ("mismatch-percent-threshold-raised", "diff > 0.25 * max(distance_m, 1)",
     "diff > 2.5 * max(distance_m, 1)"),
    ("tram-mode-dropped", 'MODES = {"walk", "bike", "bus", "rail", "ferry", "tram"}',
     'MODES = {"walk", "bike", "bus", "rail", "ferry"}'),
    ("currency-not-uppercased", 'currency = str(leg.get("currency", "")).strip().upper()',
     'currency = str(leg.get("currency", "")).strip()'),
    ("depart-seconds-zeroed", '"%Y-%m-%dT%H:%M:%SZ"', '"%Y-%m-%dT%H:%M:00Z"'),
    ("verify-checkpoint-always-true", "return chain == state.get(\"hash_chain\")",
     "return True"),
    ("cli-malformed-exits-zero",
     'print("error: cannot read input JSON: " + str(exc), file=sys.stderr)\n        return 2',
     'print("error: cannot read input JSON: " + str(exc), file=sys.stderr)\n        return 0'),
    ("summary-migrated-counts-quarantined",
     '"migrated": sum(1 for t in trips if t.get("status") == "migrated")',
     '"migrated": sum(1 for t in trips if t.get("status") == "quarantined")'),
]


def prepare_reference(workdir):
    for name in ("app", "tests"):
        shutil.copytree(os.path.join(ROOT, name), os.path.join(workdir, name),
                        ignore=shutil.ignore_patterns("__pycache__"))
    patch = os.path.join(ROOT, "solution", "reference.patch")
    proc = subprocess.run(["git", "apply", patch], cwd=workdir,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError("reference patch failed in mutant sandbox: " + proc.stderr)


def run_suite(workdir):
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
        cwd=workdir, capture_output=True, text=True, timeout=120,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    tail = (proc.stderr or proc.stdout).strip().splitlines()
    return proc.returncode, tail[-1] if tail else ""


def main():
    started = time.time()
    results = []
    with tempfile.TemporaryDirectory(prefix="mutants-16825-") as tmp:
        base = os.path.join(tmp, "base")
        os.makedirs(base)
        prepare_reference(base)
        code, line = run_suite(base)
        if code != 0:
            print("reference baseline failed in mutant sandbox: " + line)
            return 1
        print("reference baseline in mutant sandbox: " + line)
        source_path = os.path.join(base, "app", "migrate.py")
        with open(source_path, "r", encoding="utf-8") as handle:
            pristine = handle.read()
        for name, old, new in MUTANTS:
            if old not in pristine:
                print("MUTANT %s ERROR pattern not found" % name)
                results.append({"name": name, "status": "error",
                                "detail": "pattern not found"})
                continue
            with open(source_path, "w", encoding="utf-8") as handle:
                handle.write(pristine.replace(old, new, 1))
            code, line = run_suite(base)
            status = "killed" if code != 0 else "survived"
            print("MUTANT %s %s (%s)" % (name, status, line))
            results.append({"name": name, "status": status, "detail": line})
        with open(source_path, "w", encoding="utf-8") as handle:
            handle.write(pristine)
    killed = sum(1 for row in results if row["status"] == "killed")
    total = len(results)
    report = {
        "mutants_total": total,
        "mutants_killed": killed,
        "mutants_survived": total - killed,
        "kill_rate_percent": round(100.0 * killed / total, 2) if total else 0,
        "duration_seconds": round(time.time() - started, 2),
        "results": results,
    }
    out_path = os.path.join(ROOT, "audit", "mutation_report.json")
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print("mutation kill rate: %d/%d = %.2f%% in %.2fs"
          % (killed, total, report["kill_rate_percent"], report["duration_seconds"]))
    return 0 if report["kill_rate_percent"] >= 85 else 1


if __name__ == "__main__":
    sys.exit(main())
