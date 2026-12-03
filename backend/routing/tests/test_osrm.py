import pytest

from routing import geometry as geo
from routing.clients import osrm

from .fakes import osrm_route

CHI, NYC = (-87.6298, 41.8781), (-74.0060, 40.7128)


@pytest.mark.parametrize(
    "ref, expected",
    [("I 80", "I-80"), ("I 90;I 94", "I-90"), ("US 30", "US-30"), ("I-95", "I-95"), ("NJTP", "NJTP")],
)
def test_normalize_ref(ref, expected):
    assert osrm.normalize_ref(ref) == expected


def test_road_breakdown_orders_by_distance_and_adds_direction():
    legs = [
        {
            "steps": [
                {"distance": 1000, "ref": "I 80", "name": "", "geometry": {"coordinates": [[-87, 41], [-86, 41]]}},
                {"distance": 50000, "ref": "I 80", "name": "", "geometry": {"coordinates": [[-86, 41], [-80, 41]]}},
                {"distance": 30000, "ref": "I 71", "name": "", "geometry": {"coordinates": [[-80, 41], [-80, 39]]}},
                {"distance": 90000, "ref": None, "name": "Main Street", "geometry": {"coordinates": [[-80, 39], [-79, 39]]}},
            ]
        }
    ]
    roads = osrm.road_breakdown(legs)
    assert [r[0] for r in roads] == ["I-80 E", "I-71 S", "Main Street"]  # numbered highways first
    assert roads[0][1] == pytest.approx(51000 / geo.METERS_PER_MILE)


def test_parse_route_concatenates_leg_annotations():
    raw = osrm_route([CHI, (-80.0, 43.0), NYC], per_leg=50)
    route = osrm.parse_route(raw)
    assert len(route.coords) == 101
    assert route.track.total_seconds == pytest.approx(raw["duration"])
    assert route.track.total_miles == pytest.approx(raw["distance"] / geo.METERS_PER_MILE)


def test_parse_route_falls_back_without_annotations():
    raw = osrm_route([CHI, NYC], per_leg=40)
    for leg in raw["legs"]:
        del leg["annotation"]
    route = osrm.parse_route(raw)
    half = route.track.total_miles / 2
    assert geo.seconds_at_mile(route.track, half) == pytest.approx(raw["duration"] / 2, rel=1e-3)


def test_guarantees_three_distinct_routes_via_perpendicular_points(fake_upstream):
    fake = fake_upstream(direct_routes=1)
    routes = osrm.get_distinct_routes(CHI, NYC)
    assert len(routes) == 3
    assert routes[0].source == "osrm" and {r.source for r in routes[1:]} == {"via"}
    for i in range(3):
        for j in range(i + 1, 3):
            assert geo.route_similarity(routes[i].coords, routes[j].coords) <= osrm.MAX_SIMILARITY
    shortest = routes[0].distance_m
    assert all(r.distance_m <= osrm.MAX_DETOUR_RATIO * shortest for r in routes)
    via_calls = [c for c in fake.calls if c[0].count(";") == 2]
    assert via_calls and all(c[1]["alternatives"] == "false" for c in via_calls)
    direct = [c for c in fake.calls if c[0].count(";") == 1][0]
    assert direct[1]["alternatives"] == 3 and direct[1]["overview"] == "full"
    assert direct[1]["annotations"] == "duration,distance" and direct[1]["steps"] == "true"
    # names are unique and driver-friendly
    assert len({r.name for r in routes}) == 3
    assert all(r.name.startswith("via ") for r in routes)


def test_uses_osrm_alternatives_first(fake_upstream):
    fake_upstream(direct_routes=2)
    routes = osrm.get_distinct_routes(CHI, NYC)
    assert [r.source for r in routes] == ["osrm", "osrm", "via"]


def test_rejects_extreme_detours_and_duplicates(monkeypatch):
    base = osrm.parse_route(osrm_route([CHI, NYC]))
    duplicate = osrm.parse_route(osrm_route([CHI, (-80.8, 41.3), NYC]))  # ~same corridor
    detour = osrm.parse_route(osrm_route([CHI, (-81.0, 53.0), NYC]))  # far into Canada
    assert not osrm._is_usable(detour, base.distance_m)
    chosen, cells = [base], [geo.corridor_cells(base.coords)]
    assert geo.route_similarity(base.coords, duplicate.coords) > 0.85
    assert osrm._try_add(duplicate, chosen, cells, osrm.MAX_SIMILARITY) is False
    assert len(chosen) == 1


def test_no_route_raises(monkeypatch):
    monkeypatch.setattr(osrm, "_request", lambda pts, alternatives: [])
    with pytest.raises(osrm.NoRouteError):
        osrm.get_distinct_routes(CHI, NYC)


def test_routes_are_cached(fake_upstream):
    fake = fake_upstream()
    osrm.get_distinct_routes(CHI, NYC)
    n = len(fake.calls)
    osrm.get_distinct_routes(CHI, NYC)
    assert len(fake.calls) == n


def test_malformed_via_candidate_is_skipped(fake_upstream, monkeypatch):
    fake = fake_upstream(direct_routes=1)
    seen = {"bad": False}

    def flaky(url, params=None, headers=None, timeout=None):
        if url.count(";") == 2 and not seen["bad"]:
            seen["bad"] = True
            import httpx

            return httpx.Response(200, json={"code": "Ok", "routes": [{"distance": 1}]}, request=httpx.Request("GET", url))
        return fake(url, params, headers, timeout)

    monkeypatch.setattr("routing.clients.http.httpx.get", flaky)
    routes = osrm.get_distinct_routes(CHI, NYC)
    assert seen["bad"] and len(routes) == 3
