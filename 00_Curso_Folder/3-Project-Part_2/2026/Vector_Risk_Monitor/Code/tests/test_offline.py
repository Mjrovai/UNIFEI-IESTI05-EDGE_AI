"""Offline tests (no board needed): run with  python3 -m unittest discover tests

A tiny fake llama-server answers with canned replies so we can check the
structured-output path: valid JSON, invalid JSON + retry, and server down.
"""
import json
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))
from inference import InferenceError, SLMClient          # noqa: E402
from utils import (Reading, load_config, prompt_text, risk_facts,  # noqa: E402
                   rule_based_risk, sea_level_pressure, significant_change)

REPLIES: list[str] = []


class FakeLlama(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self._send({"status": "ok"})

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        text = REPLIES.pop(0) if REPLIES else "{}"
        self._send({"choices": [{"message": {"content": text}}],
                    "timings": {"prompt_n": 250, "prompt_per_second": 11.2,
                                "predicted_n": 20, "predicted_per_second": 5.5}})

    def _send(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


class InferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeLlama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.cfg = load_config()
        cls.slm = SLMClient(f"http://127.0.0.1:{cls.server.server_port}", cls.cfg)

    def test_valid_json(self):
        REPLIES[:] = ['{"risk": "high", "reason": "Hot, humid and standing water."}']
        v, m = self.slm.classify("temp=31C, humidity=85%, pressure=1006hPa, standing water=yes")
        self.assertEqual(v.risk, "high")
        self.assertEqual(m["attempts"], 1)
        self.assertEqual(m["prompt_tps"], 11.2)

    def test_code_fences_are_stripped(self):
        REPLIES[:] = ['```json\n{"risk": "low", "reason": "Cool and dry."}\n```']
        v, _ = self.slm.classify("temp=18C, humidity=40%, pressure=1018hPa, standing water=no")
        self.assertEqual(v.risk, "low")

    def test_invalid_then_retry(self):
        REPLIES[:] = ["The risk is high.", '{"risk": "medium", "reason": "Warm and humid."}']
        v, m = self.slm.classify("temp=27C, humidity=75%, pressure=1003hPa, standing water=no")
        self.assertEqual(v.risk, "medium")
        self.assertEqual(m["attempts"], 2)

    def test_wrong_label_fails(self):
        REPLIES[:] = ['{"risk": "extreme", "reason": "x x x"}'] * 3
        with self.assertRaises(InferenceError):
            self.slm.classify("temp=40C, humidity=99%, pressure=1000hPa, standing water=yes")

    def test_server_down(self):
        down = SLMClient("http://127.0.0.1:9", self.cfg)
        self.assertFalse(down.health())
        with self.assertRaises(InferenceError):
            down.classify("temp=20C, humidity=50%, pressure=1013hPa, standing water=no")


class RuleTests(unittest.TestCase):
    cfg = load_config()

    def r(self, t, h, water, p=1013.0):
        return Reading(t, h, p, water, time.time())

    def test_rules(self):
        self.assertEqual(rule_based_risk(self.r(30, 80, True), self.cfg), "high")
        self.assertEqual(rule_based_risk(self.r(30, 80, False), self.cfg), "medium")
        self.assertEqual(rule_based_risk(self.r(20, 40, True), self.cfg), "medium")
        self.assertEqual(rule_based_risk(self.r(20, 40, False), self.cfg), "low")
        self.assertEqual(rule_based_risk(self.r(None, None, False), self.cfg), "low")

    def test_change_detection(self):
        a = self.r(25.0, 60, False)
        self.assertFalse(significant_change(a, self.r(25.5, 62, False), self.cfg))
        self.assertTrue(significant_change(a, self.r(28.0, 60, False), self.cfg))
        self.assertTrue(significant_change(a, self.r(25.0, 60, True), self.cfg))
        self.assertTrue(significant_change(a, self.r(25.0, 60, False, p=1010.0), self.cfg))

    def test_sea_level_and_prompt(self):
        self.assertAlmostEqual(sea_level_pressure(915.0, 850), 1013.0, delta=3)
        r = Reading(27.0, 75.0, 1003.0, False, time.time(), pressure_trend_hpa=-1.8)
        self.assertIn("pressure=1003hPa (falling 1.8 in 1h)", r.describe())
        self.assertIn("pressure=unknown", Reading(None, None, None, True, time.time()).describe())

    def test_risk_facts(self):
        f = risk_facts(Reading(28.0, 80.0, 1010.0, False, time.time()), self.cfg)
        self.assertEqual(f, "hot=yes, humid=yes, standing water=no, rain likely=no")
        f = risk_facts(Reading(25.0, 70.0, 1012.0, False, time.time(), pressure_trend_hpa=-1.2), self.cfg)
        self.assertIn("hot=yes, humid=yes", f)
        self.assertIn("rain likely=yes", f)
        f = risk_facts(Reading(None, None, None, True, time.time()), self.cfg)
        self.assertEqual(f, "hot=unknown, humid=unknown, standing water=yes, rain likely=unknown")
        self.assertIn(" | facts: ", prompt_text(Reading(20.0, 50.0, 1013.0, True, time.time()), self.cfg))


if __name__ == "__main__":
    unittest.main()
