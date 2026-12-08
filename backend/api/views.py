import json
import os
from datetime import datetime, timedelta, timezone

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .services import demo, geocoding, risk, routing, weather


def _parse_body(request):
    try:
        return json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return None


def _parse_departure(value):
    if not value:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:  # treat naive input as UTC (documented in README)
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _validate_common(body):
    load = float(body.get("load_weight_lb", 0) or 0)
    if load < 0:
        raise ValueError("load_weight_lb must be >= 0")
    interval = int(body.get("sample_interval_miles", 25) or 25)
    if interval not in (10, 25, 50):
        raise ValueError("sample_interval_miles must be one of 10, 25, 50")
    return load, interval


@require_GET
def health(request):
    return JsonResponse({"status": "ok"})


@csrf_exempt
@require_POST
def routes_view(request):
    body = _parse_body(request)
    if body is None:
        return JsonResponse({"error": "Invalid JSON body"}, status=400)
    origin_q, dest_q = (body.get("origin") or "").strip(), (body.get("destination") or "").strip()
    if not origin_q or not dest_q:
        return JsonResponse({"error": "origin and destination are required"}, status=400)
    try:
        load, interval = _validate_common(body)
        departure = _parse_departure(body.get("departure_time"))
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    if body.get("demo") or os.environ.get("DEMO_MODE") == "1":
        return JsonResponse(demo.demo_routes(
            origin_q, dest_q, departure, load, interval, "Demo mode requested"))
    origin = destination = None
    try:
        origin = geocoding.geocode(origin_q)
        destination = geocoding.geocode(dest_q)
        raw_routes = routing.fetch_routes(origin, destination, alternatives=3)
    except (geocoding.GeocodingError, routing.RoutingError) as exc:
        if "unavailable" in str(exc):  # degrade, never blank UI; bad place names still 502
            return JsonResponse(demo.demo_routes(
                origin_q, dest_q, departure, load, interval, str(exc),
                origin=origin, destination=destination))
        return JsonResponse({"error": str(exc)}, status=502)

    # Sample checkpoints for every route, then batch ALL weather lookups
    # (across all routes) into as few Open-Meteo calls as possible.
    for route in raw_routes:
        route["checkpoints"] = routing.sample_checkpoints(
            route["geometry"], route["distance_miles"], route["duration_seconds"],
            departure, interval,
        )
    all_points = [(cp["lat"], cp["lon"]) for r in raw_routes for cp in r["checkpoints"]]
    latest_eta = max(cp["eta"] for r in raw_routes for cp in r["checkpoints"])
    try:
        hourly_list = weather.fetch_hourly(all_points, weather.forecast_days_needed(latest_eta))
    except weather.WeatherError as exc:
        return JsonResponse(demo.demo_routes(
            origin_q, dest_q, departure, load, interval, str(exc),
            origin=origin, destination=destination))

    cursor = 0
    for route in raw_routes:
        for cp in route["checkpoints"]:
            wx = weather.weather_at(hourly_list[cursor], cp["eta"])
            cursor += 1
            result = risk.checkpoint_risk(
                wx["effective_wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load
            )
            cp.update(wx)
            cp["risk_level"] = result.level
            cp["risk_label"] = result.label
            cp["load_adjusted"] = result.load_adjusted
            cp["eta"] = cp["eta"].isoformat()
            cp["forecast_time"] = wx["forecast_time"].isoformat()
        arrival = departure + timedelta(seconds=route["duration_seconds"])
        route["departure_time"] = departure.isoformat()
        route["arrival_time"] = arrival.isoformat()
        route["duration_hours"] = round(route["duration_seconds"] / 3600, 2)

    recommended_index = risk.recommend(raw_routes)
    return JsonResponse({
        "demo": False,
        "origin": origin,
        "destination": destination,
        "departure_time": departure.isoformat(),
        "load_weight_lb": load,
        "sample_interval_miles": interval,
        "route_count": len(raw_routes),
        "recommended_index": recommended_index,
        "routes": raw_routes,
        "notes": [
            "OSRM alternatives can return fewer than 3 routes for some pairs.",
            "Effective wind = max(sustained, gusts). Checkpoint weather = hourly forecast nearest the checkpoint ETA.",
        ],
    })


@csrf_exempt
@require_POST
def heatmap_view(request):
    """Corridor weather heatmap data for the next 0-48 hours.

    Accepts either {"routes": [{"geometry": [[lat, lon], ...]}, ...]} (as
    returned by /api/routes/, avoids re-routing) or {"origin", "destination"}.
    Returns corridor points each with 49 hourly risk entries (hour 0..48).
    """
    body = _parse_body(request)
    if body is None:
        return JsonResponse({"error": "Invalid JSON body"}, status=400)
    try:
        load, _ = _validate_common(body)
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    geometries = [r["geometry"] for r in body.get("routes", []) if r.get("geometry")]
    if not geometries:
        origin_q, dest_q = (body.get("origin") or "").strip(), (body.get("destination") or "").strip()
        if not origin_q or not dest_q:
            return JsonResponse(
                {"error": "Provide routes[].geometry or origin and destination"}, status=400)
        try:
            origin = geocoding.geocode(origin_q)
            destination = geocoding.geocode(dest_q)
            geometries = [r["geometry"] for r in routing.fetch_routes(origin, destination)]
        except (geocoding.GeocodingError, routing.RoutingError) as exc:
            if "unavailable" not in str(exc):
                return JsonResponse({"error": str(exc)}, status=502)
            geometries = [r["geometry"] for r in demo.demo_routes(
                origin_q, dest_q, datetime.now(timezone.utc), load, 25, str(exc))["routes"]]

    points = weather.corridor_points(geometries)
    base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    if body.get("demo") or os.environ.get("DEMO_MODE") == "1":
        return JsonResponse(demo.demo_heatmap(geometries, load, base, "Demo mode requested"))
    try:
        hourly_list = weather.fetch_hourly(
            [(p["lat"], p["lon"]) for p in points], forecast_days=3)
    except weather.WeatherError as exc:
        return JsonResponse(demo.demo_heatmap(geometries, load, base, str(exc)))

    for point, hourly in zip(points, hourly_list):
        hours = []
        for offset in range(49):  # 0..48h inclusive
            target = base + timedelta(hours=offset)
            wx = weather.weather_at(hourly, target)
            result = risk.checkpoint_risk(
                wx["effective_wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load)
            hours.append({
                "hour_offset": offset,
                "time": target.isoformat(),
                "wind_mph": wx["effective_wind_mph"],
                "rain_in_hr": wx["rain_in_hr"],
                "snow_in_hr": wx["snow_in_hr"],
                "risk_level": result.level,
                "risk_label": result.label,
            })
        point["hours"] = hours
    return JsonResponse({
        "demo": False,
        "base_time": base.isoformat(),
        "hours": 49,
        "load_weight_lb": load,
        "point_count": len(points),
        "points": points,
    })
