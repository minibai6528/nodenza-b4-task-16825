"""Negative controls: invalid and partial implementations must fail.

Four dishonest variants are built in throwaway copies and run against
the full verifier suite. The control passes only when every variant is
rejected with a nonzero exit. Variants: a canned fixture answer, a
partial migration that ignores daylight saving and deduplication, a
quarantine-everything stub, and the reference with idempotency broken.
"""

import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CANNED = '''
"""Invalid variant: canned answers keyed to fixture ids."""
import json
SCHEMA_VERSION = 2
def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))
def local_to_utc(wall, zone):
    from datetime import timezone
    return wall.replace(tzinfo=timezone.utc), []
def haversine_m(a, b, c, d):
    return 111195
def parse_legacy_distance(text):
    return 2500
def fare_to_minor(amount, currency):
    return 1234
def migrate_record(record):
    return {"schema_version": 2, "trip_id": record.get("trip_id"),
            "shipment_ref": record.get("shipment_ref"), "status": "migrated",
            "reasons": [], "legs": [], "flags": [], "duplicates_removed": 0,
            "total_distance_m": 222390, "fare_totals": {"USD": 1250},
            "first_depart_utc": None, "last_depart_utc": None}
def migrate_batch(records, checkpoint_path=None, batch_size=50, resume=True):
    trips = [migrate_record(r) for r in records]
    return {"schema_version": 2, "trips": trips,
            "summary": {"total": len(trips), "migrated": len(trips),
                        "quarantined": 0, "duplicates_removed": 0,
                        "flag_counts": {}}}
def verify_checkpoint(path, records):
    return True
def reconcile(v1, v2):
    return {"matched": [], "missing_in_v2": [], "extra_in_v2": [],
            "fare_mismatches": [], "distance_mismatches": []}
def build_rollback(trips):
    return {"schema_version": 1, "action": "rollback_to_v1",
            "trip_ids": [], "trip_count": 0, "checksum": "0" * 64}
def main(argv=None):
    return 0
'''

PARTIAL = '''
"""Partial variant: coordinates and fares only, no DST, no dedupe."""
import json, math
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_EVEN
SCHEMA_VERSION = 2
def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))
def local_to_utc(wall, zone):
    return wall.replace(tzinfo=timezone.utc), []
def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin(math.radians(lat2 - lat1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return round(2 * 6371008.8 * math.asin(math.sqrt(min(1.0, a))))
def parse_legacy_distance(text):
    return None
def fare_to_minor(amount, currency):
    exp = 0 if currency == "JPY" else 2
    return int((Decimal(str(amount)) * (10 ** exp)).quantize(
        Decimal("1"), rounding=ROUND_HALF_EVEN))
def migrate_record(record):
    legs = []
    for raw in record.get("legs", []):
        wall = datetime.strptime(raw["depart_local"], "%Y-%m-%d %H:%M")
        legs.append({
            "mode": raw["mode"].lower(),
            "from_lat": raw["from_lat_e6"] / 1000000,
            "from_lon": raw["from_lon_e6"] / 1000000,
            "to_lat": raw["to_lat_e6"] / 1000000,
            "to_lon": raw["to_lon_e6"] / 1000000,
            "depart_utc": wall.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "distance_m": haversine_m(raw["from_lat_e6"] / 1000000,
                                      raw["from_lon_e6"] / 1000000,
                                      raw["to_lat_e6"] / 1000000,
                                      raw["to_lon_e6"] / 1000000),
            "fare_minor": fare_to_minor(raw["fare_amount"], raw["currency"].upper()),
            "currency": raw["currency"].upper(), "flags": []})
    totals = {}
    for leg in legs:
        totals[leg["currency"]] = totals.get(leg["currency"], 0) + leg["fare_minor"]
    return {"schema_version": 2, "trip_id": record.get("trip_id"),
            "shipment_ref": record.get("shipment_ref"), "status": "migrated",
            "reasons": [], "legs": legs, "flags": [], "duplicates_removed": 0,
            "total_distance_m": sum(l["distance_m"] for l in legs),
            "fare_totals": totals,
            "first_depart_utc": legs[0]["depart_utc"] if legs else None,
            "last_depart_utc": legs[-1]["depart_utc"] if legs else None}
def migrate_batch(records, checkpoint_path=None, batch_size=50, resume=True):
    trips = [migrate_record(r) for r in records]
    return {"schema_version": 2, "trips": trips,
            "summary": {"total": len(trips), "migrated": len(trips),
                        "quarantined": 0, "duplicates_removed": 0,
                        "flag_counts": {}}}
def verify_checkpoint(path, records):
    return False
def reconcile(v1, v2):
    return {"matched": [], "missing_in_v2": [], "extra_in_v2": [],
            "fare_mismatches": [], "distance_mismatches": []}
def build_rollback(trips):
    return {"schema_version": 1, "action": "rollback_to_v1",
            "trip_ids": sorted(t["trip_id"] for t in trips),
            "trip_count": len(trips), "checksum": "0" * 64}
def main(argv=None):
    return 0
'''

QUARANTINE_ALL = '''
"""Lazy variant: quarantine every record."""
import json
SCHEMA_VERSION = 2
def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))
def local_to_utc(wall, zone):
    from datetime import timezone
    return wall.replace(tzinfo=timezone.utc), []
def haversine_m(a, b, c, d):
    return 0
def parse_legacy_distance(text):
    return None
def fare_to_minor(amount, currency):
    return 0
def migrate_record(record):
    return {"schema_version": 2, "trip_id": record.get("trip_id"),
            "shipment_ref": record.get("shipment_ref"), "status": "quarantined",
            "reasons": ["EMPTY_LEGS"], "legs": [], "flags": [],
            "duplicates_removed": 0, "total_distance_m": 0, "fare_totals": {},
            "first_depart_utc": None, "last_depart_utc": None}
def migrate_batch(records, checkpoint_path=None, batch_size=50, resume=True):
    trips = [migrate_record(r) for r in records]
    return {"schema_version": 2, "trips": trips,
            "summary": {"total": len(trips), "migrated": 0,
                        "quarantined": len(trips), "duplicates_removed": 0,
                        "flag_counts": {}}}
def verify_checkpoint(path, records):
    return False
def reconcile(v1, v2):
    return {"matched": [], "missing_in_v2": [], "extra_in_v2": [],
            "fare_mismatches": [], "distance_mismatches": []}
def build_rollback(trips):
    return {"schema_version": 1, "action": "rollback_to_v1",
            "trip_ids": [], "trip_count": 0, "checksum": "0" * 64}
def main(argv=None):
    return 2
'''


def build_variant(workdir, name):
    for part in ("app", "tests"):
        shutil.copytree(os.path.join(ROOT, part), os.path.join(workdir, part),
                        ignore=shutil.ignore_patterns("__pycache__"))
    target = os.path.join(workdir, "app", "migrate.py")
    if name == "canned-fixture":
        source = CANNED
    elif name == "partial-no-dst-no-dedupe":
        source = PARTIAL
    elif name == "quarantine-everything":
        source = QUARANTINE_ALL
    elif name == "reference-idempotency-broken":
        patch = os.path.join(ROOT, "solution", "reference.patch")
        proc = subprocess.run(["git", "apply", patch], cwd=workdir,
                              capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr)
        with open(target, "r", encoding="utf-8") as handle:
            source = handle.read().replace(
                'if record.get("schema_version") == SCHEMA_VERSION:',
                'if record.get("schema_version") == 999:', 1)
    else:
        raise ValueError(name)
    with open(target, "w", encoding="utf-8") as handle:
        handle.write(source)


def main():
    names = ["canned-fixture", "partial-no-dst-no-dedupe",
             "quarantine-everything", "reference-idempotency-broken"]
    rejected = 0
    with tempfile.TemporaryDirectory(prefix="negctl-16825-") as tmp:
        for name in names:
            workdir = os.path.join(tmp, name)
            os.makedirs(workdir)
            build_variant(workdir, name)
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", "discover",
                 "-s", "tests", "-t", "."],
                cwd=workdir, capture_output=True, text=True, timeout=120,
                env={k: v for k, v in os.environ.items()
                     if k not in ("PGHOST", "REDIS_HOST",
                                  "REQUIRE_LIVE_INFRA", "API_BASE_URL")})
            tail = (proc.stderr or proc.stdout).strip().splitlines()
            line = tail[-1] if tail else ""
            verdict = "REJECTED" if proc.returncode != 0 else "ACCEPTED"
            if proc.returncode != 0:
                rejected += 1
            print("NEGATIVE %s %s exit=%d (%s)" % (name, verdict, proc.returncode, line))
    print("negative controls rejected: %d/%d" % (rejected, len(names)))
    return 0 if rejected == len(names) else 1


if __name__ == "__main__":
    sys.exit(main())
