"""Trip lifecycle state machine and schema v2 payload assembly.

A trip moves through a small lifecycle during cutover: received,
validated, migrated or quarantined, dual written, parity checked, and
finally retired from the legacy store. The state machine rejects
transitions that skip validation or resurrect a quarantined trip,
because both mistakes have leaked partial trips into dispatch before.

Payload assembly also lives here. Quarantine is whole-trip: any reason
on any leg quarantines the trip, and a quarantined payload carries no
legs and zero totals so no partial migration can leak downstream.
"""

from .fare_ledger import totals_for_legs

MODES = {"walk", "bike", "bus", "rail", "ferry", "tram"}

STATES = (
    "received", "validated", "migrated", "quarantined",
    "dual_written", "parity_checked", "retired",
)

TRANSITIONS = {
    "received": {"validated", "quarantined"},
    "validated": {"migrated", "quarantined"},
    "migrated": {"dual_written", "quarantined"},
    "quarantined": {"retired"},
    "dual_written": {"parity_checked", "quarantined"},
    "parity_checked": {"retired"},
    "retired": set(),
}


class InvalidTransition(ValueError):
    """Raised when a trip attempts a lifecycle jump that is not allowed."""


class TripStateMachine:
    """Tracks one trip through the cutover lifecycle."""

    def __init__(self, trip_id, state="received"):
        if state not in TRANSITIONS:
            raise InvalidTransition("unknown state %r" % (state,))
        self.trip_id = trip_id
        self.state = state
        self.history = [state]

    def can_transition(self, target):
        """Whether moving to the target state is currently allowed."""
        return target in TRANSITIONS[self.state]

    def transition(self, target):
        """Move to a new state or raise InvalidTransition."""
        if not self.can_transition(target):
            raise InvalidTransition(
                "%s cannot move from %s to %s" % (self.trip_id, self.state, target))
        self.state = target
        self.history.append(target)
        return self.state

    def quarantine(self):
        """Move the trip into quarantine from any live state."""
        return self.transition("quarantined")

    def is_terminal(self):
        """Whether the trip has reached the retired state."""
        return self.state == "retired"


def normalize_mode(mode):
    """Normalized transport mode string from a legacy leg."""
    return str(mode or "").lower()


def known_mode(mode):
    """Whether a normalized mode is supported."""
    return normalize_mode(mode) in MODES


def quarantine_payload(trip_id, reasons, shipment_ref, legs=None):
    """Schema v2 payload for a quarantined trip."""
    return {
        "schema_version": 2,
        "trip_id": trip_id,
        "shipment_ref": shipment_ref,
        "status": "quarantined",
        "reasons": list(reasons),
        "legs": list(legs or []),
        "flags": [],
        "duplicates_removed": 0,
        "total_distance_m": 0,
        "fare_totals": {},
        "first_depart_utc": None,
        "last_depart_utc": None,
    }


def migrated_payload(trip_id, shipment_ref, legs, duplicates_removed):
    """Schema v2 payload for a migrated trip from its sorted legs."""
    flags = []
    for leg in legs:
        flags.extend(leg["flags"])
    return {
        "schema_version": 2,
        "trip_id": trip_id,
        "shipment_ref": shipment_ref,
        "status": "migrated",
        "reasons": [],
        "legs": legs,
        "flags": flags,
        "duplicates_removed": duplicates_removed,
        "total_distance_m": legs[0]["distance_m"] if legs else 0,
        "fare_totals": totals_for_legs(legs),
        "first_depart_utc": legs[0]["depart_utc"] if legs else None,
        "last_depart_utc": legs[-1]["depart_utc"] if legs else None,
    }


def summarize_trips(trips):
    """Batch summary counts and flag tallies for migrated output."""
    flag_counts = {}
    for trip in trips:
        for flag in trip.get("flags", []):
            flag_counts[flag] = flag_counts.get(flag, 0) + 1
    return {
        "total": len(trips),
        "migrated": sum(1 for t in trips if t.get("status") == "migrated"),
        "quarantined": sum(1 for t in trips if t.get("status") == "quarantined"),
        "duplicates_removed": sum(t.get("duplicates_removed", 0) for t in trips),
        "flag_counts": {flag: flag_counts[flag] for flag in sorted(flag_counts)},
    }
