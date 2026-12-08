from django.test import SimpleTestCase

from api.services import risk


class ThresholdTests(SimpleTestCase):
    def test_wind_boundaries(self):
        cases = [(0, 0), (24.9, 0), (25, 1), (34.9, 1), (35, 2), (44.9, 2),
                 (45, 3), (54.9, 3), (55, 4), (80, 4)]
        for value, expected in cases:
            self.assertEqual(risk.wind_risk(value), expected, f"wind {value}")

    def test_rain_boundaries(self):
        cases = [(0, 0), (0.09, 0), (0.10, 1), (0.24, 1), (0.25, 2), (0.49, 2),
                 (0.50, 3), (1.00, 3), (1.01, 4)]
        for value, expected in cases:
            self.assertEqual(risk.rain_risk(value), expected, f"rain {value}")

    def test_snow_boundaries(self):
        cases = [(0, 0), (0.49, 0), (0.5, 1), (0.99, 1), (1.0, 2), (1.99, 2),
                 (2.0, 3), (3.0, 3), (3.01, 4)]
        for value, expected in cases:
            self.assertEqual(risk.snow_risk(value), expected, f"snow {value}")

    def test_checkpoint_is_max_of_three(self):
        self.assertEqual(risk.checkpoint_risk(10, 0.3, 0, 10000).label, "High")
        self.assertEqual(risk.checkpoint_risk(10, 0, 2.5, 10000).label, "Severe")
        self.assertEqual(risk.checkpoint_risk(60, 0, 0, 0).label, "No Travel")


class LoadRuleTests(SimpleTestCase):
    def test_45_to_54_heavy_load_no_travel(self):
        self.assertEqual(risk.checkpoint_risk(45, 0, 0, 30001).label, "No Travel")
        self.assertEqual(risk.checkpoint_risk(54, 0, 0, 45000).label, "No Travel")
        # Exactly 30,000 lb is not "over 30,000" -> stays Severe.
        self.assertEqual(risk.checkpoint_risk(50, 0, 0, 30000).label, "Severe")
        self.assertEqual(risk.checkpoint_risk(50, 0, 0, 20000).label, "Severe")

    def test_35_to_44_very_heavy_load_severe(self):
        self.assertEqual(risk.checkpoint_risk(35, 0, 0, 40001).label, "Severe")
        self.assertEqual(risk.checkpoint_risk(44, 0, 0, 40000).label, "High")
        self.assertEqual(risk.checkpoint_risk(40, 0, 0, 35000).label, "High")

    def test_load_never_lowers_other_hazards(self):
        # Snow already No Travel; load rule must not downgrade it.
        self.assertEqual(risk.checkpoint_risk(40, 0, 3.5, 45000).label, "No Travel")
        self.assertTrue(risk.checkpoint_risk(50, 0, 0, 35000).load_adjusted)


def _route(checkpoints, duration):
    return {"checkpoints": checkpoints, "duration_seconds": duration}


def _cp(level, miles):
    return {"risk_level": level, "risk_label": risk.LABELS[level], "segment_miles": miles}


class RecommendationTests(SimpleTestCase):
    def test_no_travel_miles_beat_severe_miles(self):
        # Route A has Severe miles but no No Travel; B has No Travel miles.
        a = _route([_cp(3, 50), _cp(0, 50)], 7200)
        b = _route([_cp(4, 25), _cp(0, 75)], 3600)
        self.assertEqual(risk.recommend([a, b]), 0)

    def test_fewest_severe_then_high(self):
        a = _route([_cp(3, 25), _cp(2, 25), _cp(0, 50)], 3600)
        b = _route([_cp(3, 25), _cp(2, 50), _cp(0, 25)], 3600)
        self.assertEqual(risk.recommend([a, b]), 0)
        c = _route([_cp(3, 50), _cp(0, 50)], 1800)
        self.assertEqual(risk.recommend([a, c]), 0)

    def test_average_risk_then_duration(self):
        a = _route([_cp(1, 100)], 7200)   # avg 1.0, slower
        b = _route([_cp(0, 50), _cp(1, 50)], 9000)  # avg 0.5
        self.assertEqual(risk.recommend([a, b]), 1)
        c = _route([_cp(1, 100)], 3600)   # same risk as a, faster
        self.assertEqual(risk.recommend([a, c]), 1)
        self.assertTrue(c["recommended"])
        self.assertEqual(c["summary"]["moderate_miles"], 100)
