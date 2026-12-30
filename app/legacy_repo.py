"""Legacy schema v1 repository.

The legacy store keeps one row per trip with legs as a JSON document,
mirroring the production table that predates normalized leg storage.
This repository is backed by app.sql_store: with PGHOST in the
environment every put, get, and scan runs against the real
hash-partitioned Postgres table through pg8000; with an explicit
SqlStore.memory() it runs against the in-memory mirror for local
unit runs; with a file path it persists through a local SQLite file
so offline runs survive between processes.

Access patterns: put, get, scan in stable trip id order for
backfill, and lookup by shipment reference for support tooling.
"""

import copy
import json
import os
import sqlite3

from .sql_store import SqlStore

LEGACY_DDL = (
    "CREATE TABLE IF NOT EXISTS legacy_trips ("
    "trip_id TEXT PRIMARY KEY, shipment_ref TEXT, payload TEXT NOT NULL)"
)


class LegacyTripRepo:
    """Schema v1 trip storage with stable scan order."""

    def __init__(self, path=None, store=None):
        self._conn = None
        if store is not None:
            self.store = store
        elif path:
            self.store = SqlStore.memory()
            self._conn = sqlite3.connect(path)
            self._conn.execute(LEGACY_DDL)
            self._conn.commit()
            self._load()
        elif os.environ.get("PGHOST"):
            self.store = SqlStore.from_env()
        else:
            self.store = SqlStore.memory()

    @classmethod
    def from_env(cls):
        """Repository on the environment store: Postgres or memory."""
        return cls(store=SqlStore.from_env())

    def _load(self):
        rows = self._conn.execute(
            "SELECT payload FROM legacy_trips ORDER BY trip_id")
        for (payload,) in rows:
            self.store.upsert_legacy(json.loads(payload))

    def put(self, record):
        """Store one v1 record, replacing any record with its id."""
        trip_id = record.get("trip_id")
        if not trip_id:
            raise ValueError("legacy record needs a trip_id")
        stored = self.store.upsert_legacy(record)
        if self._conn is not None:
            self._conn.execute(
                "INSERT OR REPLACE INTO legacy_trips VALUES (?, ?, ?)",
                (trip_id, record.get("shipment_ref"),
                 json.dumps(stored, sort_keys=True)))
            self._conn.commit()
        return copy.deepcopy(stored)

    def put_many(self, records):
        """Store a sequence of records and return how many were stored."""
        count = 0
        for record in records:
            self.put(record)
            count += 1
        return count

    def get(self, trip_id):
        """Deep copy of one record, or None when absent."""
        return self.store.get_legacy(trip_id)

    def find_by_shipment(self, shipment_ref):
        """Records carrying one shipment reference, in scan order."""
        return [record for record in self.store.scan_legacy()
                if record.get("shipment_ref") == shipment_ref]

    def scan(self, offset=0, limit=None):
        """Records in stable trip id order, windowed for batches."""
        records = self.store.scan_legacy()
        records = records[offset:]
        if limit is not None:
            records = records[:limit]
        return records

    def trip_ids(self):
        """All stored trip ids in scan order."""
        return [record["trip_id"] for record in self.store.scan_legacy()]

    def delete(self, trip_id):
        """Remove one record, returning whether it existed."""
        existed = self.store.delete_legacy(trip_id)
        if self._conn is not None:
            self._conn.execute(
                "DELETE FROM legacy_trips WHERE trip_id = ?", (trip_id,))
            self._conn.commit()
        return existed

    def close(self):
        """Close backing connections when any are in use."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        self.store.close()

    def __len__(self):
        return self.store.count_legacy()

    def __contains__(self, trip_id):
        return self.store.get_legacy(trip_id) is not None
