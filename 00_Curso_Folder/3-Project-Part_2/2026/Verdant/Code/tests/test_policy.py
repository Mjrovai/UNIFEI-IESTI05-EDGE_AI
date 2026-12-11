"""Tests for the deterministic policy, the irrigation budget and safety clamping."""

from __future__ import annotations

import time
import unittest

import support  # noqa: F401

from policy import (
    GLYPH_DRY,
    GLYPH_HOT,
    GLYPH_OK,
    GLYPH_SENSOR_FAULT,
    ActuatorCommand,
    PumpBudget,
    ThresholdPolicy,
    sanitize,
)


def climate(**overrides):
    base = {
        "temp_c": 24.0,
        "rh_pct": 65.0,
        "vpd_kpa": 1.0,
        "pressure_hpa": 1013.0,
        "pressure_trend": "steady",
        "issues": [],
    }
    base.update(overrides)
    return base


class PumpBudgetTests(unittest.TestCase):
    def test_starts_full(self) -> None:
        budget = PumpBudget(20)
        self.assertEqual(budget.remaining_minutes(), 20)

    def test_records_and_decrements(self) -> None:
        budget = PumpBudget(20)
        budget.record(5)
        budget.record(7)
        self.assertEqual(budget.used_minutes(), 12)
        self.assertEqual(budget.remaining_minutes(), 8)

    def test_old_events_expire(self) -> None:
        budget = PumpBudget(20, window_s=10)
        past = time.time() - 999
        budget.record(6, now=past)
        self.assertAlmostEqual(budget.remaining_minutes(), 20, places=3)

    def test_never_negative(self) -> None:
        budget = PumpBudget(5)
        budget.record(30)
        self.assertEqual(budget.remaining_minutes(), 0)


class ThresholdPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = support.make_config()
        self.budget = PumpBudget(20)
        self.policy = ThresholdPolicy(
            self.config["safety"], self.config["actuators"], self.budget
        )
        self.assessment = {"severity": "ok", "status": {}, "stress_score": 0.0}

    def test_ideal_climate_keeps_actuators_off(self) -> None:
        command = self.policy.evaluate(climate(), self.assessment)
        self.assertFalse(command.pump_on)
        self.assertFalse(command.fan_on)
        self.assertEqual(command.glyph, GLYPH_OK)

    def test_dry_air_needs_three_confirmed_samples(self) -> None:
        dry = climate(rh_pct=25.0, vpd_kpa=2.4)
        first = self.policy.evaluate(dry, self.assessment)
        second = self.policy.evaluate(dry, self.assessment)
        third = self.policy.evaluate(dry, self.assessment)
        self.assertFalse(first.pump_on)   # needs confirmation
        self.assertFalse(second.pump_on)
        self.assertTrue(third.pump_on)
        self.assertEqual(third.glyph, GLYPH_DRY)
        self.assertGreaterEqual(third.pump_minutes, 1)

    def test_hysteresis_releases_after_confirmation(self) -> None:
        dry = climate(rh_pct=25.0, vpd_kpa=2.4)
        for _ in range(3):
            self.policy.evaluate(dry, self.assessment)
        wet = climate(rh_pct=70.0, vpd_kpa=0.8)
        for _ in range(2):
            self.assertFalse(self.policy.evaluate(wet, self.assessment).pump_on)
        self.assertFalse(self.policy.evaluate(wet, self.assessment).pump_on)

    def test_critical_sensor_fault_blocks_irrigation(self) -> None:
        faulty = climate(rh_pct=10.0, vpd_kpa=4.0, issues=[{"code": "sensor_disagreement", "severity": "critical"}])
        command = None
        for _ in range(5):
            command = self.policy.evaluate(faulty, self.assessment)
        assert command is not None
        self.assertFalse(command.pump_on)
        self.assertEqual(command.glyph, GLYPH_SENSOR_FAULT)
        self.assertEqual(command.severity, "alert")

    def test_hot_air_starts_the_fan(self) -> None:
        hot = climate(temp_c=32.0, vpd_kpa=2.0)
        command = None
        for _ in range(3):
            command = self.policy.evaluate(hot, self.assessment)
        assert command is not None
        self.assertTrue(command.fan_on)
        self.assertEqual(command.fan_pct, 100)
        self.assertEqual(command.glyph, GLYPH_HOT)

    def test_very_humid_air_ventilates_at_seventy_percent(self) -> None:
        humid = climate(rh_pct=90.0, vpd_kpa=0.2)
        command = None
        for _ in range(3):
            command = self.policy.evaluate(humid, self.assessment)
        assert command is not None
        self.assertTrue(command.fan_on)
        self.assertEqual(command.fan_pct, 70)

    def test_cold_is_reported_but_does_not_actuate(self) -> None:
        cold = climate(temp_c=8.0)
        command = None
        for _ in range(3):
            command = self.policy.evaluate(cold, self.assessment)
        assert command is not None
        self.assertEqual(command.diagnosis, "too_cold")
        self.assertFalse(command.pump_on)

    def test_falling_pressure_is_reported(self) -> None:
        dropping = climate(pressure_trend="falling")
        command = self.policy.evaluate(dropping, self.assessment)
        self.assertEqual(command.diagnosis, "pressure_drop")

    def test_fallback_is_always_labelled(self) -> None:
        command = self.policy.evaluate(climate(), self.assessment)
        self.assertEqual(command.source, "fallback")
        self.assertTrue(command.reason)


class ReconcileDiagnosisTests(unittest.TestCase):
    """O diagnóstico exibido vem da medição, não da opinião do modelo."""

    def setUp(self) -> None:
        self.config = support.make_config()

    def test_model_dry_air_but_bands_ok_becomes_optimal(self) -> None:
        from policy import GLYPH_OK, reconcile_diagnosis

        command = ActuatorCommand(diagnosis="dry_air", glyph=1, reason="ar seco")
        assessment = {"status": {"temp": "ok", "humidity": "ok", "vpd": "ok"}}
        out = reconcile_diagnosis(command, assessment, {"issues": []})
        self.assertEqual(out.diagnosis, "optimal")
        self.assertEqual(out.glyph, GLYPH_OK)
        self.assertIn("ajustado", out.reason)

    def test_high_vpd_wins_over_the_model(self) -> None:
        from policy import reconcile_diagnosis

        command = ActuatorCommand(diagnosis="optimal")
        assessment = {"status": {"temp": "ok", "humidity": "low", "vpd": "high"}}
        out = reconcile_diagnosis(command, assessment, {"issues": []})
        self.assertEqual(out.diagnosis, "dry_air")

    def test_critical_issue_forces_sensor_fault(self) -> None:
        from policy import GLYPH_SENSOR_FAULT, reconcile_diagnosis

        command = ActuatorCommand(diagnosis="optimal")
        assessment = {"status": {"vpd": "ok"}}
        out = reconcile_diagnosis(
            command, assessment, {"issues": [{"code": "i2c_error", "severity": "critical"}]}
        )
        self.assertEqual(out.diagnosis, "sensor_fault")
        self.assertEqual(out.glyph, GLYPH_SENSOR_FAULT)

    def test_agreement_does_not_touch_the_reason(self) -> None:
        from policy import reconcile_diagnosis

        command = ActuatorCommand(diagnosis="optimal", reason="tudo na faixa")
        assessment = {"status": {"temp": "ok", "humidity": "ok", "vpd": "ok"}}
        out = reconcile_diagnosis(command, assessment, {"issues": []})
        self.assertEqual(out.reason, "tudo na faixa")


class SanitizeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = support.make_config()
        self.budget = PumpBudget(20)

    def test_pump_minutes_clamped_to_configured_maximum(self) -> None:
        command = ActuatorCommand(pump_on=True, pump_minutes=99)
        out = sanitize(command, climate(), self.config, self.budget)
        self.assertEqual(out.pump_minutes, 15)

    def test_pump_refused_when_budget_is_exhausted(self) -> None:
        self.budget.record(20)
        command = ActuatorCommand(pump_on=True, pump_minutes=5)
        out = sanitize(command, climate(), self.config, self.budget)
        self.assertFalse(out.pump_on)
        self.assertIn("budget", out.reason)

    def test_pump_partially_allowed_when_budget_is_low(self) -> None:
        self.budget.record(17)
        command = ActuatorCommand(pump_on=True, pump_minutes=10)
        out = sanitize(command, climate(), self.config, self.budget)
        self.assertTrue(out.pump_on)
        self.assertEqual(out.pump_minutes, 3)

    def test_irrigation_inhibited_on_critical_sensor_fault(self) -> None:
        faulty = climate(issues=[{"code": "no_temperature", "severity": "critical"}])
        command = ActuatorCommand(pump_on=True, pump_minutes=5)
        out = sanitize(command, faulty, self.config, self.budget)
        self.assertFalse(out.pump_on)
        self.assertIn("sensor fault", out.reason)

    def test_fan_pct_floor_and_ceiling(self) -> None:
        low = sanitize(ActuatorCommand(fan_on=True, fan_pct=5), climate(), self.config, self.budget)
        high = sanitize(ActuatorCommand(fan_on=True, fan_pct=150), climate(), self.config, self.budget)
        self.assertEqual(low.fan_pct, 20)
        self.assertEqual(high.fan_pct, 100)

    def test_heat_alert_forces_full_fan(self) -> None:
        hot = climate(temp_c=36.0)
        out = sanitize(ActuatorCommand(fan_on=False, fan_pct=0), hot, self.config, self.budget)
        self.assertTrue(out.fan_on)
        self.assertEqual(out.fan_pct, 100)
        self.assertEqual(out.source, "safety")
        self.assertEqual(out.severity, "alert")

    def test_light_outside_photoperiod_is_switched_off(self) -> None:
        # A janela vem do config de teste, não do config entregue (que pode estar
        # em 0-24 para a demonstração noturna).
        config = support.make_config({"actuators.light.photoperiod_start_h": 6,
                                      "actuators.light.photoperiod_end_h": 22})
        night = time.mktime((2026, 3, 10, 2, 0, 0, 0, 0, -1))
        command = ActuatorCommand(light_on=True, light_pct=80, source="llm")
        out = sanitize(command, climate(), config, self.budget, now=night)
        self.assertFalse(out.light_on)
        self.assertIn("photoperiod", out.reason)

    def test_light_inside_photoperiod_is_kept(self) -> None:
        config = support.make_config({"actuators.light.photoperiod_start_h": 6,
                                      "actuators.light.photoperiod_end_h": 22})
        noon = time.mktime((2026, 3, 10, 12, 0, 0, 0, 0, -1))
        command = ActuatorCommand(light_on=True, light_pct=80, source="llm")
        out = sanitize(command, climate(), config, self.budget, now=noon)
        self.assertTrue(out.light_on)
        self.assertEqual(out.light_pct, 80)

    def test_manual_light_ignores_photoperiod(self) -> None:
        config = support.make_config({"actuators.light.photoperiod_start_h": 6,
                                      "actuators.light.photoperiod_end_h": 22})
        night = time.mktime((2026, 3, 10, 2, 0, 0, 0, 0, -1))
        command = ActuatorCommand(light_on=True, light_pct=80, source="manual")
        out = sanitize(command, climate(), config, self.budget, now=night)
        self.assertTrue(out.light_on)

    def test_glyph_and_confidence_are_bounded(self) -> None:
        command = ActuatorCommand(glyph=42, confidence=7.0)
        out = sanitize(command, climate(), self.config, self.budget)
        self.assertLessEqual(out.glyph, 7)
        self.assertGreaterEqual(out.glyph, 0)
        self.assertEqual(out.confidence, 1.0)

    def test_unknown_diagnosis_is_normalised(self) -> None:
        command = ActuatorCommand(diagnosis="banana")
        out = sanitize(command, climate(), self.config, self.budget)
        self.assertIn(out.diagnosis, ("optimal", "sensor_fault"))

    def test_wire_payload_shape(self) -> None:
        wire = ActuatorCommand(pump_on=True, pump_minutes=4, fan_on=True, fan_pct=50).to_wire()
        self.assertEqual(
            set(wire), {"po", "pm", "fo", "fp", "lo", "lp", "gl", "src"}
        )
        self.assertEqual(wire["po"], 1)
        self.assertEqual(wire["pm"], 4)

    def test_signature_changes_when_command_changes(self) -> None:
        a = ActuatorCommand(pump_on=True, pump_minutes=4)
        b = ActuatorCommand(pump_on=True, pump_minutes=5)
        self.assertNotEqual(a.signature(), b.signature())


if __name__ == "__main__":
    unittest.main()
