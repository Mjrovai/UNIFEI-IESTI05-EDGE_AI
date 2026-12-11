"""Testes de persistência: CSV, JSONL e o desvio para diretório gravável."""

from __future__ import annotations

import os
import tempfile
import unittest

import support  # noqa: F401

from storage import TELEMETRY_FIELDS, Storage


class StorageFallbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = support.temp_workspace("storage_")
        self.addCleanup(support.remove_workspace, self.tmp_dir)

    def base_config(self, csv_path: str) -> dict:
        return {
            "data_dir": self.tmp_dir,
            "telemetry_csv": csv_path,
            "decisions_jsonl": os.path.join(self.tmp_dir, "decisions.jsonl"),
            "metrics_jsonl": os.path.join(self.tmp_dir, "metrics.jsonl"),
        }

    def test_writes_to_the_configured_path(self) -> None:
        path = os.path.join(self.tmp_dir, "telemetry.csv")
        storage = Storage(self.base_config(path))
        self.assertEqual(storage.telemetry_path, path)
        with open(path, "r", encoding="utf-8") as handle:
            self.assertIn("vpd_kpa", handle.readline())

    def test_unwritable_path_falls_back_instead_of_losing_the_log(self) -> None:
        # Um diretório como destino garante OSError em qualquer sistema.
        blocked = os.path.join(self.tmp_dir, "nao-e-arquivo")
        os.makedirs(blocked)
        storage = Storage(self.base_config(blocked))
        self.assertNotEqual(storage.telemetry_path, blocked)
        self.assertTrue(os.path.exists(storage.telemetry_path))
        with open(storage.telemetry_path, "r", encoding="utf-8") as handle:
            self.assertIn("vpd_kpa", handle.readline())
        os.remove(storage.telemetry_path)

    def test_telemetry_row_has_every_documented_field(self) -> None:
        path = os.path.join(self.tmp_dir, "rows.csv")
        storage = Storage(self.base_config(path))
        record = storage.log_telemetry(
            {"t_aht": 24.1, "rh_aht": 61.0, "t_bmp": 24.4, "p_hpa": 1013.0},
            {"temp_c": 24.25, "rh_pct": 61.0, "vpd_kpa": 1.18, "pressure_trend": "steady", "issues": []},
            {"pump_on": False, "fan_pct": 0, "light_pct": 80, "severity": "ok"},
        )
        for field in TELEMETRY_FIELDS:
            self.assertIn(field, record)
        self.assertEqual(record["light_pct"], 80)

    def test_history_is_capped(self) -> None:
        path = os.path.join(self.tmp_dir, "hist.csv")
        storage = Storage(self.base_config(path), history_points=10)
        for index in range(50):
            storage.log_telemetry(
                {"t_aht": 20.0 + index * 0.1, "rh_aht": 60.0},
                {"temp_c": 20.0, "rh_pct": 60.0, "vpd_kpa": 0.9, "issues": []},
            )
        self.assertLessEqual(len(storage.history_points(1000)), 10)


if __name__ == "__main__":
    unittest.main()
