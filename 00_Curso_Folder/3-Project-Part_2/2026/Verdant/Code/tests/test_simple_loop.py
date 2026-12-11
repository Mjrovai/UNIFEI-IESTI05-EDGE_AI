"""Testes do entrypoint mínimo (main_simples.py).

O modo simples é o caminho que roda na placa, então ele precisa de teste próprio:
o laço inteiro (telemetria -> VPD -> modelo -> validação -> sanitize -> atuador)
é exercitado aqui com um modelo falso e um link falso.
"""

from __future__ import annotations

import json
import os
import unittest

import support  # noqa: F401

import main_simples
from inference import InferenceError
from policy import ActuatorCommand, command_args, command_csv


class WireFormatTests(unittest.TestCase):
    def test_command_args_are_seven_integers_in_firmware_order(self) -> None:
        wire = ActuatorCommand(pump_on=True, pump_minutes=4, fan_on=True, fan_pct=60).to_wire()
        self.assertEqual(command_args(wire), (1, 4, 1, 60, 0, 0, 0))

    def test_to_args_method_matches_function(self) -> None:
        command = ActuatorCommand(pump_on=True, pump_minutes=3, light_on=True, light_pct=70)
        self.assertEqual(command.to_args(), command_args(command.to_wire()))

    def test_args_are_python_ints_not_bools_or_strings(self) -> None:
        # bool é subtipo de int em Python; 1/0 é o que o firmware espera, mas
        # queremos ints de verdade para o MsgPack não escolher o tipo errado.
        for value in ActuatorCommand(pump_on=True, pump_minutes=2, fan_on=True, fan_pct=40).to_args():
            self.assertIs(type(value), int)

    def test_csv_rendering_is_human_readable(self) -> None:
        command = ActuatorCommand(pump_on=True, pump_minutes=4, fan_on=True, fan_pct=60)
        self.assertEqual(command_csv(command.to_wire()), "1,4,1,60,0,0,0")


class SimpleLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = support.temp_workspace("simple_")
        self.addCleanup(support.remove_workspace, self.tmp_dir)
        self.csv_path = os.path.join(self.tmp_dir, "telemetry.csv")
        self.config = support.make_config()
        self.applied: list[str] = []
        self.thinking: list[bool] = []

    def build_loop(self, responses):
        client = support.FakeClient(responses=list(responses))
        return main_simples.SimpleLoop(
            self.config,
            client,
            self.applied.append,
            self.thinking.append,
            self.csv_path,
        )

    def test_decide_with_valid_model_output(self) -> None:
        loop = self.build_loop([json.dumps(support.good_decision())])
        loop.on_telemetry(support.observation())
        record = loop.decide("test")
        self.assertEqual(record["source"], "llm")
        self.assertEqual(len(self.applied), 1)
        self.assertEqual(len(self.applied[0]), 7)
        self.assertTrue(all(isinstance(value, int) for value in self.applied[0]))
        self.assertEqual(self.thinking, [True, False])

    def test_csv_is_created_with_header_and_row(self) -> None:
        loop = self.build_loop([json.dumps(support.good_decision())])
        loop.on_telemetry(support.observation())
        loop.decide("test")
        with open(self.csv_path, "r", encoding="utf-8") as handle:
            lines = handle.read().strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("vpd_kpa", lines[0])

    def test_model_failure_uses_the_policy(self) -> None:
        loop = self.build_loop([InferenceError("servidor fora")])
        loop.on_telemetry(support.observation())
        record = loop.decide("test")
        self.assertEqual(record["source"], "fallback")
        self.assertEqual(loop.fallbacks, 1)
        self.assertEqual(len(self.applied), 1)

    def test_invalid_output_is_repaired(self) -> None:
        loop = self.build_loop(['{"diagnosis": "banana"}', json.dumps(support.good_decision())])
        loop.on_telemetry(support.observation())
        record = loop.decide("test")
        self.assertEqual(record["source"], "llm")
        self.assertEqual(loop.invalid, 1)

    def test_two_invalid_outputs_fall_back(self) -> None:
        loop = self.build_loop(["nada", "nada mesmo"])
        loop.on_telemetry(support.observation())
        record = loop.decide("test")
        self.assertEqual(record["source"], "fallback")

    def test_decide_without_telemetry_raises(self) -> None:
        loop = self.build_loop([])
        with self.assertRaises(RuntimeError):
            loop.decide("test")

    def test_event_frames_do_not_become_observations(self) -> None:
        loop = self.build_loop([])
        loop.on_telemetry({"event": "advice_request"})
        self.assertEqual(loop.observation, {})
        self.assertEqual(loop.last_decision, 0.0)

    def test_tick_does_nothing_without_observation(self) -> None:
        loop = self.build_loop([])
        loop.tick()
        self.assertEqual(loop.commands, 0)

    def test_tick_decides_once_then_respects_the_interval(self) -> None:
        loop = self.build_loop([json.dumps(support.good_decision())])
        loop.on_telemetry(support.observation())
        loop.tick()
        loop.tick()
        self.assertEqual(loop.commands, 1)

    def test_unwritable_csv_path_falls_back_to_temp(self) -> None:
        # Um diretório como destino força OSError em qualquer sistema.
        blocked = os.path.join(self.tmp_dir, "bloqueado")
        os.makedirs(blocked, exist_ok=True)
        client = support.FakeClient(responses=[json.dumps(support.good_decision())])
        loop = main_simples.SimpleLoop(
            self.config, client, self.applied.append, self.thinking.append, blocked
        )
        self.assertNotEqual(loop.csv_path, blocked)
        loop.on_telemetry(support.observation())
        loop.decide("test")
        self.assertTrue(os.path.exists(loop.csv_path))
        os.remove(loop.csv_path)

    def test_actuator_failure_does_not_break_the_cycle(self) -> None:
        def explode(_payload: tuple) -> None:
            raise RuntimeError("bridge caiu")

        client = support.FakeClient(responses=[json.dumps(support.good_decision())])
        loop = main_simples.SimpleLoop(
            self.config, client, explode, lambda _active: None, self.csv_path
        )
        loop.on_telemetry(support.observation())
        record = loop.decide("test")
        self.assertEqual(record["source"], "llm")
        self.assertEqual(loop.commands, 1)


if __name__ == "__main__":
    unittest.main()
