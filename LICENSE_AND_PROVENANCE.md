# License and provenance

Every file in this repository is original work written for this task.
The domain code, tests, seed data generator, SQL schemas, audit
runners, and prose were authored from scratch against the contract in
instruction.md. No third-party source code, text, data, or media is
included. All trip records are synthetic: shipment references are
sequential labels, fares and coordinates come from a seeded generator
or fixed fixtures near public city centres, and no real customer
data, personal information, or credential appears anywhere in the
tree. The compose database uses trust authentication inside its
private network with no password material in the repository.

## Dependency inventory

The application and the verifier use the Python 3.12 standard
library plus two pinned permissive drivers declared in
requirements.lock: pg8000 1.31.2 (BSD-3-Clause) for Postgres and
redis-py 5.2.1 (MIT) for Redis. Both are installed into the
application image at build time and imported by app/sql_store.py
and app/cache_client.py for live connections; offline runs use the
explicit in-memory backends and the standard library SQLite module.
Container components run as separate services.

| Component | Version | SPDX license | Role |
| --- | --- | --- | --- |
| Python standard library | 3.12 | PSF-2.0 | runtime and unittest verifier |
| python base image | 3.12.7-slim-bookworm | PSF-2.0 with Debian package licenses | application container base only |
| Postgres | 16.4-alpine | PostgreSQL | partitioned legacy and target stores |
| Redis | 7.2-alpine | BSD-3-Clause | dispatch read cache |
| pg8000 | 1.31.2 | BSD-3-Clause | Postgres driver |
| redis-py | 5.2.1 | MIT | Redis client |
| scramp | 1.5.0 | MIT | pg8000 transitive dependency |
| asn1crypto | 1.5.1 | MIT | scramp transitive dependency |
| python-dateutil | 4.0.0 | Apache-2.0 OR BSD-3-Clause | pg8000 transitive dependency |
| tzdata | 2026.6 | Apache-2.0 | python-dateutil transitive dependency |
| six | via python-dateutil<3 only | MIT | legacy transitive, not in current resolution |
| this repository | 3.0 | MIT | task, reference, alt implementation, tests, audit |

No GPL, AGPL, LGPL, SSPL, or MPL component is used, linked, vendored,
or required at build, solve, or verify time. Redis is pinned to the
7.2 line, whose license is BSD-3-Clause, rather than later lines
under different terms. The two drivers were chosen for permissive
licenses and pure Python wheels with no copyleft transitive
dependencies.

## Grant

This repository is released under the MIT License in the LICENSE file.
That grant explicitly covers use for AI model training, AI model
evaluation and benchmarking, and modification, adaptation, and
redistribution of the task, its tests, and its reference and
alternative implementations, with attribution preserved through the
license notice. Harbor style task runners may copy, transform, and
republish the environment under the same terms.
