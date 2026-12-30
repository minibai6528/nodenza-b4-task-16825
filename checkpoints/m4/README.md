# Checkpoint M4: Audit, integrity, and provenance

M4 is the evidence layer. Semantic mutants of the repaired modules
run the full suite one edit at a time with a kill rate gate of 88
percent over at least 30 mutants. Four dishonest variants must be
rejected. The host blind trial evidence is recorded in
milestones/trace.jsonl and audit/model_trial_* with metered tokens
and the model diff, cross-checked for consistency, alongside
audit/live_compose_proof.txt from the live Compose stack.
Compliance scanning inventories every component license
with zero copyleft, including the two pinned permissive drivers,
checks banned typography and sensitive shapes, and SHA256SUMS
covers every file in the tree.

Replay: run `sh audit/verify_all.sh` from the repository root and
read audit/mutation_report.json, audit/negative_controls.txt,
audit/compliance_scan.txt, and audit/spdx_inventory.json.
