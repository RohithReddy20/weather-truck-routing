"""Route analysis orchestrator.

geocode (if needed) -> 3 distinct OSRM routes -> checkpoints with exact ETAs ->
one concurrent, cached Open-Meteo pass (checkpoints + corridor grid) ->
risk scoring -> ranking -> compact JSON-ready response.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from . import geometry as geo
from . import risk
from .clients import geocoding, osrm, weather
from .clients.http import UpstreamError

logger = logging.getLogger(__name__)

HEATMAP_HOURS = 48
PAST_DAYS_ALLOWED = 2
FUTURE_DAYS_ALLOWED = 13
MIN_TRIP_MILES = 0.5


class AnalysisError(Exception):
    def __init__(self, message: str, status_code: int = 400, field: str | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.field = field


@dataclass(frozen=True)
class Location:
    lat: float
    lon: float
    label: str

    def as_dict(self) -> dict[str, Any]:
        return {"lat": round(self.lat, 6), "lon": round(self.lon, 6), "label": self.label}


@dataclass(frozen=True)
class AnalyzeParams:
    origin: Location | str
    destination: Location | str
    departure: datetime
    load_weight_lbs: float
    interval_miles: int


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def resolve_location(value: Location | str, field: str) -> Location:
    if isinstance(value, Location):
        return value
    try:
        results = geocoding.geocode(value, limit=1)
    except (UpstreamError, KeyError, TypeError, ValueError) as exc:
        raise AnalysisError(f"Geocoding service unavailable: {exc}", 502, field) from exc
    if not results:
        raise AnalysisError(f"Could not find a location matching '{value}'.", 400, field)
    top = results[0]
    return Location(top["lat"], top["lon"], top["label"])


def validate_departure(departure: datetime, now: datetime) -> None:
    earliest = now - timedelta(days=PAST_DAYS_ALLOWED)
    latest = now + timedelta(days=FUTURE_DAYS_ALLOWED)
    if not earliest <= departure <= latest:
        raise AnalysisError(
            "departure_time must be within the weather forecast range: between "
            f"{iso_z(earliest)} and {iso_z(latest)} "
            f"(up to {PAST_DAYS_ALLOWED} days ago and {FUTURE_DAYS_ALLOWED} days ahead).",
            400,
            "departure_time",
        )


# --------------------------------------------------------------------------- #
# Per-route building blocks
# --------------------------------------------------------------------------- #
def _round_coords(coords, ndigits: int = 5) -> list[list[float]]:
    return [[round(lon, ndigits), round(lat, ndigits)] for lon, lat in coords]


def _risk_segments(route_id: str, display: list[geo.Coord], cum: list[float], checkpoints: list[dict]) -> dict:
    """Cut the display line at each checkpoint's mileage interval. ``cum`` is the full
    track's exact mileage at each kept vertex, so cuts line up with checkpoint dots."""
    features = []
    for cp in checkpoints:
        start, end = cp["segment_start_mile"], cp["segment_end_mile"]
        if end - start <= 0:
            continue
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "route_id": route_id,
                    "checkpoint_index": cp["index"],
                    "risk_level": cp["risk_level"],
                    "risk_score": cp["risk_score"],
                    "start_mile": start,
                    "end_mile": end,
                },
                "geometry": {"type": "LineString", "coordinates": _round_coords(geo.line_slice(display, cum, start, end))},
            }
        )
    return {"type": "FeatureCollection", "features": features}


def _checkpoint_dict(
    sample: geo.CheckpointSample,
    interval: tuple[float, float],
    segment_miles: float,
    departure: datetime,
    series: weather.HourlySeries,
    load_weight_lbs: float,
) -> tuple[dict[str, Any], risk.CheckpointRisk]:
    eta = departure + timedelta(seconds=sample.offset_seconds)
    wx = series.at(eta.timestamp())
    # Values are rounded to their reported precision *before* classification so the
    # numbers a driver sees are exactly the numbers the rules were applied to.
    wind = round(float(wx["wind_mph"]), 1)
    rain = round(float(wx["rain_in_hr"]), 2)
    snow = round(float(wx["snow_in_hr"]), 2)
    assessed = risk.assess_checkpoint(wind, rain, snow, load_weight_lbs)
    return (
        {
            "index": sample.index,
            "mile_marker": round(sample.mile, 2),
            "segment_miles": segment_miles,
            "segment_start_mile": round(interval[0], 3),
            "segment_end_mile": round(interval[1], 3),
            "lat": round(sample.lat, 5),
            "lon": round(sample.lon, 5),
            "eta_utc": iso_z(eta),
            "offset_seconds": round(sample.offset_seconds),
            "wind_mph": wind,
            "wind_gusts_mph": round(float(wx["gust_mph"]), 1),
            "rain_in_hr": rain,
            "snow_in_hr": snow,
            "temp_f": round(float(wx["temp_f"]), 1),
            "weather_code": int(wx["weather_code"]),
            "risk_level": assessed.overall.key,
            "risk_label": assessed.overall.label,
            "risk_score": int(assessed.overall),
            "wind_risk": assessed.wind.key,
            "wind_base_risk": assessed.wind_base.key,
            "rain_risk": assessed.rain.key,
            "snow_risk": assessed.snow.key,
            "load_escalated": assessed.load_escalated,
            "dominant_factor": assessed.dominant_factor,
            "reasons": list(assessed.reasons),
        },
        assessed,
    )


def _heatmap(grid: geo.CorridorGrid, mask: list[float], cells: list[weather.Point], series_by_point, departure: datetime) -> dict:
    series = [series_by_point[p] for p in cells]
    wind_rows, rain_rows, snow_rows = [], [], []
    base = departure.timestamp()
    for h in range(HEATMAP_HOURS + 1):
        t = base + h * 3600
        samples = [s.at(t) for s in series]
        wind_rows.append([round(float(x["wind_mph"]), 1) for x in samples])
        rain_rows.append([round(float(x["rain_in_hr"]), 3) for x in samples])
        snow_rows.append([round(float(x["snow_in_hr"]), 3) for x in samples])
    return {
        "bounds": list(grid.bounds),
        "rows": grid.rows,
        "cols": grid.cols,
        "start_time": iso_z(departure),
        "hours": list(range(HEATMAP_HOURS + 1)),
        "wind": wind_rows,
        "rain": rain_rows,
        "snow": snow_rows,
        "corridor_mask": mask,
        "units": {"wind": "mph", "rain": "in/hr", "snow": "in/hr"},
        "layout": "row-major; row 0 = north edge; values at cell centres",
    }


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def analyze(params: AnalyzeParams, now: datetime | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    now = now or datetime.now(timezone.utc)
    interval = geo.validate_interval(params.interval_miles)
    departure = params.departure.astimezone(timezone.utc)
    validate_departure(departure, now)

    origin = resolve_location(params.origin, "origin")
    destination = resolve_location(params.destination, "destination")
    if geo.haversine_miles(origin.lat, origin.lon, destination.lat, destination.lon) < MIN_TRIP_MILES:
        raise AnalysisError("Origin and destination are too close together to plan a route.", 400, "destination")

    try:
        driving = osrm.get_distinct_routes((origin.lon, origin.lat), (destination.lon, destination.lat))
    except osrm.NoRouteError as exc:
        raise AnalysisError(str(exc), 422) from exc
    except UpstreamError as exc:
        raise AnalysisError(f"Routing service unavailable: {exc}", 502) from exc
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        logger.exception("Unexpected OSRM response")
        raise AnalysisError("Routing service returned an unexpected response.", 502) from exc
    t_routes = time.perf_counter()

    letters = "ABCDEFGHIJ"
    samples = [geo.sample_checkpoints(r.track, interval) for r in driving]
    display_idx = [geo.simplify_indices(r.coords) for r in driving]
    displays = [[r.coords[i] for i in idx] for r, idx in zip(driving, display_idx)]
    display_cums = [[r.track.cum_miles[i] for i in idx] for r, idx in zip(driving, display_idx)]
    grid = geo.build_corridor_grid(displays)
    mask = geo.corridor_mask(grid, displays)
    grid_points = [weather.snap(lat, lon) for lon, lat in grid.cell_centers()]

    start_date, end_date = weather.forecast_window(departure, max(r.duration_s for r in driving), now)
    cp_points = [[weather.snap(s.lat, s.lon) for s in route_samples] for route_samples in samples]
    try:
        series_by_point = weather.fetch_hourly(
            [p for pts in cp_points for p in pts] + grid_points, start_date, end_date
        )
    except UpstreamError as exc:
        if exc.rate_limited:
            raise AnalysisError(
                "The Open-Meteo free tier rate limit was reached. Wait about a minute and try again "
                "(or set OPEN_METEO_API_KEY for a commercial plan).",
                503,
            ) from exc
        raise AnalysisError(f"Weather service unavailable: {exc}", 502) from exc
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        logger.exception("Unexpected Open-Meteo response")
        raise AnalysisError("Weather service returned an unexpected response.", 502) from exc
    t_weather = time.perf_counter()

    built: list[dict[str, Any]] = []
    candidates: list[risk.RouteCandidate] = []
    for idx, route in enumerate(driving):
        route_id, label = f"route-{letters[idx].lower()}", f"Route {letters[idx]}"
        total = route.track.total_miles
        miles = [s.mile for s in samples[idx]]
        intervals = risk.checkpoint_intervals(miles, total)
        seg_miles = risk.round_preserving_sum(risk.checkpoint_weights(miles, total), total)
        checkpoints, assessed = [], []
        for s, iv, sm, pt in zip(samples[idx], intervals, seg_miles, cp_points[idx]):
            cp, a = _checkpoint_dict(s, iv, sm, departure, series_by_point[pt], params.load_weight_lbs)
            checkpoints.append(cp)
            assessed.append(a)
        profile = risk.aggregate_route_risk(miles, total, assessed)
        candidates.append(risk.RouteCandidate(route_id, label, route.name, route.duration_s, profile))
        built.append(
            {
                "id": route_id,
                "label": label,
                "name": route.name or label,
                "source": route.source,
                "distance_miles": round(total, 2),
                "duration_seconds": round(route.duration_s),
                "departure_utc": iso_z(departure),
                "eta_utc": iso_z(departure + timedelta(seconds=route.duration_s)),
                "max_risk": profile.max_risk.key,
                "max_risk_score": int(profile.max_risk),
                "average_risk": profile.average_risk,
                "risk_miles": profile.risk_miles,
                "load_escalated_checkpoints": profile.load_escalated_checkpoints,
                "geometry": {"type": "LineString", "coordinates": _round_coords(displays[idx])},
                "risk_segments": _risk_segments(route_id, displays[idx], display_cums[idx], checkpoints),
                "checkpoints": checkpoints,
            }
        )

    ranking = risk.rank_routes(candidates)
    by_id = {r["id"]: r for r in built}
    ordered = []
    for rank, cand in enumerate(ranking.ordered, start=1):
        route = by_id[cand.id]
        route["rank"] = rank
        route["is_recommended"] = rank == 1
        ordered.append(route)

    logger.info(
        "Analyzed %s -> %s: routes %.2fs, weather %.2fs, total %.2fs",
        origin.label, destination.label, t_routes - started, t_weather - t_routes, time.perf_counter() - started,
    )
    return {
        "query": {
            "origin": origin.as_dict(),
            "destination": destination.as_dict(),
            "departure_time": iso_z(departure),
            "load_weight_lbs": params.load_weight_lbs,
            "interval_miles": interval,
        },
        "recommended_route_id": ordered[0]["id"],
        "recommendation_reason": ranking.recommendation_reason,
        "decided_by": ranking.decided_by,
        "no_travel_advisory": ranking.no_travel_advisory,
        "advisory_message": ranking.advisory_message,
        "routes": ordered,
        "heatmap": _heatmap(grid, mask, grid_points, series_by_point, departure),
        "generated_at": iso_z(now),
    }
