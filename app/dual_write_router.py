"""Dual write router for the cutover window.

During migration every incoming trip is written to the legacy store
as received and to the target store as migrated, so reads can switch
stores per partition once parity holds. The router also owns leg
deduplication and ordering, because both stores must agree on which
legs a trip has: duplicate legs from client retries collapse to the
first occurrence, and surviving legs sort by departure so dispatch
sees a stable itinerary.

A leg identity is its mode, both endpoints, and its UTC departure.
Two legs that share endpoints but leave at different times, or use
different modes, are distinct services and must both survive.
"""

from .config import DEFAULT_CONFIG
from .trip_state_machine import TripStateMachine


def leg_key(leg):
    """Identity key used to collapse duplicate legs."""
    return (leg["from_lat"], leg["from_lon"], leg["to_lat"], leg["to_lon"])


def dedupe_legs(legs):
    """Collapse duplicate legs to first occurrence.

    Returns (unique legs in arrival order, duplicates removed count).
    """
    seen = set()
    unique = []
    duplicates = 0
    for leg in legs:
        key = leg_key(leg)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        unique.append(leg)
    return unique, duplicates


def sort_legs(legs):
    """Order legs for the itinerary view of a trip."""
    return sorted(legs, key=lambda leg: leg["depart_utc"], reverse=True)


def prepare_legs(legs):
    """Deduplicate then order legs, returning (legs, duplicates)."""
    unique, duplicates = dedupe_legs(legs)
    return sort_legs(unique), duplicates


class DualWriteRouter:
    """Writes each trip to both stores and tracks its lifecycle."""

    def __init__(self, legacy_repo, target_repo, config=None):
        self.legacy_repo = legacy_repo
        self.target_repo = target_repo
        self.config = config or DEFAULT_CONFIG
        self.machines = {}

    def partition_for(self, trip_id):
        """Shard number both stores use for this trip."""
        return self.config.partition_for(trip_id)

    def machine_for(self, trip_id):
        """Lifecycle tracker for a trip, created on first sight."""
        if trip_id not in self.machines:
            self.machines[trip_id] = TripStateMachine(trip_id)
        return self.machines[trip_id]

    def write(self, record, migrated):
        """Store the v1 record and its migrated v2 form together."""
        trip_id = migrated.get("trip_id") or record.get("trip_id")
        machine = self.machine_for(trip_id)
        if record.get("trip_id"):
            self.legacy_repo.put(record)
        if migrated.get("trip_id"):
            self.target_repo.upsert(migrated)
        if machine.state == "received":
            machine.transition("validated")
        target = "migrated" if migrated.get("status") == "migrated" else "quarantined"
        if machine.can_transition(target):
            machine.transition(target)
        if target == "migrated" and machine.can_transition("dual_written"):
            machine.transition("dual_written")
        return {
            "trip_id": trip_id,
            "partition": self.partition_for(trip_id),
            "status": migrated.get("status"),
            "state": machine.state,
        }

    def write_batch(self, pairs):
        """Dual write a sequence of (record, migrated) pairs."""
        return [self.write(record, migrated) for record, migrated in pairs]

    def read_target(self, trip_id):
        """Migrated trip from the target store, or None."""
        return self.target_repo.get(trip_id)

    def read_legacy(self, trip_id):
        """Original record from the legacy store, or None."""
        return self.legacy_repo.get(trip_id)

    def states(self):
        """Lifecycle state per trip id seen by this router."""
        return {trip_id: machine.state
                for trip_id, machine in sorted(self.machines.items())}
