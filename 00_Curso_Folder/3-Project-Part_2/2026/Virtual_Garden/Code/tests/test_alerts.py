"""Alert rules and sensor conversions (no hardware, no model)."""
import unittest

import _helpers as h
from alerts import ALERT, ATTENTION, OK, evaluate
from sensors import humidity_to_soil_pct, light_class

LIGHT = h.CONFIG["light_classes"]
SNAKE, POTHOS, JADE = h.PLANTS["snake_plant"], h.PLANTS["pothos"], h.PLANTS["jade_plant"]


def run(plant, temp=22.0, soil=50.0, light="average"):
    return evaluate(plant, temp, soil, light, LIGHT, h.temp_cfg(plant))


class AlertRules(unittest.TestCase):
    def test_inside_limits_is_ok(self):
        self.assertEqual(run(SNAKE), (OK, []))

    def test_dry_soil_and_cold_damage_are_alerts(self):
        self.assertEqual(run(SNAKE, soil=10), (ALERT, ["soil_dry"]))
        self.assertEqual(run(SNAKE, temp=8), (ALERT, ["temp_damage_cold"]))

    def test_single_attentions(self):
        self.assertEqual(run(SNAKE, temp=14), (ATTENTION, ["too_cold"]))
        self.assertEqual(run(SNAKE, temp=29), (ATTENTION, ["too_hot"]))
        self.assertEqual(run(POTHOS, light="low"), (ATTENTION, ["too_dark"]))
        self.assertEqual(run(SNAKE, light=None), (ATTENTION, ["light_unknown"]))

    def test_direct_sun_is_alert_except_for_the_jade_plant(self):
        self.assertEqual(run(SNAKE, light="direct"), (ALERT, ["too_bright"]))
        self.assertEqual(run(JADE, temp=20, light="direct"), (OK, []))

    def test_two_attentions_escalate_to_alert(self):
        level, codes = run(POTHOS, temp=14, light="low")
        self.assertEqual((level, sorted(codes)), (ALERT, ["too_cold", "too_dark"]))

    def test_temperature_range_is_per_plant(self):
        self.assertEqual(run(SNAKE, temp=28), (ATTENTION, ["too_hot"]))   # default up to 27
        self.assertEqual(run(POTHOS, temp=28), (OK, []))                  # Pothos up to 29


class SensorConversions(unittest.TestCase):
    def test_soil_mapping_is_linear_and_clamped(self):
        self.assertEqual(humidity_to_soil_pct(30, 30, 90), 0.0)
        self.assertAlmostEqual(humidity_to_soil_pct(60, 30, 90), 50.0)
        self.assertEqual(humidity_to_soil_pct(99, 30, 90), 100.0)

    def test_light_class_boundaries(self):
        cases = {699: "low", 700: "average", 1999: "average", 2000: "bright",
                 2999: "bright", 3000: "direct"}
        for adc, name in cases.items():
            self.assertEqual(light_class(adc, LIGHT), name, f"adc={adc}")
        self.assertIsNone(light_class(None, LIGHT))


if __name__ == "__main__":
    unittest.main()
