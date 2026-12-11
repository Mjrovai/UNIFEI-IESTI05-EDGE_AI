"""Tests for the agronomy math and the sensor cross-validation logic."""

from __future__ import annotations

import unittest

import support  # noqa: F401

from agronomy import (
    absolute_humidity_gm3,
    assess_climate,
    band_status,
    blend_humidity,
    blend_temperatures,
    derive_climate,
    deviation,
    dew_point_c,
    heat_index_c,
    pressure_trend,
    rolling_mean,
    saturation_vapor_pressure_kpa,
    validate_sensors,
    vapor_pressure_deficit_kpa,
)

GUARD = {"temp_disagreement_c": 1.5, "rh_disagreement_pct": 8.0, "stale_sensor_s": 15}
PROFILE = {
    "key": "tomato",
    "label": "Tomate",
    "vpd_min": 0.5,
    "vpd_max": 1.2,
    "temp_min": 18.0,
    "temp_max": 27.0,
    "rh_min": 60.0,
    "rh_max": 75.0,
}


class PsychrometricsTests(unittest.TestCase):
    def test_saturation_pressure_reference_points(self) -> None:
        # FAO-56 table values: 3.168 kPa at 25 C, 1.228 kPa at 10 C.
        self.assertAlmostEqual(saturation_vapor_pressure_kpa(25), 3.168, places=3)
        self.assertAlmostEqual(saturation_vapor_pressure_kpa(10), 1.228, places=3)

    def test_vpd_at_full_humidity_is_zero(self) -> None:
        self.assertEqual(vapor_pressure_deficit_kpa(25, 100), 0.0)

    def test_vpd_at_zero_humidity_equals_es(self) -> None:
        self.assertAlmostEqual(
            vapor_pressure_deficit_kpa(25, 0), saturation_vapor_pressure_kpa(25), places=6
        )

    def test_vpd_decreases_with_humidity(self) -> None:
        values = [vapor_pressure_deficit_kpa(25, rh) for rh in (20, 40, 60, 80, 100)]
        self.assertEqual(values, sorted(values, reverse=True))

    def test_vpd_is_not_negative_when_supersaturated(self) -> None:
        self.assertGreaterEqual(vapor_pressure_deficit_kpa(20, 110), 0.0)

    def test_dew_point_below_air_temperature(self) -> None:
        for temp, rh in ((25, 60), (30, 40), (15, 90)):
            self.assertLess(dew_point_c(temp, rh), temp)

    def test_dew_point_reference_value(self) -> None:
        self.assertAlmostEqual(dew_point_c(25, 60), 16.7, places=1)

    def test_dew_point_approaches_temperature_at_saturation(self) -> None:
        self.assertAlmostEqual(dew_point_c(20, 100), 20.0, places=1)

    def test_absolute_humidity_reference_value(self) -> None:
        self.assertAlmostEqual(absolute_humidity_gm3(25, 60), 13.8, places=1)

    def test_absolute_humidity_grows_with_temperature(self) -> None:
        self.assertLess(absolute_humidity_gm3(15, 60), absolute_humidity_gm3(25, 60))

    def test_heat_index_raises_apparent_temperature(self) -> None:
        self.assertGreater(heat_index_c(35, 70), 35.0)


class PressureTrendTests(unittest.TestCase):
    def test_falling(self) -> None:
        label, delta = pressure_trend(1005.0, 1010.0)
        self.assertEqual(label, "falling")
        self.assertAlmostEqual(delta, -5.0)

    def test_rising(self) -> None:
        self.assertEqual(pressure_trend(1015.0, 1010.0)[0], "rising")

    def test_steady_within_one_hpa(self) -> None:
        self.assertEqual(pressure_trend(1010.5, 1010.0)[0], "steady")

    def test_unknown_without_reference(self) -> None:
        self.assertEqual(pressure_trend(1010.0, None)[0], "unknown")


class SensorValidationTests(unittest.TestCase):
    def test_healthy_frame_has_no_issues(self) -> None:
        obs = support.observation()
        self.assertEqual(validate_sensors(obs, GUARD), [])

    def test_missing_temperature_is_critical(self) -> None:
        issues = validate_sensors({"t_aht": None, "t_bmp": None, "rh_aht": 50.0}, GUARD)
        self.assertEqual(issues[0].code, "no_temperature")
        self.assertEqual(issues[0].severity, "critical")

    def test_small_disagreement_is_drift_warning(self) -> None:
        obs = support.observation(t_aht=24.0, t_bmp=26.0)
        issues = validate_sensors(obs, GUARD)
        self.assertEqual([i.code for i in issues], ["sensor_drift"])
        self.assertEqual(issues[0].severity, "warning")

    def test_large_disagreement_is_critical(self) -> None:
        obs = support.observation(t_aht=22.0, t_bmp=29.0)
        issues = validate_sensors(obs, GUARD)
        self.assertIn("sensor_disagreement", [i.code for i in issues])
        self.assertEqual(issues[0].severity, "critical")

    def test_humidity_disagreement(self) -> None:
        obs = support.observation(rh_aht=40.0, rh_dht=80.0)
        issues = validate_sensors(obs, GUARD)
        self.assertIn("humidity_disagreement", [i.code for i in issues])

    def test_dht22_outlier_flagged(self) -> None:
        obs = support.observation(t_aht=24.0, t_bmp=24.1, t_dht=35.0)
        issues = validate_sensors(obs, GUARD)
        self.assertIn("dht22_outlier", [i.code for i in issues])

    def test_pressure_out_of_range(self) -> None:
        obs = support.observation(p_hpa=2000.0)
        self.assertIn("pressure_out_of_range", [i.code for i in validate_sensors(obs, GUARD)])

    def test_i2c_fault_reported_by_firmware(self) -> None:
        obs = support.observation(firmware_state="i2c_error")
        issues = validate_sensors(obs, GUARD)
        self.assertIn("i2c_error", [i.code for i in issues])

    def test_fault_field_from_the_real_firmware_is_critical(self) -> None:
        # The sketch sends "fault": "i2c_error"; this must reach the decision
        # layer as a critical issue or irrigation would keep running blind.
        issues = validate_sensors(support.observation(fault="i2c_error"), GUARD)
        self.assertEqual([i.code for i in issues], ["i2c_error"])
        self.assertEqual(issues[0].severity, "critical")

    def test_partial_sensor_fault_is_a_warning(self) -> None:
        issues = validate_sensors(support.observation(fault="aht20_offline"), GUARD)
        self.assertEqual([i.code for i in issues], ["aht20_offline"])
        self.assertEqual(issues[0].severity, "warning")

    def test_healthy_fault_field_adds_nothing(self) -> None:
        self.assertEqual(validate_sensors(support.observation(fault=""), GUARD), [])

    def test_missing_humidity(self) -> None:
        obs = support.observation(rh_aht=None, rh_dht=None)
        self.assertIn("missing_humidity", [i.code for i in validate_sensors(obs, GUARD)])

    def test_issue_serialisation(self) -> None:
        issue = validate_sensors({"t_aht": 22.0, "t_bmp": 29.0, "rh_aht": 50.0, "p_hpa": 1010.0}, GUARD)[0]
        payload = issue.to_dict()
        self.assertEqual(set(payload), {"code", "severity", "detail", "actions"})


class BlendingTests(unittest.TestCase):
    def test_agreeing_sensors_are_averaged(self) -> None:
        value, spread, sources = blend_temperatures(support.observation(t_aht=24.0, t_bmp=24.4))
        self.assertAlmostEqual(value, 24.2, places=2)
        self.assertAlmostEqual(spread, 0.4, places=2)
        self.assertIn("aht20+bmp280", sources["temp"])

    def test_disagreeing_sensors_prefer_aht20(self) -> None:
        value, _spread, sources = blend_temperatures(support.observation(t_aht=24.0, t_bmp=30.0))
        self.assertAlmostEqual(value, 24.0, places=2)
        self.assertIn("outlier", sources["temp"])

    def test_only_bmp_available(self) -> None:
        value, _spread, sources = blend_temperatures(support.observation(t_aht=None, t_bmp=24.4))
        self.assertAlmostEqual(value, 24.4, places=2)
        self.assertEqual(sources["temp"], "bmp280")

    def test_dht22_used_when_i2c_offline(self) -> None:
        value, _spread, sources = blend_temperatures(
            support.observation(t_aht=None, t_bmp=None, t_dht=22.5)
        )
        self.assertAlmostEqual(value, 22.5, places=2)
        self.assertIn("dht22", sources["temp"])

    def test_no_temperature_at_all(self) -> None:
        value, _spread, sources = blend_temperatures(
            support.observation(t_aht=None, t_bmp=None, t_dht=None)
        )
        self.assertIsNone(value)
        self.assertEqual(sources["temp"], "unavailable")

    def test_humidity_blend(self) -> None:
        value, sources = blend_humidity(support.observation(rh_aht=60.0, rh_dht=64.0))
        self.assertAlmostEqual(value, 61.2, places=1)
        self.assertIn("mean", sources["humidity"])

    def test_humidity_falls_back_to_dht(self) -> None:
        value, _sources = blend_humidity(support.observation(rh_aht=None, rh_dht=64.0))
        self.assertEqual(value, 64.0)


class DerivedClimateTests(unittest.TestCase):
    def test_derive_full_frame(self) -> None:
        climate = derive_climate(support.observation(), 1013.0, GUARD)
        payload = climate.to_dict()
        self.assertAlmostEqual(payload["temp_c"], 24.25, places=2)
        self.assertAlmostEqual(payload["rh_pct"], 61.0, places=1)
        self.assertGreater(payload["vpd_kpa"], 0.9)
        self.assertEqual(payload["pressure_trend"], "steady")
        self.assertEqual(payload["issues"], [])

    def test_derive_without_humidity_has_no_vpd(self) -> None:
        climate = derive_climate(support.observation(rh_aht=None, rh_dht=None), None, GUARD)
        self.assertIsNone(climate.vpd_kpa)
        self.assertTrue(any(i.code == "missing_humidity" for i in climate.issues))

    def test_derive_without_any_temperature(self) -> None:
        climate = derive_climate(
            support.observation(t_aht=None, t_bmp=None, t_dht=None, rh_aht=None), None, GUARD
        )
        self.assertIsNone(climate.temp_c)
        self.assertTrue(any(i.severity == "critical" for i in climate.issues))

    def test_falling_trend_detected(self) -> None:
        climate = derive_climate(support.observation(p_hpa=1005.0), 1010.0, GUARD)
        self.assertEqual(climate.pressure_trend, "falling")


class AssessmentTests(unittest.TestCase):
    def test_band_status_labels(self) -> None:
        self.assertEqual(band_status(24, 18, 27), "ok")
        self.assertEqual(band_status(10, 18, 27), "low")
        self.assertEqual(band_status(35, 18, 27), "high")
        self.assertEqual(band_status(17.9, 18, 27), "borderline_low")
        self.assertEqual(band_status(None, 18, 27), "unknown")

    def test_deviation_sign(self) -> None:
        self.assertLess(deviation(10, 18, 27), 0)
        self.assertGreater(deviation(35, 18, 27), 0)
        self.assertEqual(deviation(20, 18, 27), 0.0)

    def test_ideal_climate_is_ok(self) -> None:
        climate = derive_climate(support.observation(t_aht=23.0, rh_aht=65.0, t_bmp=23.2), None, GUARD)
        assessment = assess_climate(climate, PROFILE)
        self.assertEqual(assessment["severity"], "ok")
        self.assertEqual(assessment["status"]["vpd"], "ok")
        self.assertLess(assessment["stress_score"], 0.12)

    def test_very_dry_climate_is_alert(self) -> None:
        climate = derive_climate(
            support.observation(t_aht=33.0, rh_aht=20.0, t_bmp=33.2), None, GUARD
        )
        assessment = assess_climate(climate, PROFILE)
        self.assertEqual(assessment["severity"], "alert")
        self.assertEqual(assessment["status"]["vpd"], "high")
        self.assertGreater(assessment["stress_score"], 0.3)

    def test_critical_sensor_issue_forces_alert(self) -> None:
        climate = derive_climate(support.observation(t_aht=22.0, t_bmp=29.0), None, GUARD)
        assessment = assess_climate(climate, PROFILE)
        self.assertEqual(assessment["severity"], "alert")

    def test_assessment_contains_targets(self) -> None:
        climate = derive_climate(support.observation(), None, GUARD)
        assessment = assess_climate(climate, PROFILE)
        self.assertEqual(assessment["targets"]["vpd_kpa"], [0.5, 1.2])
        self.assertEqual(assessment["plant"], "Tomate")

    def test_rolling_mean(self) -> None:
        self.assertEqual(rolling_mean([1, 2, 3, 4], 2), 3.5)
        self.assertEqual(rolling_mean([], 3), None)


if __name__ == "__main__":
    unittest.main()
