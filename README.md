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
repositories own persistence on the SQL store with a Redis
cache-aside read path, the dual write router keeps both stores in
step, the backfill pipeline replays history in checkpointed batches,
the parity checker proves the stores agree, the cache client talks
to a real Redis through redis-py, the SQL store owns Postgres DDL,
parameterized statements, and the live pg8000 connection, and the
HTTP service serves the route table on a real TCP port.
`app/migrate.py` orchestrates all 17 modules, with zero orphans,
behind one public API and the seed-db, migrate-db, serve, health,
and migrate-file subcommands.

## Layout

| Path | Contents |
| --- | --- |
| task.yaml | Harbor task metadata |
| instruction.md | the contract the solver implements |
| fixtures/sample_records.json | deterministic sample v1 records |
| app/ | starter business modules, orchestrator, seed data |
| db/init/ | single-source Postgres schemas and seed, mounted on first start |
| requirements.lock | pinned pg8000 and redis drivers |
| tests/ | behavior, platform, and live integration verifier, 61 tests |
| solution/ | solve script plus reference and alternative patches |
| audit/ | mutant and negative control runners, reports, checksums |
| milestones/ | milestone DAG; the host trial writes its trace here |
| checkpoints/ | per-milestone state, notes, and verify.sh scripts |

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
ten modules. The alternative leaves the legacy modules untouched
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
negative controls, mutants, milestone replay, the container
manifest check with zero orphan modules, the SPDX and compliance
scans, and checksum verification:

    sh audit/verify_all.sh

## Verify in containers

The application image installs the pinned drivers from
requirements.lock and packages only requirements.lock, the starter
app tree, db/init, fixtures, and instruction.md, on a pinned Python
base. Compose runs Postgres 16.4 and Redis 7.2 with the partitioned
schemas and seed rows applied on first start, an api service serving
the HTTP routes against both backends, a solve service mounting only
the app tree, and a verify service mounting app and tests read-only
with REQUIRE_LIVE_INFRA=1. All five services share the internal
migration-net bridge: real TCP between containers, no outside
network, and tests, solution, checkpoints, and audit stay invisible
to a solver process.

    docker compose run --rm verify
    docker compose up -d db cache api

Local audit numbers in this repository were produced in a sandbox
without a Docker daemon, so no container build timing is claimed.
The live integration suite was exercised locally against real
Postgres 16 and Redis servers with the pinned drivers; the Compose
stack is the containerized reproduction of the same wiring.

## Data and licensing

All records are synthetic and deterministic. There is no personal
data and no credential. The only third-party Python dependencies
are the pinned permissive drivers pg8000 and redis-py. The
repository is MIT licensed with an explicit AI training, evaluation,
and modification grant. Container components and their licenses are
inventoried in LICENSE_AND_PROVENANCE.md, with zero copyleft
components in the runtime path.
