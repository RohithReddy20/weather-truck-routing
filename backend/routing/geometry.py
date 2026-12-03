"""Pure geodesic / polyline helpers.

Coordinates are GeoJSON ordered ``(lon, lat)`` tuples throughout. Nothing here
performs I/O; every function is deterministic and unit-testable.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from typing import Sequence

EARTH_RADIUS_MI = 3958.7613
EARTH_RADIUS_KM = 6371.0088
METERS_PER_MILE = 1609.344
KM_PER_DEG_LAT = 111.195  # mean, matches EARTH_RADIUS_KM

ALLOWED_INTERVALS_MILES = frozenset({10, 25, 50})

Coord = tuple[float, float]  # (lon, lat)


# --------------------------------------------------------------------------- #
# Distances
# --------------------------------------------------------------------------- #
def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(min(1.0, math.sqrt(a)))


def cumulative_miles(coords: Sequence[Coord]) -> list[float]:
    out = [0.0]
    for (lon1, lat1), (lon2, lat2) in zip(coords, coords[1:]):
        out.append(out[-1] + haversine_miles(lat1, lon1, lat2, lon2))
    return out


def _local_xy_km(lon: float, lat: float, ref_lat: float) -> tuple[float, float]:
    """Equirectangular projection around ``ref_lat`` (km). Good for short spans."""
    return lon * KM_PER_DEG_LAT * math.cos(math.radians(ref_lat)), lat * KM_PER_DEG_LAT


def point_segment_km(p: Coord, a: Coord, b: Coord) -> float:
    ref = p[1]
    px, py = _local_xy_km(p[0], p[1], ref)
    ax, ay = _local_xy_km(a[0], a[1], ref)
    bx, by = _local_xy_km(b[0], b[1], ref)
    dx, dy = bx - ax, by - ay
    seg2 = dx * dx + dy * dy
    t = 0.0 if seg2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
    cx, cy = ax + t * dx, ay + t * dy
    return math.hypot(px - cx, py - cy)


def point_polyline_km(p: Coord, line: Sequence[Coord]) -> float:
    if len(line) == 1:
        return point_segment_km(p, line[0], line[0])
    return min(point_segment_km(p, a, b) for a, b in zip(line, line[1:]))


# --------------------------------------------------------------------------- #
# Route track: geometry + cumulative distance & time
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class RouteTrack:
    coords: tuple[Coord, ...]
    cum_miles: tuple[float, ...]
    cum_seconds: tuple[float, ...]

    @property
    def total_miles(self) -> float:
        return self.cum_miles[-1]

    @property
    def total_seconds(self) -> float:
        return self.cum_seconds[-1]


def _scaled_cumsum(steps: Sequence[float], total: float | None) -> list[float]:
    out = [0.0]
    for s in steps:
        out.append(out[-1] + max(0.0, s))
    if total is not None and out[-1] > 0:
        k = total / out[-1]
        out = [v * k for v in out]
        out[-1] = total
    return out


def build_track(
    coords: Sequence[Coord],
    total_distance_m: float,
    total_duration_s: float,
    segment_distances_m: Sequence[float] | None = None,
    segment_durations_s: Sequence[float] | None = None,
) -> RouteTrack:
    """Build cumulative distance/time profiles for a full-resolution route.

    Uses OSRM per-segment ``annotation.distance`` / ``annotation.duration`` when
    they align with the geometry (``len == len(coords) - 1``); otherwise falls
    back to haversine distance and a time profile proportional to distance.
    Both profiles are rescaled so they end exactly at OSRM's reported totals.
    """
    if len(coords) < 2:
        raise ValueError("A route needs at least two coordinates")
    n_seg = len(coords) - 1
    total_miles = total_distance_m / METERS_PER_MILE

    if segment_distances_m is not None and len(segment_distances_m) == n_seg:
        cum_m = _scaled_cumsum([d / METERS_PER_MILE for d in segment_distances_m], total_miles)
    else:
        cum_m = _scaled_cumsum(
            [haversine_miles(a[1], a[0], b[1], b[0]) for a, b in zip(coords, coords[1:])], total_miles
        )

    if segment_durations_s is not None and len(segment_durations_s) == n_seg and sum(segment_durations_s) > 0:
        cum_s = _scaled_cumsum(segment_durations_s, total_duration_s)
    else:  # distance-ratio fallback
        cum_s = [total_duration_s * (m / total_miles) if total_miles > 0 else 0.0 for m in cum_m]
        cum_s[-1] = total_duration_s

    return RouteTrack(tuple((float(x), float(y)) for x, y in coords), tuple(cum_m), tuple(cum_s))


def _locate(cum: Sequence[float], value: float) -> tuple[int, float]:
    """Segment index ``i`` and fraction ``f`` such that value lies in cum[i]..cum[i+1]."""
    if value <= cum[0]:
        return 0, 0.0
    if value >= cum[-1]:
        return len(cum) - 2, 1.0
    i = bisect.bisect_right(cum, value) - 1
    i = max(0, min(i, len(cum) - 2))
    span = cum[i + 1] - cum[i]
    return i, (0.0 if span <= 0 else (value - cum[i]) / span)


def position_at_mile(track: RouteTrack, mile: float) -> Coord:
    i, f = _locate(track.cum_miles, mile)
    (x1, y1), (x2, y2) = track.coords[i], track.coords[i + 1]
    return (x1 + (x2 - x1) * f, y1 + (y2 - y1) * f)


def seconds_at_mile(track: RouteTrack, mile: float) -> float:
    i, f = _locate(track.cum_miles, mile)
    t1, t2 = track.cum_seconds[i], track.cum_seconds[i + 1]
    return t1 + (t2 - t1) * f


# --------------------------------------------------------------------------- #
# Checkpoints
# --------------------------------------------------------------------------- #
def validate_interval(interval_miles: int) -> int:
    if isinstance(interval_miles, bool) or interval_miles not in ALLOWED_INTERVALS_MILES:
        raise ValueError(f"interval_miles must be one of {sorted(ALLOWED_INTERVALS_MILES)}")
    return int(interval_miles)


def checkpoint_miles(total_miles: float, interval_miles: int) -> list[float]:
    """Mile 0, every ``interval_miles``, and the exact destination mileage."""
    validate_interval(interval_miles)
    if total_miles <= 0:
        return [0.0]
    out: list[float] = []
    k = 0
    while k * interval_miles < total_miles - 1e-9:
        out.append(float(k * interval_miles))
        k += 1
    out.append(float(total_miles))
    return out


@dataclass(frozen=True)
class CheckpointSample:
    index: int
    mile: float
    lon: float
    lat: float
    offset_seconds: float


def sample_checkpoints(track: RouteTrack, interval_miles: int) -> list[CheckpointSample]:
    samples = []
    for i, mile in enumerate(checkpoint_miles(track.total_miles, interval_miles)):
        lon, lat = position_at_mile(track, mile)
        samples.append(CheckpointSample(i, mile, lon, lat, seconds_at_mile(track, mile)))
    return samples


# --------------------------------------------------------------------------- #
# Simplification & slicing
# --------------------------------------------------------------------------- #
def _dp_significance(coords: Sequence[Coord]) -> list[float]:
    """Douglas-Peucker significance per vertex (km).

    Keeping every vertex whose significance >= eps reproduces classic DP at
    tolerance ``eps``; computing it once lets us pick a vertex budget exactly.
    """
    n = len(coords)
    sig = [0.0] * n
    sig[0] = sig[-1] = math.inf
    ref_lat = sum(c[1] for c in coords[:: max(1, n // 64)]) / len(coords[:: max(1, n // 64)])
    xy = [_local_xy_km(lon, lat, ref_lat) for lon, lat in coords]
    stack = [(0, n - 1, math.inf)]
    while stack:
        a, b, parent = stack.pop()
        if b - a < 2:
            continue
        ax, ay = xy[a]
        bx, by = xy[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy)
        best_i, best_d = a + 1, -1.0
        for i in range(a + 1, b):
            px, py = xy[i]
            if norm == 0:
                d = math.hypot(px - ax, py - ay)
            else:
                d = abs(dy * px - dx * py + bx * ay - by * ax) / norm
            if d > best_d:
                best_i, best_d = i, d
        s = min(best_d, parent)
        sig[best_i] = s
        stack.append((a, best_i, s))
        stack.append((best_i, b, s))
    return sig


def simplify_indices(coords: Sequence[Coord], max_points: int = 1200, target_points: int = 900) -> list[int]:
    """Indices of a Douglas-Peucker simplification with ~``target_points`` vertices."""
    n = len(coords)
    if n <= max_points:
        return list(range(n))
    sig = _dp_significance(coords)
    threshold = sorted(sig, reverse=True)[target_points - 1]
    keep = [i for i, s in enumerate(sig) if s >= threshold]
    if len(keep) > max_points:  # many equal significances; trim deterministically
        keep = sorted(sorted(keep, key=lambda i: -sig[i])[:max_points])
    return keep


def simplify(coords: Sequence[Coord], max_points: int = 1200, target_points: int = 900) -> list[Coord]:
    return [coords[i] for i in simplify_indices(coords, max_points, target_points)]


def line_slice(coords: Sequence[Coord], cum: Sequence[float], start: float, end: float) -> list[Coord]:
    """Sub-polyline between two mileages, with interpolated endpoints."""
    start, end = max(start, cum[0]), min(end, cum[-1])
    if end < start:
        start, end = end, start

    def at(mile: float) -> Coord:
        i, f = _locate(cum, mile)
        (x1, y1), (x2, y2) = coords[i], coords[i + 1]
        return (x1 + (x2 - x1) * f, y1 + (y2 - y1) * f)

    out = [at(start)]
    lo = bisect.bisect_right(cum, start)
    hi = bisect.bisect_left(cum, end)
    out.extend(coords[lo:hi])
    out.append(at(end))
    return out


# --------------------------------------------------------------------------- #
# Route distinctness
# --------------------------------------------------------------------------- #
_CELL_DEG = 0.01  # ~0.7 mi


def resample(coords: Sequence[Coord], spacing_miles: float) -> list[tuple[float, float, float]]:
    """Evenly spaced (lon, lat, mile) samples along a polyline."""
    cum = cumulative_miles(coords)
    total = cum[-1]
    if total == 0:
        return [(coords[0][0], coords[0][1], 0.0)]
    n = max(2, int(total / spacing_miles) + 1)
    out = []
    for k in range(n):
        m = total * k / (n - 1)
        i, f = _locate(cum, m)
        (x1, y1), (x2, y2) = coords[i], coords[i + 1]
        out.append((x1 + (x2 - x1) * f, y1 + (y2 - y1) * f, m))
    return out


def _cell(lon: float, lat: float) -> tuple[int, int]:
    return (math.floor(lon / _CELL_DEG), math.floor(lat / _CELL_DEG))


def corridor_cells(coords: Sequence[Coord]) -> set[tuple[int, int]]:
    cells = set()
    for lon, lat, _ in resample(coords, 0.3):
        cx, cy = _cell(lon, lat)
        for ox in (-1, 0, 1):
            for oy in (-1, 0, 1):
                cells.add((cx + ox, cy + oy))
    return cells


def overlap_fraction(a: Sequence[Coord], b: Sequence[Coord], b_cells: set | None = None) -> float:
    """Fraction of route ``a``'s length running along route ``b`` (within ~1 mi)."""
    cells = b_cells if b_cells is not None else corridor_cells(b)
    samples = resample(a, 0.5)
    hits = sum(1 for lon, lat, _ in samples if _cell(lon, lat) in cells)
    return hits / len(samples)


def route_similarity(a: Sequence[Coord], b: Sequence[Coord]) -> float:
    """Symmetric corridor similarity in [0, 1] (max of the two overlap fractions)."""
    return max(overlap_fraction(a, b), overlap_fraction(b, a))


def backtrack_miles(coords: Sequence[Coord], spacing: float = 0.25, min_gap_miles: float = 3.0) -> float:
    """Miles of route that retrace an earlier part of itself (U-turn spurs, loops)."""
    first_seen: dict[tuple[int, int], float] = {}
    retraced = 0
    samples = resample(coords, spacing)
    for lon, lat, mile in samples:
        c = _cell(lon, lat)
        seen = first_seen.get(c)
        if seen is None:
            first_seen[c] = mile
        elif mile - seen > min_gap_miles:
            retraced += 1
    return retraced * spacing


def perpendicular_via_point(origin: Coord, destination: Coord, along: float, offset: float) -> Coord:
    """Point at fraction ``along`` of the O-D chord, pushed ``offset`` x chord length
    perpendicular to it (positive = left of travel direction)."""
    ref_lat = (origin[1] + destination[1]) / 2
    k = math.cos(math.radians(ref_lat))
    ox, oy = origin[0] * k, origin[1]
    dx, dy = destination[0] * k - ox, destination[1] - oy
    length = math.hypot(dx, dy)
    if length == 0:
        return origin
    px, py = -dy / length, dx / length  # left-hand normal
    x = ox + dx * along + px * offset * length
    y = oy + dy * along + py * offset * length
    return (x / k, max(-85.0, min(85.0, y)))


# --------------------------------------------------------------------------- #
# Corridor grid
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class CorridorGrid:
    bounds: tuple[float, float, float, float]  # minLon, minLat, maxLon, maxLat
    rows: int
    cols: int

    def cell_centers(self) -> list[Coord]:
        """Row-major cell centres; row 0 is the northern-most row."""
        min_lon, min_lat, max_lon, max_lat = self.bounds
        dlon = (max_lon - min_lon) / self.cols
        dlat = (max_lat - min_lat) / self.rows
        return [
            (min_lon + (c + 0.5) * dlon, max_lat - (r + 0.5) * dlat)
            for r in range(self.rows)
            for c in range(self.cols)
        ]

    @property
    def cell_size_km(self) -> float:
        min_lon, min_lat, max_lon, max_lat = self.bounds
        k = math.cos(math.radians((min_lat + max_lat) / 2))
        w = (max_lon - min_lon) * KM_PER_DEG_LAT * k / self.cols
        h = (max_lat - min_lat) * KM_PER_DEG_LAT / self.rows
        return math.sqrt(w * h)


def corridor_bounds(
    routes: Sequence[Sequence[Coord]],
    pad_fraction: float = 0.18,
    min_pad_deg: float = 0.25,
    max_pad_deg: float = 1.25,
) -> tuple[float, float, float, float]:
    """Bounding box of all routes padded by ~18 % of the span (distance-uniform)."""
    lons = [c[0] for r in routes for c in r]
    lats = [c[1] for r in routes for c in r]
    min_lon, max_lon, min_lat, max_lat = min(lons), max(lons), min(lats), max(lats)
    mid_lat = (min_lat + max_lat) / 2
    k = max(0.2, math.cos(math.radians(mid_lat)))
    span = max((max_lon - min_lon) * k, max_lat - min_lat)  # in latitude-degree units
    pad = max(min_pad_deg, min(max_pad_deg, pad_fraction * span))
    return (
        round(min_lon - pad / k, 4),
        round(max(-85.0, min_lat - pad), 4),
        round(max_lon + pad / k, 4),
        round(min(85.0, max_lat + pad), 4),
    )


def grid_shape(bounds: tuple[float, float, float, float], min_cells: int = 64, max_cells: int = 90, target: int = 80) -> tuple[int, int]:
    """Aspect-ratio aware (rows, cols) with rows*cols in [min_cells, max_cells]."""
    min_lon, min_lat, max_lon, max_lat = bounds
    k = math.cos(math.radians((min_lat + max_lat) / 2))
    aspect = ((max_lon - min_lon) * k) / max(1e-9, (max_lat - min_lat))  # width / height
    best: tuple[float, int, int, int] | None = None
    for rows in range(3, max_cells + 1):
        for cols in range(3, max_cells // rows + 1):
            n = rows * cols
            if n < min_cells or n > max_cells:
                continue
            score = (abs(math.log((cols / rows) / aspect)), abs(n - target))
            cand = (score[0] + score[1] * 0.002, rows, cols, n)
            if best is None or cand < best:
                best = cand
    assert best is not None
    return best[1], best[2]


def build_corridor_grid(routes: Sequence[Sequence[Coord]]) -> CorridorGrid:
    bounds = corridor_bounds(routes)
    rows, cols = grid_shape(bounds)
    return CorridorGrid(bounds, rows, cols)


def corridor_mask(grid: CorridorGrid, routes: Sequence[Sequence[Coord]]) -> list[float]:
    """Smooth [0, 1] weight per cell: 1 on the corridor, cosine falloff to 0 outside.

    The inner radius covers a cell's half-diagonal so every cell the routes pass
    through is fully on; the falloff spans ~1 cell so the rendered heatmap
    feathers out smoothly instead of ending in a hard box.
    """
    cell = grid.cell_size_km
    inner = max(20.0, 0.75 * cell)
    outer = inner + max(40.0, 1.1 * cell)
    lines = [simplify(r, max_points=400, target_points=300) for r in routes]
    mask = []
    for center in grid.cell_centers():
        d = min(point_polyline_km(center, line) for line in lines)
        if d <= inner:
            mask.append(1.0)
        elif d >= outer:
            mask.append(0.0)
        else:
            t = (d - inner) / (outer - inner)
            mask.append(round(0.5 * (1 + math.cos(math.pi * t)), 3))
    return mask
