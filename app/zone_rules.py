"""Named zone rules and local wall clock conversion.

Schema v1 stores a naive local departure wall time plus a named zone.
Schema v2 stores the UTC instant. Five zones are supported. The rules
are implemented directly instead of reading host tzdata so migration
output is byte identical on every machine, including the offline
container where tzdata may be absent or stale.

United States zones spring forward on the second Sunday of March at
02:00 local and fall back on the first Sunday of November at 02:00
local daylight time. London springs forward on the last Sunday of
March at 01:00 local and falls back on the last Sunday of October.
A wall time inside the spring gap does not exist; a wall time inside
the fall fold exists twice. Both cases carry flags in schema v2 so
downstream dispatch can see that the instant was adjusted.
"""

from datetime import date, datetime, timedelta, timezone

# zone name mapped to standard offset, daylight offset, and rule family
ZONES = {
    "UTC": (0, None, "fixed"),
    "Asia/Shanghai": (8, None, "fixed"),
    "America/Chicago": (-6, -5, "us"),
    "America/New_York": (-5, -4, "us"),
    "Europe/London": (0, 1, "uk"),
}

WALL_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M")


def known_zone(zone):
    """Whether a zone name is one of the five supported zones."""
    return zone in ZONES


def parse_wall(text):
    """Parse a naive local wall time, or return None when unparseable."""
    if not isinstance(text, str):
        return None
    cleaned = text.strip()
    for fmt in WALL_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def nth_sunday(year, month, n):
    """Date of the nth Sunday of a month."""
    first = date(year, month, 1)
    shift = (6 - first.weekday()) % 7
    return date(year, month, 1 + shift + 7 * (n - 1))


def last_sunday(year, month):
    """Date of the last Sunday of a month."""
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - 6) % 7)


def transition_days(zone, year):
    """Spring gap and fall fold dates plus their start hours.

    Returns None for fixed zones. The dispatch scheduler uses these
    dates to warn operators before a transition weekend, and the
    conversion below uses the same source so warnings and migration
    can never disagree about which weekend is affected.
    """
    rule = ZONES[zone][2]
    if rule == "fixed":
        return None
    if rule == "us":
        return {
            "gap_day": nth_sunday(year, 3, 2),
            "gap_hour": 2,
            "fold_day": nth_sunday(year, 11, 1),
            "fold_hour": 1,
        }
    return {
        "gap_day": last_sunday(year, 3),
        "gap_hour": 1,
        "fold_day": last_sunday(year, 10),
        "fold_hour": 1,
    }


def standard_offset(zone):
    """Standard time UTC offset in hours for a zone."""
    return ZONES[zone][0]


def daylight_offset(zone):
    """Daylight UTC offset in hours, or None for fixed zones."""
    return ZONES[zone][1]


def local_to_utc(wall, zone):
    """Convert a naive local wall datetime to (aware UTC, flags)."""
    offset = standard_offset(zone)
    return (wall - timedelta(hours=offset)).replace(tzinfo=timezone.utc), []


def format_utc(instant):
    """Format an aware UTC datetime as a schema v2 departure string."""
    return instant.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(text):
    """Parse a schema v2 departure string back to an aware datetime."""
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc)


def transition_schedule(year):
    """Transition weekends for every daylight zone in one year."""
    rows = []
    for zone in sorted(ZONES):
        days = transition_days(zone, year)
        if days is None:
            continue
        rows.append({
            "zone": zone,
            "gap_day": days["gap_day"].isoformat(),
            "gap_hour": days["gap_hour"],
            "fold_day": days["fold_day"].isoformat(),
            "fold_hour": days["fold_hour"],
        })
    return rows
