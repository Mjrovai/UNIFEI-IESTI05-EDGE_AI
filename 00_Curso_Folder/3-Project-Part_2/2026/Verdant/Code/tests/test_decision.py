"""Tests for JSON extraction and strict validation of model output."""

from __future__ import annotations

import json
import unittest

import support  # noqa: F401

from decision import extract_json, validate_decision

PROFILE = {"key": "tomato", "label": "Tomate", "vpd_min": 0.5, "vpd_max": 1.2}


class ExtractJsonTests(unittest.TestCase):
    def test_clean_object(self) -> None:
        self.assertEqual(extract_json('{"a": 1}'), {"a": 1})

    def test_markdown_fence(self) -> None:
        text = '```json\n{"diagnosis": "optimal"}\n```'
        self.assertEqual(extract_json(text)["diagnosis"], "optimal")

    def test_prose_around_object(self) -> None:
        text = 'Sure! Here is the decision:\n{"diagnosis": "too_hot", "severity": "alert"}\nHope it helps.'
        self.assertEqual(extract_json(text)["diagnosis"], "too_hot")

    def test_garbage_returns_none(self) -> None:
        self.assertIsNone(extract_json("I cannot answer that."))
        self.assertIsNone(extract_json(""))

    def test_json_array_is_rejected(self) -> None:
        self.assertIsNone(extract_json("[1, 2, 3]"))

    def test_truncated_object_returns_none(self) -> None:
        self.assertIsNone(extract_json('{"diagnosis": "optimal", "severity":'))


class SchemaRestrictionTests(unittest.TestCase):
    """Sem falha real, 'sensor_fault' não deve existir no enum do schema."""

    def test_schema_lists_every_diagnosis_by_default(self) -> None:
        from prompts import decision_schema

        enum = decision_schema(True)["properties"]["diagnosis"]["enum"]
        self.assertIn("sensor_fault", enum)
        self.assertIn("optimal", enum)

    def test_schema_drops_sensor_fault_when_sensors_are_healthy(self) -> None:
        from prompts import decision_schema

        enum = decision_schema(False)["properties"]["diagnosis"]["enum"]
        self.assertNotIn("sensor_fault", enum)
        self.assertEqual(len(enum), 6)

    def test_original_schema_is_not_mutated(self) -> None:
        from prompts import DECISION_SCHEMA, decision_schema

        decision_schema(False)
        self.assertIn("sensor_fault", DECISION_SCHEMA["properties"]["diagnosis"]["enum"])

    def test_response_format_wraps_the_schema(self) -> None:
        from prompts import response_format_for

        payload = response_format_for(False)
        self.assertEqual(payload["type"], "json_schema")
        self.assertEqual(payload["json_schema"]["name"], "greenhouse_decision")
        self.assertNotIn("sensor_fault", payload["json_schema"]["schema"]["properties"]["diagnosis"]["enum"])


class ValidateDecisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = support.make_config()

    def test_valid_payload_has_no_errors(self) -> None:
        command, errors = validate_decision(support.good_decision(), PROFILE, self.config)
        self.assertEqual(errors, [])
        self.assertEqual(command.diagnosis, "optimal")
        self.assertEqual(command.severity, "ok")
        self.assertEqual(command.source, "llm")
        self.assertAlmostEqual(command.confidence, 0.8)

    def test_non_object_payload(self) -> None:
        command, errors = validate_decision(None, PROFILE, self.config)
        self.assertTrue(errors)
        self.assertEqual(command.diagnosis, "optimal")

    def test_unknown_diagnosis_is_an_error(self) -> None:
        _command, errors = validate_decision(support.good_decision(diagnosis="banana"), PROFILE, self.config)
        self.assertTrue(any("diagnosis" in e for e in errors))

    def test_unknown_severity_is_an_error(self) -> None:
        _command, errors = validate_decision(support.good_decision(severity="panic"), PROFILE, self.config)
        self.assertTrue(any("severity" in e for e in errors))

    def test_pump_on_without_minutes_is_repaired_and_reported(self) -> None:
        command, errors = validate_decision(
            support.good_decision(pump_on=True, pump_minutes=0), PROFILE, self.config
        )
        self.assertTrue(any("pump_minutes" in e for e in errors))
        self.assertGreaterEqual(command.pump_minutes, 1)

    def test_minutes_without_pump_is_an_error(self) -> None:
        command, errors = validate_decision(
            support.good_decision(pump_on=False, pump_minutes=5), PROFILE, self.config
        )
        self.assertTrue(errors)
        self.assertEqual(command.pump_minutes, 0)

    def test_pump_minutes_above_maximum(self) -> None:
        command, errors = validate_decision(
            support.good_decision(pump_on=True, pump_minutes=60), PROFILE, self.config
        )
        self.assertTrue(any("between" in e for e in errors))
        self.assertLessEqual(command.pump_minutes, 15)

    def test_fan_pct_floor(self) -> None:
        command, errors = validate_decision(
            support.good_decision(fan_on=True, fan_pct=5), PROFILE, self.config
        )
        self.assertTrue(errors)
        self.assertEqual(command.fan_pct, 20)

    def test_light_pct_floor(self) -> None:
        command, errors = validate_decision(
            support.good_decision(light_on=True, light_pct=2), PROFILE, self.config
        )
        self.assertTrue(errors)
        self.assertEqual(command.light_pct, 10)

    def test_sensor_fault_must_not_irrigate(self) -> None:
        command, errors = validate_decision(
            support.good_decision(diagnosis="sensor_fault", pump_on=True, pump_minutes=5),
            PROFILE,
            self.config,
        )
        self.assertTrue(any("sensor_fault" in e for e in errors))
        self.assertFalse(command.pump_on)

    def test_sensor_fault_requires_a_real_issue(self) -> None:
        # Um 0.8B inventa "sensor_fault" com leitura saudável; isso pintava o
        # glifo de erro na matriz sem motivo. Com o clima informado, vira erro
        # de validação e o reparo/fallback assumem.
        healthy = {"issues": [], "temp_c": 24.0, "rh_pct": 61.0}
        _command, errors = validate_decision(
            support.good_decision(diagnosis="sensor_fault"), PROFILE, self.config, healthy
        )
        self.assertTrue(any("sensor_fault" in e for e in errors))

    def test_sensor_fault_is_accepted_with_a_critical_issue(self) -> None:
        faulty = {"issues": [{"code": "i2c_error", "severity": "critical"}]}
        _command, errors = validate_decision(
            support.good_decision(diagnosis="sensor_fault"), PROFILE, self.config, faulty
        )
        self.assertEqual(errors, [])

    def test_healthy_diagnosis_is_unaffected_by_the_cross_check(self) -> None:
        healthy = {"issues": []}
        _command, errors = validate_decision(support.good_decision(), PROFILE, self.config, healthy)
        self.assertEqual(errors, [])

    def test_string_booleans_are_accepted(self) -> None:
        command, errors = validate_decision(
            support.good_decision(pump_on="true", pump_minutes=3), PROFILE, self.config
        )
        self.assertEqual(errors, [])
        self.assertTrue(command.pump_on)

    def test_integer_booleans_are_accepted(self) -> None:
        command, errors = validate_decision(
            support.good_decision(fan_on=1, fan_pct=50), PROFILE, self.config
        )
        self.assertEqual(errors, [])
        self.assertTrue(command.fan_on)

    def test_confidence_above_one_is_clamped_without_error(self) -> None:
        # Um 0.8B erra a escala com frequência; rejeitar custaria um ciclo de
        # reparo de 30-60 s. Clampar é o comportamento correto.
        command, errors = validate_decision(
            support.good_decision(confidence=3.0), PROFILE, self.config
        )
        self.assertEqual(errors, [])
        self.assertEqual(command.confidence, 1.0)

    def test_missing_confidence(self) -> None:
        payload = support.good_decision()
        payload.pop("confidence")
        command, errors = validate_decision(payload, PROFILE, self.config)
        self.assertTrue(errors)
        self.assertEqual(command.confidence, 0.5)

    def test_empty_advice_is_an_error(self) -> None:
        _command, errors = validate_decision(
            support.good_decision(advice="   "), PROFILE, self.config
        )
        self.assertTrue(any("advice" in e for e in errors))

    def test_advice_is_truncated(self) -> None:
        command, _errors = validate_decision(
            support.good_decision(advice="a" * 500), PROFILE, self.config
        )
        self.assertLessEqual(len(command.reason), 200)

    def test_glyph_matches_diagnosis(self) -> None:
        command, _errors = validate_decision(
            support.good_decision(diagnosis="too_hot"), PROFILE, self.config
        )
        self.assertEqual(command.glyph, 2)

    def test_payload_serialises_to_json(self) -> None:
        command, _errors = validate_decision(support.good_decision(), PROFILE, self.config)
        json.dumps(command.to_dict())  # must not raise


if __name__ == "__main__":
    unittest.main()
