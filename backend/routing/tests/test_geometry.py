import math

import pytest

from routing import geometry as geo
from routing import risk


def straight_track(total_miles=100.0, n=201, lat=40.0, duration_s=6000.0, durations=None):
    """East-bound straight line of ``total_miles`` with ``n`` vertices."""
    deg = total_miles / (geo.EARTH_RADIUS_MI * math.radians(1) * math.cos(math.radians(lat)))
    coords = [(-100 + deg * i / (n - 1), lat) for i in range(n)]
    seg_m = [geo.haversine_miles(a[1], a[0], b[1], b[0]) * geo.METERS_PER_MILE for a, b in zip(coords, coords[1:])]
    return geo.build_track(coords, sum(seg_m), duration_s, seg_m, durations)


def test_haversine_known_distance():
    # Chicago -> New York great-circle ~ 711 mi
    d = geo.haversine_miles(41.8781, -87.6298, 40.7128, -74.0060)
    assert 709 < d < 714
    assert geo.haversine_miles(10, 10, 10, 10) == 0


@pytest.mark.parametrize(
    "interval, total, expected",
    [
        (10, 35.0, [0, 10, 20, 30, 35.0]),
        (25, 100.0, [0, 25, 50, 75, 100.0]),
        (50, 120.4, [0, 50, 100, 120.4]),
        (25, 10.0, [0, 10.0]),
        (50, 50.0, [0, 50.0]),
        (10, 0.0, [0.0]),
    ],
)
def test_checkpoint_miles_exact(interval, total, expected):
    assert geo.checkpoint_miles(total, interval) == pytest.approx(expected)


@pytest.mark.parametrize("bad", [0, 5, 15, 20, 30, 100, True, 25.5])
def test_interval_validation(bad):
    with pytest.raises(ValueError):
        geo.validate_interval(bad)


@pytest.mark.parametrize("interval", [10, 25, 50])
def test_sampling_weights_and_monotonic_etas(interval):
    track = straight_track(total_miles=263.7, n=500, duration_s=4 * 3600)
    samples = geo.sample_checkpoints(track, interval)
    miles = [s.mile for s in samples]
    assert miles[0] == 0 and miles[-1] == pytest.approx(263.7)
    assert all(b - a == pytest.approx(interval) for a, b in zip(miles[:-2], miles[1:-1]))
    weights = risk.checkpoint_weights(miles, track.total_miles)
    assert sum(weights) == pytest.approx(track.total_miles)
    offsets = [s.offset_seconds for s in samples]
    assert offsets[0] == 0 and offsets[-1] == pytest.approx(4 * 3600)
    assert all(b > a for a, b in zip(offsets, offsets[1:]))
    # endpoints are the real route endpoints
    assert (samples[0].lon, samples[0].lat) == track.coords[0]
    assert samples[-1].lon == pytest.approx(track.coords[-1][0])


def test_eta_uses_segment_annotations():
    # first half driven at 3x the time of second half
    n = 101
    durations = [3.0] * 50 + [1.0] * 50
    track = straight_track(total_miles=100, n=n, duration_s=200.0, durations=durations)
    assert geo.seconds_at_mile(track, 50) == pytest.approx(150.0)
    assert geo.seconds_at_mile(track, 25) == pytest.approx(75.0)
    assert geo.seconds_at_mile(track, 75) == pytest.approx(175.0)


def test_eta_distance_ratio_fallback_when_annotations_missing():
    track = straight_track(total_miles=100, n=101, duration_s=7200.0, durations=None)
    assert geo.seconds_at_mile(track, 50) == pytest.approx(3600.0)


def test_eta_rescaled_to_route_duration():
    # annotation durations sum to 100 but OSRM route duration is 120 (turn penalties)
    track = straight_track(total_miles=10, n=11, duration_s=120.0, durations=[10.0] * 10)
    assert track.total_seconds == 120.0
    assert geo.seconds_at_mile(track, 5) == pytest.approx(60.0)


def test_build_track_rejects_misaligned_annotations():
    coords = [(0, 0), (0.1, 0), (0.2, 0)]
    track = geo.build_track(coords, 20_000, 100, segment_distances_m=[1.0], segment_durations_s=[5.0])
    assert track.total_miles == pytest.approx(20_000 / geo.METERS_PER_MILE)
    assert geo.seconds_at_mile(track, track.total_miles / 2) == pytest.approx(50.0, rel=1e-3)


def test_position_interpolates_between_vertices():
    coords = [(0.0, 0.0), (1.0, 0.0)]
    track = geo.build_track(coords, 1000, 10)
    lon, lat = geo.position_at_mile(track, track.total_miles / 4)
    assert lon == pytest.approx(0.25) and lat == 0


def test_simplify_vertex_budget_and_endpoints():
    coords = [(i * 0.001, math.sin(i / 50.0) * 0.2) for i in range(5000)]
    idx = geo.simplify_indices(coords)
    assert 500 <= len(idx) <= 1200
    assert idx[0] == 0 and idx[-1] == len(coords) - 1
    assert idx == sorted(idx)
    short = coords[:300]
    assert geo.simplify(short) == short


def test_line_slice_endpoints_interpolated():
    coords = [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0)]
    cum = [0.0, 10.0, 20.0]
    part = geo.line_slice(coords, cum, 5.0, 15.0)
    assert part == [(0.5, 0.0), (1.0, 0.0), (1.5, 0.0)]


def test_via_point_is_perpendicular_to_chord():
    o, d = (-90.0, 40.0), (-80.0, 40.0)
    left = geo.perpendicular_via_point(o, d, 0.5, 0.2)
    right = geo.perpendicular_via_point(o, d, 0.5, -0.2)
    assert left[0] == pytest.approx(-85.0) and right[0] == pytest.approx(-85.0)
    assert left[1] > 40 > right[1]
    chord = 10 * math.cos(math.radians(40))
    assert left[1] - 40 == pytest.approx(0.2 * chord)


def test_route_similarity_and_backtracking():
    a = [(-90 + i * 0.01, 40.0) for i in range(1001)]
    b = [(-90 + i * 0.01, 40.0 + 0.0001) for i in range(1001)]  # same road
    c = [(-90 + i * 0.01, 40.0 + 1.5 * math.sin(math.pi * i / 1000)) for i in range(1001)]  # bowed
    assert geo.route_similarity(a, b) > 0.95
    assert geo.route_similarity(a, c) < 0.3
    assert geo.backtrack_miles(a) == 0
    spur = a[:500] + [(-85 + 0.0, 40 + k * 0.01) for k in range(1, 100)] + [(-85, 40 + k * 0.01) for k in range(99, 0, -1)] + a[500:]
    assert geo.backtrack_miles(spur) > 30


def test_corridor_bounds_padding_clamped():
    short = [[(-87.70, 41.85), (-87.60, 41.90)]]
    b = geo.corridor_bounds(short)
    assert b[1] == pytest.approx(41.85 - 0.25) and b[3] == pytest.approx(41.90 + 0.25)
    long = [[(-122.0, 47.0), (-74.0, 40.0)]]
    lb = geo.corridor_bounds(long)
    assert 40.0 - lb[1] == pytest.approx(1.25)  # max pad


@pytest.mark.parametrize(
    "bounds, wide",
    [((-90, 40, -74, 43), True), ((-112, 33, -110, 47), False), ((-1, -1, 1, 1), None)],
)
def test_grid_shape_aspect_and_size(bounds, wide):
    rows, cols = geo.grid_shape(bounds)
    assert 64 <= rows * cols <= 90 and rows >= 3 and cols >= 3
    if wide is True:
        assert cols > rows
    elif wide is False:
        assert rows > cols


def test_grid_cell_centers_row_major_north_first():
    grid = geo.CorridorGrid((0.0, 0.0, 10.0, 5.0), rows=5, cols=10)
    centers = grid.cell_centers()
    assert len(centers) == 50
    assert centers[0] == pytest.approx((0.5, 4.5))
    assert centers[9] == pytest.approx((9.5, 4.5))
    assert centers[-1] == pytest.approx((9.5, 0.5))


def test_corridor_mask_smooth_falloff():
    route = [(-95 + i * 0.05, 40.0) for i in range(201)]  # -95 .. -85 at lat 40
    grid = geo.build_corridor_grid([route])
    mask = geo.corridor_mask(grid, [route])
    assert len(mask) == grid.rows * grid.cols
    assert all(0.0 <= m <= 1.0 for m in mask)
    centers = grid.cell_centers()
    inner = max(20.0, 0.75 * grid.cell_size_km)
    on = [m for c, m in zip(centers, mask) if geo.point_polyline_km(c, route) <= inner]
    assert on and min(on) == 1.0  # every cell the corridor passes through is fully on
    corners = [mask[0], mask[grid.cols - 1], mask[-grid.cols], mask[-1]]
    assert max(corners) < 0.1  # padded corners fade out
    assert any(0 < m < 1 for m in mask)  # smooth, not a hard edge
    far = geo.CorridorGrid((-96.0, 44.0, -84.0, 47.0), 4, 16)  # 4-7 degrees north of the route
    assert max(geo.corridor_mask(far, [route])) == 0.0
