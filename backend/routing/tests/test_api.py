from datetime import datetime, timedelta, timezone

import pytest
from rest_framework.test import APIClient

from .fakes import wind_by_longitude

CHI = {"lat": 41.8781, "lon": -87.6298, "label": "Chicago, IL"}
NYC = {"lat": 40.7128, "lon": -74.0060, "label": "New York, NY"}


def _departure(hours=2):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _body(**overrides):
    body = {
        "origin": CHI,
        "destination": NYC,
        "departure_time": _departure(),
        "load_weight_lbs": 42000,
        "interval_miles": 25,
    }
    body.update(overrides)
    return body


@pytest.fixture
def client():
    return APIClient()


def test_health(client):
    res = client.get("/api/health/")
    assert res.status_code == 200 and res.json() == {"status": "ok"}


def test_geocode(client, fake_upstream):
    fake = fake_upstream()
    res = client.get("/api/geocode/", {"q": "Chicago"})
    assert res.status_code == 200
    top = res.json()["results"][0]
    assert top == {"label": "Chicago, IL", "city": "Chicago", "state": "Illinois", "country": "United States", "lat": 41.8756, "lon": -87.6244}
    photon = [c for c in fake.calls if "photon" in c[0]][0]
    assert photon[1]["q"] == "Chicago" and photon[1]["limit"] == 6


def test_geocode_falls_back_to_nominatim(client, respond):
    calls = respond(
        (200, {"type": "FeatureCollection", "features": []}),
        (200, [{"lat": "39.7392", "lon": "-104.9903", "name": "Denver", "address": {"city": "Denver", "state": "Colorado", "country": "United States"}}]),
    )
    res = client.get("/api/geocode/", {"q": "Denver"})
    assert res.json()["results"][0]["label"] == "Denver, CO"
    assert "nominatim" in calls[1][0]


def test_geocode_validation(client):
    assert client.get("/api/geocode/").status_code == 400
    assert client.get("/api/geocode/", {"q": "a"}).status_code == 400


def test_analyze_full_contract(client, fake_upstream):
    fake_upstream(wind_fn=wind_by_longitude)
    res = client.post("/api/routes/analyze/", _body(), format="json")
    assert res.status_code == 200, res.content
    data = res.json()
    assert set(data) >= {"query", "recommended_route_id", "recommendation_reason", "no_travel_advisory", "advisory_message", "routes", "heatmap"}
    assert data["query"]["interval_miles"] == 25 and data["query"]["load_weight_lbs"] == 42000
    routes = data["routes"]
    assert len(routes) == 3
    assert [r["rank"] for r in routes] == [1, 2, 3]
    assert [r["is_recommended"] for r in routes] == [True, False, False]
    assert data["recommended_route_id"] == routes[0]["id"]
    assert len({r["id"] for r in routes}) == 3

    for r in routes:
        rm = r["risk_miles"]
        assert set(rm) == {"low", "moderate", "high", "severe", "no_travel"}
        assert round(sum(rm.values()), 2) == r["distance_miles"]  # exact
        assert 0 <= r["average_risk"] <= 4
        assert r["geometry"]["type"] == "LineString" and len(r["geometry"]["coordinates"]) >= 2
        assert r["risk_segments"]["type"] == "FeatureCollection"
        cps = r["checkpoints"]
        assert cps[0]["mile_marker"] == 0 and cps[-1]["mile_marker"] == r["distance_miles"]
        assert all(b["mile_marker"] - a["mile_marker"] == pytest.approx(25) for a, b in zip(cps[:-2], cps[1:-1]))
        assert round(sum(c["segment_miles"] for c in cps), 2) == r["distance_miles"]
        etas = [c["eta_utc"] for c in cps]
        assert etas == sorted(etas) and etas[0] == data["query"]["departure_time"]
        assert etas[-1] == r["eta_utc"]
        cp = cps[0]
        for key in ("index", "mile_marker", "segment_miles", "lat", "lon", "eta_utc", "wind_mph", "wind_gusts_mph",
                    "rain_in_hr", "snow_in_hr", "temp_f", "weather_code", "risk_level", "risk_score", "wind_risk",
                    "rain_risk", "snow_risk", "load_escalated", "dominant_factor", "reasons"):
            assert key in cp

    # 47 mph east of -80 with 42,000 lb -> load-escalated No Travel on every route
    assert all(r["risk_miles"]["no_travel"] > 0 for r in routes)
    assert all(r["load_escalated_checkpoints"] > 0 for r in routes)
    assert data["no_travel_advisory"] is True and "Delay departure" in data["advisory_message"]
    escalated = [c for c in routes[0]["checkpoints"] if c["load_escalated"]][0]
    assert escalated["risk_level"] == "no_travel" and escalated["wind_risk"] == "no_travel"
    assert escalated["wind_base_risk"] == "severe" and escalated["dominant_factor"] == "wind"

    hm = data["heatmap"]
    cells = hm["rows"] * hm["cols"]
    assert 64 <= cells <= 90
    assert hm["hours"] == list(range(49))
    for layer in ("wind", "rain", "snow"):
        assert len(hm[layer]) == 49 and all(len(row) == cells for row in hm[layer])
    assert len(hm["corridor_mask"]) == cells and max(hm["corridor_mask"]) == 1.0
    min_lon, min_lat, max_lon, max_lat = hm["bounds"]
    assert min_lon < -87.6 and max_lon > -74.0 and min_lat < 40.7 and max_lat > 41.9


def test_analyze_light_load_avoids_escalation(client, fake_upstream):
    fake_upstream(wind_fn=wind_by_longitude)
    data = client.post("/api/routes/analyze/", _body(load_weight_lbs=30000), format="json").json()
    assert data["no_travel_advisory"] is False
    assert all(r["risk_miles"]["no_travel"] == 0 and r["load_escalated_checkpoints"] == 0 for r in data["routes"])
    assert all(r["max_risk"] == "severe" for r in data["routes"])


def test_analyze_geocodes_string_locations(client, fake_upstream):
    fake_upstream()
    res = client.post("/api/routes/analyze/", _body(origin="Chicago", destination={"label": "New York"}), format="json")
    assert res.status_code == 200, res.content
    q = res.json()["query"]
    assert q["origin"]["label"] == "Chicago, IL" and q["destination"]["label"] == "New York, NY"


@pytest.mark.parametrize(
    "overrides, field",
    [
        ({"interval_miles": 30}, "interval_miles"),
        ({"interval_miles": "abc"}, "interval_miles"),
        ({"load_weight_lbs": 80001}, "load_weight_lbs"),
        ({"load_weight_lbs": -1}, "load_weight_lbs"),
        ({"origin": {"lat": 95, "lon": 0}}, "origin"),
        ({"origin": 12}, "origin"),
        ({"destination": ""}, "destination"),
    ],
)
def test_analyze_validation_errors(client, overrides, field):
    res = client.post("/api/routes/analyze/", _body(**overrides), format="json")
    assert res.status_code == 400
    assert res.json()["field"] == field


@pytest.mark.parametrize("days", [-3, 14])
def test_analyze_departure_out_of_forecast_range(client, days):
    res = client.post("/api/routes/analyze/", _body(departure_time=_departure(days * 24)), format="json")
    assert res.status_code == 400
    assert res.json()["field"] == "departure_time" and "forecast range" in res.json()["error"]


def test_analyze_unknown_place(client, fake_upstream):
    fake_upstream()
    res = client.post("/api/routes/analyze/", _body(origin="Atlantis"), format="json")
    assert res.status_code == 400 and res.json()["field"] == "origin"


def test_analyze_same_point_rejected(client, fake_upstream):
    fake_upstream()
    res = client.post("/api/routes/analyze/", _body(destination=CHI), format="json")
    assert res.status_code == 400


def test_upstream_failure_is_502(client, respond):
    respond((503, {"message": "down"}))
    res = client.post("/api/routes/analyze/", _body(), format="json")
    assert res.status_code == 502


def test_spa_fallback_404_without_build(client, settings, tmp_path):
    settings.FRONTEND_DIST_DIR = tmp_path
    assert client.get("/some/client/route").status_code == 404
    (tmp_path / "index.html").write_text("<html>app</html>")
    res = client.get("/some/client/route")
    assert res.status_code == 200 and b"app" in b"".join(res.streaming_content)


def test_weather_rate_limit_is_503_with_guidance(client, fake_upstream, monkeypatch):
    fake = fake_upstream()

    def limited(url, params=None, headers=None, timeout=None):
        if "/v1/forecast" in url:
            import httpx

            return httpx.Response(429, json={"error": True, "reason": "limit"}, request=httpx.Request("GET", url))
        return fake(url, params, headers, timeout)

    monkeypatch.setattr("routing.clients.http.httpx.get", limited)
    res = client.post("/api/routes/analyze/", _body(), format="json")
    assert res.status_code == 503 and "rate limit" in res.json()["error"]


def test_geocode_no_match_survives_nominatim_outage(client, respond):
    respond((200, {"type": "FeatureCollection", "features": []}), (503, {"error": "down"}))
    res = client.get("/api/geocode/", {"q": "Nowhereville"})
    assert res.status_code == 200 and res.json()["results"] == []


def test_geocode_both_providers_down_is_502(client, respond):
    respond((503, {"error": "down"}))
    res = client.get("/api/geocode/", {"q": "Denver"})
    assert res.status_code == 502 and "error" in res.json()


def test_unexpected_error_is_json_500(client, monkeypatch):
    def boom(params):
        raise RuntimeError("kaboom")

    monkeypatch.setattr("routing.views.analyze", boom)
    res = client.post("/api/routes/analyze/", _body(), format="json")
    assert res.status_code == 500 and res["Content-Type"].startswith("application/json")
    assert "kaboom" not in res.json()["error"]


def test_malformed_json_uses_error_shape(client):
    res = client.post("/api/routes/analyze/", "{not json", content_type="application/json")
    assert res.status_code == 400 and set(res.json()) == {"error"}


def test_method_not_allowed_uses_error_shape(client):
    res = client.get("/api/routes/analyze/")
    assert res.status_code == 405 and "error" in res.json()


def test_unknown_api_path_is_json_404(client):
    res = client.get("/api/does-not-exist/")
    assert res.status_code == 404 and res.json() == {"error": "Not found."}


def test_missing_trailing_slash_redirects_not_404(client):
    res = client.get("/api/health")
    assert res.status_code == 301 and res["Location"].endswith("/api/health/")
