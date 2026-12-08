"""Seeded demo fallback: if an external API (Nominatim/OSRM/Open-Meteo) is
unreachable, return a deterministic synthetic response in the exact same
shape, flagged demo=True, so the UI is never blank during a walkthrough.
A weather front sits mid-corridor and drifts with time, so checkpoint risk
colors and the 0-48h heatmap slider still change realistically.
Force it with DEMO_MODE=1 in the environment or {"demo": true} in the request.
"""
import math
from datetime import timedelta

from . import risk, routing

DEFAULT_ORIGIN = {"query": "Dallas, TX", "display_name": "Dallas, TX (demo)",
                  "lat": 32.7767, "lon": -96.7970}
DEFAULT_DEST = {"query": "Denver, CO", "display_name": "Denver, CO (demo)",
                "lat": 39.7392, "lon": -104.9903}


def _synthetic_weather(fraction, hour_offset, route_index=0):
    front = 0.42 + 0.011 * hour_offset + route_index * 0.07
    proximity = math.exp(-((fraction - front) ** 2) / 0.008)
    gust = 14 + 44 * proximity + 3 * math.sin(fraction * 9)
    return {
        "wind_mph": round(gust * 0.72, 1),
        "gust_mph": round(gust, 1),
        "effective_wind_mph": round(gust, 1),
        "rain_in_hr": round(0.55 * proximity, 3),
        "snow_in_hr": round(1.4 * proximity, 3) if fraction > 0.55 else 0.0,
    }


def demo_routes(origin_q, dest_q, departure, load, interval, reason,
                origin=None, destination=None):
    origin = origin or {**DEFAULT_ORIGIN, "query": origin_q,
                        "display_name": f"{origin_q} (demo)"}
    destination = destination or {**DEFAULT_DEST, "query": dest_q,
                                  "display_name": f"{dest_q} (demo)"}
    straight = routing.haversine_miles(origin["lat"], origin["lon"],
                                       destination["lat"], destination["lon"]) or 780.0
    routes = []
    for idx, (bulge, factor) in enumerate([(0.0, 1.16), (0.8, 1.24), (-0.8, 1.30)]):
        geometry = []
        for step in range(61):
            f = step / 60
            bend = math.sin(f * math.pi) * bulge
            geometry.append([
                round(origin["lat"] + (destination["lat"] - origin["lat"]) * f + bend, 5),
                round(origin["lon"] + (destination["lon"] - origin["lon"]) * f + bend * 0.6, 5),
            ])
        distance = round(straight * factor, 1)
        duration = int(distance / 57.0 * 3600)
        checkpoints = routing.sample_checkpoints(geometry, distance, duration, departure, interval)
        for cp in checkpoints:
            fraction = cp["distance_along_miles"] / distance if distance else 0
            wx = _synthetic_weather(fraction, 0, idx)
            result = risk.checkpoint_risk(wx["effective_wind_mph"], wx["rain_in_hr"],
                                          wx["snow_in_hr"], load)
            cp.update(wx)
            cp["risk_level"], cp["risk_label"] = result.level, result.label
            cp["load_adjusted"] = result.load_adjusted
            cp["forecast_time"] = cp["eta"].isoformat()
            cp["eta"] = cp["eta"].isoformat()
        routes.append({
            "distance_miles": distance, "duration_seconds": duration,
            "duration_hours": round(duration / 3600, 2), "geometry": geometry,
            "checkpoints": checkpoints, "departure_time": departure.isoformat(),
            "arrival_time": (departure + timedelta(seconds=duration)).isoformat(),
        })
    recommended = risk.recommend(routes)
    return {
        "demo": True, "demo_reason": reason,
        "origin": origin, "destination": destination,
        "departure_time": departure.isoformat(), "load_weight_lb": load,
        "sample_interval_miles": interval, "route_count": len(routes),
        "recommended_index": recommended, "routes": routes,
        "notes": ["DEMO DATA: an external API was unreachable (or demo mode was "
                  "requested); routes and weather are seeded synthetic values."],
    }


def demo_heatmap(geometries, load, base, reason):
    from .weather import corridor_points
    points = corridor_points(geometries)
    # Fraction along corridor approximated by longitude span for the front.
    lons = [pt[1] for g in geometries for pt in g] or [0, 1]
    lo, hi = min(lons), max(lons)
    for point in points:
        fraction = (point["lon"] - lo) / (hi - lo) if hi > lo else 0.5
        hours = []
        for offset in range(49):
            wx = _synthetic_weather(fraction, offset)
            result = risk.checkpoint_risk(wx["effective_wind_mph"], wx["rain_in_hr"],
                                          wx["snow_in_hr"], load)
            hours.append({
                "hour_offset": offset,
                "time": (base + timedelta(hours=offset)).isoformat(),
                "wind_mph": wx["effective_wind_mph"],
                "rain_in_hr": wx["rain_in_hr"], "snow_in_hr": wx["snow_in_hr"],
                "risk_level": result.level, "risk_label": result.label,
            })
        point["hours"] = hours
    return {"demo": True, "demo_reason": reason, "base_time": base.isoformat(),
            "hours": 49, "load_weight_lb": load,
            "point_count": len(points), "points": points}
