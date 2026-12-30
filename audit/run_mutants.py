"""Real mutation testing against the reference implementation.

Each mutant is a single semantic edit to one repaired domain module
after the reference patch is applied in a throwaway copy of the
repository. The full verifier suite runs against every mutant. A
mutant is killed when the suite fails and survives when the suite
still passes. The report lands in audit/mutation_report.json with
per-mutant outcomes and the overall kill rate. Every row is a
real test run in this sandbox.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# name, file under app/, exact source text, mutated text
MUTANTS = [
    ("earth-radius-swapped", "road_graph.py",
     "EARTH_RADIUS_M = 6371008.8", "EARTH_RADIUS_M = 6378137.0"),
    ("haversine-truncates", "road_graph.py",
     "return round(2 * EARTH_RADIUS_M", "return int(2 * EARTH_RADIUS_M"),
    ("mile-factor-rounded", "road_graph.py",
     '"mi": Decimal("1609.344")', '"mi": Decimal("1600")'),
    ("mismatch-metre-threshold-raised", "road_graph.py",
     "return diff > metres and", "return diff > 50000 and"),
    ("mismatch-ratio-threshold-raised", "road_graph.py",
     "diff > ratio * max(distance_m, 1)", "diff > 2.5 * max(distance_m, 1)"),
    ("latitude-bound-widened", "geo_grid_index.py",
     "LAT_LIMIT_E6 = 90000000", "LAT_LIMIT_E6 = 99000000"),
    ("boolean-coordinate-accepted", "geo_grid_index.py",
     "if isinstance(value, bool):\n        return False",
     "if isinstance(value, bool):\n        return True"),
    ("coordinate-precision-truncated", "geo_grid_index.py",
     "return round(int(value) / 1000000, 6)",
     "return round(int(value) / 1000000, 4)"),
    ("dst-gap-not-shifted", "zone_rules.py",
     "wall = wall + timedelta(hours=1)", "wall = wall + timedelta(hours=0)"),
    ("dst-fold-takes-later", "zone_rules.py",
     'flags.append("DST_FOLD_EARLIER")\n        offset = dst_off',
     'flags.append("DST_FOLD_EARLIER")\n        offset = std_off'),
    ("us-dst-starts-first-sunday", "zone_rules.py",
     '"gap_day": nth_sunday(year, 3, 2)', '"gap_day": nth_sunday(year, 3, 1)'),
    ("uk-dst-starts-first-sunday", "zone_rules.py",
     '"gap_day": last_sunday(year, 3)', '"gap_day": nth_sunday(year, 3, 1)'),
    ("chicago-standard-offset-off", "zone_rules.py",
     '"America/Chicago": (-6, -5, "us")', '"America/Chicago": (-5, -5, "us")'),
    ("shanghai-offset-off", "zone_rules.py",
     '"Asia/Shanghai": (8, None, "fixed")', '"Asia/Shanghai": (9, None, "fixed")'),
    ("depart-seconds-zeroed", "zone_rules.py",
     '"%Y-%m-%dT%H:%M:%SZ"', '"%Y-%m-%dT%H:%M:00Z"'),
    ("fare-rounds-half-up", "fare_ledger.py",
     "rounding=ROUND_HALF_EVEN", 'rounding="ROUND_HALF_UP"'),
    ("jpy-exponent-two", "fare_ledger.py", '"JPY": 0', '"JPY": 2'),
    ("negative-fare-allowed", "fare_ledger.py",
     "if amount < 0:", "if amount < -100:"),
    ("fare-total-overwrites", "fare_ledger.py",
     "self._totals[code] = self._totals.get(code, 0) + fare_minor",
     "self._totals[code] = fare_minor"),
    ("currency-not-uppercased", "fare_ledger.py",
     'return str(code or "").strip().upper()',
     'return str(code or "").strip()'),
    ("mode-not-stripped", "trip_state_machine.py",
     'return str(mode or "").strip().lower()',
     'return str(mode or "").lower()'),
    ("reasons-sorted-descending", "trip_state_machine.py",
     '"reasons": sorted(set(reasons))',
     '"reasons": sorted(set(reasons), reverse=True)'),
    ("flags-not-deduplicated", "trip_state_machine.py",
     '"flags": sorted(set(flags))', '"flags": flags'),
    ("distance-total-first-leg", "trip_state_machine.py",
     '"total_distance_m": sum(leg["distance_m"] for leg in legs)',
     '"total_distance_m": legs[0]["distance_m"] if legs else 0'),
    ("summary-migrated-counts-quarantined", "trip_state_machine.py",
     '"migrated": sum(1 for t in trips if t.get("status") == "migrated")',
     '"migrated": sum(1 for t in trips if t.get("status") == "quarantined")'),
    ("dedupe-disabled", "dual_write_router.py",
     "if key in seen:", "if False:"),
    ("legs-sorted-descending", "dual_write_router.py",
     "return sorted(legs, key=lambda leg:",
     "return sorted(legs, reverse=True, key=lambda leg:"),
    ("hash-chain-ignores-status", "serialization.py",
     'payload = chain + str(trip.get("trip_id") or "") + str(trip.get("status") or "")',
     'payload = chain + str(trip.get("trip_id") or "")'),
    ("rollback-checksum-unsorted", "serialization.py",
     "return sha256_text(canonical_json(sorted_trips(trips)))",
     "return sha256_text(canonical_json(list(trips)))"),
    ("checkpoint-digest-ignored", "backfill_pipeline.py",
     'if state.get("input_digest") != digest:', "if False:"),
    ("verify-checkpoint-always-true", "backfill_pipeline.py",
     "return verify_checkpoint_state(state, records)", "return True"),
    ("reconcile-missing-extra-swapped", "parity_checker.py",
     '"missing_in_v2": sorted(set(expected) - set(stored))',
     '"missing_in_v2": sorted(set(stored) - set(expected))'),
    ("idempotency-removed", "migrate.py",
     'if record.get("schema_version") == SCHEMA_VERSION:',
     'if record.get("schema_version") == 999:'),
    ("longitude-bound-widened", "geo_grid_index.py",
     "LON_LIMIT_E6 = 180000000", "LON_LIMIT_E6 = 190000000"),
    ("tram-mode-dropped", "migrate.py",
     '("walk", "bike", "bus", "rail", "ferry", "tram")',
     '("walk", "bike", "bus", "rail", "ferry")'),
    ("cli-malformed-exits-zero", "migrate.py",
     'print("error: cannot read input JSON: " + str(exc), file=sys.stderr)\n        return 2',
     'print("error: cannot read input JSON: " + str(exc), file=sys.stderr)\n        return 0'),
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
        env=dict({k: v for k, v in os.environ.items() if k not in ("PGHOST", "REDIS_HOST", "REQUIRE_LIVE_INFRA", "API_BASE_URL")}, PYTHONDONTWRITEBYTECODE="1"))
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
        pristine = {}
        for _name, filename, _old, _new in MUTANTS:
            if filename not in pristine:
                path = os.path.join(base, "app", filename)
                with open(path, "r", encoding="utf-8") as handle:
                    pristine[filename] = handle.read()
        for name, filename, old, new in MUTANTS:
            source = pristine[filename]
            if old not in source:
                print("MUTANT %s ERROR pattern not found in %s" % (name, filename))
                results.append({"name": name, "file": filename,
                                "status": "error", "detail": "pattern not found"})
                continue
            path = os.path.join(base, "app", filename)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(source.replace(old, new, 1))
            code, line = run_suite(base)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(source)
            status = "killed" if code != 0 else "survived"
            print("MUTANT %s %s (%s)" % (name, status, line))
            results.append({"name": name, "file": filename,
                            "status": status, "detail": line})
    killed = sum(1 for row in results if row["status"] == "killed")
    total = len(results)
    report = {
        "mutants_total": total,
        "mutants_killed": killed,
        "mutants_survived": total - killed,
        "kill_rate": round(killed / total, 4) if total else 0,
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
    return 0 if total >= 30 and report["kill_rate"] >= 0.95 else 1


if __name__ == "__main__":
    sys.exit(main())
