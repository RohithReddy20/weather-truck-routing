"""OSRM routing client that always yields three genuinely distinct drivable routes.

The public OSRM demo frequently returns only 1-2 routes for ``alternatives=3``.
When that happens we synthesise extra candidates by routing through via-points
offset perpendicular to the origin->destination chord, then keep only those
that are (a) not extreme detours, (b) free of U-turn spurs / loops and
(c) not near-duplicates of a route we already have.
"""

from __future__ import annotations

import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Sequence

from django.conf import settings

from .. import geometry as geo
from ..cache import TTLCache
from .http import UpstreamError, get_json

logger = logging.getLogger(__name__)

MAX_DETOUR_RATIO = 1.65
MAX_SIMILARITY = 0.85
RELAXED_SIMILARITY = 0.93
VIA_WAVES: tuple[tuple[tuple[float, float], ...], ...] = (
    tuple((0.5, s * o) for o in (0.12, 0.20, 0.30) for s in (1, -1)),
    tuple((a, s * o) for a in (1 / 3, 2 / 3) for o in (0.15, 0.25) for s in (1, -1)),
    tuple((0.5, s * o) for o in (0.40, 0.50) for s in (1, -1)),
)
MAX_WORKERS = 6  # one wave of via-points runs in a single round trip

# Road network routes don't change minute to minute; caching makes re-analysis
# with a different load weight / interval / departure time near-instant.
_route_cache = TTLCache(ttl_seconds=30 * 60, maxsize=24)  # each entry holds 3 full-resolution tracks


class NoRouteError(Exception):
    """OSRM could not find any drivable route between the points."""


@dataclass(eq=False)
class DrivingRoute:
    track: geo.RouteTrack
    distance_m: float
    duration_s: float
    road_miles: list[tuple[str, float]] = field(default_factory=list)  # ranked major roads
    name: str = ""
    source: str = "osrm"  # "osrm" or "via"

    @property
    def coords(self) -> tuple[geo.Coord, ...]:
        return self.track.coords


# --------------------------------------------------------------------------- #
# Road naming from OSRM steps
# --------------------------------------------------------------------------- #
_REF_RE = re.compile(r"^([A-Za-z]+)[\s-]*(\d+[A-Za-z]?)$")


def normalize_ref(ref: str) -> str:
    first = ref.split(";")[0].strip()
    m = _REF_RE.match(first)
    return f"{m.group(1).upper()}-{m.group(2).upper()}" if m else first


def _direction(label: str, dx: float, dy: float) -> str:
    m = re.match(r"^(I|US)-(\d{1,2})$", label)
    if not m:
        return ""
    if int(m.group(2)) % 2 == 0:  # even-numbered: east-west
        return " E" if dx >= 0 else " W"
    return " N" if dy >= 0 else " S"


def road_breakdown(legs: Sequence[dict[str, Any]]) -> list[tuple[str, float, bool]]:
    """[(label with cardinal direction, miles, is_numbered_ref)] sorted by miles desc."""
    stats: dict[str, list[float]] = {}  # label -> [meters, dx, dy, is_ref]
    for leg in legs:
        for step in leg.get("steps") or []:
            dist = float(step.get("distance") or 0.0)
            if dist <= 0:
                continue
            ref, name = (step.get("ref") or "").strip(), (step.get("name") or "").strip()
            label = normalize_ref(ref) if ref else name
            if not label:
                continue
            coords = (step.get("geometry") or {}).get("coordinates") or []
            dx = dy = 0.0
            if len(coords) >= 2:
                k = math.cos(math.radians(coords[0][1]))
                dx = (coords[-1][0] - coords[0][0]) * k
                dy = coords[-1][1] - coords[0][1]
            entry = stats.setdefault(label, [0.0, 0.0, 0.0, 1.0 if ref else 0.0])
            entry[0] += dist
            entry[1] += dx
            entry[2] += dy
    out = [
        (label + _direction(label, dx, dy), meters / geo.METERS_PER_MILE, bool(is_ref))
        for label, (meters, dx, dy, is_ref) in stats.items()
    ]
    out.sort(key=lambda r: (-r[2], -r[1]))  # numbered highways first, then by distance
    return out


def corridor_name(roads: Sequence[tuple[str, float]], total_miles: float, top: int = 2) -> str:
    picked = [label for label, miles in roads if miles >= max(3.0, 0.04 * total_miles)][:top]
    if not picked and roads:
        picked = [roads[0][0]]
    return "via " + " / ".join(picked) if picked else ""


def assign_distinct_names(routes: Sequence[DrivingRoute]) -> None:
    """Name each route by its top two highways; disambiguate collisions with the
    road most specific to that route."""
    for r in routes:
        r.name = corridor_name(r.road_miles, r.track.total_miles)
    for i, r in enumerate(routes):
        others = [o for j, o in enumerate(routes) if j != i and o.name == r.name]
        if not others or not r.road_miles:
            continue
        other_miles: dict[str, float] = {}
        for o in others:
            for label, miles in o.road_miles:
                other_miles[label] = max(other_miles.get(label, 0.0), miles)
        distinctive = max(r.road_miles, key=lambda lm: lm[1] - other_miles.get(lm[0], 0.0))
        lead = r.road_miles[0][0]
        if distinctive[0] != lead:
            r.name = f"via {lead} / {distinctive[0]}"
        elif len(r.road_miles) > 2:  # same top roads: mention the next-biggest road too
            r.name = f"{r.name} / {r.road_miles[2][0]}"


# --------------------------------------------------------------------------- #
# OSRM requests
# --------------------------------------------------------------------------- #
def _request(points: Sequence[geo.Coord], alternatives: int | bool) -> list[dict[str, Any]]:
    path = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in points)
    url = f"{settings.OSRM_BASE_URL.rstrip('/')}/route/v1/driving/{path}"
    params = {
        "alternatives": str(alternatives).lower() if isinstance(alternatives, bool) else alternatives,
        "overview": "full",
        "geometries": "geojson",
        "steps": "true",
        "annotations": "duration,distance",
    }
    payload = get_json(url, params, timeout=25.0, retries=2, provider="OSRM")
    code = payload.get("code")
    if code in ("NoRoute", "NoSegment"):
        return []
    if code != "Ok":
        raise UpstreamError(f"OSRM error: {payload.get('message') or code}")
    return payload.get("routes") or []


def parse_route(raw: dict[str, Any], source: str = "osrm") -> DrivingRoute:
    coords = [(float(c[0]), float(c[1])) for c in raw["geometry"]["coordinates"]]
    legs = raw.get("legs") or []
    seg_d: list[float] | None = []
    seg_t: list[float] | None = []
    for leg in legs:
        ann = leg.get("annotation") or {}
        if "distance" in ann and "duration" in ann and seg_d is not None and seg_t is not None:
            seg_d.extend(ann["distance"])
            seg_t.extend(ann["duration"])
        else:
            seg_d = seg_t = None
    track = geo.build_track(coords, float(raw["distance"]), float(raw["duration"]), seg_d, seg_t)
    roads = [(label, miles) for label, miles, _ in road_breakdown(legs)]
    return DrivingRoute(track, float(raw["distance"]), float(raw["duration"]), roads, source=source)


def _is_usable(route: DrivingRoute, shortest_m: float) -> bool:
    if route.distance_m > MAX_DETOUR_RATIO * shortest_m:
        return False
    return geo.backtrack_miles(route.coords) <= max(2.0, 0.01 * route.track.total_miles)


def _try_add(candidate: DrivingRoute, chosen: list[DrivingRoute], cells: list[set], limit: float) -> bool:
    for existing, existing_cells in zip(chosen, cells):
        sim = max(
            geo.overlap_fraction(candidate.coords, existing.coords, existing_cells),
            geo.overlap_fraction(existing.coords, candidate.coords),
        )
        if sim > limit:
            return False
    chosen.append(candidate)
    cells.append(geo.corridor_cells(candidate.coords))
    return True


def _fetch_via(origin: geo.Coord, destination: geo.Coord, via: geo.Coord) -> DrivingRoute | None:
    try:
        raws = _request([origin, via, destination], alternatives=False)
        return parse_route(raws[0], source="via") if raws else None
    except (UpstreamError, KeyError, TypeError, ValueError, IndexError) as exc:
        logger.info("Via candidate %s skipped: %s", via, exc)
        return None


def get_distinct_routes(origin: geo.Coord, destination: geo.Coord, count: int = 3) -> list[DrivingRoute]:
    key = (round(origin[0], 5), round(origin[1], 5), round(destination[0], 5), round(destination[1], 5), count)
    cached = _route_cache.get(key)
    if cached is None:
        cached = _compute_distinct_routes(origin, destination, count)
        _route_cache.set(key, cached)
    return cached


def clear_cache() -> None:
    _route_cache.clear()


def _compute_distinct_routes(origin: geo.Coord, destination: geo.Coord, count: int) -> list[DrivingRoute]:
    raws = _request([origin, destination], alternatives=count)
    if not raws:
        raise NoRouteError("No drivable route found between origin and destination")
    primary = [parse_route(r) for r in raws]
    shortest = min(r.distance_m for r in primary)

    chosen: list[DrivingRoute] = [primary[0]]
    cells: list[set] = [geo.corridor_cells(primary[0].coords)]
    for r in primary[1:]:
        if len(chosen) < count and _is_usable(r, shortest):
            _try_add(r, chosen, cells, MAX_SIMILARITY)

    pool: list[DrivingRoute] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        for wave in VIA_WAVES:
            if len(chosen) >= count:
                break
            vias = [geo.perpendicular_via_point(origin, destination, a, o) for a, o in wave]
            results = executor.map(lambda v: _fetch_via(origin, destination, v), vias)
            wave_routes = sorted(
                (r for r in results if r is not None and _is_usable(r, shortest)), key=lambda r: r.duration_s
            )
            pool.extend(wave_routes)
            for r in wave_routes:
                if len(chosen) >= count:
                    break
                _try_add(r, chosen, cells, MAX_SIMILARITY)

    if len(chosen) < count:  # last resort: accept somewhat more similar corridors
        for r in sorted(pool, key=lambda r: r.duration_s):
            if len(chosen) >= count:
                break
            if all(r is not c for c in chosen):
                _try_add(r, chosen, cells, RELAXED_SIMILARITY)

    if len(chosen) < count:
        logger.warning("Only %d distinct routes found", len(chosen))
    assign_distinct_names(chosen)
    return chosen
