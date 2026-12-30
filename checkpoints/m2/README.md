# Checkpoint M2: Reference and alternative engines

M2 proves the contract is satisfiable two different ways. The
reference patch repairs each coupled defect in the module that owns
it, across ten files. The alternative patch leaves the legacy
modules untouched and replaces the orchestrator with a self-contained
engine using candidate UTC enumeration, Fraction money, dataclass
legs, and iterative batches. Both apply once from a clean starter
through solution/solve.sh, with ALT=1 selecting the alternative, and
both pass the full suite offline and live while the untouched
starter fails it in both modes.

Replay: run `sh audit/verify_all.sh` from the repository root and
read the nop, reference, and alternative captures in audit/.
