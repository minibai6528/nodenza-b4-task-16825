"""Postgres schema and statement builders for both stores.

Production persistence is Postgres with hash partitioning by trip id.
This module is the single source for DDL and parameterized statements
so the migration files under db/migrations, the offline repositories,
and operator tooling describe the same tables. Statements use bound
parameters only; values never interpolate into SQL text.

No database driver is imported here. The deployment layer supplies a
driver with a permissive license, and offline runs verify statement
shapes and parameter tuples without a server.
"""

LEGACY_TABLE = "legacy_trips"
TARGET_TABLE = "target_trips"
LEG_TABLE = "target_legs"
QUARANTINE_TABLE = "quarantine_trips"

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
            QUARANTINE_DDL.strip()]
    rows.extend(partition_ddl(LEGACY_TABLE, partition_count))
    rows.extend(partition_ddl(TARGET_TABLE, partition_count))
    rows.extend(INDEX_DDL)
    return rows


def legacy_upsert():
    """Parameterized upsert for one legacy record row."""
    return (
        "INSERT INTO legacy_trips (trip_id, shipment_ref, payload) "
        "VALUES (%s, %s, %s) "
        "ON CONFLICT (trip_id) DO UPDATE SET "
        "shipment_ref = EXCLUDED.shipment_ref, payload = EXCLUDED.payload"
    )


def target_upsert():
    """Parameterized upsert for one migrated trip row."""
    return (
        "INSERT INTO target_trips (trip_id, shipment_ref, status, "
        "total_distance_m, fare_totals, flags, first_depart_utc, "
        "last_depart_utc, duplicates_removed, payload) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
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
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (trip_id, leg_index) DO UPDATE SET "
        "distance_m = EXCLUDED.distance_m, fare_minor = EXCLUDED.fare_minor"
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
