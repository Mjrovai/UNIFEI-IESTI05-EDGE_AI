import csv
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import mock_open, patch

PYTHON_DIR = Path(__file__).resolve().parents[1] / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from metrics import extract_llama_timings, read_cpu_temp_c, read_ram_usage
from state import AppState, sensitivity_to_stabilization_delay


class TestStateAndMetrics(unittest.TestCase):
    def test_sensitivity_to_stabilization_delay_bounds(self) -> None:
        self.assertEqual(sensitivity_to_stabilization_delay(1), 1.0)
        self.assertEqual(sensitivity_to_stabilization_delay(100), 0.1)
        self.assertEqual(sensitivity_to_stabilization_delay(50), 0.55)
        self.assertEqual(sensitivity_to_stabilization_delay(-20), 1.0)
        self.assertEqual(sensitivity_to_stabilization_delay(200), 0.1)

    def test_app_state_updates_and_csv_logging(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "recycling_log.csv")
            state = AppState(log_path=csv_path)

            delay = state.update_sensitivity(100)
            self.assertEqual(delay, 0.1)
            self.assertEqual(state.get_stabilization_delay(), 0.1)
            self.assertEqual(state.get_motion_threshold(), 1.0)

            self.assertFalse(state.set_continuous(False))
            self.assertTrue(state.set_continuous())

            state.set_mouse_connected(True)
            state.update_motion(4.567)
            status = state.get_status()
            self.assertTrue(status["mouse_connected"])
            self.assertEqual(status["last_motion"], 4.57)

            state.update_result(
                {
                    "code": 1.0,
                    "category": "plastic",
                    "category_label": "Plástico",
                    "recyclable": True,
                    "item": "Garrafa PET",
                    "reason": "Garrafa plastica limpa.",
                    "latency_ms": 14200.5,
                    "prompt_tps": 12.4,
                    "gen_tps": 5.8,
                    "cpu_temp_c": 61.2,
                    "ram_used_pct": 54.0,
                    "source": "mouse-sensor",
                }
            )

            self.assertEqual(state.get_last_code(), 1.0)
            with open(csv_path, "r", encoding="utf-8") as f:
                rows = list(csv.reader(f))

            self.assertEqual(len(rows), 2)
            self.assertEqual(
                rows[0],
                [
                    "timestamp",
                    "source",
                    "sensitivity_pct",
                    "stabilization_delay_sec",
                    "item",
                    "category",
                    "recyclable",
                    "code",
                    "latency_ms",
                    "prompt_tps",
                    "gen_tps",
                    "cpu_temp_c",
                    "ram_used_pct",
                    "reason",
                ],
            )
            self.assertEqual(rows[1][1], "mouse-sensor")
            self.assertEqual(rows[1][2], "100")
            self.assertEqual(rows[1][3], "0.1")
            self.assertEqual(rows[1][5], "plastic")

    def test_extract_llama_timings(self) -> None:
        resp = {
            "timings": {
                "prompt_per_second": 18.456,
                "predicted_per_second": 6.789,
            }
        }
        self.assertEqual(extract_llama_timings(resp), (18.46, 6.79))
        self.assertEqual(extract_llama_timings({}), (0.0, 0.0))

    @patch("metrics.glob.glob", return_value=["/sys/class/thermal/thermal_zone0/temp"])
    @patch("builtins.open", new_callable=mock_open, read_data="58300\n")
    def test_read_cpu_temp_c(self, _mock_file, _mock_glob) -> None:
        self.assertEqual(read_cpu_temp_c(), 58.3)

    @patch(
        "builtins.open",
        new_callable=mock_open,
        read_data="MemTotal:        2048000 kB\nMemFree:          200000 kB\nMemAvailable:    1024000 kB\n",
    )
    def test_read_ram_usage(self, _mock_file) -> None:
        used_mb, used_pct = read_ram_usage()
        self.assertEqual(used_mb, 1000.0)
        self.assertEqual(used_pct, 50.0)


if __name__ == "__main__":
    unittest.main()

