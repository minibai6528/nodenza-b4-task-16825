# Checkpoint M3: Batch safety and reconciliation

M3 covers the operational half of a large migration: checkpoint input digest and hash chain, crash resume equality, tamper detection, dual-write reconciliation buckets, and the rollback manifest checksum.

Replay: run `sh audit/verify_all.sh` from the repository root. The milestone replay step validates the DAG shape, confirms this checkpoint directory exists, and re-checks the acceptance evidence named in milestones/DAG.json.
