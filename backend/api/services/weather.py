"""Weather via Open-Meteo free forecast API (no key required).

Units: requested explicitly as wind_speed_unit=mph and
precipitation_unit=inch. Verified against the live API (2026-12-08):
hourly_units then reports snowfall as "inch" (its default is cm), rain and
precipitation as "inch", wind as "mp/h". The code still checks hourly_units
and converts defensively (cm->in, mm->in) if the API ever changes.

Open-Meteo hourly precipitation/rain/snowfall values are totals for the
preceding hour, so they are treated as in/hr rates for the risk rules.
Effective wind for risk = max(sustained wind, gusts) — gusts are what push
a loaded trailer; both values are returned so the choice is transparent.
"""
import math
from datetime import datetime, timezone

import requests

API_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARS = "wind_speed_10m,wind_gusts_10m,precipitation,rain,snowfall"
CHUNK = 40  # locations per request; keeps URL length sane


class WeatherError(Exception):
    pass


def _convert(value, unit):
    if value is None:
        return 0.0
    if unit == "cm":
        return value / 2.54
    if unit == "mm":
        return value / 25.4
    return float(value)  # already inches


def fetch_hourly(points, forecast_days):
    """points: list of (lat, lon). Returns list (same order) of dicts with
    'times' (list of aware UTC datetimes) and per-variable hourly lists,
    already unit-converted to mph / inches-per-hour."""
    results = []
    for start in range(0, len(points), CHUNK):
        chunk = points[start:start + CHUNK]
        params = {
            "latitude": ",".join(str(p[0]) for p in chunk),
            "longitude": ",".join(str(p[1]) for p in chunk),
            "hourly": HOURLY_VARS,
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "forecast_days": max(1, min(16, forecast_days)),
            "timezone": "GMT",
        }
        try:
            resp = requests.get(API_URL, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            raise WeatherError(f"Weather service unavailable: {exc}") from exc
        # Single location -> dict; multiple -> list of dicts.
        if isinstance(data, dict):
            data = [data]
        for entry in data:
            units = entry.get("hourly_units", {})
            hourly = entry["hourly"]
            times = [
                datetime.fromisoformat(t).replace(tzinfo=timezone.utc)
                for t in hourly["time"]
            ]
            results.append({
                "times": times,
                "wind_mph": [float(v or 0) for v in hourly["wind_speed_10m"]],
                "gust_mph": [float(v or 0) for v in hourly["wind_gusts_10m"]],
                "rain_in_hr": [_convert(v, units.get("rain", "inch")) for v in hourly["rain"]],
                "snow_in_hr": [_convert(v, units.get("snowfall", "inch")) for v in hourly["snowfall"]],
            })
    return results


def nearest_hour_index(times, target):
    """Index of the hourly timestamp nearest to target (aware UTC)."""
    best, best_delta = 0, None
    for i, t in enumerate(times):
        delta = abs((t - target).total_seconds())
        if best_delta is None or delta < best_delta:
            best, best_delta = i, delta
    return best


def weather_at(hourly, target):
    idx = nearest_hour_index(hourly["times"], target)
    wind = hourly["wind_mph"][idx]
    gust = hourly["gust_mph"][idx]
    return {
        "forecast_time": hourly["times"][idx],
        "wind_mph": round(wind, 1),
        "gust_mph": round(gust, 1),
        "effective_wind_mph": round(max(wind, gust), 1),
        "rain_in_hr": round(hourly["rain_in_hr"][idx], 3),
        "snow_in_hr": round(hourly["snow_in_hr"][idx], 3),
    }


def forecast_days_needed(latest):
    now = datetime.now(timezone.utc)
    days = (latest.date() - now.date()).days + 1
    return max(1, min(16, days))


def corridor_points(geometries, spacing_miles=25, lateral_miles=(0, 20, -20), cap=160):
    """Grid-ish corridor sample: points along each route every spacing_miles,
    plus lateral offsets perpendicular to travel direction, de-duplicated."""
    from .routing import haversine_miles

    points = {}
    for geometry in geometries:
        if len(geometry) < 2:
            continue
        cumulative = [0.0]
        for (a, b) in zip(geometry, geometry[1:]):
            cumulative.append(cumulative[-1] + haversine_miles(a[0], a[1], b[0], b[1]))
        total = cumulative[-1]
        target, idx = 0.0, 0
        while target <= total:
            while idx < len(cumulative) - 2 and cumulative[idx + 1] < target:
                idx += 1
            seg = cumulative[idx + 1] - cumulative[idx] or 1e-9
            frac = (target - cumulative[idx]) / seg
            lat1, lon1 = geometry[idx]
            lat2, lon2 = geometry[idx + 1]
            lat, lon = lat1 + (lat2 - lat1) * frac, lon1 + (lon2 - lon1) * frac
            # Perpendicular direction (degrees, lon scaled by cos(lat)).
            dlat, dlon = lat2 - lat1, (lon2 - lon1)
            norm = (dlat ** 2 + dlon ** 2) ** 0.5 or 1e-9
            plat, plon = -dlon / norm, dlat / norm
            for lateral in lateral_miles:
                deg = lateral / 69.0
                plat_pt = lat + plat * deg
                plon_pt = lon + plon * deg / max(0.2, abs(math.cos(math.radians(lat))))
                key = (round(plat_pt, 2), round(plon_pt, 2))
                points[key] = {"lat": round(plat_pt, 4), "lon": round(plon_pt, 4)}
            target += spacing_miles
    result = list(points.values())
    if len(result) > cap:  # thin evenly to keep the payload/performance sane
        step = len(result) / cap
        result = [result[int(i * step)] for i in range(cap)]
    return result
