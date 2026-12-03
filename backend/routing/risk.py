"""Pure, deterministic risk domain logic.

Everything in this module is side-effect free: no I/O, no clocks, no globals
mutated. It encodes the exact dispatch rules for checkpoint risk, load-weight
escalation, distance-weighted risk miles and route ranking.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Iterable, Sequence


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def key(self) -> str:
        return _KEYS[self]

    @property
    def label(self) -> str:
        return _LABELS[self]


_KEYS = {
    RiskLevel.LOW: "low",
    RiskLevel.MODERATE: "moderate",
    RiskLevel.HIGH: "high",
    RiskLevel.SEVERE: "severe",
    RiskLevel.NO_TRAVEL: "no_travel",
}
_LABELS = {
    RiskLevel.LOW: "Low",
    RiskLevel.MODERATE: "Moderate",
    RiskLevel.HIGH: "High",
    RiskLevel.SEVERE: "Severe",
    RiskLevel.NO_TRAVEL: "No Travel",
}
RISK_KEYS: tuple[str, ...] = tuple(_KEYS[level] for level in RiskLevel)

# Load escalation thresholds (strictly greater than).
HEAVY_LOAD_NO_TRAVEL_LBS = 30_000  # > 30,000 lb at 45-54 mph -> No Travel
HEAVY_LOAD_SEVERE_LBS = 40_000  # > 40,000 lb at 35-44 mph -> Severe


# --------------------------------------------------------------------------- #
# Base threshold classification
# --------------------------------------------------------------------------- #
def classify_wind(wind_mph: float) -> RiskLevel:
    """Half-open bands so fractional speeds (34.7, 44.9 mph) never fall in a gap."""
    if wind_mph < 25:
        return RiskLevel.LOW
    if wind_mph < 35:
        return RiskLevel.MODERATE
    if wind_mph < 45:
        return RiskLevel.HIGH
    if wind_mph < 55:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def classify_rain(rain_in_hr: float) -> RiskLevel:
    if rain_in_hr < 0.10:
        return RiskLevel.LOW
    if rain_in_hr <= 0.25:
        return RiskLevel.MODERATE
    if rain_in_hr <= 0.50:
        return RiskLevel.HIGH
    if rain_in_hr <= 1.00:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def classify_snow(snow_in_hr: float) -> RiskLevel:
    if snow_in_hr < 0.5:
        return RiskLevel.LOW
    if snow_in_hr <= 1.0:
        return RiskLevel.MODERATE
    if snow_in_hr <= 2.0:
        return RiskLevel.HIGH
    if snow_in_hr <= 3.0:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def apply_load_escalation(wind_mph: float, load_weight_lbs: float) -> tuple[RiskLevel, bool]:
    """Return (wind risk after load rules, whether the load escalated it)."""
    base = classify_wind(wind_mph)
    if base == RiskLevel.NO_TRAVEL:  # >= 55 mph: No Travel for any load
        return base, False
    if base == RiskLevel.SEVERE and load_weight_lbs > HEAVY_LOAD_NO_TRAVEL_LBS:
        return RiskLevel.NO_TRAVEL, True
    if base == RiskLevel.HIGH and load_weight_lbs > HEAVY_LOAD_SEVERE_LBS:
        return RiskLevel.SEVERE, True
    return base, False


# --------------------------------------------------------------------------- #
# Combined checkpoint risk
# --------------------------------------------------------------------------- #
_WIND_BANDS = {
    RiskLevel.MODERATE: "25–34 mph",
    RiskLevel.HIGH: "35–44 mph",
    RiskLevel.SEVERE: "45–54 mph",
    RiskLevel.NO_TRAVEL: "≥ 55 mph",
}
_RAIN_BANDS = {
    RiskLevel.MODERATE: "0.10–0.25 in/hr",
    RiskLevel.HIGH: ">0.25–0.50 in/hr",
    RiskLevel.SEVERE: ">0.50–1.00 in/hr",
    RiskLevel.NO_TRAVEL: "> 1.00 in/hr",
}
_SNOW_BANDS = {
    RiskLevel.MODERATE: "0.5–1.0 in/hr",
    RiskLevel.HIGH: ">1.0–2.0 in/hr",
    RiskLevel.SEVERE: ">2.0–3.0 in/hr",
    RiskLevel.NO_TRAVEL: "> 3.0 in/hr",
}


@dataclass(frozen=True)
class CheckpointRisk:
    overall: RiskLevel
    wind_base: RiskLevel
    wind: RiskLevel  # after load escalation
    rain: RiskLevel
    snow: RiskLevel
    load_escalated: bool
    dominant_factor: str  # wind | rain | snow | none
    reasons: tuple[str, ...]


def _fmt_lbs(lbs: float) -> str:
    return f"{lbs:,.0f} lb"


def assess_checkpoint(
    wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_weight_lbs: float
) -> CheckpointRisk:
    wind_base = classify_wind(wind_mph)
    wind, escalated = apply_load_escalation(wind_mph, load_weight_lbs)
    rain = classify_rain(rain_in_hr)
    snow = classify_snow(snow_in_hr)
    overall = max(wind, rain, snow)

    # Tie-break order for the dominant factor follows the rule table: wind, rain, snow.
    dominant = "none"
    if overall > RiskLevel.LOW:
        for name, level in (("wind", wind), ("rain", rain), ("snow", snow)):
            if level == overall:
                dominant = name
                break

    reasons: list[str] = []
    if wind_base == RiskLevel.NO_TRAVEL:
        reasons.append(f"Wind {wind_mph:.1f} mph ≥ 55 mph → No Travel for any load weight")
    elif wind_base > RiskLevel.LOW:
        reasons.append(
            f"Wind {wind_mph:.1f} mph is in the {wind_base.label} band ({_WIND_BANDS[wind_base]})"
        )
    if escalated:
        limit = HEAVY_LOAD_NO_TRAVEL_LBS if wind == RiskLevel.NO_TRAVEL else HEAVY_LOAD_SEVERE_LBS
        reasons.append(
            f"Load {_fmt_lbs(load_weight_lbs)} > {_fmt_lbs(limit)} with wind "
            f"{_WIND_BANDS[wind_base]} escalates wind risk {wind_base.label} → {wind.label}"
        )
    if rain > RiskLevel.LOW:
        reasons.append(
            f"Rain {rain_in_hr:.2f} in/hr is in the {rain.label} band ({_RAIN_BANDS[rain]})"
        )
    if snow > RiskLevel.LOW:
        reasons.append(
            f"Snow {snow_in_hr:.2f} in/hr is in the {snow.label} band ({_SNOW_BANDS[snow]})"
        )
    if not reasons:
        reasons.append("All conditions below thresholds (wind < 25 mph, rain < 0.10 in/hr, snow < 0.5 in/hr)")

    return CheckpointRisk(
        overall=overall,
        wind_base=wind_base,
        wind=wind,
        rain=rain,
        snow=snow,
        load_escalated=escalated,
        dominant_factor=dominant,
        reasons=tuple(reasons),
    )


# --------------------------------------------------------------------------- #
# Distance weighting
# --------------------------------------------------------------------------- #
def checkpoint_weights(mile_markers: Sequence[float], total_miles: float) -> list[float]:
    """Voronoi (midpoint) mileage each checkpoint represents along the route.

    First checkpoint covers [0, mid(d0, d1)], interior i covers
    [mid(d_{i-1}, d_i), mid(d_i, d_{i+1})], last covers [mid(d_{n-2}, d_{n-1}), total].
    Weights always sum to ``total_miles``.
    """
    n = len(mile_markers)
    if n == 0:
        return []
    if n == 1:
        return [float(total_miles)]
    bounds = [0.0]
    bounds.extend((mile_markers[i - 1] + mile_markers[i]) / 2.0 for i in range(1, n))
    bounds.append(float(total_miles))
    return [bounds[i + 1] - bounds[i] for i in range(n)]


def checkpoint_intervals(mile_markers: Sequence[float], total_miles: float) -> list[tuple[float, float]]:
    """[start, end] mileage interval of each checkpoint's Voronoi cell."""
    weights = checkpoint_weights(mile_markers, total_miles)
    out: list[tuple[float, float]] = []
    start = 0.0
    for w in weights:
        out.append((start, start + w))
        start += w
    if out:
        out[-1] = (out[-1][0], float(total_miles))
    return out


def round_preserving_sum(values: Sequence[float], total: float, decimals: int = 2) -> list[float]:
    """Round ``values`` to ``decimals`` so they sum exactly to ``round(total, decimals)``.

    Largest-remainder apportionment on integer hundredths; avoids the classic
    "risk miles add up to 789.99 of 790.00" display bug.
    """
    scale = 10**decimals
    target_units = round(total * scale)
    raw = [max(0.0, v) * scale for v in values]
    floors = [math.floor(r) for r in raw]
    remainder = target_units - sum(floors)
    order = sorted(range(len(raw)), key=lambda i: (raw[i] - floors[i], raw[i]), reverse=True)
    if remainder > 0:
        for i in order[:remainder]:
            floors[i] += 1
    elif remainder < 0:
        for i in reversed(order):
            if remainder == 0:
                break
            if floors[i] > 0:
                floors[i] -= 1
                remainder += 1
    return [f / scale for f in floors]


@dataclass(frozen=True)
class RouteRiskProfile:
    risk_miles: dict[str, float]  # keys = RISK_KEYS, rounded to 0.01 mi, sums to total
    average_risk: float  # 0.00 - 4.00, rounded to 0.01
    max_risk: RiskLevel
    load_escalated_checkpoints: int


def aggregate_route_risk(
    mile_markers: Sequence[float],
    total_miles: float,
    checkpoint_risks: Sequence[CheckpointRisk],
) -> RouteRiskProfile:
    if len(mile_markers) != len(checkpoint_risks):
        raise ValueError("mile_markers and checkpoint_risks must be the same length")
    weights = checkpoint_weights(mile_markers, total_miles)
    raw = {key: 0.0 for key in RISK_KEYS}
    weighted_score = 0.0
    for weight, risk in zip(weights, checkpoint_risks):
        raw[risk.overall.key] += weight
        weighted_score += weight * int(risk.overall)
    rounded = round_preserving_sum([raw[k] for k in RISK_KEYS], total_miles)
    average = weighted_score / total_miles if total_miles > 0 else 0.0
    max_risk = max((r.overall for r in checkpoint_risks), default=RiskLevel.LOW)
    return RouteRiskProfile(
        risk_miles=dict(zip(RISK_KEYS, rounded)),
        average_risk=round(average, 2),
        max_risk=max_risk,
        load_escalated_checkpoints=sum(1 for r in checkpoint_risks if r.load_escalated),
    )


# --------------------------------------------------------------------------- #
# Ranking & recommendation
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class RouteCandidate:
    id: str
    label: str  # "Route A"
    name: str  # "via I-80 E / I-90 E"
    duration_seconds: float
    profile: RouteRiskProfile


@dataclass
class RankingResult:
    ordered: list[RouteCandidate]
    recommendation_reason: str
    no_travel_advisory: bool
    advisory_message: str | None
    decided_by: str = field(default="")


def _centi(miles: float) -> int:
    return round(miles * 100)


def ranking_key(route: RouteCandidate) -> tuple[int, int, int, int, float]:
    rm = route.profile.risk_miles
    return (
        _centi(rm["no_travel"]),
        _centi(rm["severe"]),
        _centi(rm["high"]),
        round(route.profile.average_risk * 100),
        route.duration_seconds,
    )


def format_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{int(round(seconds))} s"
    minutes = int(round(seconds / 60.0))
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours} h {mins} min"
    if hours:
        return f"{hours} h"
    return f"{mins} min"


def _num(miles: float) -> str:
    return f"{miles:,.2f}".rstrip("0").rstrip(".")


def _mi(miles: float) -> str:
    return f"{_num(miles)} mi"


def _ref(route: RouteCandidate) -> str:
    return f"{route.label} ({route.name})" if route.name else route.label


def rank_routes(routes: Iterable[RouteCandidate]) -> RankingResult:
    indexed = list(routes)
    if not indexed:
        raise ValueError("rank_routes requires at least one route")
    # Stable sort: identical keys keep their input (OSRM) order.
    ordered = sorted(indexed, key=ranking_key)
    winner = ordered[0]

    advisory = all(_centi(r.profile.risk_miles["no_travel"]) > 0 for r in ordered)
    advisory_message = None
    if advisory:
        advisory_message = (
            "No-Travel conditions are forecast on every route "
            f"(least exposure: {_mi(winner.profile.risk_miles['no_travel'])} on {_ref(winner)}). "
            "Delay departure until conditions improve. If the trip cannot wait, "
            f"{winner.label} is the least hazardous option."
        )

    if len(ordered) == 1:
        return RankingResult(
            ordered, f"{_ref(winner)} is the only drivable route found.", advisory, advisory_message, "only_route"
        )

    runner = ordered[1]
    w, r = winner.profile.risk_miles, runner.profile.risk_miles
    tiers = (("no_travel", "No Travel"), ("severe", "Severe"), ("high", "High"))
    tied: list[str] = []
    for key, label in tiers:
        if _centi(w[key]) != _centi(r[key]):
            prefix = f"Tied on {_join(tied)} miles; " if tied else ""
            reason = (
                f"{prefix}{_ref(winner)} has the fewest {label} miles: "
                f"{_num(w[key])} {label} miles vs {_num(r[key])} {label} miles on {_ref(runner)}."
            )
            return RankingResult(ordered, reason, advisory, advisory_message, key)
        tied.append(label)

    wa, ra = winner.profile.average_risk, runner.profile.average_risk
    if round(wa * 100) != round(ra * 100):
        reason = (
            f"Tied on No Travel, Severe and High miles; {_ref(winner)} has the lowest average risk: "
            f"{wa:.2f} vs {ra:.2f} on {_ref(runner)}."
        )
        return RankingResult(ordered, reason, advisory, advisory_message, "average_risk")

    all_low = winner.profile.max_risk == RiskLevel.LOW and runner.profile.max_risk == RiskLevel.LOW
    tie_text = "Tied on Low risk" if all_low else "Tied on risk exposure (No Travel, Severe, High miles and average risk)"
    delta = runner.duration_seconds - winner.duration_seconds
    if round(delta) > 0:
        reason = (
            f"{tie_text}; {_ref(winner)} has the fastest travel time by {format_duration(delta)} "
            f"vs {_ref(runner)}."
        )
        return RankingResult(ordered, reason, advisory, advisory_message, "duration")

    reason = f"{tie_text} and effectively identical travel time with {_ref(runner)}; {winner.label} listed first."
    return RankingResult(ordered, reason, advisory, advisory_message, "tie")


def _join(labels: Sequence[str]) -> str:
    if len(labels) <= 1:
        return "".join(labels)
    return ", ".join(labels[:-1]) + " and " + labels[-1]
