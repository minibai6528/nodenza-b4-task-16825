# Checkpoint M4: Audit, integrity, and provenance

M4 hardens the task itself: semantic mutants, invalid-variant negative controls, source level integrity guards, the isolated model trial record, SPDX inventory, and checksum verification over the whole tree.

Replay: run `sh audit/verify_all.sh` from the repository root. The milestone replay step validates the DAG shape, confirms this checkpoint directory exists, and re-checks the acceptance evidence named in milestones/DAG.json.
