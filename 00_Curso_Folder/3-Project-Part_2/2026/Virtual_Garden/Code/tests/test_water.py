"""Watering guardrails and report() in main.py, with the board-only module replaced by a stub."""
import os
import sys
import tempfile
import types
import unittest

import _helpers  # noqa: F401  (puts python/ on the import path)

# --- main.py needs arduino.app_utils (only exists on the board) and starts Flask ---
os.environ["VG_NO_WARMUP"] = "1"
os.environ["VG_DATA_DIR"] = tempfile.mkdtemp(prefix="vg_test_")
stub = types.ModuleType("arduino.app_utils")
stub.Bridge = type("Bridge", (), {"provide": lambda s, n, f: None, "call": lambda s, *a, **k: None})()
stub.App = type("App", (), {"run": staticmethod(lambda user_loop=None: None)})
sys.modules["arduino"] = types.ModuleType("arduino")
sys.modules["arduino.app_utils"] = stub
import flask  # noqa: E402

flask.Flask.run = lambda self, **kw: None          # do not open port 7000
import main  # noqa: E402

MAX_SOIL = main.CONFIG["watering"]["max_soil_pct_to_water"]


class Watering(unittest.TestCase):
    def setUp(self):
        main.water_offset.clear()
        main.last_watered.clear()
        main.last_soil.clear()

    def test_a_second_watering_too_soon_is_refused(self):
        self.assertTrue(main.water_plant(0, "button")["ok"])
        r = main.water_plant(0, "button")
        self.assertEqual((r["ok"], r["reason"]), (False, "too_soon"))
        self.assertGreater(r["wait_s"], 0)

    def test_the_agent_may_only_water_dry_soil(self):
        main.last_soil["snake_plant"] = MAX_SOIL + 20
        r = main.water_plant(0, "agent")
        self.assertEqual((r["ok"], r["reason"]), (False, "soil_not_dry"))
        self.assertEqual(main.last_watered, {})                 # nothing was watered
        main.last_soil["snake_plant"] = MAX_SOIL - 20
        self.assertTrue(main.water_plant(0, "agent")["ok"])

    def test_the_button_is_not_blocked_by_the_soil_level(self):
        main.last_soil["snake_plant"] = 95
        self.assertTrue(main.water_plant(0, "button")["ok"])

    def test_every_attempt_is_logged(self):
        main.water_plant(0, "agent")
        main.last_soil["snake_plant"] = 5
        lines = main.COMMAND_LOG.tail(10, "water")
        self.assertTrue(lines and lines[-1]["source"] == "agent")


class Report(unittest.TestCase):
    def setUp(self):
        main.water_offset.clear()
        main.last_watered.clear()

    def test_report_returns_the_alert_level_for_the_leds(self):
        self.assertEqual(main.report(22.0, 55, 80, 1500, 0, False), 0.0)    # wet soil, ok
        self.assertEqual(main.report(22.0, 55, 30, 1500, 0, False), 2.0)    # dry soil, alert

    def test_report_writes_serial_style_lines_for_the_dashboard(self):
        main.SERIAL.clear()
        main.report(26.8, 65.6, 63.1, 1588, 0, True)
        self.assertEqual([l["text"] for l in main.SERIAL],
                         ["[btn] watered",
                          "Reporting: 26.80C, 65.60%, soil_sim=63.10%, ldr=1588, plant=0, watered=yes",
                          "[result] level=0"])

    def test_invalid_input_returns_minus_one_instead_of_raising(self):
        self.assertEqual(main.report("abc", 55, 80, 1500, 0, False), -1.0)


if __name__ == "__main__":
    unittest.main()
