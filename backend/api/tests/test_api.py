import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import Client, SimpleTestCase

from api.services import routing


class SamplingTests(SimpleTestCase):
    def test_checkpoints_every_25_miles_with_eta_interpolation(self):
        # ~1 degree of latitude ~= 69 miles.
        geometry = [[32.0, -97.0], [33.0, -97.0]]
        departure = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
        cps = routing.sample_checkpoints(geometry, 69.0, 3600, departure, 25)
        self.assertEqual([cp["distance_along_miles"] for cp in cps], [0.0, 25.0, 50.0, 69.1])
        self.assertAlmostEqual(sum(cp["segment_miles"] for cp in cps), 69.1, places=1)
        self.assertEqual(cps[0]["eta"], departure)
        self.assertEqual(cps[-1]["eta"], departure + timedelta(hours=1))


def _fake_hourly(points, forecast_days):
    base = datetime(2026, 12, 8, tzinfo=timezone.utc)
    return [{
        "times": [base + timedelta(hours=h) for h in range(72)],
        "wind_mph": [10.0] * 72,
        "gust_mph": [50.0] * 72,   # effective wind 50 -> Severe; load 35k -> No Travel
        "rain_in_hr": [0.0] * 72,
        "snow_in_hr": [0.0] * 72,
    } for _ in points]


class RoutesEndpointTests(SimpleTestCase):
    @patch("api.views.weather.fetch_hourly", side_effect=_fake_hourly)
    @patch("api.views.routing.fetch_routes")
    @patch("api.views.geocoding.geocode")
    def test_routes_endpoint_with_mocked_apis(self, mock_geo, mock_routes, mock_wx):
        mock_geo.side_effect = [
            {"query": "Dallas, TX", "display_name": "Dallas", "lat": 32.78, "lon": -96.80},
            {"query": "Denver, CO", "display_name": "Denver", "lat": 39.74, "lon": -104.99},
        ]
        mock_routes.return_value = [{
            "distance_miles": 69.0, "duration_seconds": 3600,
            "geometry": [[32.0, -97.0], [33.0, -97.0]],
        }]
        resp = Client().post(
            "/api/routes/",
            data=json.dumps({
                "origin": "Dallas, TX", "destination": "Denver, CO",
                "departure_time": "2026-12-08T12:00:00Z",
                "load_weight_lb": 35000, "sample_interval_miles": 25,
            }),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["route_count"], 1)
        self.assertEqual(data["recommended_index"], 0)
        cp = data["routes"][0]["checkpoints"][0]
        self.assertEqual(cp["effective_wind_mph"], 50.0)
        self.assertEqual(cp["risk_label"], "No Travel")  # load rule applied
        self.assertTrue(cp["load_adjusted"])

    def test_validation_errors(self):
        client = Client()
        resp = client.post("/api/routes/", data="{}", content_type="application/json")
        self.assertEqual(resp.status_code, 400)
        resp = client.post(
            "/api/routes/",
            data=json.dumps({"origin": "A", "destination": "B", "sample_interval_miles": 7}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 400)

    @patch("api.views.weather.fetch_hourly", side_effect=_fake_hourly)
    def test_heatmap_endpoint_with_mocked_weather(self, mock_wx):
        resp = Client().post(
            "/api/heatmap/",
            data=json.dumps({
                "load_weight_lb": 10000,
                "routes": [{"geometry": [[32.0, -97.0], [33.0, -97.0]]}],
            }),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertGreater(data["point_count"], 0)
        self.assertEqual(len(data["points"][0]["hours"]), 49)


class DemoFallbackTests(SimpleTestCase):
    def test_forced_demo_routes_and_heatmap(self):
        resp = Client().post("/api/routes/", data=json.dumps({
            "origin": "Dallas, TX", "destination": "Denver, CO", "demo": True,
            "departure_time": "2026-12-09T14:00:00Z", "load_weight_lb": 35000,
        }), content_type="application/json")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["demo"])
        self.assertEqual(data["route_count"], 3)
        levels = {cp["risk_level"] for r in data["routes"] for cp in r["checkpoints"]}
        self.assertTrue(max(levels) >= 2)  # synthetic front produces real risk colors

    @patch("api.views.geocoding.geocode",
           side_effect=Exception("x"))
    def test_unavailable_geocoding_degrades_to_demo(self, _mock):
        from api.services import geocoding as geo
        _mock.side_effect = geo.GeocodingError("Geocoding service unavailable: down")
        resp = Client().post("/api/routes/", data=json.dumps({
            "origin": "Dallas, TX", "destination": "Denver, CO",
            "departure_time": "2026-12-09T14:00:00Z", "load_weight_lb": 35000,
        }), content_type="application/json")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["demo"])
