"""Target schema v2 repository.

The v2 store normalizes legs into their own table in production.
This repository is backed by app.sql_store and app.cache_client:
with PGHOST and REDIS_HOST in the environment, upserts write the
real hash-partitioned Postgres tables through pg8000 (target_trips,
target_legs, quarantine_trips in one transaction) and populate the
real Redis dispatch cache through redis-py, including geo cell
index sets; reads are cache-aside, so a cache hit answers without
touching Postgres and a miss falls through to the database and
refills the cache. With explicit memory backends the same contract
runs locally with no server, and with a file path trips persist
through a local SQLite file between processes.

Upserts are keyed by trip id so replaying a batch during backfill
converges instead of duplicating trips.
"""

import copy
import json
import os
import sqlite3

from .cache_client import CacheClient
from .config import DEFAULT_CONFIG
from .sql_store import SqlStore

TARGET_DDL = (
    "CREATE TABLE IF NOT EXISTS target_trips ("
    "trip_id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL)"
)


class TargetTripRepo:
    """Schema v2 trip storage with cache-aside reads and snapshots."""

    def __init__(self, path=None, store=None, cache=None, config=None):
        self.config = config or DEFAULT_CONFIG
        self._conn = None
        if store is not None:
            self.store = store
        elif path:
            self.store = SqlStore.memory()
            self._conn = sqlite3.connect(path)
            self._conn.execute(TARGET_DDL)
            self._conn.commit()
            self._load()
        elif os.environ.get("PGHOST"):
            self.store = SqlStore.from_env()
        else:
            self.store = SqlStore.memory()
        if cache is not None:
            self.cache = cache
        elif os.environ.get("REDIS_HOST") and not path:
            self.cache = CacheClient.from_env()
        else:
            self.cache = CacheClient.memory()

    @classmethod
    def from_env(cls):
        """Repository on the environment store and cache."""
        return cls(store=SqlStore.from_env(),
                   cache=CacheClient.from_env())

    def _load(self):
        rows = self._conn.execute(
            "SELECT payload FROM target_trips ORDER BY trip_id")
        for (payload,) in rows:
            self.store.upsert_target(json.loads(payload))

    def upsert(self, trip):
        """Insert or replace one v2 trip by id, database and cache."""
        trip_id = trip.get("trip_id")
        if not trip_id:
            raise ValueError("target trip needs a trip_id")
        stored = self.store.upsert_target(trip)
        if self._conn is not None:
            self._conn.execute(
                "INSERT OR REPLACE INTO target_trips VALUES (?, ?, ?)",
                (trip_id, trip.get("status"),
                 json.dumps(stored, sort_keys=True)))
            self._conn.commit()
        if stored.get("status") == "migrated":
            self.cache.cache_trip(stored,
                                  ttl_seconds=self.config.cache_ttl_seconds)
        else:
            self.cache.evict_trip(trip_id)
        return copy.deepcopy(stored)

    def upsert_many(self, trips):
        """Upsert a sequence of trips and return how many were stored."""
        count = 0
        for trip in trips:
            self.upsert(trip)
            count += 1
        return count

    def get_with_cache_status(self, trip_id):
        """One stored trip plus whether the cache answered the read."""
        cached = self.cache.get_trip(trip_id)
        if cached is not None:
            return cached, True
        trip = self.store.get_target(trip_id)
        if trip is not None and trip.get("status") == "migrated":
            self.cache.cache_trip(
                trip, ttl_seconds=self.config.cache_ttl_seconds)
        return trip, False

    def get(self, trip_id):
        """One stored trip, or None when absent."""
        trip, _hit = self.get_with_cache_status(trip_id)
        return trip

    def by_status(self, status):
        """Trips with one status, ordered by trip id."""
        return [trip for trip in self.store.snapshot_target()
                if trip.get("status") == status]

    def migrated(self):
        """All migrated trips ordered by trip id."""
        return self.by_status("migrated")

    def quarantined(self):
        """All quarantined trips ordered by trip id."""
        return self.by_status("quarantined")

    def snapshot(self):
        """Every stored trip ordered by id, for parity and rollback."""
        return self.store.snapshot_target()

    def totals_by_currency(self):
        """Fare totals across migrated trips, separate per currency."""
        totals = {}
        for trip in self.migrated():
            for code, minor in trip.get("fare_totals", {}).items():
                totals[code] = totals.get(code, 0) + minor
        return {code: totals[code] for code in sorted(totals)}

    def delete(self, trip_id):
        """Remove one trip, returning whether it existed."""
        existed = self.store.delete_target(trip_id)
        self.cache.evict_trip(trip_id)
        if self._conn is not None:
            self._conn.execute(
                "DELETE FROM target_trips WHERE trip_id = ?", (trip_id,))
            self._conn.commit()
        return existed

    def close(self):
        """Close backing connections when any are in use."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        self.cache.close()
        self.store.close()

    def __len__(self):
        return self.store.count_target()

    def __contains__(self, trip_id):
        return self.store.get_target(trip_id) is not None
