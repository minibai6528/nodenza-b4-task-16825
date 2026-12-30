"""Legacy trip store migration, schema v1 to schema v2.

This module is the public entry point and the orchestrator. Record
rules live in the domain modules: geo_grid_index validates and
converts coordinates, road_graph recomputes segment distance and
parses legacy distance strings, zone_rules converts wall clock
departures, fare_ledger converts money, trip_state_machine assembles
payloads, dual_write_router deduplicates and orders legs,
backfill_pipeline checkpoints batches, and parity_checker compares
stores and builds the rollback manifest.

The contract is instruction.md. In short, each v1 trip holds legs
with integer microdegree coordinates, a naive local departure wall
time plus a named zone, a decimal fare string plus currency, and an
optional legacy distance string. The v2 trip carries decimal degree
coordinates, haversine segment distances in whole metres, UTC
departure instants with daylight saving gap and fold handling,
integer minor unit fares, deduplicated and sorted legs, exact
totals, quarantine reasons for invalid trips, idempotent pass-through
of v2 records, checkpointed batch migration with resume,
reconciliation, and a rollback manifest.

The same orchestrator drives the live platform. seed-db writes the
deterministic seed_data records through legacy_repo into the
sql_store Postgres tables, migrate-db scans the legacy store,
migrates in checkpointed batches, dual writes through
dual_write_router into target_repo with its Redis cache_client
bypass, and reports parity_checker results, serve runs the
http_service API on a real TCP port, and health probes Postgres
with SELECT 1 and Redis with PING. config carries the shared
partition, batch, and cache settings for every path. The file
contract stays available as migrate-file and as the bare
input/output argument form.
"""

import argparse
import copy
import json
import sys

from . import http_service, seed_data
from .backfill_pipeline import BackfillPipeline
from .cache_client import CacheClient
from .config import DEFAULT_CONFIG, config_from_mapping
from .dual_write_router import DualWriteRouter, prepare_legs
from .fare_ledger import check_fare, fare_to_minor, normalize_currency
from .geo_grid_index import (
    GeoGridIndex, e6_to_degrees, valid_lat_e6, valid_lon_e6)
from .legacy_repo import LegacyTripRepo
from .parity_checker import build_rollback as _build_rollback
from .parity_checker import compare as _compare
from .parity_checker import parity_holds
from .road_graph import (
    RoadEdge, RoadGraph, RoadNode, distance_mismatch, haversine_m,
    parse_legacy_distance)
from .serialization import canonical_json
from .sql_store import SqlStore
from .target_repo import TargetTripRepo
from .trip_state_machine import (
    migrated_payload, normalize_mode, quarantine_payload)
from .zone_rules import format_utc, known_zone, local_to_utc, parse_wall

SCHEMA_VERSION = 2

__all__ = [
    "SCHEMA_VERSION", "canonical_json", "local_to_utc", "haversine_m",
    "parse_legacy_distance", "fare_to_minor", "migrate_record",
    "migrate_batch", "verify_checkpoint", "reconcile", "build_rollback",
    "main",
]


def _migrate_leg(leg, reasons):
    """Migrate one leg, appending quarantine reasons as they are found.

    Every field is checked even after a failure so a quarantined trip
    reports the full sorted reason set in one pass, which is what
    operations needs to fix source data without round trips.
    """
    if not isinstance(leg, dict):
        reasons.append("INVALID_LEG")
        return None
    mode = normalize_mode(leg.get("mode"))
    if mode not in ("walk", "bike", "bus", "rail", "ferry", "tram"):
        reasons.append("UNKNOWN_MODE")
    coords_ok = (
        valid_lat_e6(leg.get("from_lat_e6"))
        and valid_lat_e6(leg.get("to_lat_e6"))
        and valid_lon_e6(leg.get("from_lon_e6"))
        and valid_lon_e6(leg.get("to_lon_e6"))
    )
    if not coords_ok:
        reasons.append("INVALID_COORD")
    zone = leg.get("zone")
    if not known_zone(zone):
        reasons.append("UNKNOWN_ZONE")
    wall = parse_wall(leg.get("depart_local"))
    if wall is None:
        reasons.append("BAD_TIMESTAMP")
    fare_minor, fare_reasons = check_fare(leg.get("fare_amount"),
                                          leg.get("currency"))
    reasons.extend(fare_reasons)
    if reasons:
        return None
    from_lat = e6_to_degrees(leg["from_lat_e6"])
    from_lon = e6_to_degrees(leg["from_lon_e6"])
    to_lat = e6_to_degrees(leg["to_lat_e6"])
    to_lon = e6_to_degrees(leg["to_lon_e6"])
    distance_m = haversine_m(from_lat, from_lon, to_lat, to_lon)
    utc_dt, flags = local_to_utc(wall, zone)
    legacy_m = parse_legacy_distance(leg.get("legacy_distance"))
    if distance_mismatch(legacy_m, distance_m):
        flags = flags + ["DISTANCE_MISMATCH"]
    return {
        "mode": mode,
        "from_lat": from_lat,
        "from_lon": from_lon,
        "to_lat": to_lat,
        "to_lon": to_lon,
        "depart_utc": format_utc(utc_dt),
        "distance_m": distance_m,
        "fare_minor": fare_minor,
        "currency": normalize_currency(leg.get("currency")),
        "flags": sorted(set(flags)),
    }


def migrate_record(record):
    """Migrate one schema v1 record to a schema v2 trip payload."""
    if not isinstance(record, dict):
        return quarantine_payload(None, ["INVALID_RECORD"], None)
    if record.get("schema_version") == SCHEMA_VERSION:
        return record
    trip_id = record.get("trip_id")
    shipment_ref = record.get("shipment_ref")
    reasons = []
    if not isinstance(trip_id, str) or not trip_id.strip():
        reasons.append("MISSING_TRIP_ID")
        trip_id = trip_id if isinstance(trip_id, str) else None
    legs_in = record.get("legs")
    if not isinstance(legs_in, list) or not legs_in:
        reasons.append("EMPTY_LEGS")
        legs_in = []
    legs = []
    for leg in legs_in:
        leg_reasons = []
        migrated = _migrate_leg(leg, leg_reasons)
        reasons.extend(leg_reasons)
        if migrated is not None:
            legs.append(migrated)
    if reasons:
        return quarantine_payload(trip_id, reasons, shipment_ref, legs)
    unique, duplicates = prepare_legs(legs)
    return migrated_payload(trip_id, shipment_ref, unique, duplicates)


def migrate_batch(records, checkpoint_path=None, batch_size=50, resume=True):
    """Migrate records in checkpointed batches through the pipeline."""
    pipeline = BackfillPipeline(migrate_record)
    return pipeline.run(records, checkpoint_path=checkpoint_path,
                        batch_size=batch_size, resume=resume)


def verify_checkpoint(checkpoint_path, records):
    """Whether a checkpoint honestly describes the given records."""
    pipeline = BackfillPipeline(migrate_record)
    return pipeline.verify(checkpoint_path, records)


def reconcile(v1_records, v2_trips):
    """Compare fresh migration of v1 records against stored v2 trips."""
    expected = [migrate_record(record) for record in v1_records]
    return _compare(expected, v2_trips)


def build_rollback(v2_trips):
    """Rollback manifest covering the given v2 trips."""
    return _build_rollback(v2_trips)


def _open_repos():
    """Legacy and target repositories on the environment backends."""
    store = SqlStore.from_env()
    cache = CacheClient.from_env()
    legacy = LegacyTripRepo(store=store)
    target = TargetTripRepo(store=store, cache=cache)
    if store.is_live:
        store.ensure_schema(DEFAULT_CONFIG.partition_count)
    return store, cache, legacy, target


def seed_db(count=24):
    """Write deterministic seed records into the legacy store.

    The station network is also loaded into the road graph and geo
    grid index and checked for connectivity, so a seed run proves
    the spatial modules agree with the seeded stations before any
    migration traffic relies on them for dispatch lookups.
    """
    store, cache, legacy, target = _open_repos()
    try:
        records = seed_data.generate(count=count)
        stored = legacy.put_many(records)
        stations = seed_data.generate_stations()
        routes = seed_data.generate_routes()
        graph = RoadGraph()
        index = GeoGridIndex()
        for station in stations:
            graph.add_node(RoadNode(station["node_id"], station["lat"],
                                    station["lon"]))
            index.add(station["node_id"], station["lat"], station["lon"])
        for route in routes:
            graph.add_edge(RoadEdge(route["from_id"], route["to_id"],
                                    route["mode"], 1000))
        components = graph.components()
        reachable = graph.reachable(stations[0]["node_id"]) if stations \
            else []
        nearby = index.nearby_ids(stations[0]["lat"],
                                  stations[0]["lon"]) if stations else []
        return {"seeded": stored, "legacy_trips": len(legacy),
                "stations": len(stations), "routes": len(routes),
                "graph_components": len(components),
                "reachable_stations": len(reachable),
                "indexed_stations": len(index),
                "nearby_stations": len(nearby),
                "postgres": "live" if store.is_live else "memory",
                "redis": "live" if cache.is_live else "memory"}
    finally:
        target.close()
        cache.close()
        legacy.close()

def migrate_db(batch_size=None):
    """Migrate every legacy record into the target store and cache.

    Reads the legacy store, runs the checkpointed batch engine,
    dual writes each pair through the router into the target
    repository (Postgres rows plus Redis cache and geo index), then
    compares a fresh migration against the stored snapshot.
    """
    config = config_from_mapping(
        {"batch_size": batch_size} if batch_size else {})
    store, cache, legacy, target = _open_repos()
    try:
        records = legacy.scan()
        result = migrate_batch(records, batch_size=config.batch_size)
        router = DualWriteRouter(legacy, target, config=config)
        # Dual write upserts already populate the Redis cache and
        # geo index through the target repository.
        receipts = router.write_batch(list(zip(records, result["trips"])))
        report = _compare(
            [migrate_record(record) for record in records],
            target.snapshot())
        report["parity_holds"] = parity_holds(report)
        summary = dict(result["summary"])
        summary.update({
            "dual_written": len(receipts),
            "legacy_trips": len(legacy),
            "target_trips": len(target),
            "parity": report,
            "postgres": "live" if store.is_live else "memory",
            "redis": "live" if cache.is_live else "memory",
        })
        return summary
    finally:
        target.close()
        cache.close()
        legacy.close()


def health():
    """Probe Postgres with SELECT 1 and Redis with PING."""
    store, cache, legacy, target = _open_repos()
    try:
        return {
            "status": "ok",
            "postgres": "ok" if store.ping() else "down",
            "postgres_backend": store.backend,
            "redis": "ok" if cache.ping() else "down",
            "redis_backend": cache.backend,
            "legacy_trips": len(legacy),
            "target_trips": len(target),
        }
    finally:
        target.close()
        cache.close()
        legacy.close()


def serve(host="0.0.0.0", port=8080):
    """Run the HTTP API backed by the environment repositories."""
    _store, _cache, legacy, target = _open_repos()
    service = http_service.TripService(
        migrate_record, migrate_batch, legacy, target,
        reconcile_fn=reconcile, rollback_fn=build_rollback)
    return http_service.serve(host, port, service)


def _migrate_file(argv):
    parser = argparse.ArgumentParser(
        description="Migrate a legacy trip store from v1 to v2.")
    parser.add_argument("input")
    parser.add_argument("output")
    parser.add_argument("--checkpoint", default=None)
    parser.add_argument("--batch-size", type=int, default=50)
    args = parser.parse_args(argv)
    try:
        with open(args.input, "r", encoding="utf-8") as handle:
            records = json.load(handle)
    except (OSError, ValueError) as exc:
        print("error: cannot read input JSON: " + str(exc), file=sys.stderr)
        return 2
    if not isinstance(records, list):
        print("error: input must be a JSON list of v1 records", file=sys.stderr)
        return 2
    result = migrate_batch(records, checkpoint_path=args.checkpoint,
                           batch_size=args.batch_size)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return 0


SUBCOMMANDS = ("seed-db", "migrate-db", "serve", "health", "migrate-file")


def main(argv=None):
    """Command line entry point.

    Subcommands seed-db, migrate-db, serve, and health drive the
    live Postgres and Redis platform; migrate-file and the bare
    input/output form keep the file batch contract.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in SUBCOMMANDS:
        return _migrate_file(argv)
    command, rest = argv[0], argv[1:]
    if command == "migrate-file":
        return _migrate_file(rest)
    parser = argparse.ArgumentParser(
        description="Legacy trip store migration platform.")
    parser.add_argument("--count", type=int, default=24)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(rest)
    if command == "seed-db":
        print(json.dumps(seed_db(count=args.count), sort_keys=True))
        return 0
    if command == "migrate-db":
        print(json.dumps(migrate_db(batch_size=args.batch_size),
                         sort_keys=True))
        return 0
    if command == "health":
        print(json.dumps(health(), sort_keys=True))
        return 0
    return serve(host=args.host, port=args.port)


if __name__ == "__main__":
    sys.exit(main())
