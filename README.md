# Legacy trip store migration, schema v1 to v2

A Harbor task in the maps and travel domain, built test-first. The
verifier proves concrete acceptance behaviors offline with fixed
synthetic fixtures: microdegree coordinates become decimal degrees,
haversine distance is canonical, five named zones resolve daylight
saving gaps and folds by explicit rule, fares become integer minor
units with per-currency exponents and round half to even, invalid trips
quarantine with sorted reasons, duplicates collapse, v2 records pass
through idempotently, batch migration checkpoints and resumes exactly,
dual-write reconciliation buckets every discrepancy, and the rollback
manifest carries a canonical checksum.

## Layout

| Path | Contents |
| --- | --- |
| task.yaml | Harbor task metadata |
| instruction.md | the contract the solver implements |
| app/migrate.py | starter stub with the public signatures |
| app/seed_data.py | deterministic synthetic v1 records, seed 16825 |
| tests/ | behavior verifier, 37 tests, standard library unittest |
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
| alternative | git apply solution/alt_impl.patch | suite passes, see audit/alt_impl_result.txt |
| cheating variants | python3 audit/run_negative_controls.py | all rejected, see audit/negative_controls.txt |
| mutants | python3 audit/run_mutants.py | kill report in audit/mutation_report.json |

The reference and the alternative are genuinely different engines. The
reference classifies the wall clock against explicit daylight windows
and uses Decimal money. The alternative enumerates candidate UTC
instants per offset, keeps the candidates whose offset is in force,
parses money as exact fractions, moves legs through frozen dataclasses,
and recurses over batches. Both satisfy the same fixtures.

## Verify locally, no Docker needed

Run the suite against the stub, then apply a patch and run it again:

    python3 -m unittest discover -s tests -t .
    sh solution/solve.sh
    python3 -m unittest discover -s tests -t .

Or run the full audit, which exercises nop, reference, alternative,
negative controls, mutants, milestone replay, the model trial record,
the SPDX and compliance scans, and checksum verification:

    sh audit/verify_all.sh

## Verify in containers

The solve service mounts only the app tree, so a solver process cannot
see tests, solution, checkpoints, or audit. The verify service mounts
app and tests read-only. Neither service has network access.

    docker compose run --rm verify

Local audit numbers in this repository were produced in an offline
sandbox without a Docker daemon, so no container build timing is
claimed. The Dockerfile and compose file are provided for containerized
reproduction and install nothing beyond the Python 3.12 slim base.

## Data and licensing

All records are synthetic and deterministic. There is no personal data,
no credential, and no third-party dependency. The repository is MIT
licensed with an explicit AI training, evaluation, and modification
grant. See LICENSE_AND_PROVENANCE.md for the full SPDX inventory.
