"""Deterministic fake upstream HTTP (OSRM / Open-Meteo / Photon) for tests."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from urllib.parse import unquote

import httpx

from routing import geometry as geo


def _line(points, per_leg=120):
    coords = []
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        leg = [(x1 + (x2 - x1) * i / per_leg, y1 + (y2 - y1) * i / per_leg) for i in range(per_leg)]
        coords.extend(leg)
    coords.append(points[-1])
    return coords


def osrm_route(points, ref="I 80", per_leg=120, speed_mph=60.0):
    """A route visiting ``points`` (lon, lat) with one leg per consecutive pair."""
    legs, all_coords = [], []
    for k, (a, b) in enumerate(zip(points, points[1:])):
        leg_coords = _line([a, b], per_leg)
        dists = [geo.haversine_miles(p[1], p[0], q[1], q[0]) * geo.METERS_PER_MILE for p, q in zip(leg_coords, leg_coords[1:])]
        durs = [d / geo.METERS_PER_MILE / speed_mph * 3600 for d in dists]
        legs.append(
            {
                "distance": sum(dists),
                "duration": sum(durs),
                "annotation": {"distance": dists, "duration": durs},
                "steps": [
                    {
                        "distance": sum(dists),
                        "ref": ref if k == 0 else "US 30",
                        "name": "Interstate",
                        "geometry": {"type": "LineString", "coordinates": [list(leg_coords[0]), list(leg_coords[-1])]},
                    }
                ],
            }
        )
        all_coords.extend(leg_coords if k == 0 else leg_coords[1:])
    return {
        "distance": sum(l["distance"] for l in legs),
        "duration": sum(l["duration"] for l in legs),
        "geometry": {"type": "LineString", "coordinates": [list(c) for c in all_coords]},
        "legs": legs,
    }


def _parse_points(path: str):
    raw = unquote(path.split("/route/v1/driving/")[1])
    return [tuple(float(v) for v in pair.split(",")) for pair in raw.split(";")]


class FakeUpstream:
    """Callable replacement for ``httpx.get`` routing by URL."""

    def __init__(self, wind_fn=None, rain_fn=None, snow_fn=None, snow_unit="inch", direct_routes=1):
        self.calls: list[tuple[str, dict]] = []
        self.wind_fn = wind_fn or (lambda lat, lon, t: 10.0)
        self.rain_fn = rain_fn or (lambda lat, lon, t: 0.0)
        self.snow_fn = snow_fn or (lambda lat, lon, t: 0.0)
        self.snow_unit = snow_unit
        self.direct_routes = direct_routes

    def __call__(self, url, params=None, headers=None, timeout=None):
        params = dict(params or {})
        self.calls.append((url, params))
        request = httpx.Request("GET", url)
        if "/route/v1/driving/" in url:
            return httpx.Response(200, json=self._osrm(url), request=request)
        if "/v1/forecast" in url:
            return httpx.Response(200, json=self._meteo(params), request=request)
        if "photon" in url:
            return httpx.Response(200, json=self._photon(params), request=request)
        return httpx.Response(404, json={"error": "unknown"}, request=request)

    # -- OSRM -------------------------------------------------------------
    def _osrm(self, url):
        pts = _parse_points(url)
        if len(pts) == 2:
            o, d = pts
            routes = [osrm_route([o, d])]
            if self.direct_routes > 1:
                routes.append(osrm_route([o, geo.perpendicular_via_point(o, d, 0.5, 0.35), d], ref="I 76"))
            return {"code": "Ok", "routes": routes[: self.direct_routes]}
        o, via, d = pts
        north = (via[1] - (o[1] + d[1]) / 2) > 0
        return {"code": "Ok", "routes": [osrm_route(pts, ref="I 90" if north else "I 70")]}

    # -- Open-Meteo -------------------------------------------------------
    def _meteo(self, params):
        lats = [float(v) for v in params["latitude"].split(",")]
        lons = [float(v) for v in params["longitude"].split(",")]
        start = date.fromisoformat(params["start_date"])
        end = date.fromisoformat(params["end_date"])
        hours = int(((end - start).days + 1) * 24)
        t0 = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
        times = [t0 + timedelta(hours=h) for h in range(hours)]
        snow_div = 2.54 if self.snow_unit == "cm" else 1.0
        locs = []
        for lat, lon in zip(lats, lons):
            locs.append(
                {
                    "latitude": lat,
                    "longitude": lon,
                    "hourly_units": {"time": "iso8601", "snowfall": self.snow_unit, "rain": "inch", "wind_speed_10m": "mp/h"},
                    "hourly": {
                        "time": [t.strftime("%Y-%m-%dT%H:%M") for t in times],
                        "temperature_2m": [30.0 for _ in times],
                        "wind_speed_10m": [self.wind_fn(lat, lon, t) for t in times],
                        "wind_gusts_10m": [self.wind_fn(lat, lon, t) * 1.4 for t in times],
                        "rain": [self.rain_fn(lat, lon, t) for t in times],
                        "snowfall": [self.snow_fn(lat, lon, t) * snow_div for t in times],
                        "weather_code": [3 for _ in times],
                    },
                }
            )
        return locs[0] if len(locs) == 1 else locs

    # -- Photon -----------------------------------------------------------
    def _photon(self, params):
        q = params.get("q", "").lower()
        places = {
            "chicago": ("Chicago", "Illinois", -87.6244, 41.8756),
            "new york": ("New York", "New York", -74.0060, 40.7128),
        }
        feats = []
        for key, (name, state, lon, lat) in places.items():
            if key in q:
                feats.append(
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [lon, lat]},
                        "properties": {"name": name, "state": state, "country": "United States", "type": "city"},
                    }
                )
        return {"type": "FeatureCollection", "features": feats}


def wind_by_longitude(lat, lon, t):
    """Calm in the west, gale in the east of a Chicago -> NYC style corridor."""
    return 47.0 if lon > -80.0 else 12.0


def sinusoid(lat, lon, t):
    return 20 + 10 * math.sin(t.timestamp() / 3600.0)
