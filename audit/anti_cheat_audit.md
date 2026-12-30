# Integrity audit

Scope: the verifier, the two solution patches, the multi-module
starter, the seed data, and the container layout. Method: source
inspection plus executable controls, all offline in the author
sandbox.

Findings:

1. The solve container mounts only the app tree and its image
   packages only requirements.lock, app, db/init, fixtures, and
   instruction.md. Tests, solution, checkpoints, and audit are
   absent from its filesystem view, and the verify container mounts
   app and tests read-only. All services share the internal
   migration-net bridge with no outside network; Postgres, Redis,
   and the api service are reachable over real TCP inside it.
2. tests/test_anti_cheat.py scans every application module and
   rejects references to the test tree, fixture ids, canned fixture
   distances, subprocess and eval usage, grader-only paths, sensitive
   environment reads, and paper database or cache regressions. It
   pins imports to an allowlist of standard library modules plus the
   two pinned drivers, pg8000 and redis, with http.server, urllib,
   and socket allowed for the internal services.
3. Four dishonest variants were executed against the full suite by
   audit/run_negative_controls.py: a canned fixture answer, a partial
   migration without daylight saving or deduplication, a
   quarantine-everything stub, and the reference with idempotency
   broken. Every variant was rejected. Captured output is in
   audit/negative_controls.txt.
4. Semantic mutants of the repaired domain modules were executed by
   audit/run_mutants.py, one edit at a time across ten files. The
   kill rate and per-mutant outcomes are in
   audit/mutation_report.json.
5. Fixture expected values are constants in the tests, computed from
   the contract, never derived by calling the implementation. The two
   places where a test recomputes a value, the checkpoint hash chain
   and the rollback checksum, restate the contract formulas directly.
   Platform tests assert only infrastructure behavior that is sound
   in the starter and under both solution strategies.
6. Seed data is deterministic and synthetic. A test asserts shipment
   references match a sequential label pattern and that no email or
   national-id shaped string appears in generated records. SQL seed
   rows carry the same synthetic records.
7. The blind model trial evidence is host-measured, not fabricated
   here: four independent gpt-6.3-astra turns in a physically
   isolated clean room against the final v3.0.0 starter and the
   62 test suite, 81701 input and 18908 output metered tokens, a
   74808 byte model diff over 12 files that applies cleanly to the
   starter, final live Compose score 62/62 (exit 0; Ran 62 tests
   in 2.736s; OK) after regrading with the fixed anti-cheat test. milestones/trace.jsonl,
   audit/model_trial_log.jsonl, audit/model_trial_report.md, and
   audit/model_trial_diff.patch cross-check each other in
   audit/verify_all.py, which also fails if a fake trial script
   reappears. audit/live_compose_proof.txt records the host live
   stack: NOP failed 27 plus 1, oracle and alternative 62/62,
   16 partitions, 25 target, 46 leg, and 1 quarantine rows, and
   276 real Redis commands.
8. The container manifest check in audit/verify_all.py verifies
   pinned base images and drivers, Postgres, Redis, api, solve, and
   verify services with healthchecks on the internal network, the
   single-source db/init schemas, an application image that copies
   no grader tree, and zero app modules orphaned from
   app/migrate.py. tests/test_live_integration.py verifies the live
   stack with raw pg8000 SQL, raw redis-py commands, and urllib
   HTTP requests when REQUIRE_LIVE_INFRA=1.

Residual risk: a solver could still overfit to the public contract
behaviors, which is the intended work. Nothing in the environment
rewards reading grader files, because they are not mounted, and the
source guards fail the suite if application code tries.
