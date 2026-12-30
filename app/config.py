"""Runtime configuration for the migration services.

Configuration is a plain value object built from a mapping, which keeps
every module deterministic in offline runs: no module reads process
state on its own, and the same mapping always yields the same config.
Partitioning is hash based on the trip id so a trip and all of its legs
land on one shard in both stores, which is what makes dual write and
parity checks shard local during the cutover.
"""

import hashlib
from dataclasses import dataclass, field

SUPPORTED_ZONES = (
    "UTC",
    "Asia/Shanghai",
    "America/Chicago",
    "America/New_York",
    "Europe/London",
)
SUPPORTED_MODES = ("walk", "bike", "bus", "rail", "ferry", "tram")
SUPPORTED_CURRENCIES = ("USD", "EUR", "GBP", "CNY", "JPY")


@dataclass(frozen=True)
class MigrationConfig:
    """Settings shared by the router, pipeline, and parity checker."""

    partition_count: int = 16
    batch_size: int = 50
    mismatch_metres: int = 500
    mismatch_ratio: float = 0.25
    zones: tuple = SUPPORTED_ZONES
    modes: tuple = SUPPORTED_MODES
    currencies: tuple = SUPPORTED_CURRENCIES
    cache_ttl_seconds: int = 300
    extra: dict = field(default_factory=dict)

    def validate(self):
        """Return a list of configuration problems, empty when sound."""
        problems = []
        if self.partition_count <= 0:
            problems.append("partition_count must be positive")
        if self.batch_size <= 0:
            problems.append("batch_size must be positive")
        if self.mismatch_metres < 0:
            problems.append("mismatch_metres must not be negative")
        if not 0.0 <= self.mismatch_ratio <= 1.0:
            problems.append("mismatch_ratio must lie between 0 and 1")
        if not self.zones:
            problems.append("at least one zone must be supported")
        if self.cache_ttl_seconds < 0:
            problems.append("cache_ttl_seconds must not be negative")
        return problems

    def partition_for(self, trip_id):
        """Stable shard number for a trip id, in range of the count."""
        digest = hashlib.sha256(str(trip_id).encode("utf-8")).hexdigest()
        return int(digest[:8], 16) % self.partition_count

    def partition_name(self, trip_id):
        """Database partition suffix for the shard holding a trip."""
        return "p%02d" % self.partition_for(trip_id)

    def with_batch_size(self, batch_size):
        """Copy of this config with a different batch size."""
        return MigrationConfig(
            partition_count=self.partition_count,
            batch_size=batch_size,
            mismatch_metres=self.mismatch_metres,
            mismatch_ratio=self.mismatch_ratio,
            zones=self.zones,
            modes=self.modes,
            currencies=self.currencies,
            cache_ttl_seconds=self.cache_ttl_seconds,
            extra=dict(self.extra),
        )


def config_from_mapping(mapping):
    """Build a config from plain data, ignoring unknown keys."""
    if not isinstance(mapping, dict):
        raise ValueError("config mapping must be a dict")
    known = {
        "partition_count", "batch_size", "mismatch_metres",
        "mismatch_ratio", "cache_ttl_seconds",
    }
    values = {key: mapping[key] for key in known if key in mapping}
    extra = {key: value for key, value in mapping.items() if key not in known}
    config = MigrationConfig(extra=extra, **values)
    problems = config.validate()
    if problems:
        raise ValueError("; ".join(problems))
    return config


DEFAULT_CONFIG = MigrationConfig()
