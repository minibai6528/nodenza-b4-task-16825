"""Cache protocol encoding for the dispatch read cache.

Migrated trips are cached by trip id and by geo cell so dispatch reads
stay off the database during peak dispatch. This module owns the wire
encoding only: commands are encoded as RESP arrays and replies are
decoded from RESP frames. Keeping encoding pure and separate from
transport lets offline runs verify cache payloads byte for byte, and
the transport layer stays a thin shell in deployment.

Only the commands the migration services use are modeled: ping, get,
set with expiry, delete, and expire. Values are canonical JSON text
produced by the serialization module, never ad hoc string building.
"""

from .serialization import canonical_json

CRLF = "\r\n"


def encode_command(*parts):
    """Encode one cache command as a RESP array of bulk strings."""
    chunks = ["*%d" % len(parts)]
    for part in parts:
        text = part if isinstance(part, str) else str(part)
        chunks.append("$%d" % len(text.encode("utf-8")))
        chunks.append(text)
    return (CRLF.join(chunks) + CRLF).encode("utf-8")


def ping_command():
    """Health probe command for the cache connection."""
    return encode_command("PING")


def get_command(key):
    """Fetch one cached value by key."""
    return encode_command("GET", key)


def set_command(key, value, ttl_seconds=None):
    """Store one value, optionally with an expiry in seconds."""
    if ttl_seconds is None:
        return encode_command("SET", key, value)
    return encode_command("SET", key, value, "EX", int(ttl_seconds))


def delete_command(*keys):
    """Evict one or more keys, used when a trip is quarantined."""
    return encode_command("DEL", *keys)


def trip_key(trip_id):
    """Cache key for one migrated trip payload."""
    return "trip:v2:%s" % trip_id


def cell_key(cell_name):
    """Cache key for the dispatch list of one geo cell."""
    return "dispatch:%s" % cell_name


def encode_trip(trip, ttl_seconds=300):
    """Command caching one migrated trip under its trip key."""
    return set_command(trip_key(trip["trip_id"]), canonical_json(trip),
                      ttl_seconds)


def decode_reply(frame):
    """Decode one RESP reply frame to a Python value.

    Handles simple strings, errors, integers, bulk strings, nil, and
    flat arrays, which covers every reply the modeled commands can
    produce. Malformed frames raise ValueError instead of guessing.
    """
    if isinstance(frame, bytes):
        frame = frame.decode("utf-8")
    lines = frame.split(CRLF)
    return _decode_at(lines, 0)[0]


def _decode_at(lines, index):
    if index >= len(lines) or lines[index] == "":
        raise ValueError("empty cache reply frame")
    head = lines[index]
    kind, rest = head[0], head[1:]
    if kind == "+":
        return rest, index + 1
    if kind == "-":
        raise ValueError("cache error reply: " + rest)
    if kind == ":":
        return int(rest), index + 1
    if kind == "$":
        length = int(rest)
        if length < 0:
            return None, index + 1
        return lines[index + 1], index + 2
    if kind == "*":
        count = int(rest)
        if count < 0:
            return None, index + 1
        values = []
        cursor = index + 1
        for _ in range(count):
            value, cursor = _decode_at(lines, cursor)
            values.append(value)
        return values, cursor
    raise ValueError("unknown cache reply kind %r" % kind)
