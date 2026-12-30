"""Live infrastructure integration: Postgres, Redis, and HTTP.

These run only when the Compose verify service provides the real
backends (REQUIRE_LIVE_INFRA=1 with PGHOST, REDIS_HOST, and
API_BASE_URL pointing at the internal migration-net services).
Offline they skip cleanly. When live, they seed and migrate through
the application entry points, then verify the results with raw
pg8000 SQL, raw redis-py commands, and urllib HTTP requests, so a
paper database, paper cache, or paper HTTP layer cannot pass.
Contract values (daylight saving instants, minor unit fares,
haversine metres) are asserted exactly, so the untouched starter
fails here for the same arithmetic reasons it fails offline.
"""

import json
import os
import unittest
import urllib.request

LIVE = os.environ.get("REQUIRE_LIVE_INFRA") == "1" or bool(
    os.environ.get("PGHOST"))
API_BASE = os.environ.get("API_BASE_URL", "http://api:8080")


def pg_connect():
    import pg8000.dbapi
    return pg8000.dbapi.connect(
        host=os.environ["PGHOST"],
        port=int(os.environ.get("PGPORT", "5432")),
        database=os.environ.get("PGDATABASE", "tripstore"),
        user=os.environ.get("PGUSER", "tripstore"),
        password=os.environ.get("PGPASSWORD") or None,
    )


def redis_connect():
    import redis
    return redis.Redis(host=os.environ["REDIS_HOST"],
                       port=int(os.environ.get("REDIS_PORT", "6379")),
                       decode_responses=True,
                       socket_connect_timeout=5)


def query(sql, params=()):
    conn = pg_connect()
    try:
        cursor = conn.cursor()
        cursor.execute(sql, params)
        rows = cursor.fetchall()
        cursor.close()
        conn.commit()
        return rows
    finally:
        conn.close()


def http(method, path, body=None):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        API_BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=10) as response:
        return (response.status,
                json.loads(response.read().decode("utf-8")),
                dict(response.headers))


@unittest.skipUnless(LIVE, "live infra not configured")
class LiveIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import migrate
        from app.cache_client import CacheClient
        from app.legacy_repo import LegacyTripRepo
        from app.sql_store import SqlStore

        store = SqlStore.from_env()
        assert store.is_live, "PGHOST must select the real Postgres"
        store.ensure_schema()
        assert store.ping()
        cache = CacheClient.from_env()
        assert cache.is_live, "REDIS_HOST must select the real Redis"
        assert cache.ping()
        cls.seed_summary = migrate.seed_db(count=24)
        legacy = LegacyTripRepo.from_env()
        legacy.put({"trip_id": "live-quarantine",
                    "shipment_ref": "shipment-live", "legs": []})
        legacy.close()
        cls.migrate_summary = migrate.migrate_db()

    def test_hash_partitions_exist_in_postgres(self):
        for table in ("legacy_trips", "target_trips"):
            rows = query(
                "SELECT count(*) FROM pg_inherits "
                "WHERE inhparent = %s::regclass", (table,))
            self.assertEqual(rows[0][0], 16, table)
        rows = query(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public'")
        tables = {row[0] for row in rows}
        for table in ("legacy_trips", "target_trips", "target_legs",
                      "quarantine_trips", "migration_checkpoints"):
            self.assertIn(table, tables)

    def test_seed_migration_lands_exact_rows(self):
        rows = query(
            "SELECT count(*) FROM target_trips "
            "WHERE trip_id LIKE 'trip-%%'")
        self.assertGreaterEqual(rows[0][0], 24)
        rows = query(
            "SELECT depart_utc, distance_m, fare_minor, currency "
            "FROM target_legs WHERE trip_id = %s ORDER BY leg_index",
            ("trip-dst-gap",))
        self.assertEqual(len(rows), 1)
        depart, distance_m, fare_minor, currency = rows[0]
        self.assertEqual(
            depart.strftime("%Y-%m-%dT%H:%M:%SZ"), "2026-03-08T08:30:00Z")
        self.assertEqual(distance_m, 11120)
        self.assertEqual(fare_minor, 1234)
        self.assertEqual(currency, "USD")
        rows = query(
            "SELECT depart_utc, distance_m, fare_minor "
            "FROM target_legs WHERE trip_id = %s ORDER BY leg_index",
            ("trip-dst-fold",))
        self.assertEqual(len(rows), 1)
        depart, distance_m, fare_minor = rows[0]
        self.assertEqual(
            depart.strftime("%Y-%m-%dT%H:%M:%SZ"), "2026-10-25T00:30:00Z")
        self.assertEqual(distance_m, 5560)
        self.assertEqual(fare_minor, 350)
        rows = query(
            "SELECT payload FROM target_trips WHERE trip_id = %s",
            ("trip-dst-gap",))
        payload = rows[0][0]
        if isinstance(payload, str):
            payload = json.loads(payload)
        self.assertIn("DST_GAP_SHIFTED", payload["flags"])
        self.assertEqual(payload["fare_totals"], {"USD": 1234})
        self.assertEqual(payload["total_distance_m"], 11120)

    def test_quarantine_row_and_idempotent_rerun(self):
        from app import migrate
        rows = query(
            "SELECT reasons FROM quarantine_trips WHERE trip_id = %s",
            ("live-quarantine",))
        self.assertEqual(len(rows), 1)
        self.assertIn("EMPTY_LEGS", list(rows[0][0]))
        before = query(
            "SELECT (SELECT count(*) FROM target_trips), "
            "(SELECT count(*) FROM target_legs), "
            "(SELECT count(*) FROM quarantine_trips)")[0]
        migrate.migrate_db()
        after = query(
            "SELECT (SELECT count(*) FROM target_trips), "
            "(SELECT count(*) FROM target_legs), "
            "(SELECT count(*) FROM quarantine_trips)")[0]
        self.assertEqual(tuple(before), tuple(after))

    def test_redis_cache_and_geo_index_are_live(self):
        client = redis_connect()
        self.assertTrue(client.ping())
        raw = client.get("trip:v2:trip-dst-gap")
        self.assertIsNotNone(raw)
        payload = json.loads(raw)
        self.assertEqual(payload["trip_id"], "trip-dst-gap")
        self.assertEqual(payload["fare_totals"], {"USD": 1234})
        self.assertGreater(client.ttl("trip:v2:trip-dst-gap"), 0)
        rows = query(
            "SELECT grid_cell FROM target_legs WHERE trip_id = %s",
            ("trip-dst-gap",))
        cell = rows[0][0]
        members = client.smembers("dispatch:%s" % cell)
        self.assertIn("trip-dst-gap", members)
        before = client.info("stats")["total_commands_processed"]
        client.ping()
        client.get("trip:v2:trip-dst-gap")
        after = client.info("stats")["total_commands_processed"]
        self.assertGreater(after, before)

    def test_http_service_end_to_end(self):
        status, payload, _headers = http("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["postgres"], "ok")
        self.assertEqual(payload["redis"], "ok")
        record = {
            "trip_id": "live-http-1",
            "shipment_ref": "shipment-live-http",
            "legs": [{
                "mode": "rail",
                "from_lat_e6": 41878100, "from_lon_e6": -87629600,
                "to_lat_e6": 41978100, "to_lon_e6": -87629600,
                "depart_local": "2026-03-08 02:30",
                "zone": "America/Chicago",
                "fare_amount": "12.345", "currency": "usd",
                "legacy_distance": "11.1 km",
            }],
        }
        status, payload, _headers = http(
            "POST", "/v1/migrate/record", record)
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "migrated")
        self.assertEqual(payload["legs"][0]["depart_utc"],
                         "2026-03-08T08:30:00Z")
        self.assertEqual(payload["fare_totals"], {"USD": 1234})
        client = redis_connect()
        client.delete("trip:v2:live-http-1")
        status, payload, headers = http("GET", "/v1/trips/live-http-1")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Cache"), "MISS")
        status, payload, headers = http("GET", "/v1/trips/live-http-1")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Cache"), "HIT")
        self.assertEqual(payload["total_distance_m"], 11120)
        status, payload, _headers = http("GET", "/v1/parity")
        self.assertEqual(status, 200)
        self.assertTrue(payload["parity_holds"], payload)
        self.assertIn("live-http-1", payload["matched"])
        status, payload, _headers = http("GET", "/v1/rollback")
        self.assertEqual(status, 200)
        self.assertIn("live-http-1", payload["trip_ids"])

    def test_http_parity_buckets_and_rollback_order(self):
        # Manufacture one trip present only in legacy (missing in v2)
        # and one present only in target (extra in v2), then check
        # the live HTTP parity buckets point the right way and the
        # rollback manifest ids come back sorted. Rows are removed
        # again so later parity checks see a clean store.
        missing_record = {
            "trip_id": "live-missing-1",
            "shipment_ref": "shipment-live-missing",
            "legs": [{
                "mode": "bus",
                "from_lat_e6": 40712800, "from_lon_e6": -74006000,
                "to_lat_e6": 40812800, "to_lon_e6": -74006000,
                "depart_local": "2026-06-01 09:00",
                "zone": "America/New_York",
                "fare_amount": "2.75", "currency": "USD",
            }],
        }
        extra_trip = {
            "schema_version": 2, "trip_id": "live-extra-1",
            "shipment_ref": "shipment-live-extra", "status": "migrated",
            "legs": [], "reasons": [], "flags": [],
            "total_distance_m": 0, "fare_totals": {},
            "first_depart_utc": None, "last_depart_utc": None,
            "duplicates_removed": 0,
        }
        conn = pg_connect()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO legacy_trips (trip_id, shipment_ref, payload) "
                "VALUES (%s, %s, %s::jsonb) "
                "ON CONFLICT (trip_id) DO UPDATE SET "
                "payload = EXCLUDED.payload",
                ("live-missing-1", "shipment-live-missing",
                 json.dumps(missing_record)))
            cursor.execute(
                "INSERT INTO target_trips (trip_id, shipment_ref, status, "
                "payload) VALUES (%s, %s, %s, %s::jsonb) "
                "ON CONFLICT (trip_id) DO UPDATE SET "
                "payload = EXCLUDED.payload",
                ("live-extra-1", "shipment-live-extra", "migrated",
                 json.dumps(extra_trip)))
            cursor.close()
            conn.commit()
            status, payload, _headers = http("GET", "/v1/parity")
            self.assertEqual(status, 200)
            self.assertIn("live-missing-1", payload["missing_in_v2"])
            self.assertNotIn("live-missing-1", payload["extra_in_v2"])
            self.assertIn("live-extra-1", payload["extra_in_v2"])
            self.assertNotIn("live-extra-1", payload["missing_in_v2"])
            self.assertFalse(payload["parity_holds"])
            status, payload, _headers = http("GET", "/v1/rollback")
            self.assertEqual(status, 200)
            self.assertEqual(payload["trip_ids"],
                             sorted(payload["trip_ids"]))
            self.assertIn("live-extra-1", payload["trip_ids"])
            self.assertEqual(payload["trip_count"],
                             len(payload["trip_ids"]))
        finally:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM legacy_trips WHERE trip_id = %s",
                ("live-missing-1",))
            cursor.execute(
                "DELETE FROM target_trips WHERE trip_id = %s",
                ("live-extra-1",))
            cursor.close()
            conn.commit()
            conn.close()
            redis_connect().delete("trip:v2:live-extra-1")


if __name__ == "__main__":
    unittest.main()
