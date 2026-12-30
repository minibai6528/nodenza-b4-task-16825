# Checkpoint M1: Contract, fixtures, and starter engineering

M1 pins the oracle before repair and builds the starter as a real
multi-module legacy system. Fixture arithmetic was checked
independently: one degree on the equator at radius 6371008.8 metres
is the pinned haversine fixture, the 2026 Chicago gap and London fold
dates fall on Sundays, and bankers rounding cases sit on exact
halves. The starter modules carry coupled defects in spatial math,
zone conversion, money, lifecycle payloads, dual write ordering,
checkpointing, and parity, while routing, grid bucketing,
repositories, cache encoding, SQL shapes, and service routes are
sound infrastructure covered by platform tests.

Replay: run `sh audit/verify_all.sh` from the repository root. The
milestone replay step validates the DAG shape, confirms this
checkpoint directory exists, and re-checks the acceptance evidence
named in milestones/DAG.json. The container manifest step verifies
pinned Postgres and Redis services, partitioned schema files, seed
rows, and an application image that packages only app and fixtures.
