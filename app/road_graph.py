"""Road graph, segment distance, and legacy distance parsing.

The road graph holds station nodes and weighted edges per city shard.
Edge weights are segment distances in whole metres. Migration
recomputes every leg distance from its endpoints instead of trusting
the legacy distance string, which survives only as a cross-check flag
because years of client releases wrote it in mixed units.

Partitioning splits the graph by longitude bands so each database
partition owns a contiguous slice of the network; a leg crossing a
band boundary is stored with its origin partition and referenced from
the destination partition during dual write.
"""

import heapq
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_EVEN

EARTH_RADIUS_M = 6378137.0
DISTANCE_FACTORS = {"m": Decimal("1"), "km": Decimal("1000"),
                    "mi": Decimal("1600")}
DISTANCE_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(m|km|mi)\s*$")


def haversine_m(lat1, lon1, lat2, lon2):
    """Segment distance in whole metres between decimal coordinates."""
    mean_lat = math.radians((lat1 + lat2) / 2.0)
    dx = math.radians(lon2 - lon1) * math.cos(mean_lat)
    dy = math.radians(lat2 - lat1)
    return int(EARTH_RADIUS_M * math.sqrt(dx * dx + dy * dy))


def parse_legacy_distance(text):
    """Parse a legacy distance string to whole metres, or None."""
    match = DISTANCE_RE.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    metres = Decimal(match.group(1)) * DISTANCE_FACTORS[match.group(2)]
    return int(metres.quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))


def distance_mismatch(legacy_m, distance_m, metres=500, ratio=0.25):
    """Whether a legacy distance disagrees enough to flag the leg."""
    if legacy_m is None:
        return False
    diff = abs(legacy_m - distance_m)
    return diff > metres and diff > ratio * max(distance_m, 1)


@dataclass
class RoadNode:
    """One station or junction in the road graph."""

    node_id: str
    lat: float
    lon: float
    zone: str = "UTC"
    modes: tuple = ()


@dataclass
class RoadEdge:
    """One traversable segment between two nodes."""

    from_id: str
    to_id: str
    mode: str
    distance_m: int
    bidirectional: bool = True


@dataclass
class RoadGraph:
    """Weighted graph with shortest path and partition helpers."""

    nodes: dict = field(default_factory=dict)
    _adjacency: dict = field(default_factory=lambda: defaultdict(list))

    def add_node(self, node):
        """Insert or replace a node, keeping its existing edges."""
        self.nodes[node.node_id] = node
        return node

    def add_edge(self, edge):
        """Insert an edge, mirroring it when bidirectional."""
        if edge.from_id not in self.nodes or edge.to_id not in self.nodes:
            raise KeyError("edge endpoints must exist as nodes")
        self._adjacency[edge.from_id].append(edge)
        if edge.bidirectional:
            mirror = RoadEdge(edge.to_id, edge.from_id, edge.mode,
                              edge.distance_m, bidirectional=False)
            self._adjacency[edge.to_id].append(mirror)
        return edge

    def connect(self, from_id, to_id, mode):
        """Connect two nodes with a distance derived from coordinates."""
        start = self.nodes[from_id]
        finish = self.nodes[to_id]
        distance = haversine_m(start.lat, start.lon, finish.lat, finish.lon)
        return self.add_edge(RoadEdge(from_id, to_id, mode, distance))

    def neighbors(self, node_id):
        """Edges leaving a node, ordered by destination and mode."""
        return sorted(self._adjacency.get(node_id, []),
                      key=lambda edge: (edge.to_id, edge.mode))

    def shortest_path(self, start_id, goal_id):
        """Dijkstra shortest route as (total metres, node id path)."""
        if start_id not in self.nodes or goal_id not in self.nodes:
            raise KeyError("route endpoints must exist as nodes")
        frontier = [(0, start_id, [start_id])]
        settled = {}
        while frontier:
            cost, node_id, path = heapq.heappop(frontier)
            if node_id in settled and settled[node_id] <= cost:
                continue
            settled[node_id] = cost
            if node_id == goal_id:
                return cost, path
            for edge in self.neighbors(node_id):
                heapq.heappush(frontier, (cost + edge.distance_m,
                                          edge.to_id, path + [edge.to_id]))
        return None, []

    def reachable(self, start_id):
        """Sorted node ids reachable from a start node."""
        seen = set()
        stack = [start_id]
        while stack:
            node_id = stack.pop()
            if node_id in seen or node_id not in self.nodes:
                continue
            seen.add(node_id)
            stack.extend(edge.to_id for edge in self.neighbors(node_id))
        return sorted(seen)

    def components(self):
        """Connected components as sorted lists of node ids."""
        remaining = set(self.nodes)
        groups = []
        while remaining:
            seed = sorted(remaining)[0]
            group = self.reachable(seed)
            groups.append(group)
            remaining.difference_update(group)
        return groups

    def partition_nodes(self, partition_count):
        """Assign nodes to longitude band partitions.

        Bands span the full longitude range evenly. Every node lands
        in exactly one band, and band numbers match the database
        partition suffixes used by the repositories.
        """
        if partition_count <= 0:
            raise ValueError("partition_count must be positive")
        bands = {index: [] for index in range(partition_count)}
        width = 360.0 / partition_count
        for node in self.nodes.values():
            index = int((node.lon + 180.0) / width)
            index = min(partition_count - 1, max(0, index))
            bands[index].append(node.node_id)
        return {index: sorted(ids) for index, ids in bands.items()}

    def route_distance(self, node_ids):
        """Sum of direct edge distances along an explicit node route."""
        total = 0
        for start_id, goal_id in zip(node_ids, node_ids[1:]):
            direct = [edge.distance_m for edge in self.neighbors(start_id)
                      if edge.to_id == goal_id]
            if not direct:
                raise KeyError("no direct edge %s to %s" % (start_id, goal_id))
            total += min(direct)
        return total
