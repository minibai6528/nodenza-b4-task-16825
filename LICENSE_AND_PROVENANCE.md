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

The application and the verifier use only the Python 3.12 standard
library, so there are zero third-party Python runtime or test
dependencies to license. No database driver is imported: SQL
statements are parameterized strings in app/sql_store.py, cache wire
encoding is pure functions in app/cache_client.py, and offline
persistence uses the standard library SQLite module. Container
components run as separate services and are never linked into the
application.

| Component | Version | SPDX license | Role |
| --- | --- | --- | --- |
| Python standard library | 3.12 | PSF-2.0 | runtime and unittest verifier |
| python base image | 3.12.7-slim-bookworm | PSF-2.0 with Debian package licenses | application container base only |
| Postgres | 16.4-alpine | PostgreSQL | partitioned legacy and target stores |
| Redis | 7.2-alpine | BSD-3-Clause | dispatch read cache |
| this repository | 2.0 | MIT | task, reference, alt implementation, tests, audit |

No GPL, AGPL, LGPL, SSPL, or MPL component is used, linked, vendored,
or required at build, solve, or verify time. Redis is pinned to the
7.2 line, whose license is BSD-3-Clause, rather than later lines
under different terms. Packages sometimes pulled in by other stacks,
such as database drivers with copyleft adjacent transitive licenses,
are deliberately absent because the offline path needs no driver and
the deployment layer supplies its own permissively licensed client.

## Grant

This repository is released under the MIT License in the LICENSE file.
That grant explicitly covers use for AI model training, AI model
evaluation and benchmarking, and modification, adaptation, and
redistribution of the task, its tests, and its reference and
alternative implementations, with attribution preserved through the
license notice. Harbor style task runners may copy, transform, and
republish the environment under the same terms.
