"""Canonical serialization, digests, and the checkpoint hash chain.

Every digest in the system is taken over canonical JSON: sorted keys,
tight separators, ASCII output. That single rule is what lets the
backfill pipeline, the parity checker, and the rollback manifest agree
on identity without sharing a database transaction.
"""

import hashlib
import json

GENESIS_SEED = b"nodenza-16825-genesis"
GENESIS = hashlib.sha256(GENESIS_SEED).hexdigest()


def canonical_json(obj):
    """Serialize an object deterministically for hashing and storage."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True)


def sha256_text(text):
    """Hex digest of a text value encoded as UTF-8."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def input_digest(records):
    """Digest binding a checkpoint to one exact input list."""
    return sha256_text(canonical_json(records))


def chain_step(chain, trip):
    """Advance the checkpoint hash chain by one processed trip."""
    payload = chain + str(trip.get("trip_id") or "")
    return sha256_text(payload)


def chain_over(trips):
    """Fold the hash chain over a sequence of processed trips."""
    chain = GENESIS
    for trip in trips:
        chain = chain_step(chain, trip)
    return chain


def checksum_trips(trips):
    """Checksum over a trip collection for the rollback manifest."""
    return sha256_text(canonical_json(list(trips)))


def sorted_trips(trips):
    """Trips with an id, ordered by id, for manifests and reports."""
    usable = [t for t in trips if isinstance(t, dict) and t.get("trip_id")]
    return sorted(usable, key=lambda entry: entry["trip_id"])
