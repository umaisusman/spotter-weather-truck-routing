"""Geocoding via OpenStreetMap Nominatim (free, no API key)."""
import requests
from django.conf import settings

_cache = {}


class GeocodingError(Exception):
    pass


def geocode(place: str) -> dict:
    key = place.strip().lower()
    if key in _cache:
        return _cache[key]
    try:
        resp = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": place, "format": "json", "limit": 1},
            headers={"User-Agent": settings.NOMINATIM_USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        results = resp.json()
    except requests.RequestException as exc:
        raise GeocodingError(f"Geocoding service unavailable: {exc}") from exc
    if not results:
        raise GeocodingError(f"Could not find location: {place!r}")
    top = results[0]
    result = {
        "query": place,
        "display_name": top.get("display_name", place),
        "lat": float(top["lat"]),
        "lon": float(top["lon"]),
    }
    _cache[key] = result
    return result
