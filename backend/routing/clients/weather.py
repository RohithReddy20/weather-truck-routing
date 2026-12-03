"""Open-Meteo hourly forecast client: batched, concurrent, cached, unit-normalised."""

from __future__ import annotations

import bisect
import logging
from array import array
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Sequence

from django.conf import settings

from ..cache import TTLCache
from .http import UpstreamError, get_json

logger = logging.getLogger(__name__)

HOURLY_VARS = "temperature_2m,wind_speed_10m,wind_gusts_10m,rain,snowfall,weather_code"
BATCH_SIZE = 45
MAX_WORKERS = 4
SNAP_DEG = 0.05
FORECAST_MAX_END_DAYS = 15  # Open-Meteo accepts end_date up to today + 15 days

_cache = TTLCache(ttl_seconds=10 * 60, maxsize=6_000)  # ~7 KB/entry (float arrays)

Point = tuple[float, float]  # (lat, lon) snapped


def snap(lat: float, lon: float) -> Point:
    """Round to the 0.05° cache grid (≈ model resolution, so no accuracy loss)."""
    return (round(round(lat / SNAP_DEG) * SNAP_DEG, 2), round(round(lon / SNAP_DEG) * SNAP_DEG, 2))


@dataclass(frozen=True)
class HourlySeries:
    """Hourly forecast for one point. Compact ``array`` storage keeps the cache small."""

    times: Sequence[float]  # epoch seconds, ascending
    temp_f: Sequence[float]
    wind_mph: Sequence[float]
    gust_mph: Sequence[float]
    rain_in: Sequence[float]
    snow_in: Sequence[float]
    weather_code: Sequence[int]

    def _bracket(self, t: float) -> tuple[int, float]:
        times = self.times
        if t <= times[0]:
            return 0, 0.0
        if t >= times[-1]:
            return len(times) - 1, 0.0
        i = bisect.bisect_right(times, t) - 1
        return i, (t - times[i]) / (times[i + 1] - times[i])

    def _lerp(self, values: Sequence[float], i: int, f: float) -> float:
        if f == 0.0:
            return values[i]
        return values[i] + (values[i + 1] - values[i]) * f

    def at(self, t: float) -> dict[str, float | int]:
        """Linear interpolation between enclosing hours; nearest hour for weather_code."""
        i, f = self._bracket(t)
        nearest = i + 1 if f >= 0.5 else i
        return {
            "temp_f": self._lerp(self.temp_f, i, f),
            "wind_mph": self._lerp(self.wind_mph, i, f),
            "gust_mph": self._lerp(self.gust_mph, i, f),
            "rain_in_hr": max(0.0, self._lerp(self.rain_in, i, f)),
            "snow_in_hr": max(0.0, self._lerp(self.snow_in, i, f)),
            "weather_code": self.weather_code[nearest],
        }


# --------------------------------------------------------------------------- #
# Response parsing
# --------------------------------------------------------------------------- #
def normalize_payload(payload: Any) -> list[dict[str, Any]]:
    """Open-Meteo returns an object for one coordinate and a list for several."""
    if isinstance(payload, dict):
        if payload.get("error"):
            raise UpstreamError(f"Open-Meteo error: {payload.get('reason', 'unknown')}")
        return [payload]
    if isinstance(payload, list):
        return payload
    raise UpstreamError("Open-Meteo returned an unexpected payload")


def _snow_factor(unit: str | None) -> float:
    unit = (unit or "").strip().lower()
    if unit == "cm":
        return 1 / 2.54
    if unit == "mm":
        return 1 / 25.4
    return 1.0  # "inch"


def _filled(values: Iterable[Any] | None, n: int) -> list[float]:
    """Replace nulls by the nearest previous (or next) valid value; 0 if none."""
    raw = (list(values or []) + [None] * n)[:n]
    out: list[float | None] = [float(v) if v is not None else None for v in raw]
    last = None
    for i, v in enumerate(out):
        if v is None:
            out[i] = last
        else:
            last = v
    nxt = None
    for i in range(n - 1, -1, -1):
        if out[i] is None:
            out[i] = nxt
        else:
            nxt = out[i]
    return [v if v is not None else 0.0 for v in out]


def _epoch(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    dt = datetime.fromisoformat(str(value))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def parse_location(loc: dict[str, Any]) -> HourlySeries:
    hourly = loc.get("hourly") or {}
    units = loc.get("hourly_units") or {}
    times = [_epoch(t) for t in hourly.get("time") or []]
    if not times:
        raise UpstreamError("Open-Meteo response is missing hourly data")
    n = len(times)
    snow_k = _snow_factor(units.get("snowfall"))
    rain_k = 1 / 25.4 if (units.get("rain") or "").lower() == "mm" else 1.0
    return HourlySeries(
        times=array("d", times),
        temp_f=array("d", _filled(hourly.get("temperature_2m"), n)),
        wind_mph=array("d", _filled(hourly.get("wind_speed_10m"), n)),
        gust_mph=array("d", _filled(hourly.get("wind_gusts_10m"), n)),
        rain_in=array("d", (v * rain_k for v in _filled(hourly.get("rain"), n))),
        snow_in=array("d", (v * snow_k for v in _filled(hourly.get("snowfall"), n))),
        weather_code=array("i", (int(v) for v in _filled(hourly.get("weather_code"), n))),
    )


# --------------------------------------------------------------------------- #
# Fetching
# --------------------------------------------------------------------------- #
def forecast_window(departure: datetime, max_duration_s: float, now: datetime) -> tuple[date, date]:
    """``min(today, departure) .. max(dep + trip, dep + 48h) + 1 day`` (API-clamped)."""
    start = min(now.date(), departure.date())
    end_dt = max(departure + timedelta(seconds=max_duration_s), departure + timedelta(hours=48))
    end = end_dt.date() + timedelta(days=1)
    end = min(end, now.date() + timedelta(days=FORECAST_MAX_END_DAYS))
    return start, max(start, end)


def _fetch_batch(points: Sequence[Point], start: date, end: date) -> list[HourlySeries]:
    params = {
        "latitude": ",".join(f"{lat:.2f}" for lat, _ in points),
        "longitude": ",".join(f"{lon:.2f}" for _, lon in points),
        "hourly": HOURLY_VARS,
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "temperature_unit": "fahrenheit",
        "timezone": "UTC",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
    }
    if settings.OPEN_METEO_API_KEY:  # commercial plan (customer-api.open-meteo.com)
        params["apikey"] = settings.OPEN_METEO_API_KEY
    url = f"{settings.OPEN_METEO_BASE_URL.rstrip('/')}/v1/forecast"
    payload = get_json(url, params, timeout=20.0, retries=3, backoff=0.8, provider="Open-Meteo")
    locations = normalize_payload(payload)
    if len(locations) != len(points):
        raise UpstreamError(f"Open-Meteo returned {len(locations)} locations for {len(points)} requested")
    return [parse_location(loc) for loc in locations]


def fetch_hourly(points: Iterable[Point], start: date, end: date) -> dict[Point, HourlySeries]:
    """Hourly series for every (snapped) point. Cached; misses fetched in batches of
    45 coordinates with at most 4 concurrent requests."""
    unique = list(dict.fromkeys(points))
    result: dict[Point, HourlySeries] = {}
    missing: list[Point] = []
    for p in unique:
        hit = _cache.get((p, start, end))
        if hit is None:
            missing.append(p)
        else:
            result[p] = hit
    if missing:
        batches = [missing[i : i + BATCH_SIZE] for i in range(0, len(missing), BATCH_SIZE)]
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            for batch, series_list in zip(batches, executor.map(lambda b: _fetch_batch(b, start, end), batches)):
                for p, series in zip(batch, series_list):
                    _cache.set((p, start, end), series)
                    result[p] = series
    logger.info("Weather: %d points (%d cached, %d fetched)", len(unique), len(unique) - len(missing), len(missing))
    return result


def clear_cache() -> None:
    _cache.clear()
