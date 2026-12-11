"""Testes do contrato numérico do Bridge (seção em utils.py).

O contrato existe porque o RouterBridge não transporta ``std::string`` em
nenhuma direção: a telemetria chega como 8 floats, os eventos como 1 inteiro e o
comando sai como 7 inteiros. Se a ordem dos campos mudar de um lado só, o sistema
lê temperatura no lugar da umidade e decide errado — por isso a ordem é verificada
campo por campo aqui.
"""

from __future__ import annotations

import math
import unittest

import support  # noqa: F401

from utils import (
    EVENTS,
    FAULTS,
    TELEMETRY_ORDER,
    event_to_dict,
    telemetry_to_dict,
)


class TelemetryMappingTests(unittest.TestCase):
    def test_field_order_is_pinned(self) -> None:
        self.assertEqual(
            TELEMETRY_ORDER,
            ("t_aht", "rh_aht", "t_bmp", "p_hpa", "t_dht", "rh_dht", "mode", "fault"),
        )

    def test_eight_numbers_map_to_the_documented_fields(self) -> None:
        payload = telemetry_to_dict([24.1, 61.0, 24.4, 1013.2, float("nan"), float("nan"), 0, 0])
        self.assertAlmostEqual(payload["t_aht"], 24.1)
        self.assertAlmostEqual(payload["rh_aht"], 61.0)
        self.assertAlmostEqual(payload["t_bmp"], 24.4)
        self.assertAlmostEqual(payload["p_hpa"], 1013.2)
        self.assertTrue(math.isnan(payload["t_dht"]))
        self.assertEqual(payload["mode"], "auto")
        self.assertEqual(payload["fault"], "")

    def test_local_mode_and_fault_codes(self) -> None:
        payload = telemetry_to_dict([22.0, 50.0, 22.1, 1010.0, 0.0, 0.0, 1, 1])
        self.assertEqual(payload["mode"], "local")
        self.assertEqual(payload["fault"], "i2c_error")

    def test_partial_frame_is_tolerated(self) -> None:
        payload = telemetry_to_dict([24.0, 60.0])
        self.assertAlmostEqual(payload["t_aht"], 24.0)
        self.assertIsNone(payload["p_hpa"])
        self.assertEqual(payload["fault"], "")

    def test_empty_frame_is_tolerated(self) -> None:
        payload = telemetry_to_dict([])
        self.assertIsNone(payload["t_aht"])
        self.assertEqual(payload["mode"], "auto")

    def test_mapped_dict_has_no_event_key(self) -> None:
        payload = telemetry_to_dict([24.0, 60.0, 24.2, 1013.0, 0.0, 0.0, 0, 0])
        self.assertNotIn("event", payload)


class EventMappingTests(unittest.TestCase):
    def test_boot(self) -> None:
        self.assertEqual(event_to_dict(1), {"event": "boot"})

    def test_advice_request(self) -> None:
        self.assertEqual(event_to_dict(2), {"event": "advice_request"})

    def test_mode_change_carries_the_mode(self) -> None:
        self.assertEqual(event_to_dict(3), {"event": "mode_change", "mode": "local"})
        self.assertEqual(event_to_dict(4), {"event": "mode_change", "mode": "auto"})

    def test_unknown_code_is_reported_not_crashing(self) -> None:
        self.assertEqual(event_to_dict(99), {"event": "unknown", "code": 99})
        self.assertEqual(event_to_dict("lixo"), {"event": "unknown", "code": 0})

    def test_tables_cover_the_firmware_values(self) -> None:
        self.assertEqual(set(EVENTS), {1, 2, 3, 4})
        self.assertEqual(set(FAULTS), {0, 1, 2})


if __name__ == "__main__":
    unittest.main()
