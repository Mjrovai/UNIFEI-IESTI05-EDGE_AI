"""The tools the model can call (tools.py), over a fake state."""
import time
import unittest

import _helpers as h
from tools import make_tools


def make(latest="default", water=None):
    if latest == "default":
        latest = {"ts": time.monotonic(), "plant_idx": 0, "temp_c": 22.04, "air_humidity_pct": 55.4,
                  "ldr_adc": 1500, "light": "average", "level": 0, "codes": []}
    state = {"latest": latest, "soil": {"snake_plant": 67.2}, "watered": {}}
    calls = []

    def fake_water(idx, source):
        calls.append((idx, source))
        return {"ok": True, "reason": "watered"}

    return make_tools(h.CONFIG, state, lambda q, p: [], water or fake_water), calls


class Tools(unittest.TestCase):
    def test_status_of_the_selected_plant(self):
        call, _ = make()
        r = call("get_plant_status", {})
        self.assertEqual((r["plant"], r["alert_level"], r["alerts"]), ("snake_plant", "ok", []))
        self.assertEqual(r["readings"]["air_temperature_c"], 22.0)
        self.assertEqual(r["soil_moisture_pct"], 67)
        self.assertEqual(r["limits"]["temperature_comfort_c"], [16, 27])

    def test_status_carries_the_alerts_from_the_rules(self):
        latest = {"ts": time.monotonic(), "plant_idx": 0, "temp_c": 29.0, "air_humidity_pct": 50,
                  "ldr_adc": 1500, "light": "average", "level": 1, "codes": ["too_hot"]}
        r = make(latest)[0]("get_plant_status", {})
        self.assertEqual((r["alert_level"], r["alerts"]), ("attention", ["too_hot"]))

    def test_a_stray_plant_argument_is_ignored(self):
        # the model passed a plant the user never named; the tool always answers for the
        # monitored plant, with its live readings and alerts
        r = make()[0]("get_plant_status", {"plant": "pothos"})
        self.assertEqual((r["plant"], r["alert_level"]), ("snake_plant", "ok"))
        self.assertIn("readings", r)

    def test_unknown_plant_and_no_reading_yet(self):
        call, _ = make()
        none_yet = make(latest=None)[0]("get_plant_status", {})
        self.assertEqual((none_yet["note"], none_yet["alert_level"]), ("no sensor reading yet", "unknown"))

    def test_activate_watering_is_called_as_the_agent(self):
        call, calls = make()
        call("activate_watering", {})
        self.assertEqual(calls, [(0, "agent")])
        call("activate_watering", {"plant": "jade_plant"})  # a stray plant argument is ignored
        self.assertEqual(calls, [(0, "agent"), (0, "agent")])

    def test_a_tool_never_breaks_the_loop(self):
        def boom(idx, source):
            raise RuntimeError("down")
        call, _ = make(water=boom)
        self.assertEqual(call("activate_watering", {})["error"], "RuntimeError: down")
        self.assertIn("unknown tool", call("get_sensor_readings", {})["error"])
        self.assertIn("bad arguments", call("get_plant_status", {"colour": "red"})["error"])


if __name__ == "__main__":
    unittest.main()
