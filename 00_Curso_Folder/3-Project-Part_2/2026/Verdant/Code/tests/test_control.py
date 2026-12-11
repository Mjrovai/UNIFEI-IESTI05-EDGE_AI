"""End-to-end tests of the controller with a fake model and a fake MCU link."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest

import support  # noqa: F401

from control import GreenhouseController
from inference import InferenceError
from rag import Retriever
from storage import Storage


class ControllerTestCase(unittest.TestCase):
    """Shared fixture: real config, real RAG corpus, temp storage, fake model."""

    responses: list = []

    def setUp(self) -> None:
        self.tmp_dir = support.temp_workspace("control_")
        self.addCleanup(support.remove_workspace, self.tmp_dir)
        overrides = {
            "storage.data_dir": self.tmp_dir,
            "storage.telemetry_csv": os.path.join(self.tmp_dir, "telemetry.csv"),
            "storage.decisions_jsonl": os.path.join(self.tmp_dir, "decisions.jsonl"),
            "storage.metrics_jsonl": os.path.join(self.tmp_dir, "metrics.jsonl"),
            "web.history_points": 60,
        }
        self.config = support.make_config(overrides)
        self.storage = Storage(self.config["storage"], history_points=60)
        self.retriever = Retriever(self.config["rag"], base_dir=str(support.ROOT))
        self.client = support.FakeClient(
            responses=list(self.responses), tool_calls=list(getattr(self, "tool_calls", []))
        )
        self.controller = GreenhouseController(
            self.config, self.client, self.retriever, self.storage
        )

    def feed(self, payload: dict | None = None) -> None:
        self.controller.on_telemetry(payload or support.observation())


class TelemetryTests(ControllerTestCase):
    def test_state_is_derived(self) -> None:
        self.feed()
        snap = self.controller.snapshot()
        self.assertAlmostEqual(snap["climate"]["temp_c"], 24.25, places=2)
        self.assertEqual(snap["counters"]["telemetry"], 1)
        self.assertEqual(snap["plant"]["key"], "tomato")
        self.assertFalse(snap["sensor_stale"])

    def test_csv_row_is_written(self) -> None:
        self.feed()
        path = self.config["storage"]["telemetry_csv"]
        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.read().strip().splitlines()
        self.assertEqual(len(lines), 2)  # header + one row
        self.assertIn("vpd_kpa", lines[0])

    def test_event_frames_do_not_become_observations(self) -> None:
        self.feed({"event": "advice_request"})
        self.assertEqual(self.controller.observation, {})
        self.assertTrue(self.controller._manual_request)

    def test_malformed_telemetry_is_ignored(self) -> None:
        self.controller.on_telemetry("not json")
        self.assertEqual(self.controller.observation, {})
        self.assertEqual(self.controller.counters["telemetry"], 0)

    def test_ramp_requires_two_samples(self) -> None:
        self.feed()
        self.assertIsNone(self.controller.ramp()["dT"])
        self.feed(support.observation(t_aht=27.0, t_bmp=27.1))
        ramp = self.controller.ramp()
        self.assertIsNotNone(ramp["dT"])
        self.assertGreater(ramp["dT"], 1.0)

    def test_switch_to_local_mode_from_telemetry(self) -> None:
        self.feed(support.observation(mode="local"))
        self.assertEqual(self.controller.mcu_mode, "local")
        self.assertEqual(self.controller.snapshot()["mode"], "local")

    def test_stale_auto_telemetry_does_not_reenable_the_model(self) -> None:
        self.controller.set_mode("local")
        self.feed(support.observation(mode="auto"))
        self.assertEqual(self.controller.snapshot()["mode"], "local")


class DecisionTests(ControllerTestCase):
    responses = [json.dumps(support.good_decision())]

    def test_first_tick_calls_the_model_and_applies_the_command(self) -> None:
        self.feed()
        self.controller.tick()
        self.assertEqual(self.client.calls, 1)
        self.assertIsNotNone(self.controller.last_command)
        self.assertEqual(self.controller.last_command.source, "llm")
        self.assertEqual(self.controller.last_outcome.source, "llm")
        self.assertTrue(self.controller.link.commands)
        wire = self.controller.link.commands[-1]
        self.assertEqual(set(wire), {"po", "pm", "fo", "fp", "lo", "lp", "gl", "src"})

    def test_decision_is_persisted(self) -> None:
        self.feed()
        self.controller.tick()
        path = self.config["storage"]["decisions_jsonl"]
        with open(path, "r", encoding="utf-8") as handle:
            record = json.loads(handle.readline())
        self.assertEqual(record["source"], "llm")
        self.assertIn("command", record)
        self.assertIn("metrics", record)

    def test_second_tick_inside_the_interval_does_not_call_again(self) -> None:
        self.feed()
        self.controller.tick()
        self.controller.tick()
        self.assertEqual(self.client.calls, 1)


class FallbackTests(ControllerTestCase):
    responses = [InferenceError("server down")]

    def test_model_failure_falls_back_to_the_policy(self) -> None:
        self.feed()
        self.controller.tick()
        self.assertEqual(self.controller.last_outcome.source, "fallback")
        self.assertEqual(self.controller.counters["llm_errors"], 1)
        self.assertTrue(self.controller.last_command.reason)

    def test_fallback_still_commands_the_link(self) -> None:
        self.feed()
        self.controller.tick()
        self.assertTrue(self.controller.link.commands)


class InvalidOutputTests(ControllerTestCase):
    responses = ['{"diagnosis": "banana"}', json.dumps(support.good_decision())]

    def test_invalid_output_is_repaired_once(self) -> None:
        self.feed()
        self.controller.tick()
        self.assertEqual(self.client.calls, 2)
        self.assertEqual(self.controller.last_outcome.repairs, 1)
        self.assertEqual(self.controller.last_outcome.source, "llm")
        self.assertEqual(self.controller.counters["invalid_outputs"], 1)


class UnrepairableOutputTests(ControllerTestCase):
    responses = ["not json at all", "still not json"]

    def test_two_invalid_outputs_fall_back(self) -> None:
        self.feed()
        self.controller.tick()
        self.assertEqual(self.controller.last_outcome.source, "fallback")
        self.assertTrue(self.controller.last_outcome.errors)


class ModeTests(ControllerTestCase):
    responses = [json.dumps(support.good_decision())]

    def test_local_mode_skips_the_model(self) -> None:
        self.controller.set_mode("local")
        self.feed()
        self.controller.tick()
        self.assertEqual(self.client.calls, 0)

    def test_invalid_mode_is_rejected(self) -> None:
        self.assertFalse(self.controller.set_mode("turbo")["ok"])

    def test_stale_telemetry_skips_the_model(self) -> None:
        self.feed()
        self.controller.observation_mono -= 100.0
        self.controller.tick()
        self.assertEqual(self.client.calls, 0)
        self.assertTrue(self.controller.snapshot()["sensor_stale"])

    def test_set_plant(self) -> None:
        self.assertTrue(self.controller.set_plant("basil")["ok"])
        self.assertEqual(self.controller.profile["label"], "Manjericao")
        self.assertFalse(self.controller.set_plant("banana")["ok"])


class IrrigationTests(ControllerTestCase):
    def test_budget_is_enforced_across_requests(self) -> None:
        self.feed()
        first = self.controller.request_irrigation(15)
        second = self.controller.request_irrigation(15)
        third = self.controller.request_irrigation(5)
        self.assertTrue(first["accepted"])
        self.assertEqual(first["minutes"], 15)
        self.assertTrue(second["accepted"])
        self.assertEqual(second["minutes"], 5)
        self.assertFalse(third["accepted"])

    def test_irrigation_is_refused_on_sensor_fault(self) -> None:
        self.feed(support.observation(t_aht=22.0, t_bmp=29.0))
        result = self.controller.request_irrigation(5)
        self.assertFalse(result["accepted"])
        self.assertIn("sensor fault", result["reason"])

    def test_irrigation_without_telemetry_is_refused(self) -> None:
        result = self.controller.request_irrigation(5)
        self.assertFalse(result["accepted"])
        self.assertEqual(result["reason"], "no telemetry")


class ChatTests(ControllerTestCase):
    responses = ["Mantenha a irrigacao pela manha."]

    def test_question_without_tools(self) -> None:
        self.feed()
        answer = self.controller.answer_question("Devo irrigar agora?")
        self.assertIn("irrigacao", answer["answer"])
        self.assertIsInstance(answer["sources"], list)
        self.assertEqual(self.controller.counters["questions"], 1)

    def test_empty_question_is_rejected(self) -> None:
        self.assertIn("error", self.controller.answer_question("  "))

    def test_rag_context_reaches_the_prompt(self) -> None:
        self.feed()
        self.controller.answer_question("qual o VPD ideal do tomate")
        prompt = self.client.requests[-1]["messages"][-1]["content"]
        self.assertIn("care notes", prompt)


class ChatToolTests(ControllerTestCase):
    responses = ["", "A temperatura esta em 24 C."]
    tool_calls = [
        [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "get_climate", "arguments": "{}"},
            }
        ]
    ]

    def test_tool_call_is_dispatched(self) -> None:
        self.feed()
        answer = self.controller.answer_question("Como esta o clima?")
        self.assertIn("24", answer["answer"])
        self.assertEqual(answer["tool_calls"], ["get_climate"])
        self.assertEqual(self.client.calls, 2)


class IntrospectionTests(ControllerTestCase):
    def test_snapshot_is_json_serialisable(self) -> None:
        self.feed()
        json.dumps(self.controller.snapshot())

    def test_snapshot_light_omits_history(self) -> None:
        self.feed()
        self.assertEqual(self.controller.snapshot(light=True)["history"], [])

    def test_diagnostics_contains_every_block(self) -> None:
        self.feed()
        diagnostics = self.controller.diagnostics()
        for key in ("snapshot", "host", "inference", "rag", "config", "decisions", "server"):
            self.assertIn(key, diagnostics)
        self.assertEqual(diagnostics["rag"]["backend"], "bm25")

    def test_metrics_are_written_periodically(self) -> None:
        self.feed()
        self.controller._last_metrics_log = 0.0
        self.controller._maybe_log_metrics(time.monotonic())
        path = self.config["storage"]["metrics_jsonl"]
        self.assertTrue(os.path.exists(path))
        with open(path, "r", encoding="utf-8") as handle:
            record = json.loads(handle.readline())
        self.assertIn("host", record)
        self.assertIn("inference", record)


if __name__ == "__main__":
    unittest.main()
