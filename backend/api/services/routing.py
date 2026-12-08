"""Routing via the OSRM public demo server + checkpoint sampling."""
import math
from datetime import timedelta

import requests

MILES_PER_METER = 1 / 1609.344
EARTH_RADIUS_MILES = 3958.8


class RoutingError(Exception):
    pass


def haversine_miles(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def fetch_routes(origin, destination, alternatives=3):
    """origin/destination: dicts with lat/lon. Returns list of route dicts.

    Note: OSRM alternatives may return fewer than `alternatives` routes for
    some origin/destination pairs (e.g. Dallas->Denver returns 2). Callers
    must handle 1..3 routes gracefully.
    """
    coords = f"{origin['lon']},{origin['lat']};{destination['lon']},{destination['lat']}"
    try:
        resp = requests.get(
            f"https://router.project-osrm.org/route/v1/driving/{coords}",
            params={"alternatives": alternatives, "overview": "full", "geometries": "geojson"},
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        raise RoutingError(f"Routing service unavailable: {exc}") from exc
    if data.get("code") != "Ok" or not data.get("routes"):
        raise RoutingError(f"No route found ({data.get('code', 'unknown error')})")
    routes = []
    for raw in data["routes"]:
        # GeoJSON coordinates are [lon, lat]; flip to [lat, lon] for Leaflet.
        geometry = [[lat, lon] for lon, lat in raw["geometry"]["coordinates"]]
        routes.append({
            "distance_miles": round(raw["distance"] * MILES_PER_METER, 1),
            "duration_seconds": int(raw["duration"]),
            "geometry": geometry,
        })
    return routes


def sample_checkpoints(geometry, distance_miles, duration_seconds, departure, interval_miles):
    """Sample points every `interval_miles` along the polyline.

    ETA at a checkpoint = departure + duration * (distance_along / total),
    i.e. constant average speed over the route (OSRM gives one duration).
    Each checkpoint's segment_miles = distance to the next checkpoint
    (final checkpoint: 0), so segment miles sum to the route distance.
    """
    if not geometry:
        return []
    # Cumulative distance at each vertex.
    cumulative = [0.0]
    for (lat1, lon1), (lat2, lon2) in zip(geometry, geometry[1:]):
        cumulative.append(cumulative[-1] + haversine_miles(lat1, lon1, lat2, lon2))
    polyline_miles = cumulative[-1] or distance_miles or 1.0

    targets = []
    d = 0.0
    while d < polyline_miles:
        targets.append(d)
        d += interval_miles
    if not targets or targets[-1] < polyline_miles:
        targets.append(polyline_miles)

    checkpoints = []
    seg_idx = 0
    for i, target in enumerate(targets):
        while seg_idx < len(cumulative) - 2 and cumulative[seg_idx + 1] < target:
            seg_idx += 1
        seg_len = cumulative[seg_idx + 1] - cumulative[seg_idx]
        frac = (target - cumulative[seg_idx]) / seg_len if seg_len else 0.0
        lat1, lon1 = geometry[seg_idx]
        lat2, lon2 = geometry[min(seg_idx + 1, len(geometry) - 1)]
        lat = lat1 + (lat2 - lat1) * frac
        lon = lon1 + (lon2 - lon1) * frac
        fraction_of_trip = target / polyline_miles if polyline_miles else 0.0
        eta = departure + timedelta(seconds=duration_seconds * fraction_of_trip)
        next_target = targets[i + 1] if i + 1 < len(targets) else target
        checkpoints.append({
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "distance_along_miles": round(target, 1),
            "segment_miles": round(next_target - target, 1),
            "eta": eta,
        })
    return checkpoints
