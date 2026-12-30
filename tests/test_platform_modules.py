"""Platform module tests for the multi-module starter engineering.

These cover infrastructure that is sound in the starter tree and must
stay sound under either solution strategy: road graph routing, geo
grid bucketing, repository persistence, cache client behavior, SQL
statement shapes, configuration partitioning, lifecycle transitions,
and the service route table. Contract arithmetic is pinned separately
by the migration suites, so these tests never assert a value that
only one solution strategy produces.
"""

import os
import tempfile
import unittest

from app.cache_client import CacheClient, cell_key, trip_key
from app.config import MigrationConfig, config_from_mapping
from app.dual_write_router import DualWriteRouter
from app.geo_grid_index import GeoGridIndex, bounding_box, cell_for
from app.http_service import TripService, routes
from app.legacy_repo import LegacyTripRepo
from app.migrate import migrate_batch, migrate_record
from app.road_graph import RoadEdge, RoadGraph, RoadNode
from app.seed_data import generate_routes, generate_stations
from app.sql_store import (
    SqlStore, leg_insert, partition_ddl, schema_statements,
    target_params, target_upsert)
from app.target_repo import TargetTripRepo
from app.trip_state_machine import InvalidTransition, TripStateMachine
from app.zone_rules import transition_schedule


def sample_graph():
    graph = RoadGraph()
    for node_id, lat, lon in (("a", 0.0, 0.0), ("b", 0.0, 1.0),
                              ("c", 1.0, 1.0), ("d", 5.0, 5.0)):
        graph.add_node(RoadNode(node_id, lat, lon))
    graph.add_edge(RoadEdge("a", "b", "rail", 100))
    graph.add_edge(RoadEdge("b", "c", "rail", 50))
    graph.add_edge(RoadEdge("a", "c", "bus", 400))
    return graph


class RoadGraphTests(unittest.TestCase):
    def test_shortest_path_prefers_cheaper_route(self):
        cost, path = sample_graph().shortest_path("a", "c")
        self.assertEqual(cost, 150)
        self.assertEqual(path, ["a", "b", "c"])

    def test_components_and_reachability(self):
        graph = sample_graph()
        self.assertEqual(graph.reachable("a"), ["a", "b", "c"])
        self.assertEqual(graph.components(), [["a", "b", "c"], ["d"]])

    def test_partition_bands_cover_every_node_once(self):
        bands = sample_graph().partition_nodes(4)
        flat = [node for ids in bands.values() for node in ids]
        self.assertEqual(sorted(flat), ["a", "b", "c", "d"])

    def test_route_distance_sums_direct_edges(self):
        self.assertEqual(sample_graph().route_distance(["a", "b", "c"]), 150)


class GeoGridTests(unittest.TestCase):
    def test_index_nearby_and_box_queries(self):
        index = GeoGridIndex()
        index.add("p1", 41.8781, -87.6296)
        index.add("p2", 41.8881, -87.6296)
        index.add("p3", 0.0, 0.0)
        self.assertIn("p1", index.nearby_ids(41.8781, -87.6296))
        self.assertNotIn("p3", index.nearby_ids(41.8781, -87.6296))
        box = bounding_box(41.8781, -87.6296, 5000)
        self.assertEqual(index.points_in_box(box), ["p1", "p2"])
        self.assertEqual(len(index), 3)

    def test_cell_arithmetic_is_stable(self):
        self.assertEqual(cell_for(0.0, 0.0), (0, 0))
        self.assertEqual(cell_for(-0.01, -0.01), (-1, -1))


class RepoTests(unittest.TestCase):
    def test_legacy_repo_scan_and_shipment_lookup(self):
        repo = LegacyTripRepo(store=SqlStore.memory())
        repo.put_many([
            {"trip_id": "t1", "shipment_ref": "shipment-0001", "legs": []},
            {"trip_id": "t2", "shipment_ref": "shipment-0001", "legs": []},
        ])
        self.assertEqual(repo.trip_ids(), ["t1", "t2"])
        self.assertEqual(len(repo.find_by_shipment("shipment-0001")), 2)
        self.assertEqual([r["trip_id"] for r in repo.scan(1, 1)], ["t2"])

    def test_repos_persist_through_sqlite_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy_path = os.path.join(tmp, "legacy.db")
            repo = LegacyTripRepo(legacy_path)
            repo.put({"trip_id": "t1", "shipment_ref": "shipment-0001",
                      "legs": []})
            repo.close()
            reopened = LegacyTripRepo(legacy_path)
            self.assertIn("t1", reopened)
            reopened.close()
            target_path = os.path.join(tmp, "target.db")
            target = TargetTripRepo(target_path)
            target.upsert({"trip_id": "t1", "status": "migrated",
                           "fare_totals": {"USD": 100}})
            target.close()
            reopened_target = TargetTripRepo(target_path)
            self.assertEqual(reopened_target.totals_by_currency(),
                             {"USD": 100})
            reopened_target.close()

    def test_dual_write_router_tracks_lifecycle(self):
        router = DualWriteRouter(
            LegacyTripRepo(store=SqlStore.memory()),
            TargetTripRepo(store=SqlStore.memory(),
                           cache=CacheClient.memory()))
        record = {"trip_id": "t1", "shipment_ref": "shipment-0001",
                  "legs": []}
        migrated = {"trip_id": "t1", "status": "migrated", "legs": []}
        receipt = router.write(record, migrated)
        self.assertEqual(receipt["state"], "dual_written")
        self.assertEqual(router.read_target("t1")["status"], "migrated")
        self.assertEqual(router.read_legacy("t1")["trip_id"], "t1")


class CacheAndSqlTests(unittest.TestCase):
    def test_cache_client_memory_backend_round_trip(self):
        cache = CacheClient.memory()
        self.assertTrue(cache.ping())
        self.assertTrue(cache.setex("k", 60, "v"))
        self.assertEqual(cache.get("k"), "v")
        self.assertTrue(0 < cache.ttl("k") <= 60)
        self.assertEqual(cache.sadd(cell_key("cell:1:2"), "t1", "t2"), 2)
        self.assertEqual(cache.smembers(cell_key("cell:1:2")),
                         {"t1", "t2"})
        self.assertTrue(cache.expire(cell_key("cell:1:2"), 60))
        self.assertEqual(cache.delete("k"), 1)
        self.assertIsNone(cache.get("k"))
        self.assertEqual(trip_key("t1"), "trip:v2:t1")
        stats = cache.info_stats()
        self.assertGreater(stats["total_commands_processed"], 0)

    def test_sql_store_memory_backend_round_trip(self):
        store = SqlStore.memory()
        self.assertTrue(store.ping())
        store.upsert_legacy({"trip_id": "t1", "shipment_ref": "s1",
                             "legs": []})
        self.assertEqual(store.count_legacy(), 1)
        store.upsert_target({
            "trip_id": "t1", "status": "migrated", "legs": [{
                "mode": "rail", "from_lat": 41.8781, "from_lon": -87.6296,
                "to_lat": 41.9781, "to_lon": -87.6296,
                "depart_utc": "2026-06-01T15:00:00Z",
                "distance_m": 11119, "fare_minor": 1000,
                "currency": "USD", "flags": []}],
            "fare_totals": {"USD": 1000}, "total_distance_m": 11119})
        self.assertEqual(store.count_target(), 1)
        self.assertEqual(len(store.leg_rows("t1")), 1)
        store.upsert_target({"trip_id": "t2", "status": "quarantined",
                             "reasons": ["EMPTY_LEGS"], "legs": []})
        self.assertEqual(store.get_target("t2")["status"], "quarantined")
        self.assertEqual(store.partition_count(), 16)

    def test_sql_statements_are_parameterized_and_partitioned(self):
        self.assertIn("%s", target_upsert())
        self.assertIn("ON CONFLICT", leg_insert())
        partitions = partition_ddl("target_trips", 16)
        self.assertEqual(len(partitions), 16)
        self.assertIn("MODULUS 16, REMAINDER 15", partitions[-1])
        statements = schema_statements(16)
        joined = "\n".join(statements)
        self.assertIn("PARTITION BY HASH", joined)
        self.assertIn("target_legs", joined)
        self.assertIn("migration_checkpoints", joined)
        self.assertIn("quarantine_trips", joined)
        params = target_params(
            {"trip_id": "t1", "status": "migrated"}, "{}", "{}")
        self.assertEqual(params[0], "t1")
        self.assertEqual(len(params), 10)


class ConfigAndLifecycleTests(unittest.TestCase):
    def test_partition_assignment_is_stable_and_bounded(self):
        config = MigrationConfig(partition_count=16)
        self.assertEqual(config.partition_for("trip-1"),
                         config.partition_for("trip-1"))
        for index in range(50):
            shard = config.partition_for("trip-%d" % index)
            self.assertTrue(0 <= shard < 16)
        self.assertEqual(config_from_mapping({"batch_size": 5}).batch_size, 5)
        with self.assertRaises(ValueError):
            config_from_mapping({"batch_size": 0})

    def test_state_machine_rejects_skipped_validation(self):
        machine = TripStateMachine("t1")
        with self.assertRaises(InvalidTransition):
            machine.transition("migrated")
        machine.transition("validated")
        machine.transition("migrated")
        machine.transition("dual_written")
        machine.transition("parity_checked")
        machine.transition("retired")
        self.assertTrue(machine.is_terminal())

    def test_seed_stations_and_routes_are_deterministic(self):
        self.assertEqual(generate_stations(), generate_stations())
        routes = generate_routes()
        self.assertEqual(len(routes), 4)
        self.assertEqual(routes[0]["from_id"], "station-chi-01")


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.legacy = LegacyTripRepo(store=SqlStore.memory())
        self.target = TargetTripRepo(store=SqlStore.memory(),
                                     cache=CacheClient.memory())
        self.service = TripService(migrate_record, migrate_batch,
                                   self.legacy, self.target)

    def test_health_transitions_and_unknown_routes(self):
        status, payload = self.service.handle("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")
        status, payload = self.service.handle("GET", "/transitions?year=2026")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["transitions"]), 3)
        status, _payload = self.service.handle("GET", "/nope")
        self.assertEqual(status, 404)
        status, _payload = self.service.handle("DELETE", "/health")
        self.assertEqual(status, 405)
        self.assertIn(("POST", "/v1/migrate/batch"), routes())
        self.assertIn(("GET", "/v1/parity"), routes())

    def test_transition_schedule_covers_daylight_zones(self):
        schedule = transition_schedule(2026)
        zones = [row["zone"] for row in schedule]
        self.assertEqual(zones, ["America/Chicago", "America/New_York",
                                 "Europe/London"])


if __name__ == "__main__":
    unittest.main()
