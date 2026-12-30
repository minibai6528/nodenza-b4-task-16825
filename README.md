# Legacy trip store migration, schema v1 to v2

A Harbor task in the maps and travel domain, built test-first. The
verifier proves concrete acceptance behaviors offline with fixed
synthetic fixtures: microdegree coordinates become decimal degrees,
haversine distance is canonical, five named zones resolve daylight
saving gaps and folds by explicit rule, fares become integer minor
units with per-currency exponents and round half to even, invalid
trips quarantine with sorted reasons, duplicates collapse, v2 records
pass through idempotently, batch migration checkpoints and resumes
exactly, dual-write reconciliation buckets every discrepancy, and the
rollback manifest carries a canonical checksum.

## Starter engineering

The starter is a working multi-module legacy system with real
coupling defects, sized like the service it models. The road graph
and geo grid index own spatial data and partition bands, zone rules
own wall clock conversion, the fare ledger owns money, the trip state
machine owns lifecycle and payload assembly, legacy and target
repositories own persistence with optional SQLite backing, the dual
write router keeps both stores in step, the backfill pipeline replays
history in checkpointed batches, the parity checker proves the stores
agree, cache encoding models the dispatch read cache wire format, the
SQL store owns Postgres DDL and parameterized statements, and the
service handlers expose the route table as pure functions.
`app/migrate.py` orchestrates them behind one public API.

## Layout

| Path | Contents |
| --- | --- |
| task.yaml | Harbor task metadata |
| instruction.md | the contract the solver implements |
| fixtures/instruction.md | copy packaged into the application image |
| app/ | starter business modules, orchestrator, seed data |
| db/migrations/ | Postgres legacy and target schemas, partitioned |
| db/seed.sql | deterministic synthetic seed rows |
| db/init/ | first-start init copies mounted into the database |
| tests/ | behavior and platform verifier, 55 tests, unittest |
| solution/ | solve script plus reference and alternative patches |
| audit/ | mutant and negative control runners, reports, checksums |
| milestones/ | milestone DAG and execution trace |
| checkpoints/ | per-milestone checkpoint state and replay notes |

## Patch states and reproducibility

The repository ships in the nop state. Each row below is a state a
reviewer can reproduce from a clean clone, and the audit outputs in
audit/ were captured from exactly these states in a local sandbox.

| State | How to reach it | Expected verifier result |
| --- | --- | --- |
| nop baseline | clean clone, no patch | suite fails, see audit/nop_result.txt |
| reference | sh solution/solve.sh | suite passes, see audit/oracle_result.txt |
| alternative | ALT=1 bash solution/solve.sh | suite passes, see audit/alt_impl_result.txt |
| invalid variants | python3 audit/run_negative_controls.py | all rejected, see audit/negative_controls.txt |
| mutants | python3 audit/run_mutants.py | kill report in audit/mutation_report.json |

The reference and the alternative are genuinely different strategies.
The reference repairs each coupled defect where it lives across
eleven modules. The alternative leaves the legacy modules untouched
and replaces the orchestrator with a self-contained engine that
enumerates candidate UTC instants per offset, parses money as exact
fractions, moves legs through frozen dataclasses, and recurses over
batches. Both satisfy the same fixtures.

## Verify locally, no Docker needed

Run the suite against the starter, then apply a patch and run again:

    python3 -m unittest discover -s tests -t .
    sh solution/solve.sh
    python3 -m unittest discover -s tests -t .

Or run the full audit, which exercises nop, reference, alternative,
negative controls, mutants, milestone replay, the model trial record,
the container manifest check, the SPDX and compliance scans, and
checksum verification:

    sh audit/verify_all.sh

## Verify in containers

The application image packages only the starter app tree and
fixtures/instruction.md, on a pinned Python base. Compose adds
Postgres 16.4 and Redis 7.2 services with the partitioned schemas and
seed rows applied on first start, plus a migrate service wired to
both. The solve service mounts only the app tree with no network, so
a solver process cannot see tests, solution, checkpoints, or audit.
The verify service mounts app and tests read-only with no network.

    docker compose run --rm verify
    docker compose up -d db cache

Local audit numbers in this repository were produced in an offline
sandbox without a Docker daemon, so no container build timing is
claimed. The Dockerfile and compose file are provided for
containerized reproduction and install nothing beyond pinned base
images.

## Data and licensing

All records are synthetic and deterministic. There is no personal
data, no credential, and no third-party Python dependency. The
repository is MIT licensed with an explicit AI training, evaluation,
and modification grant. Container components and their licenses are
inventoried in LICENSE_AND_PROVENANCE.md, with zero copyleft
components in the runtime path.
