# Checkpoint M3: Batch safety and reconciliation

M3 covers the cutover safety properties: checkpointed batches resume
to a result identical to an uninterrupted run, a digest mismatch
raises instead of mixing inputs, checkpoint tampering is detected by
recomputing the hash chain, reconciliation buckets matched, missing,
extra, fare mismatch, and distance mismatch trips, and the rollback
manifest checksum covers trips sorted by id.

Replay: run `sh audit/verify_all.sh` from the repository root. The
batch and reconcile suites run inside every nop, reference, and
alternative capture, and milestone replay validates this checkpoint.
