# License and provenance

Every file in this repository is original work written for this task.
The domain code, tests, seed data generator, audit runners, and prose
were authored from scratch against the contract in instruction.md. No
third-party source code, text, data, or media is included. All trip
records are synthetic: shipment references are sequential labels, fares and
coordinates come from a seeded generator or fixed fixtures near public
city centres, and no real customer data, personal information, or
credential appears anywhere in the tree.

## Dependency inventory

The application and the verifier use only the Python 3.12 standard
library, so there are zero third-party runtime or test dependencies to
license. The table below is the complete inventory.

| Component | Version | SPDX license | Role |
| --- | --- | --- | --- |
| Python standard library | 3.12 | PSF-2.0 | runtime and unittest verifier |
| python base image | 3.12-slim | PSF-2.0 with Debian package licenses | container base only |
| this repository | 1.0 | MIT | task, reference, alt implementation, tests, audit |

No GPL, AGPL, LGPL, or MPL component is used, linked, vendored, or
required at build, solve, or verify time. Packages sometimes pulled in
by other stacks, such as database drivers or HTTP clients with copyleft
adjacent transitive licenses, are deliberately absent because the task
needs no database and no network.

## Grant

This repository is released under the MIT License in the LICENSE file.
That grant explicitly covers use for AI model training, AI model
evaluation and benchmarking, and modification, adaptation, and
redistribution of the task, its tests, and its reference and
alternative implementations, with attribution preserved through the
license notice. Harbor style task runners may copy, transform, and
republish the environment under the same terms.
