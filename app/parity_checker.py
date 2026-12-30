"""Parity checking and the rollback manifest.

Before a partition switches reads to the target store, parity must
hold: a fresh migration of the legacy records is compared against the
stored v2 trips, and every discrepancy lands in exactly one bucket.
Missing trips mean backfill has not reached them, extra trips mean
the target holds data the legacy store never produced, and fare or
distance mismatches mean the two engines disagree on arithmetic.

The rollback manifest is the escape hatch. It lists the migrated trip
ids with a checksum over their canonical form, so operations can
prove which trips a rollback to schema v1 covers.
"""

from .serialization import checksum_trips, sorted_trips


def index_migrated(trips):
    """Migrated trips keyed by id, ignoring quarantined entries."""
    indexed = {}
    for trip in trips:
        if isinstance(trip, dict) and trip.get("status") == "migrated" \
                and trip.get("trip_id"):
            indexed[trip["trip_id"]] = trip
    return indexed


def compare(expected_trips, stored_trips):
    """Bucket every difference between fresh and stored migration."""
    expected = index_migrated(expected_trips)
    stored = index_migrated(stored_trips)
    matched = []
    fare_bad = []
    distance_bad = []
    for trip_id in sorted(set(expected) & set(stored)):
        fare_ok = expected[trip_id].get("fare_totals") == \
            stored[trip_id].get("fare_totals")
        dist_ok = expected[trip_id].get("total_distance_m") == \
            stored[trip_id].get("total_distance_m")
        if not fare_ok:
            fare_bad.append(trip_id)
        if not dist_ok:
            distance_bad.append(trip_id)
        if fare_ok and dist_ok:
            matched.append(trip_id)
    return {
        "matched": matched,
        "missing_in_v2": sorted(set(stored) - set(expected)),
        "extra_in_v2": sorted(set(expected) - set(stored)),
        "fare_mismatches": fare_bad,
        "distance_mismatches": distance_bad,
    }


def parity_holds(report):
    """Whether a parity report shows two stores in full agreement."""
    return not (report["missing_in_v2"] or report["extra_in_v2"]
                or report["fare_mismatches"] or report["distance_mismatches"])


def build_rollback(v2_trips):
    """Schema v1 rollback manifest over the given v2 trips."""
    trips = [t for t in v2_trips if isinstance(t, dict) and t.get("trip_id")]
    return {
        "schema_version": 1,
        "action": "rollback_to_v1",
        "trip_ids": [t["trip_id"] for t in trips],
        "trip_count": len(trips),
        "checksum": checksum_trips(trips),
    }


def rollback_covers(manifest, trip_id):
    """Whether a rollback manifest includes one trip id."""
    return trip_id in manifest.get("trip_ids", [])


def ordered_snapshot(trips):
    """Trips in manifest order, exposed for operator tooling."""
    return sorted_trips(trips)
