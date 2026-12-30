# Solution patches

Two independent implementations of the instruction.md contract live
here as patches against the multi-module starter tree in app/.

| Patch | Engine | Apply command |
| --- | --- | --- |
| reference.patch | repairs the coupled defects in place across ten domain modules: zone rules classify the wall clock against explicit daylight windows, fare ledger uses Decimal money, road graph restores true haversine, pipeline restores digest and chain checks | sh solution/solve.sh |
| alt_impl.patch | replaces the orchestrator with a self-contained engine: candidate UTC enumeration, Fraction money, dataclass legs, iterative batches, domain modules untouched, same live platform subcommands | ALT=1 bash solution/solve.sh |

Apply at most one patch to a clean tree. The solve script is
idempotent for the selected strategy and refuses to stack one
strategy on top of the other. Both patches pass the full 62 test
verifier suite offline and live against Postgres, Redis, and the
HTTP API, and the untouched starter fails it in both modes. The captured
runs are in audit/oracle_result.txt and audit/alt_impl_result.txt,
with the baseline failure in audit/nop_result.txt.
