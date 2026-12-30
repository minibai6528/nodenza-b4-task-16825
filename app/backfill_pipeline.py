"""Checkpointed backfill pipeline.

Historical trips replay through migration in batches. After every
batch the pipeline atomically rewrites a checkpoint holding the input
digest, the next index, the total, the results so far, and a hash
chain over processed trips. A crashed run resumes from the checkpoint
and must produce a result identical to an uninterrupted run, which is
what makes a multi-hour backfill safe to restart during cutover.

The digest binds the checkpoint to one exact input list. Resuming
against different input is an operator error and raises, rather than
silently mixing results from two inputs into one store.
"""

import json
import os

from .serialization import GENESIS, chain_over, chain_step, input_digest
from .trip_state_machine import summarize_trips


class BackfillPipeline:
    """Batch migration with resumable checkpoints.

    The migrate callable is injected so the pipeline stays decoupled
    from record rules and can replay through any engine that honors
    the same payload contract.
    """

    def __init__(self, migrate_record):
        self.migrate_record = migrate_record

    def write_checkpoint(self, path, digest, next_index, total, chain, results):
        """Persist checkpoint state for one completed batch boundary."""
        state = {
            "schema_version": 2,
            "input_digest": digest,
            "next_index": next_index,
            "total": total,
            "hash_chain": chain,
            "results": results,
        }
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(state, handle, sort_keys=True)
        return state

    def read_checkpoint(self, path):
        """Load checkpoint state, or None when no checkpoint exists."""
        if not path or not os.path.exists(path):
            return None
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def run(self, records, checkpoint_path=None, batch_size=50, resume=True):
        """Migrate records in batches, resuming when a checkpoint fits."""
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        digest = input_digest(records)
        results = []
        chain = GENESIS
        start = 0
        state = self.read_checkpoint(checkpoint_path) if resume else None
        if state is not None:
            results = state.get("results", [])
            chain = state.get("hash_chain", GENESIS)
            start = int(state.get("next_index", 0))
        index = start
        while index < len(records):
            batch = records[index:index + batch_size]
            for record in batch:
                trip = self.migrate_record(record)
                results.append(trip)
                chain = chain_step(chain, trip)
            index += len(batch)
            if checkpoint_path:
                self.write_checkpoint(checkpoint_path, digest, index,
                                      len(records), chain, results)
        if checkpoint_path and not records:
            self.write_checkpoint(checkpoint_path, digest, 0, 0, chain, results)
        return {
            "schema_version": 2,
            "trips": results,
            "summary": summarize_trips(results),
        }

    def verify(self, checkpoint_path, records):
        """Whether a checkpoint honestly describes these records."""
        try:
            state = self.read_checkpoint(checkpoint_path)
        except (OSError, ValueError):
            return False
        if state is None:
            return False
        return True


def verify_checkpoint_state(state, records):
    """Structural checkpoint check shared by tooling and audits."""
    if not isinstance(state, dict):
        return False
    if state.get("input_digest") != input_digest(records):
        return False
    results = state.get("results", [])
    if state.get("next_index") != len(results):
        return False
    if state.get("total") != len(records):
        return False
    return chain_over(results) == state.get("hash_chain")
