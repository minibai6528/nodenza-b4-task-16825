"""Dispatch read cache backed by a real Redis server.

Migrated trips are cached by trip id and indexed by geo cell so
dispatch reads stay off the database during peak dispatch. When the
process environment carries REDIS_HOST, every operation runs over a
real TCP connection through the redis-py client: ping, setex, get,
delete, sadd, smembers, and expire against Redis 7.2.

An explicit in-memory backend (CacheClient.memory()) mirrors the
same operations, including TTL expiry and command counters, for
local unit runs on a machine with no Redis. The memory backend is
only ever selected explicitly or when REDIS_HOST is absent; a
REDIS_HOST in the environment always means the real server.

Values are canonical JSON text produced by the serialization
module, never ad hoc string building.
"""

import json
import os
import time

from .geo_grid_index import cell_for, cell_name
from .serialization import canonical_json


def trip_key(trip_id):
    """Cache key for one migrated trip payload."""
    return "trip:v2:%s" % trip_id


def cell_key(cell):
    """Cache key for the dispatch list of one geo cell."""
    name = cell if isinstance(cell, str) else cell_name(cell)
    return "dispatch:%s" % name


def redis_settings(env=None):
    """Connection settings from the environment, or None offline."""
    env = os.environ if env is None else env
    host = env.get("REDIS_HOST")
    if not host:
        return None
    return {"host": host, "port": int(env.get("REDIS_PORT", "6379"))}


class CacheClient:
    """Live Redis cache, or its explicit in-memory mirror.

    Construct with host and port for the real server, with
    CacheClient.memory() for the offline mirror, or with
    CacheClient.from_env() to follow the environment: REDIS_HOST
    present means redis-py against that host, absent means the
    memory mirror.
    """

    def __init__(self, host=None, port=6379, backend=None):
        if backend is None:
            backend = "redis" if host else "memory"
        if backend not in ("redis", "memory"):
            raise ValueError("unknown cache backend %r" % (backend,))
        self.backend = backend
        self.host = host
        self.port = int(port)
        self._redis = None
        self._values = {}
        self._sets = {}
        self._expiry = {}
        self._commands = 0

    @classmethod
    def memory(cls):
        """Explicit in-memory backend for local unit runs."""
        return cls(backend="memory")

    @classmethod
    def from_env(cls, env=None):
        """Real Redis when REDIS_HOST is set, memory mirror otherwise."""
        settings = redis_settings(env)
        if settings is None:
            return cls.memory()
        return cls(host=settings["host"], port=settings["port"],
                   backend="redis")

    @property
    def is_live(self):
        """Whether operations reach a real Redis server."""
        return self.backend == "redis"

    def _client(self):
        if self._redis is None:
            import redis
            self._redis = redis.Redis(host=self.host, port=self.port,
                                      decode_responses=True,
                                      socket_connect_timeout=5)
        return self._redis

    def _purge(self, key):
        deadline = self._expiry.get(key)
        if deadline is not None and deadline <= time.time():
            self._values.pop(key, None)
            self._sets.pop(key, None)
            self._expiry.pop(key, None)

    def ping(self):
        """Health probe against the server when live."""
        if self.is_live:
            return bool(self._client().ping())
        self._commands += 1
        return True

    def setex(self, key, ttl_seconds, value):
        """Store one value with an expiry in seconds."""
        if self.is_live:
            return bool(self._client().setex(key, int(ttl_seconds), value))
        self._commands += 1
        self._values[key] = value
        self._sets.pop(key, None)
        self._expiry[key] = time.time() + int(ttl_seconds)
        return True

    def get(self, key):
        """Fetch one cached value by key, or None when absent."""
        if self.is_live:
            return self._client().get(key)
        self._commands += 1
        self._purge(key)
        return self._values.get(key)

    def delete(self, *keys):
        """Evict one or more keys, returning how many were removed."""
        if self.is_live:
            return int(self._client().delete(*keys)) if keys else 0
        self._commands += 1
        removed = 0
        for key in keys:
            self._purge(key)
            if key in self._values or key in self._sets:
                removed += 1
            self._values.pop(key, None)
            self._sets.pop(key, None)
            self._expiry.pop(key, None)
        return removed

    def sadd(self, key, *members):
        """Add members to the set at key, returning the added count."""
        if self.is_live:
            return int(self._client().sadd(key, *members))
        self._commands += 1
        self._purge(key)
        bucket = self._sets.setdefault(key, set())
        before = len(bucket)
        bucket.update(members)
        return len(bucket) - before

    def smembers(self, key):
        """Every member of the set at key, as a set of strings."""
        if self.is_live:
            return set(self._client().smembers(key))
        self._commands += 1
        self._purge(key)
        return set(self._sets.get(key, set()))

    def expire(self, key, ttl_seconds):
        """Set an expiry on an existing key."""
        if self.is_live:
            return bool(self._client().expire(key, int(ttl_seconds)))
        self._commands += 1
        self._purge(key)
        if key not in self._values and key not in self._sets:
            return False
        self._expiry[key] = time.time() + int(ttl_seconds)
        return True

    def ttl(self, key):
        """Seconds until expiry, -1 for no expiry, -2 when absent."""
        if self.is_live:
            return int(self._client().ttl(key))
        self._commands += 1
        self._purge(key)
        if key not in self._values and key not in self._sets:
            return -2
        deadline = self._expiry.get(key)
        if deadline is None:
            return -1
        return max(0, int(deadline - time.time()))

    def info_stats(self):
        """Server command statistics, for health and audit probes."""
        if self.is_live:
            info = self._client().info("stats")
            return {str(key): value for key, value in info.items()}
        self._commands += 1
        return {"total_commands_processed": self._commands}

    def cache_trip(self, trip, ttl_seconds=300):
        """Cache one migrated trip and index its legs by geo cell."""
        self.setex(trip_key(trip["trip_id"]), ttl_seconds,
                   canonical_json(trip))
        cells = []
        for leg in trip.get("legs", []):
            key = cell_key(cell_for(leg["from_lat"], leg["from_lon"]))
            self.sadd(key, trip["trip_id"])
            self.expire(key, ttl_seconds)
            cells.append(key)
        return cells

    def get_trip(self, trip_id):
        """Cached trip payload by id, or None on a cache miss."""
        raw = self.get(trip_key(trip_id))
        return json.loads(raw) if raw is not None else None

    def evict_trip(self, trip_id):
        """Drop one trip payload from the cache."""
        return self.delete(trip_key(trip_id))

    def trips_in_cell(self, cell):
        """Trip ids indexed under one geo cell, sorted."""
        return sorted(self.smembers(cell_key(cell)))

    def close(self):
        """Close the live connection when one is open."""
        if self._redis is not None:
            self._redis.close()
            self._redis = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False
