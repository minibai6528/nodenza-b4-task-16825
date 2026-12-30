"""Target schema v2 repository.

The v2 store normalizes legs into their own table in production; this
repository keeps the same contract offline with trip payloads keyed by
trip id, status indexes for quarantine review, and snapshots for the
rollback manifest. Upserts are keyed by trip id so replaying a batch
during backfill converges instead of duplicating trips.
"""

import copy
import json
import sqlite3

TARGET_DDL = (
    "CREATE TABLE IF NOT EXISTS target_trips ("
    "trip_id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL)"
)


class TargetTripRepo:
    """Schema v2 trip storage with status lookup and snapshots."""

    def __init__(self, path=None):
        self._trips = {}
        self._conn = None
        if path:
            self._conn = sqlite3.connect(path)
            self._conn.execute(TARGET_DDL)
            self._conn.commit()
            self._load()

    def _load(self):
        rows = self._conn.execute(
            "SELECT trip_id, payload FROM target_trips ORDER BY trip_id")
        for trip_id, payload in rows:
            self._trips[trip_id] = json.loads(payload)

    def upsert(self, trip):
        """Insert or replace one v2 trip by id."""
        trip_id = trip.get("trip_id")
        if not trip_id:
            raise ValueError("target trip needs a trip_id")
        self._trips[trip_id] = trip
        if self._conn is not None:
            self._conn.execute(
                "INSERT OR REPLACE INTO target_trips VALUES (?, ?, ?)",
                (trip_id, trip.get("status"),
                 json.dumps(trip, sort_keys=True)))
            self._conn.commit()
        return trip

    def upsert_many(self, trips):
        """Upsert a sequence of trips and return how many were stored."""
        count = 0
        for trip in trips:
            self.upsert(trip)
            count += 1
        return count

    def get(self, trip_id):
        """One stored trip, or None when absent."""
        return self._trips.get(trip_id)

    def by_status(self, status):
        """Trips with one status, ordered by trip id."""
        return [self._trips[trip_id] for trip_id in sorted(self._trips)
                if self._trips[trip_id].get("status") == status]

    def migrated(self):
        """All migrated trips ordered by trip id."""
        return self.by_status("migrated")

    def quarantined(self):
        """All quarantined trips ordered by trip id."""
        return self.by_status("quarantined")

    def snapshot(self):
        """Every stored trip ordered by id, for parity and rollback."""
        return [self._trips[trip_id] for trip_id in sorted(self._trips)]

    def totals_by_currency(self):
        """Fare totals across migrated trips, separate per currency."""
        totals = {}
        for trip in self.migrated():
            for code, minor in trip.get("fare_totals", {}).items():
                totals[code] = totals.get(code, 0) + minor
        return {code: totals[code] for code in sorted(totals)}

    def delete(self, trip_id):
        """Remove one trip, returning whether it existed."""
        if trip_id not in self._trips:
            return False
        del self._trips[trip_id]
        if self._conn is not None:
            self._conn.execute(
                "DELETE FROM target_trips WHERE trip_id = ?", (trip_id,))
            self._conn.commit()
        return True

    def close(self):
        """Close the backing file when one is in use."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __len__(self):
        return len(self._trips)

    def __contains__(self, trip_id):
        return trip_id in self._trips
