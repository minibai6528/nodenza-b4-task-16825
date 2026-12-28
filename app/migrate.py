"""Legacy trip store migration, schema v1 to schema v2. Starter stub.

The task is to replace every stub below with a working implementation.
The full contract lives in instruction.md. In short, each v1 trip holds
legs with integer microdegree coordinates, a naive local departure wall
time plus a named zone, a decimal fare string plus currency, and an
optional legacy distance string. The v2 trip must carry decimal degree
coordinates, haversine segment distances in whole metres, UTC departure
instants with daylight saving gap and fold handling, integer minor unit
fares, deduplicated and sorted legs, exact totals, quarantine reasons
for invalid trips, idempotent pass-through of v2 records, checkpointed
batch migration with resume, reconciliation, and a rollback manifest.

Nothing in this stub is a partial solution. Every public function raises
NotImplementedError so the baseline fails the verifier, which is the
expected nop behavior for this Harbor task.
"""

SCHEMA_VERSION = 2


def canonical_json(obj):
    raise NotImplementedError("canonical_json is not implemented yet")


def local_to_utc(wall, zone):
    raise NotImplementedError("local_to_utc is not implemented yet")


def haversine_m(lat1, lon1, lat2, lon2):
    raise NotImplementedError("haversine_m is not implemented yet")


def parse_legacy_distance(text):
    raise NotImplementedError("parse_legacy_distance is not implemented yet")


def fare_to_minor(amount_text, currency):
    raise NotImplementedError("fare_to_minor is not implemented yet")


def migrate_record(record):
    raise NotImplementedError("migrate_record is not implemented yet")


def migrate_batch(records, checkpoint_path=None, batch_size=50, resume=True):
    raise NotImplementedError("migrate_batch is not implemented yet")


def verify_checkpoint(checkpoint_path, records):
    raise NotImplementedError("verify_checkpoint is not implemented yet")


def reconcile(v1_records, v2_trips):
    raise NotImplementedError("reconcile is not implemented yet")


def build_rollback(v2_trips):
    raise NotImplementedError("build_rollback is not implemented yet")


def main(argv=None):
    raise NotImplementedError("main is not implemented yet")


if __name__ == "__main__":
    raise SystemExit(main())
