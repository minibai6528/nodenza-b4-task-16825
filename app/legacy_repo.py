"""Legacy schema v1 repository.

The legacy store keeps one row per trip with legs as a JSON document,
mirroring the production table that predates normalized leg storage.
This repository offers the same access patterns offline: put, get,
scan in stable order for backfill, and lookup by shipment reference
for support tooling. An optional SQLite file backs the repository so
local runs can persist between processes without a database server;
the production deployment uses the Postgres schema in db/migrations.
"""

import copy
import json
import sqlite3

LEGACY_DDL = (
    "CREATE TABLE IF NOT EXISTS legacy_trips ("
    "trip_id TEXT PRIMARY KEY, shipment_ref TEXT, payload TEXT NOT NULL)"
)


class LegacyTripRepo:
    """Schema v1 trip storage with stable scan order."""

    def __init__(self, path=None):
        self._records = {}
        self._order = []
        self._conn = None
        if path:
            self._conn = sqlite3.connect(path)
            self._conn.execute(LEGACY_DDL)
            self._conn.commit()
            self._load()

    def _load(self):
        rows = self._conn.execute(
            "SELECT trip_id, payload FROM legacy_trips ORDER BY rowid")
        for trip_id, payload in rows:
            self._records[trip_id] = json.loads(payload)
            self._order.append(trip_id)

    def put(self, record):
        """Store one v1 record, replacing any record with its id."""
        trip_id = record.get("trip_id")
        if not trip_id:
            raise ValueError("legacy record needs a trip_id")
        stored = copy.deepcopy(record)
        if trip_id not in self._records:
            self._order.append(trip_id)
        self._records[trip_id] = stored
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
        record = self._records.get(trip_id)
        return copy.deepcopy(record) if record is not None else None

    def find_by_shipment(self, shipment_ref):
        """Records carrying one shipment reference, in scan order."""
        return [copy.deepcopy(self._records[trip_id])
                for trip_id in self._order
                if self._records[trip_id].get("shipment_ref") == shipment_ref]

    def scan(self, offset=0, limit=None):
        """Records in insertion order, windowed for backfill batches."""
        ids = self._order[offset:]
        if limit is not None:
            ids = ids[:limit]
        return [copy.deepcopy(self._records[trip_id]) for trip_id in ids]

    def trip_ids(self):
        """All stored trip ids in scan order."""
        return list(self._order)

    def delete(self, trip_id):
        """Remove one record, returning whether it existed."""
        if trip_id not in self._records:
            return False
        del self._records[trip_id]
        self._order.remove(trip_id)
        if self._conn is not None:
            self._conn.execute(
                "DELETE FROM legacy_trips WHERE trip_id = ?", (trip_id,))
            self._conn.commit()
        return True

    def close(self):
        """Close the backing file when one is in use."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __len__(self):
        return len(self._records)

    def __contains__(self, trip_id):
        return trip_id in self._records
