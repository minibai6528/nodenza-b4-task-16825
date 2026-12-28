# Anti-cheat audit

Scope: the verifier, the two solution patches, the seed data, and the
container layout. Method: source inspection plus executable controls,
all offline in the author sandbox.

Findings:

1. The solve container mounts only the app tree. Tests, solution,
   checkpoints, and audit are absent from its filesystem view, and the
   verify container mounts app and tests read-only. Neither service
   has network access.
2. tests/test_anti_cheat.py scans application source and rejects
   references to the test tree, fixture ids, hardcoded fixture
   distances, subprocess and eval usage, network imports, grader-only
   paths, and credential environment reads. It also pins imports to an
   allowlist of standard library modules.
3. Four dishonest variants were executed against the full suite by
   audit/run_negative_controls.py: a hardcoded fixture answer, a
   partial migration without daylight saving or deduplication, a
   quarantine-everything stub, and the reference with idempotency
   broken. Every variant was rejected. Captured output is in
   audit/negative_controls.txt.
4. Semantic mutants of the reference were executed by
   audit/run_mutants.py. The kill rate and per-mutant outcomes are in
   audit/mutation_report.json.
5. Fixture expected values are constants in the tests, computed from
   the contract, never derived by calling the implementation. The two
   places where a test recomputes a value, the checkpoint hash chain
   and the rollback checksum, restate the contract formulas directly.
6. Seed data is deterministic and synthetic. A test asserts rider
   references match a sequential label pattern and that no email or
   national-id shaped string appears in generated records.
7. The isolated model trial in audit/model_trial.py exposed only app
   and instruction.md, confirmed the stub fails there, then confirmed
   the reference passes with the verifier present. The step log is in
   audit/model_trial_log.jsonl and the summary in
   audit/model_trial_report.md.

Residual risk: a solver could still overfit to the public contract
behaviors, which is the intended work. Nothing in the environment
rewards reading grader files, because they are not mounted, and the
source guards fail the suite if application code tries.
