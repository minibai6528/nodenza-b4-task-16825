# Solution patches

Two independent implementations of the instruction.md contract live
here as patches against the starter stub in app/migrate.py.

| Patch | Engine | Apply command |
| --- | --- | --- |
| reference.patch | wall clock classification, Decimal money, iterative batches | sh solution/solve.sh |
| alt_impl.patch | candidate UTC enumeration, Fraction money, dataclass legs, recursive batches | git apply solution/alt_impl.patch |

Apply at most one patch to a clean tree. The solve script is idempotent
and reports when the reference is already applied. Both patches pass
the full 37 test verifier suite, and the untouched stub fails it. The
captured runs are in audit/oracle_result.txt and
audit/alt_impl_result.txt, with the baseline failure in
audit/nop_result.txt.
