"""Risk classification — exact thresholds from the assessment spec.

Levels: 0 Low, 1 Moderate, 2 High, 3 Severe, 4 No Travel.
Boundary rule: lower bound inclusive (25 mph = Moderate, 0.10 in/hr rain =
Moderate, 1.00 in/hr rain = Severe because No Travel is *above* 1.00,
3.0 in/hr snow = Severe because No Travel is above 3.0).
"""
from dataclasses import dataclass

LABELS = ["Low", "Moderate", "High", "Severe", "No Travel"]


def wind_risk(wind_mph: float) -> int:
    if wind_mph < 25:
        return 0
    if wind_mph < 35:
        return 1
    if wind_mph < 45:
        return 2
    if wind_mph < 55:
        return 3
    return 4


def rain_risk(rain_in_hr: float) -> int:
    if rain_in_hr < 0.10:
        return 0
    if rain_in_hr < 0.25:
        return 1
    if rain_in_hr < 0.50:
        return 2
    if rain_in_hr <= 1.00:
        return 3
    return 4


def snow_risk(snow_in_hr: float) -> int:
    if snow_in_hr < 0.5:
        return 0
    if snow_in_hr < 1.0:
        return 1
    if snow_in_hr < 2.0:
        return 2
    if snow_in_hr <= 3.0:
        return 3
    return 4


@dataclass
class CheckpointRisk:
    level: int
    label: str
    wind_level: int
    rain_level: int
    snow_level: int
    load_adjusted: bool


def checkpoint_risk(wind_mph, rain_in_hr, snow_in_hr, load_weight_lb) -> CheckpointRisk:
    """Checkpoint risk = max(wind, rain, snow), then load rules applied.

    Load rules (spec):
    - >=55 mph wind -> No Travel for any load (already covered by wind_risk).
    - 45-54 mph wind + load > 30,000 lb -> No Travel.
    - 35-44 mph wind + load > 40,000 lb -> at least Severe.
    Load adjustment never lowers a risk raised by rain/snow.
    """
    w, r, s = wind_risk(wind_mph), rain_risk(rain_in_hr), snow_risk(snow_in_hr)
    level = max(w, r, s)
    adjusted = False
    if 45 <= wind_mph < 55 and load_weight_lb > 30000 and level < 4:
        level, adjusted = 4, True
    elif 35 <= wind_mph < 45 and load_weight_lb > 40000 and level < 3:
        level, adjusted = 3, True
    return CheckpointRisk(level, LABELS[level], w, r, s, adjusted)


def summarize_route(checkpoints, duration_seconds):
    """Aggregate miles-by-risk for a route.

    Each checkpoint carries `segment_miles`: the length of road it represents
    (distance to the next checkpoint; the final checkpoint represents 0 mi).
    Recommendation ordering (spec + documented No Travel choice):
      1. fewest No Travel miles  (No Travel is worse than Severe, so it is
         the primary key rather than being folded into Severe miles)
      2. fewest Severe miles
      3. fewest High miles
      4. lowest mileage-weighted average risk score
      5. shortest travel time
    """
    miles = {label: 0.0 for label in LABELS}
    weighted = 0.0
    total = 0.0
    for cp in checkpoints:
        seg = float(cp.get("segment_miles", 0.0))
        miles[cp["risk_label"]] += seg
        weighted += seg * cp["risk_level"]
        total += seg
    avg = weighted / total if total else 0.0
    summary = {
        "no_travel_miles": round(miles["No Travel"], 1),
        "severe_miles": round(miles["Severe"], 1),
        "high_miles": round(miles["High"], 1),
        "moderate_miles": round(miles["Moderate"], 1),
        "low_miles": round(miles["Low"], 1),
        "average_risk_score": round(avg, 3),
        "average_risk_label": LABELS[min(4, round(avg))],
    }
    sort_key = (
        summary["no_travel_miles"],
        summary["severe_miles"],
        summary["high_miles"],
        summary["average_risk_score"],
        duration_seconds,
    )
    return summary, sort_key


def recommend(routes):
    """routes: list of dicts with checkpoints + duration_seconds.
    Annotates each with summary/recommended; returns index of recommended."""
    keys = []
    for route in routes:
        summary, key = summarize_route(route["checkpoints"], route["duration_seconds"])
        route["summary"] = summary
        keys.append(key)
    best = min(range(len(routes)), key=lambda i: keys[i]) if routes else None
    for i, route in enumerate(routes):
        route["recommended"] = i == best
    return best
