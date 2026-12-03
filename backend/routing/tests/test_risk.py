import pytest

from routing import risk
from routing.risk import RiskLevel as R

L, M, H, S, N = R.LOW, R.MODERATE, R.HIGH, R.SEVERE, R.NO_TRAVEL


def test_risk_level_order_keys_and_labels():
    assert [int(level) for level in R] == [0, 1, 2, 3, 4]
    assert [level.key for level in R] == ["low", "moderate", "high", "severe", "no_travel"]
    assert [level.label for level in R] == ["Low", "Moderate", "High", "Severe", "No Travel"]
    assert risk.RISK_KEYS == ("low", "moderate", "high", "severe", "no_travel")


# ---------------------------------------------------------------- thresholds
@pytest.mark.parametrize(
    "wind, expected",
    [
        (0, L), (24.9, L), (24.99, L), (25, M), (25.01, M), (34.7, M), (34.99, M),
        (35, H), (35.01, H), (44.9, H), (44.99, H), (45, S), (45.01, S), (54.9, S),
        (54.99, S), (55, N), (55.01, N), (90, N),
    ],
)
def test_wind_thresholds(wind, expected):
    assert risk.classify_wind(wind) == expected


@pytest.mark.parametrize(
    "rain, expected",
    [
        (0, L), (0.09, L), (0.099, L), (0.10, M), (0.11, M), (0.25, M), (0.251, H), (0.26, H),
        (0.50, H), (0.501, S), (0.51, S), (1.00, S), (1.001, N), (1.01, N), (3.0, N),
    ],
)
def test_rain_thresholds(rain, expected):
    assert risk.classify_rain(rain) == expected


@pytest.mark.parametrize(
    "snow, expected",
    [
        (0, L), (0.49, L), (0.499, L), (0.5, M), (0.51, M), (1.0, M), (1.01, H), (2.0, H),
        (2.01, S), (3.0, S), (3.01, N), (6.0, N),
    ],
)
def test_snow_thresholds(snow, expected):
    assert risk.classify_snow(snow) == expected


# ---------------------------------------------------------------- load escalation
@pytest.mark.parametrize(
    "wind, load, expected, escalated",
    [
        # 45-54 mph: > 30,000 lb -> No Travel; exactly 30,000 does not escalate
        (45, 30_000, S, False),
        (45, 30_001, N, True),
        (50, 29_999, S, False),
        (54.9, 30_001, N, True),
        (54.99, 80_000, N, True),
        # 35-44 mph: > 40,000 lb -> Severe; exactly 40,000 does not escalate
        (35, 40_000, H, False),
        (35, 40_001, S, True),
        (44.9, 40_000, H, False),
        (44.9, 40_001, S, True),
        (40, 35_000, H, False),  # > 30k alone is irrelevant at 35-44 mph
        # >= 55 mph: No Travel at any weight (base rule, not an escalation)
        (55, 0, N, False),
        (55, 30_000, N, False),
        (70, 80_000, N, False),
        # below 35 mph: never escalated
        (34.99, 80_000, M, False),
        (10, 80_000, L, False),
    ],
)
def test_load_escalation_boundaries(wind, load, expected, escalated):
    level, was_escalated = risk.apply_load_escalation(wind, load)
    assert level == expected
    assert was_escalated is escalated


# ---------------------------------------------------------------- combined checkpoint risk
def test_combined_risk_is_max_of_factors():
    a = risk.assess_checkpoint(wind_mph=26, rain_in_hr=0.3, snow_in_hr=1.5, load_weight_lbs=10_000)
    assert (a.wind, a.rain, a.snow, a.overall) == (M, H, H, H)
    assert a.dominant_factor == "rain"  # tie between rain & snow resolves in rule-table order


def test_combined_low_has_no_dominant_factor():
    a = risk.assess_checkpoint(5, 0.0, 0.0, 80_000)
    assert a.overall == L and a.dominant_factor == "none" and not a.load_escalated
    assert "below thresholds" in a.reasons[0]


def test_load_escalation_reason_and_dominance():
    a = risk.assess_checkpoint(wind_mph=47.3, rain_in_hr=0.12, snow_in_hr=0.0, load_weight_lbs=42_000)
    assert a.wind_base == S and a.wind == N and a.overall == N
    assert a.load_escalated and a.dominant_factor == "wind"
    joined = " ".join(a.reasons)
    assert "42,000 lb > 30,000 lb" in joined and "Severe → No Travel" in joined
    assert "Rain 0.12 in/hr" in joined


def test_severe_escalation_reason_mentions_40k():
    a = risk.assess_checkpoint(38, 0, 0, 40_001)
    assert a.overall == S and a.load_escalated
    assert any("40,001 lb > 40,000 lb" in r and "High → Severe" in r for r in a.reasons)


def test_snow_can_dominate_escalated_wind():
    a = risk.assess_checkpoint(40, 0, 3.5, 45_000)
    assert a.wind == S and a.snow == N and a.overall == N and a.dominant_factor == "snow"
    assert a.load_escalated  # escalation still reported even when not the max factor


def test_wind_55_reason():
    a = risk.assess_checkpoint(55, 0, 0, 0)
    assert a.overall == N and not a.load_escalated
    assert "≥ 55 mph" in a.reasons[0]


# ---------------------------------------------------------------- Voronoi weights
def test_weights_regular_interval():
    w = risk.checkpoint_weights([0, 25, 50, 75, 100], 100)
    assert w == [12.5, 25, 25, 25, 12.5]
    assert sum(w) == 100


def test_weights_irregular_last_segment():
    w = risk.checkpoint_weights([0, 25, 50, 60.4], 60.4)
    assert w == pytest.approx([12.5, 25, 17.7, 5.2])
    assert sum(w) == pytest.approx(60.4)


@pytest.mark.parametrize("markers,total", [([0.0], 0.0), ([0.0, 7.3], 7.3), ([0.0, 10.0, 12.0], 12.0)])
def test_weights_short_routes(markers, total):
    w = risk.checkpoint_weights(markers, total)
    assert len(w) == len(markers)
    assert sum(w) == pytest.approx(total)
    if len(markers) == 2:
        assert w == pytest.approx([total / 2, total / 2])


def test_single_checkpoint_weight_is_total():
    assert risk.checkpoint_weights([0.0], 5.0) == [5.0]
    assert risk.checkpoint_weights([], 5.0) == []


def test_intervals_partition_route():
    iv = risk.checkpoint_intervals([0, 10, 20, 23], 23)
    assert iv[0] == (0.0, 5.0)
    assert iv[-1] == (21.5, 23.0)
    for (a, b), (c, d) in zip(iv, iv[1:]):
        assert b == pytest.approx(c)


def test_round_preserving_sum_exact():
    vals = [100 / 3, 100 / 3, 100 / 3]
    out = risk.round_preserving_sum(vals, 100)
    assert round(sum(out), 2) == 100.0
    assert sorted(out) == [33.33, 33.33, 33.34]


def test_aggregate_route_risk_sums_and_average():
    markers = [0, 25, 50, 75, 100]
    levels = [L, M, H, S, N]
    assessed = [_fake(level) for level in levels]
    prof = risk.aggregate_route_risk(markers, 100, assessed)
    assert prof.risk_miles == {"low": 12.5, "moderate": 25.0, "high": 25.0, "severe": 25.0, "no_travel": 12.5}
    assert round(sum(prof.risk_miles.values()), 2) == 100.0
    # (12.5*0 + 25*1 + 25*2 + 25*3 + 12.5*4) / 100 = 2.0
    assert prof.average_risk == 2.0
    assert prof.max_risk == N


def test_aggregate_handles_float_totals_exactly():
    markers = [0, 10, 20, 30, 33.337]
    assessed = [_fake(L), _fake(M), _fake(L), _fake(M), _fake(H)]
    prof = risk.aggregate_route_risk(markers, 33.337, assessed)
    assert round(sum(prof.risk_miles.values()), 2) == round(33.337, 2)


def _fake(level, escalated=False):
    return risk.CheckpointRisk(level, level, level, L, L, escalated, "wind", ("x",))


# ---------------------------------------------------------------- ranking
def _cand(cid, nt=0.0, sev=0.0, high=0.0, avg=0.0, dur=3600.0, low=None, max_risk=None):
    total = 500.0
    low_v = total - nt - sev - high if low is None else low
    rm = {"low": low_v, "moderate": 0.0, "high": high, "severe": sev, "no_travel": nt}
    mr = max_risk or (N if nt else S if sev else H if high else L)
    prof = risk.RouteRiskProfile(rm, avg, mr, 0)
    return risk.RouteCandidate(cid, f"Route {cid.upper()}", f"via I-{ord(cid)}", dur, prof)


def test_rank_tier1_no_travel_wins_over_everything():
    a = _cand("a", nt=5.0, sev=0, high=0, avg=0.1, dur=1000)
    b = _cand("b", nt=0.0, sev=100, high=100, avg=2.5, dur=9000)
    res = risk.rank_routes([a, b])
    assert [c.id for c in res.ordered] == ["b", "a"]
    assert res.decided_by == "no_travel"
    assert "0 No Travel miles vs 5 No Travel miles" in res.recommendation_reason
    assert not res.no_travel_advisory


def test_rank_tier2_severe():
    a = _cand("a", sev=42.5, avg=0.5, dur=1000)
    b = _cand("b", sev=0.0, high=300, avg=1.9, dur=5000)
    res = risk.rank_routes([a, b])
    assert res.ordered[0].id == "b" and res.decided_by == "severe"
    assert "0 Severe miles vs 42.5 Severe miles on Route A" in res.recommendation_reason
    assert res.recommendation_reason.startswith("Tied on No Travel miles;")


def test_rank_tier3_high():
    a = _cand("a", sev=10, high=50, avg=0.3, dur=1000)
    b = _cand("b", sev=10, high=20, avg=0.9, dur=5000)
    res = risk.rank_routes([a, b])
    assert res.ordered[0].id == "b" and res.decided_by == "high"
    assert "Tied on No Travel and Severe miles" in res.recommendation_reason


def test_rank_tier4_average_risk():
    a = _cand("a", high=20, avg=0.61, dur=1000)
    b = _cand("b", high=20, avg=0.42, dur=5000)
    res = risk.rank_routes([a, b])
    assert res.ordered[0].id == "b" and res.decided_by == "average_risk"
    assert "0.42 vs 0.61" in res.recommendation_reason


def test_rank_tier5_duration_all_low():
    a = _cand("a", dur=10_000)
    b = _cand("b", dur=10_000 - 44 * 60)
    res = risk.rank_routes([a, b])
    assert res.ordered[0].id == "b" and res.decided_by == "duration"
    assert res.recommendation_reason.startswith("Tied on Low risk;")
    assert "fastest travel time by 44 min" in res.recommendation_reason


def test_rank_duration_with_nonlow_tie_wording():
    a = _cand("a", high=10, avg=0.2, dur=7200)
    b = _cand("b", high=10, avg=0.2, dur=3600)
    res = risk.rank_routes([a, b])
    assert res.ordered[0].id == "b"
    assert "Tied on risk exposure" in res.recommendation_reason and "1 h" in res.recommendation_reason


def test_rank_three_routes_full_order_and_stability():
    a = _cand("a", dur=5000)
    b = _cand("b", dur=5000)
    c = _cand("c", sev=1, dur=100)
    res = risk.rank_routes([a, b, c])
    assert [x.id for x in res.ordered] == ["a", "b", "c"]  # identical keys keep input order
    assert res.decided_by == "tie"


def test_rank_miles_compared_at_display_precision():
    a = _cand("a", sev=10.004, dur=1000)
    b = _cand("b", sev=10.001, dur=2000)
    res = risk.rank_routes([a, b])  # both display as 10 mi -> falls through to duration
    assert res.ordered[0].id == "a" and res.decided_by == "duration"


def test_no_travel_advisory_when_all_routes_blocked():
    a = _cand("a", nt=30, dur=1000)
    b = _cand("b", nt=12.5, dur=2000)
    c = _cand("c", nt=50, dur=500)
    res = risk.rank_routes([a, b, c])
    assert res.no_travel_advisory is True
    assert res.ordered[0].id == "b"
    assert "Delay departure" in res.advisory_message and "Route B" in res.advisory_message
    assert "12.5 mi" in res.advisory_message


def test_no_advisory_when_one_route_clear():
    res = risk.rank_routes([_cand("a", nt=30), _cand("b", nt=0)])
    assert res.no_travel_advisory is False and res.advisory_message is None


def test_single_route():
    res = risk.rank_routes([_cand("a")])
    assert res.decided_by == "only_route"


def test_format_duration():
    assert risk.format_duration(44 * 60) == "44 min"
    assert risk.format_duration(3600) == "1 h"
    assert risk.format_duration(3600 + 5 * 60) == "1 h 5 min"
    assert risk.format_duration(20) == "20 s"
