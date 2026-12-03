from datetime import date, datetime, timedelta, timezone

import pytest

from routing.clients import weather
from routing.clients.http import UpstreamError


def _loc(times, wind, rain=None, snow=None, snow_unit="inch", codes=None):
    n = len(times)
    return {
        "hourly_units": {"snowfall": snow_unit, "rain": "inch"},
        "hourly": {
            "time": times,
            "temperature_2m": [30.0 + i for i in range(n)],
            "wind_speed_10m": wind,
            "wind_gusts_10m": [None if w is None else w * 1.5 for w in wind],
            "rain": rain or [0.0] * n,
            "snowfall": snow or [0.0] * n,
            "weather_code": codes or [0] * n,
        },
    }


TIMES = ["2026-12-04T08:00", "2026-12-04T09:00", "2026-12-04T10:00"]
T8 = datetime(2026, 12, 4, 8, tzinfo=timezone.utc).timestamp()


def test_normalize_single_object_and_list():
    single = _loc(TIMES, [1, 2, 3])
    assert weather.normalize_payload(single) == [single]
    assert weather.normalize_payload([single, single]) == [single, single]
    with pytest.raises(UpstreamError):
        weather.normalize_payload({"error": True, "reason": "bad end_date"})
    with pytest.raises(UpstreamError):
        weather.normalize_payload("nope")


def test_snowfall_cm_converted_to_inches():
    s = weather.parse_location(_loc(TIMES, [0, 0, 0], snow=[2.54, 5.08, 0.0], snow_unit="cm"))
    assert s.snow_in == pytest.approx((1.0, 2.0, 0.0))
    s2 = weather.parse_location(_loc(TIMES, [0, 0, 0], snow=[1.0, 2.0, 0.0], snow_unit="inch"))
    assert s2.snow_in == pytest.approx((1.0, 2.0, 0.0))


def test_linear_interpolation_between_hours():
    s = weather.parse_location(
        _loc(TIMES, [20.0, 40.0, 60.0], rain=[0.0, 0.2, 0.4], snow=[1.0, 0.0, 0.0], codes=[1, 61, 71])
    )
    at = s.at(T8 + 15 * 60)  # 08:15
    assert at["wind_mph"] == pytest.approx(25.0)
    assert at["gust_mph"] == pytest.approx(37.5)
    assert at["rain_in_hr"] == pytest.approx(0.05)
    assert at["snow_in_hr"] == pytest.approx(0.75)
    assert at["temp_f"] == pytest.approx(30.25)
    assert at["weather_code"] == 1  # nearest hour (08:00)
    assert s.at(T8 + 45 * 60)["weather_code"] == 61  # nearest hour (09:00)
    assert s.at(T8 + 3600)["wind_mph"] == 40.0  # exact hour
    assert s.at(T8 - 7200)["wind_mph"] == 20.0  # clamped before
    assert s.at(T8 + 10 * 3600)["wind_mph"] == 60.0  # clamped after


def test_null_values_are_filled():
    s = weather.parse_location(_loc(TIMES, [None, 30.0, None]))
    assert tuple(s.wind_mph) == (30.0, 30.0, 30.0)


def test_forecast_window():
    now = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
    dep = datetime(2026, 12, 4, 8, tzinfo=timezone.utc)
    start, end = weather.forecast_window(dep, 15 * 3600, now)
    assert start == date(2026, 12, 3)
    assert end == date(2026, 12, 7)  # dep + 48h = Dec 6 08:00, +1 day
    start, end = weather.forecast_window(dep, 72 * 3600, now)
    assert end == date(2026, 12, 8)  # long trip beyond 48h
    past = datetime(2026, 12, 2, 8, tzinfo=timezone.utc)
    assert weather.forecast_window(past, 3600, now)[0] == date(2026, 12, 2)
    far = now + timedelta(days=13)
    assert weather.forecast_window(far, 3600, now)[1] == date(2026, 12, 18)  # API clamp


def test_snap_to_cache_grid():
    assert weather.snap(41.8781, -87.6298) == (41.9, -87.65)
    assert weather.snap(40.024, -74.026) == (40.0, -74.05)


def test_fetch_batches_of_45_with_cache(fake_upstream):
    fake = fake_upstream()
    pts = [(40.0 + i * 0.05, -90.0) for i in range(100)]
    start, end = date(2026, 12, 3), date(2026, 12, 5)
    out = weather.fetch_hourly(pts + pts[:10], start, end)
    assert len(out) == 100
    meteo_calls = [c for c in fake.calls if "/v1/forecast" in c[0]]
    assert sorted(len(c[1]["latitude"].split(",")) for c in meteo_calls) == [10, 45, 45]
    p = meteo_calls[0][1]
    assert p["wind_speed_unit"] == "mph" and p["precipitation_unit"] == "inch"
    assert p["temperature_unit"] == "fahrenheit" and p["timezone"] == "UTC"
    assert "snowfall" in p["hourly"] and "weather_code" in p["hourly"]
    # Second call is served entirely from cache
    weather.fetch_hourly(pts, start, end)
    assert len([c for c in fake.calls if "/v1/forecast" in c[0]]) == 3


def test_single_coordinate_object_response(fake_upstream):
    fake_upstream(snow_unit="cm", snow_fn=lambda lat, lon, t: 1.25)
    out = weather.fetch_hourly([(41.0, -88.0)], date(2026, 12, 3), date(2026, 12, 4))
    series = out[(41.0, -88.0)]
    assert series.snow_in[0] == pytest.approx(1.25)
    assert len(series.times) == 48


def test_retries_transient_errors(respond):
    ok = _loc(TIMES, [5, 5, 5])
    calls = respond((503, {"error": True}), (429, {"error": True}), (200, ok))
    out = weather.fetch_hourly([(10.0, 10.0)], date(2026, 12, 4), date(2026, 12, 4))
    assert len(calls) == 3 and tuple(out[(10.0, 10.0)].wind_mph) == (5.0, 5.0, 5.0)
    assert calls[0][2]["User-Agent"].startswith("WeatherAwareTruckRouting")


def test_error_after_retries_exhausted(respond):
    respond((500, {"error": True}))
    with pytest.raises(UpstreamError):
        weather.fetch_hourly([(10.0, 10.0)], date(2026, 12, 4), date(2026, 12, 4))


def test_rate_limit_fails_fast_with_flag(respond):
    calls = respond((429, {"error": True, "reason": "Minutely API request limit exceeded"}))
    with pytest.raises(UpstreamError) as info:
        weather.fetch_hourly([(10.0, 10.0)], date(2026, 12, 4), date(2026, 12, 4))
    assert info.value.rate_limited
    assert len(calls) == 2  # one retry, then give up instead of stalling the request
