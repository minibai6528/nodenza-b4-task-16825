"""Maps and travel trip store migration package.

The package models the production system that still writes schema v1
trip records while the schema v2 store is being rolled out. Modules
split along the same seams as the running services: road graph and
geo index own spatial data, zone rules own wall clock conversion, the
fare ledger owns money, the state machine owns trip lifecycle, the two
repositories own persistence, the dual write router keeps both stores
in step during cutover, the backfill pipeline replays history in
checkpointed batches, and the parity checker proves the two stores
agree before the legacy store is retired.

Public entry points live in app.migrate so callers keep one stable
entry surface while internals move between modules.
"""

__version__ = "3.0.0"
SCHEMA_VERSION = 2
LEGACY_SCHEMA_VERSION = 1

__all__ = ["SCHEMA_VERSION", "LEGACY_SCHEMA_VERSION", "__version__"]
