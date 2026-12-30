-- Schema v2 target store with normalized legs and quarantine review.
CREATE TABLE IF NOT EXISTS target_trips (
    trip_id text NOT NULL,
    shipment_ref text,
    status text NOT NULL CHECK (status IN ('migrated', 'quarantined')),
    total_distance_m integer NOT NULL DEFAULT 0,
    fare_totals jsonb NOT NULL DEFAULT '{}'::jsonb,
    flags text[] NOT NULL DEFAULT '{}',
    first_depart_utc timestamptz,
    last_depart_utc timestamptz,
    duplicates_removed integer NOT NULL DEFAULT 0,
    payload jsonb NOT NULL,
    PRIMARY KEY (trip_id)
) PARTITION BY HASH (trip_id);

CREATE TABLE IF NOT EXISTS target_trips_p00 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 0);
CREATE TABLE IF NOT EXISTS target_trips_p01 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 1);
CREATE TABLE IF NOT EXISTS target_trips_p02 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 2);
CREATE TABLE IF NOT EXISTS target_trips_p03 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 3);
CREATE TABLE IF NOT EXISTS target_trips_p04 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 4);
CREATE TABLE IF NOT EXISTS target_trips_p05 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 5);
CREATE TABLE IF NOT EXISTS target_trips_p06 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 6);
CREATE TABLE IF NOT EXISTS target_trips_p07 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 7);
CREATE TABLE IF NOT EXISTS target_trips_p08 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 8);
CREATE TABLE IF NOT EXISTS target_trips_p09 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 9);
CREATE TABLE IF NOT EXISTS target_trips_p10 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 10);
CREATE TABLE IF NOT EXISTS target_trips_p11 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 11);
CREATE TABLE IF NOT EXISTS target_trips_p12 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 12);
CREATE TABLE IF NOT EXISTS target_trips_p13 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 13);
CREATE TABLE IF NOT EXISTS target_trips_p14 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 14);
CREATE TABLE IF NOT EXISTS target_trips_p15 PARTITION OF target_trips FOR VALUES WITH (MODULUS 16, REMAINDER 15);

CREATE TABLE IF NOT EXISTS target_legs (
    trip_id text NOT NULL,
    leg_index integer NOT NULL,
    mode text NOT NULL CHECK (mode IN ('walk', 'bike', 'bus', 'rail', 'ferry', 'tram')),
    from_lat double precision NOT NULL CHECK (from_lat BETWEEN -90 AND 90),
    from_lon double precision NOT NULL CHECK (from_lon BETWEEN -180 AND 180),
    to_lat double precision NOT NULL CHECK (to_lat BETWEEN -90 AND 90),
    to_lon double precision NOT NULL CHECK (to_lon BETWEEN -180 AND 180),
    depart_utc timestamptz NOT NULL,
    distance_m integer NOT NULL CHECK (distance_m >= 0),
    fare_minor integer NOT NULL CHECK (fare_minor >= 0),
    currency text NOT NULL CHECK (currency IN ('USD', 'EUR', 'GBP', 'CNY', 'JPY')),
    flags text[] NOT NULL DEFAULT '{}',
    grid_cell text NOT NULL,
    PRIMARY KEY (trip_id, leg_index)
);

CREATE TABLE IF NOT EXISTS quarantine_trips (
    trip_id text NOT NULL,
    reasons text[] NOT NULL,
    payload jsonb NOT NULL,
    quarantined_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (trip_id)
);

CREATE TABLE IF NOT EXISTS migration_checkpoints (
    run_id text NOT NULL,
    input_digest text NOT NULL,
    next_index integer NOT NULL,
    total integer NOT NULL,
    hash_chain text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id)
);

CREATE INDEX IF NOT EXISTS target_legs_depart_idx ON target_legs (depart_utc);
CREATE INDEX IF NOT EXISTS target_legs_cell_idx ON target_legs (grid_cell, depart_utc);
CREATE INDEX IF NOT EXISTS target_trips_status_idx ON target_trips (status);
