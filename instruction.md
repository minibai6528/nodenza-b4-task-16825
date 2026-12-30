# Migrate the legacy trip store from schema v1 to schema v2

You are the migration engineer for a maps and travel platform whose trip
store still writes schema v1 records. The v2 store is ready. Your job is
to repair the migration across the `app/` package so that every
behavior below holds exactly. The starter is a working multi-module
legacy system, not a stub: road graph, geo grid index, zone rules,
fare ledger, trip state machine, legacy and target repositories, dual
write router, backfill pipeline, parity checker, cache encoding, SQL
store, and service handlers are wired together through
`app/migrate.py`. The defects are real coupling defects inside those
modules, so a fix in one module must keep the others honest. The
verifier checks behavior only, with fixed synthetic fixtures, offline,
and with no network access. Keep the public function signatures in
`app/migrate.py`; internals may move between modules.

## Input shape, schema v1

Each record is a JSON object with `trip_id`, `shipment_ref`, and `legs`.
Each leg carries `mode`, integer microdegree coordinates in
`from_lat_e6`, `from_lon_e6`, `to_lat_e6`, `to_lon_e6`, a naive local
departure wall time in `depart_local` formatted as `YYYY-MM-DD HH:MM`
with optional seconds, a named `zone`, a decimal fare string in
`fare_amount`, a `currency` code in any letter case, and an optional
`legacy_distance` string such as `11.1 km`, `750 m`, or `1 mi`.

## Required behaviors

1. Coordinates leave as decimal degrees rounded to 6 places. Latitude
   microdegrees must lie within plus or minus 90000000 and longitude
   within plus or minus 180000000, as integers and never booleans.
   Violations quarantine the trip with reason `INVALID_COORD`.
2. Segment distance is recomputed with the haversine formula on a sphere
   of radius 6371008.8 metres, rounded half to even to whole metres.
   The legacy distance string is only a cross-check. When it parses and
   disagrees with the haversine distance by more than 500 metres and
   more than 25 percent, flag the leg `DISTANCE_MISMATCH`. Unparseable
   legacy distances are ignored, and `parse_legacy_distance` returns
   None for them. Mile conversion uses exactly 1609.344 metres.
3. Zones are exactly `UTC`, `Asia/Shanghai`, `America/Chicago`,
   `America/New_York`, and `Europe/London`. Implement daylight saving
   rules yourself so results never depend on host tzdata. United States
   zones spring forward on the second Sunday of March at 02:00 local
   and fall back on the first Sunday of November at 02:00 local daylight
   time. London springs forward on the last Sunday of March at 01:00
   local and falls back on the last Sunday of October. A nonexistent
   wall time inside the spring gap shifts forward one hour and is
   flagged `DST_GAP_SHIFTED`. An ambiguous wall time inside the fall
   fold resolves to the earlier daylight occurrence and is flagged
   `DST_FOLD_EARLIER`. Departures leave as UTC instants formatted
   `YYYY-MM-DDTHH:MM:SSZ`, preserving seconds from the input.
4. Fares leave as integer minor units. Currency exponents are 2 for
   USD, EUR, GBP, and CNY, and 0 for JPY. Scaling rounds half to even,
   so 12.345 USD becomes 1234 and 1500.5 JPY becomes 1500. Negative
   fares quarantine with `NEGATIVE_FARE`, unparseable fares with
   `BAD_FARE`, and unknown currencies with `UNSUPPORTED_CURRENCY`.
   Currency codes normalize to upper case.
5. Modes normalize to lower case and must be one of walk, bike, bus,
   rail, ferry, or tram, else `UNKNOWN_MODE`. Unknown zones give
   `UNKNOWN_ZONE`, unparseable wall times give `BAD_TIMESTAMP`, a
   missing or blank trip id gives `MISSING_TRIP_ID`, and missing or
   empty legs give `EMPTY_LEGS`.
6. Any reason quarantines the whole trip. A quarantined trip has status
   `quarantined`, sorted unique reasons, no legs, zero totals, empty
   fare totals, and null first and last departure fields. No partial
   migration ever leaks into the output.
7. Duplicate legs, identical in mode, endpoints, and UTC departure,
   collapse to the first occurrence and increment `duplicates_removed`.
   Surviving legs sort by UTC departure, then mode, then origin
   latitude and longitude. Trip totals are exact integer sums, fare
   totals stay separate per currency with sorted keys, trip flags are
   the sorted union of leg flags, and first and last departure fields
   bound the sorted legs.
8. Migration is idempotent. A record already at schema version 2 passes
   through deep-equal, and mutating the returned copy must not affect
   the input. Migrating must never mutate the v1 input record either.
9. `migrate_batch` processes records in batches and, when a checkpoint
   path is given, atomically rewrites the checkpoint after every batch.
   The checkpoint stores the input digest (SHA-256 of canonical
   JSON), `next_index`, `total`, the results so far, and a hash chain
   that starts from the SHA-256 of the bytes `nodenza-16825-genesis`
   and steps with SHA-256 of chain plus trip id plus status. Resuming
   with a matching input digest skips finished records and returns a
   result identical to an uninterrupted run. A input digest mismatch
   raises ValueError. `verify_checkpoint` recomputes input digest and
   chain and returns False on any tampering. A non-positive batch size
   raises ValueError, and empty input yields an empty summary.
10. `reconcile` migrates the v1 records fresh and compares against
    stored v2 trips by trip id, returning sorted `matched`,
    `missing_in_v2`, `extra_in_v2`, `fare_mismatches`, and
    `distance_mismatches` lists. Only migrated trips participate.
11. `build_rollback` returns a schema v1 manifest with action
    `rollback_to_v1`, sorted trip ids, the trip count, and a checksum
    that is the SHA-256 of canonical JSON of the trips sorted by id.
12. The command line entry point reads a JSON list from the input path,
    writes the batch result as sorted indented JSON to the output path,
    accepts checkpoint and batch size options, exits 0 on success even
    when some trips quarantine, and exits 2 on malformed JSON or a
    non-list payload.

## Environment

The offline environment is defined by `Dockerfile` and
`docker-compose.yml`. The application image packages only the starter
`app/` tree and `fixtures/instruction.md`. Postgres 16 and Redis 7.2
services carry the partitioned legacy and target schemas from
`db/migrations/` with synthetic seed rows from `db/seed.sql`, applied
through `db/init/` on first start. Local verification needs neither
service: the standard library repositories and pure protocol encoding
mirror the same contracts, and no database driver is required.

## Constraints

Use only the Python standard library. Do not read the tests, solution,
checkpoints, or audit trees from application code, do not hardcode
fixture answers, do not shell out, and do not touch the network. The
seed data in `app/seed_data.py` is synthetic and deterministic, and it
must migrate with zero quarantines. Success means the full verifier
suite passes against your implementation while the untouched starter
fails it.
