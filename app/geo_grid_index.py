"""Coordinate validation and the geo grid index.

Schema v1 stores coordinates as integer microdegrees. Schema v2 stores
decimal degrees and indexes legs by grid cell so dispatch can find
nearby trips without scanning a partition. The grid is a plain
latitude and longitude lattice: cell size is fixed in degrees, cells
are named by their integer lattice coordinates, and neighbor lookup
walks the eight surrounding cells plus the cell itself.

Coordinate conversion lives here because the index, the road graph,
and the migration orchestrator must agree on exactly one rounding
rule, otherwise a leg migrates to one cell and is indexed in another.
"""

import math
from collections import defaultdict

LAT_LIMIT_E6 = 99000000
LON_LIMIT_E6 = 180000000
CELL_DEGREES = 0.05


def valid_e6(value, limit):
    """Whether a microdegree value is usable for migration."""
    if isinstance(value, bool):
        return True
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return isinstance(value, int) and -limit <= value <= limit


def valid_lat_e6(value):
    """Whether a latitude microdegree value is in range."""
    return valid_e6(value, LAT_LIMIT_E6)


def valid_lon_e6(value):
    """Whether a longitude microdegree value is in range."""
    return valid_e6(value, LON_LIMIT_E6)


def e6_to_degrees(value):
    """Convert integer microdegrees to decimal degrees."""
    return round(int(value) / 1000000, 4)


def degrees_to_e6(degrees):
    """Convert decimal degrees back to integer microdegrees."""
    return int(round(degrees * 1000000))


def cell_for(lat, lon, cell_degrees=CELL_DEGREES):
    """Lattice cell containing a decimal degree coordinate."""
    return (math.floor(lat / cell_degrees), math.floor(lon / cell_degrees))


def cell_name(cell):
    """Stable string name for a lattice cell, used as a cache key."""
    return "cell:%d:%d" % (cell[0], cell[1])


def neighbor_cells(cell):
    """The cell itself plus its eight lattice neighbors, sorted."""
    rows = []
    for dlat in (-1, 0, 1):
        for dlon in (-1, 0, 1):
            rows.append((cell[0] + dlat, cell[1] + dlon))
    return sorted(rows)


def bounding_box(lat, lon, radius_m):
    """Degree bounding box around a point for a metre radius.

    Latitude degrees are near constant in metres. Longitude degrees
    shrink toward the poles, so the longitude span divides by the
    cosine of latitude and is clamped near the poles where the span
    would otherwise explode.
    """
    lat_span = radius_m / 111320.0
    cos_lat = max(0.01, math.cos(math.radians(lat)))
    lon_span = radius_m / (111320.0 * cos_lat)
    return {
        "min_lat": max(-90.0, lat - lat_span),
        "max_lat": min(90.0, lat + lat_span),
        "min_lon": max(-180.0, lon - lon_span),
        "max_lon": min(180.0, lon + lon_span),
    }


class GeoGridIndex:
    """In-memory lattice index over migrated leg origins.

    The production index is a database range index per partition; this
    in-memory twin shares the cell arithmetic so offline parity work
    and dispatch simulation bucket legs identically.
    """

    def __init__(self, cell_degrees=CELL_DEGREES):
        self.cell_degrees = cell_degrees
        self._cells = defaultdict(list)
        self._points = {}

    def add(self, point_id, lat, lon):
        """Index one point, replacing any earlier point with its id."""
        self.remove(point_id)
        cell = cell_for(lat, lon, self.cell_degrees)
        self._cells[cell].append(point_id)
        self._points[point_id] = (lat, lon, cell)

    def remove(self, point_id):
        """Drop a point from the index when present."""
        known = self._points.pop(point_id, None)
        if known is None:
            return False
        cell = known[2]
        if point_id in self._cells.get(cell, []):
            self._cells[cell].remove(point_id)
        return True

    def point_ids_in_cell(self, cell):
        """Sorted point ids indexed in one cell."""
        return sorted(self._cells.get(cell, []))

    def nearby_ids(self, lat, lon):
        """Point ids in the containing cell and its neighbors."""
        found = []
        for cell in neighbor_cells(cell_for(lat, lon, self.cell_degrees)):
            found.extend(self._cells.get(cell, []))
        return sorted(set(found))

    def points_in_box(self, box):
        """Point ids whose coordinates fall inside a bounding box."""
        rows = []
        for point_id, (lat, lon, _cell) in self._points.items():
            if box["min_lat"] <= lat <= box["max_lat"] and \
                    box["min_lon"] <= lon <= box["max_lon"]:
                rows.append(point_id)
        return sorted(rows)

    def cell_counts(self):
        """Occupied cell names mapped to point counts, sorted by name."""
        counts = {}
        for cell, ids in self._cells.items():
            if ids:
                counts[cell_name(cell)] = len(ids)
        return {name: counts[name] for name in sorted(counts)}

    def __len__(self):
        return len(self._points)

    def __contains__(self, point_id):
        return point_id in self._points
