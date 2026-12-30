"""Postgres persistence for the legacy and target trip stores.

Production persistence is Postgres 16 with hash partitioning by trip
id. This module is the single source for DDL and parameterized
statements, and it also owns the live connection: when the process
environment carries PGHOST, every operation runs against the real
server through the pg8000 driver, executing SELECT 1 health probes,
INSERT ... ON CONFLICT DO UPDATE upserts, partitioned table reads
and writes, and explicit transaction commits.

An explicit in-memory backend (SqlStore.memory()) mirrors the same
operations for local unit runs on a machine with no Postgres. The
memory backend is only ever selected explicitly or when PGHOST is
absent; a PGHOST in the environment always means the real server.

Statements use bound parameters only; values never interpolate into
SQL text.
"""

import copy
import json
import os

from .geo_grid_index import cell_for, cell_name
from .serialization import canonical_json

LEGACY_TABLE = "legacy_trips"
TARGET_TABLE = "target_trips"
LEG_TABLE = "target_legs"
QUARANTINE_TABLE = "quarantine_trips"
CHECKPOINT_TABLE = "migration_checkpoints"

LEGACY_DDL = """
CREATE TABLE IF NOT EXISTS legacy_trips (
    trip_id text NOT NULL,
    shipment_ref text,
    payload jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (trip_id)
) PARTITION BY HASH (trip_id)
"""

TARGET_DDL = """
CREATE TABLE IF NOT EXISTS target_trips (
    trip_id text NOT NULL,
    shipment_ref text,
    status text NOT NULL,
    total_distance_m integer NOT NULL DEFAULT 0,
    fare_totals jsonb NOT NULL DEFAULT '{}'::jsonb,
    flags text[] NOT NULL DEFAULT '{}',
    first_depart_utc timestamptz,
    last_depart_utc timestamptz,
    duplicates_removed integer NOT NULL DEFAULT 0,
    payload jsonb NOT NULL,
    PRIMARY KEY (trip_id)
) PARTITION BY HASH (trip_id)
"""

LEG_DDL = """
CREATE TABLE IF NOT EXISTS target_legs (
    trip_id text NOT NULL,
    leg_index integer NOT NULL,
    mode text NOT NULL,
    from_lat double precision NOT NULL,
    from_lon double precision NOT NULL,
    to_lat double precision NOT NULL,
    to_lon double precision NOT NULL,
    depart_utc timestamptz NOT NULL,
    distance_m integer NOT NULL,
    fare_minor integer NOT NULL,
    currency text NOT NULL,
    flags text[] NOT NULL DEFAULT '{}',
    grid_cell text NOT NULL,
    PRIMARY KEY (trip_id, leg_index)
)
"""

QUARANTINE_DDL = """
CREATE TABLE IF NOT EXISTS quarantine_trips (
    trip_id text NOT NULL,
    reasons text[] NOT NULL,
    payload jsonb NOT NULL,
    quarantined_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (trip_id)
)
"""

CHECKPOINT_DDL = """
CREATE TABLE IF NOT EXISTS migration_checkpoints (
    run_id text NOT NULL,
    input_digest text NOT NULL,
    next_index integer NOT NULL,
    total integer NOT NULL,
    hash_chain text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id)
)
"""

INDEX_DDL = (
    "CREATE INDEX IF NOT EXISTS target_legs_depart_idx "
    "ON target_legs (depart_utc)",
    "CREATE INDEX IF NOT EXISTS target_legs_cell_idx "
    "ON target_legs (grid_cell, depart_utc)",
    "CREATE INDEX IF NOT EXISTS target_trips_status_idx "
    "ON target_trips (status)",
    "CREATE INDEX IF NOT EXISTS legacy_trips_shipment_idx "
    "ON legacy_trips (shipment_ref)",
)


def partition_ddl(table, partition_count):
    """Partition creation statements for one hash partitioned table."""
    if partition_count <= 0:
        raise ValueError("partition_count must be positive")
    rows = []
    for index in range(partition_count):
        rows.append(
            "CREATE TABLE IF NOT EXISTS %s_p%02d PARTITION OF %s "
            "FOR VALUES WITH (MODULUS %d, REMAINDER %d)"
            % (table, index, table, partition_count, index))
    return rows


def schema_statements(partition_count=16):
    """Every DDL statement for a fresh deployment, in apply order."""
    rows = [LEGACY_DDL.strip(), TARGET_DDL.strip(), LEG_DDL.strip(),
            QUARANTINE_DDL.strip(), CHECKPOINT_DDL.strip()]
    rows.extend(partition_ddl(LEGACY_TABLE, partition_count))
    rows.extend(partition_ddl(TARGET_TABLE, partition_count))
    rows.extend(INDEX_DDL)
    return rows


def legacy_upsert():
    """Parameterized upsert for one legacy record row."""
    return (
        "INSERT INTO legacy_trips (trip_id, shipment_ref, payload) "
        "VALUES (%s, %s, %s::jsonb) "
        "ON CONFLICT (trip_id) DO UPDATE SET "
        "shipment_ref = EXCLUDED.shipment_ref, payload = EXCLUDED.payload"
    )


def target_upsert():
    """Parameterized upsert for one migrated trip row."""
    return (
        "INSERT INTO target_trips (trip_id, shipment_ref, status, "
        "total_distance_m, fare_totals, flags, first_depart_utc, "
        "last_depart_utc, duplicates_removed, payload) "
        "VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s::timestamptz, "
        "%s::timestamptz, %s, %s::jsonb) "
        "ON CONFLICT (trip_id) DO UPDATE SET status = EXCLUDED.status, "
        "total_distance_m = EXCLUDED.total_distance_m, "
        "fare_totals = EXCLUDED.fare_totals, flags = EXCLUDED.flags, "
        "first_depart_utc = EXCLUDED.first_depart_utc, "
        "last_depart_utc = EXCLUDED.last_depart_utc, "
        "duplicates_removed = EXCLUDED.duplicates_removed, "
        "payload = EXCLUDED.payload"
    )


def leg_insert():
    """Parameterized insert for one normalized leg row."""
    return (
        "INSERT INTO target_legs (trip_id, leg_index, mode, from_lat, "
        "from_lon, to_lat, to_lon, depart_utc, distance_m, fare_minor, "
        "currency, flags, grid_cell) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::timestamptz, %s, %s, "
        "%s, %s, %s) "
        "ON CONFLICT (trip_id, leg_index) DO UPDATE SET "
        "mode = EXCLUDED.mode, from_lat = EXCLUDED.from_lat, "
        "from_lon = EXCLUDED.from_lon, to_lat = EXCLUDED.to_lat, "
        "to_lon = EXCLUDED.to_lon, depart_utc = EXCLUDED.depart_utc, "
        "distance_m = EXCLUDED.distance_m, "
        "fare_minor = EXCLUDED.fare_minor, "
        "currency = EXCLUDED.currency, flags = EXCLUDED.flags, "
        "grid_cell = EXCLUDED.grid_cell"
    )


def quarantine_upsert():
    """Parameterized upsert for one quarantined trip row."""
    return (
        "INSERT INTO quarantine_trips (trip_id, reasons, payload) "
        "VALUES (%s, %s, %s::jsonb) "
        "ON CONFLICT (trip_id) DO UPDATE SET "
        "reasons = EXCLUDED.reasons, payload = EXCLUDED.payload, "
        "quarantined_at = now()"
    )


def legacy_params(record, payload_json):
    """Bound parameters for the legacy upsert of one record."""
    return (record.get("trip_id"), record.get("shipment_ref"), payload_json)


def target_params(trip, fare_totals_json, payload_json):
    """Bound parameters for the target upsert of one trip."""
    return (
        trip.get("trip_id"), trip.get("shipment_ref"), trip.get("status"),
        trip.get("total_distance_m", 0), fare_totals_json,
        list(trip.get("flags", [])), trip.get("first_depart_utc"),
        trip.get("last_depart_utc"), trip.get("duplicates_removed", 0),
        payload_json,
    )


def leg_params(trip_id, index, leg, grid_cell):
    """Bound parameters for one normalized leg row."""
    return (
        trip_id, index, leg["mode"], leg["from_lat"], leg["from_lon"],
        leg["to_lat"], leg["to_lon"], leg["depart_utc"], leg["distance_m"],
        leg["fare_minor"], leg["currency"], list(leg.get("flags", [])),
        grid_cell,
    )


def pg_settings(env=None):
    """Connection settings from the environment, or None offline."""
    env = os.environ if env is None else env
    host = env.get("PGHOST")
    if not host:
        return None
    return {
        "host": host,
        "port": int(env.get("PGPORT", "5432")),
        "database": env.get("PGDATABASE", "tripstore"),
        "user": env.get("PGUSER", "tripstore"),
        "password": env.get("PGPASSWORD") or None,
    }


def _payload_value(value):
    """Normalize a jsonb column value back to a Python object."""
    if isinstance(value, (dict, list)):
        return copy.deepcopy(value)
    return json.loads(value)


class SqlStore:
    """Live Postgres store, or its explicit in-memory mirror.

    Construct with settings from pg_settings() for the real server,
    with SqlStore.memory() for the offline mirror, or with
    SqlStore.from_env() to follow the environment: PGHOST present
    means pg8000 against that host, absent means the memory mirror.
    """

    def __init__(self, settings=None, backend=None):
        if backend is None:
            backend = "postgres" if settings else "memory"
        if backend not in ("postgres", "memory"):
            raise ValueError("unknown sql backend %r" % (backend,))
        self.backend = backend
        self.settings = settings
        self._conn = None
        self._legacy = {}
        self._target = {}
        self._quarantine = {}
        self._checkpoints = {}

    @classmethod
    def memory(cls):
        """Explicit in-memory backend for local unit runs."""
        return cls(backend="memory")

    @classmethod
    def from_env(cls, env=None):
        """Real Postgres when PGHOST is set, memory mirror otherwise."""
        settings = pg_settings(env)
        if settings is None:
            return cls.memory()
        return cls(settings=settings, backend="postgres")

    @property
    def is_live(self):
        """Whether operations reach a real Postgres server."""
        return self.backend == "postgres"

    def _connect(self):
        if self._conn is None:
            import pg8000.dbapi
            self._conn = pg8000.dbapi.connect(
                host=self.settings["host"],
                port=self.settings["port"],
                database=self.settings["database"],
                user=self.settings["user"],
                password=self.settings["password"],
            )
        return self._conn

    def _query(self, sql, params=()):
        conn = self._connect()
        cursor = conn.cursor()
        try:
            cursor.execute(sql, params)
            return cursor.fetchall()
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.commit()

    def _write(self, statements):
        """Run (sql, params) pairs in one transaction and commit."""
        conn = self._connect()
        cursor = conn.cursor()
        try:
            for sql, params in statements:
                cursor.execute(sql, params)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()

    def ping(self):
        """Health probe: SELECT 1 against the server when live."""
        if not self.is_live:
            return True
        rows = self._query("SELECT 1")
        return bool(rows) and rows[0][0] == 1

    def ensure_schema(self, partition_count=16):
        """Create tables, hash partitions, and indexes if missing."""
        if not self.is_live:
            return 0
        statements = [(sql, ()) for sql in schema_statements(partition_count)]
        self._write(statements)
        return len(statements)

    def partition_count(self, table=TARGET_TABLE):
        """Live hash partition count for a partitioned table."""
        if not self.is_live:
            return 16
        rows = self._query(
            "SELECT count(*) FROM pg_inherits "
            "WHERE inhparent = %s::regclass", (table,))
        return int(rows[0][0])

    def upsert_legacy(self, record):
        """Insert or replace one v1 record in the legacy store."""
        trip_id = record.get("trip_id")
        if not trip_id:
            raise ValueError("legacy record needs a trip_id")
        if self.is_live:
            self._write([(legacy_upsert(),
                          legacy_params(record, canonical_json(record)))])
        else:
            self._legacy[trip_id] = copy.deepcopy(record)
        return copy.deepcopy(record)

    def get_legacy(self, trip_id):
        """One v1 record by id, or None when absent."""
        if self.is_live:
            rows = self._query(
                "SELECT payload FROM legacy_trips WHERE trip_id = %s",
                (trip_id,))
            return _payload_value(rows[0][0]) if rows else None
        record = self._legacy.get(trip_id)
        return copy.deepcopy(record) if record is not None else None

    def scan_legacy(self):
        """Every v1 record in stable trip id order, for backfill."""
        if self.is_live:
            rows = self._query(
                "SELECT payload FROM legacy_trips ORDER BY trip_id")
            return [_payload_value(row[0]) for row in rows]
        return [copy.deepcopy(self._legacy[trip_id])
                for trip_id in sorted(self._legacy)]

    def delete_legacy(self, trip_id):
        """Remove one v1 record, returning whether it existed."""
        if self.is_live:
            existed = self.get_legacy(trip_id) is not None
            self._write([("DELETE FROM legacy_trips WHERE trip_id = %s",
                          (trip_id,))])
            return existed
        return self._legacy.pop(trip_id, None) is not None

    def count_legacy(self):
        """Number of v1 records in the legacy store."""
        if self.is_live:
            rows = self._query("SELECT count(*) FROM legacy_trips")
            return int(rows[0][0])
        return len(self._legacy)

    def upsert_target(self, trip):
        """Insert or replace one v2 trip, legs, and quarantine row.

        Migrated trips land in target_trips plus one target_legs row
        per leg inside a single transaction; quarantined trips land
        in quarantine_trips. Either way the opposite store loses any
        stale row for the trip, so replaying a batch converges.
        """
        trip_id = trip.get("trip_id")
        if not trip_id:
            raise ValueError("target trip needs a trip_id")
        if not self.is_live:
            if trip.get("status") == "quarantined":
                self._quarantine[trip_id] = copy.deepcopy(trip)
                self._target.pop(trip_id, None)
            else:
                self._target[trip_id] = copy.deepcopy(trip)
                self._quarantine.pop(trip_id, None)
            return copy.deepcopy(trip)
        if trip.get("status") == "quarantined":
            self._write([
                (quarantine_upsert(),
                 (trip_id, list(trip.get("reasons", [])),
                  canonical_json(trip))),
                ("DELETE FROM target_legs WHERE trip_id = %s", (trip_id,)),
                ("DELETE FROM target_trips WHERE trip_id = %s", (trip_id,)),
            ])
            return copy.deepcopy(trip)
        statements = [
            (target_upsert(),
             target_params(trip,
                           canonical_json(trip.get("fare_totals", {})),
                           canonical_json(trip))),
            ("DELETE FROM target_legs WHERE trip_id = %s", (trip_id,)),
            ("DELETE FROM quarantine_trips WHERE trip_id = %s", (trip_id,)),
        ]
        for index, leg in enumerate(trip.get("legs", [])):
            grid = cell_name(cell_for(leg["from_lat"], leg["from_lon"]))
            statements.append(
                (leg_insert(), leg_params(trip_id, index, leg, grid)))
        self._write(statements)
        return copy.deepcopy(trip)

    def get_target(self, trip_id):
        """One v2 trip by id from target or quarantine, or None."""
        if self.is_live:
            rows = self._query(
                "SELECT payload FROM target_trips WHERE trip_id = %s",
                (trip_id,))
            if rows:
                return _payload_value(rows[0][0])
            rows = self._query(
                "SELECT payload FROM quarantine_trips WHERE trip_id = %s",
                (trip_id,))
            return _payload_value(rows[0][0]) if rows else None
        trip = self._target.get(trip_id, self._quarantine.get(trip_id))
        return copy.deepcopy(trip) if trip is not None else None

    def snapshot_target(self):
        """Every v2 trip, migrated and quarantined, ordered by id."""
        if self.is_live:
            rows = self._query(
                "SELECT payload FROM target_trips ORDER BY trip_id")
            trips = [_payload_value(row[0]) for row in rows]
            rows = self._query(
                "SELECT payload FROM quarantine_trips ORDER BY trip_id")
            trips.extend(_payload_value(row[0]) for row in rows)
            return sorted(trips, key=lambda trip: trip["trip_id"])
        merged = dict(self._quarantine)
        merged.update(self._target)
        return [copy.deepcopy(merged[trip_id]) for trip_id in sorted(merged)]

    def delete_target(self, trip_id):
        """Remove one v2 trip everywhere, returning whether it existed."""
        if self.is_live:
            existed = self.get_target(trip_id) is not None
            self._write([
                ("DELETE FROM target_legs WHERE trip_id = %s", (trip_id,)),
                ("DELETE FROM target_trips WHERE trip_id = %s", (trip_id,)),
                ("DELETE FROM quarantine_trips WHERE trip_id = %s",
                 (trip_id,)),
            ])
            return existed
        existed = trip_id in self._target or trip_id in self._quarantine
        self._target.pop(trip_id, None)
        self._quarantine.pop(trip_id, None)
        return existed

    def count_target(self):
        """Number of v2 trips across target and quarantine stores."""
        if self.is_live:
            rows = self._query(
                "SELECT (SELECT count(*) FROM target_trips) + "
                "(SELECT count(*) FROM quarantine_trips)")
            return int(rows[0][0])
        return len(self._target) + len(self._quarantine)

    def leg_rows(self, trip_id):
        """Normalized leg rows for one trip, ordered by leg index."""
        if self.is_live:
            rows = self._query(
                "SELECT leg_index, mode, depart_utc, distance_m, "
                "fare_minor, currency, grid_cell FROM target_legs "
                "WHERE trip_id = %s ORDER BY leg_index", (trip_id,))
            return [
                {"leg_index": row[0], "mode": row[1],
                 "depart_utc": row[2], "distance_m": row[3],
                 "fare_minor": row[4], "currency": row[5],
                 "grid_cell": row[6]}
                for row in rows
            ]
        trip = self._target.get(trip_id)
        if trip is None:
            return []
        return [
            {"leg_index": index, "mode": leg["mode"],
             "depart_utc": leg["depart_utc"],
             "distance_m": leg["distance_m"],
             "fare_minor": leg["fare_minor"],
             "currency": leg["currency"],
             "grid_cell": cell_name(cell_for(leg["from_lat"],
                                             leg["from_lon"]))}
            for index, leg in enumerate(trip.get("legs", []))
        ]

    def save_checkpoint(self, run_id, state):
        """Persist one backfill checkpoint row."""
        if self.is_live:
            self._write([(
                "INSERT INTO migration_checkpoints (run_id, input_digest, "
                "next_index, total, hash_chain) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (run_id) DO UPDATE SET "
                "input_digest = EXCLUDED.input_digest, "
                "next_index = EXCLUDED.next_index, "
                "total = EXCLUDED.total, "
                "hash_chain = EXCLUDED.hash_chain, updated_at = now()",
                (run_id, state["input_digest"], state["next_index"],
                 state["total"], state["hash_chain"]))])
        else:
            self._checkpoints[run_id] = copy.deepcopy(state)
        return copy.deepcopy(state)

    def load_checkpoint(self, run_id):
        """One persisted checkpoint row as a dict, or None."""
        if self.is_live:
            rows = self._query(
                "SELECT input_digest, next_index, total, hash_chain "
                "FROM migration_checkpoints WHERE run_id = %s", (run_id,))
            if not rows:
                return None
            digest, next_index, total, chain = rows[0]
            return {"input_digest": digest, "next_index": next_index,
                    "total": total, "hash_chain": chain}
        state = self._checkpoints.get(run_id)
        return copy.deepcopy(state) if state is not None else None

    def close(self):
        """Close the live connection when one is open."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False
