#!/usr/bin/env python3
"""Offline greenhouse simulator for the Verdant control loop.

Purpose: exercise *the real Python control loop* without an UNO Q. It replaces
the MCU with a small physical model (temperature drifts toward ambient, the fan
cools, irrigation raises humidity, the light adds heat) and the model server with
either the deterministic policy (``--mode fallback``) or a live llama-server
(``--mode live``).

Why it matters for the delivery: it produces the demo's fallback plan (if the
board misbehaves during the recording, this shows the same decisions and the same
dashboard), it lets you verify the controller on a laptop, and it generates a
table of decisions for the report.

    python scripts/simulate.py --minutes 10 --mode fallback
    python scripts/simulate.py --minutes 10 --mode live --base-url http://127.0.0.1:8080
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))

from control import GreenhouseController  # noqa: E402
from inference import InferenceError, LlamaClient  # noqa: E402
from rag import Retriever  # noqa: E402
from storage import Storage  # noqa: E402
from utils import config_get, load_config, setup_logging  # noqa: E402


class FakeModel:
    """Deterministic stand-in used by --mode fallback (forces the safety net)."""

    def __init__(self) -> None:
        self.calls = 0
        self.failures = 0

        class _Breaker:
            failures = 0
            rejected = 0

            def snapshot(self):
                return {"failures": 0, "open": False, "retry_in_s": 0.0}

        self.breaker = _Breaker()

    def complete(self, *_args, **_kwargs):
        self.calls += 1
        self.failures += 1
        raise InferenceError("simulated model outage")

    def health(self, timeout: float = 3.0):
        return {"ok": False, "status": "simulated", "latency_ms": 0.0}

    def stats(self):
        return {"calls": self.calls, "failures": self.failures, "breaker": self.breaker.snapshot()}

    def embed(self, texts, timeout: float = 30.0):
        return [[0.0] for _ in texts]


class Greenhouse:
    """Very small lumped model: enough to make the loop react believably."""

    def __init__(self, temp: float = 26.0, rh: float = 62.0, pressure: float = 1012.0):
        self.temp = temp
        self.rh = rh
        self.pressure = pressure
        self.ambient = 21.0
        self.buttons = 0

    def step(self, dt_s: float, command: dict | None) -> dict:
        command = command or {}
        # Passive drift toward ambient (the enclosure leaks).
        self.temp += (self.ambient - self.temp) * 0.004 * dt_s
        self.rh += (55.0 - self.rh) * 0.003 * dt_s

        if command.get("fan_on"):
            self.temp -= 0.010 * dt_s * (command.get("fan_pct", 0) / 100.0)
            self.rh -= 0.030 * dt_s * (command.get("fan_pct", 0) / 100.0)
        if command.get("pump_on"):
            self.rh += 0.120 * dt_s
            self.temp -= 0.004 * dt_s
        if command.get("light_on"):
            self.temp += 0.006 * dt_s * (command.get("light_pct", 0) / 100.0)

        self.temp = max(5.0, min(45.0, self.temp))
        self.rh = max(5.0, min(100.0, self.rh))
        self.pressure += random.uniform(-0.15, 0.15)

        noise = lambda scale: random.uniform(-scale, scale)  # noqa: E731
        return {
            "fw": "sim",
            "mode": "auto",
            "t_aht": round(self.temp + noise(0.15), 2),
            "rh_aht": round(self.rh + noise(0.4), 1),
            "t_bmp": round(self.temp + noise(0.2), 2),
            "p_hpa": round(self.pressure, 1),
            "t_dht": None,
            "rh_dht": None,
            "buttons": self.buttons,
            "pump": 0,
            "fan": 0,
            "light": 0,
            "glyph": 0,
            "fault": "",
            "uptime": 0,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Simulate the Verdant control loop without hardware")
    parser.add_argument("--minutes", type=float, default=10.0)
    parser.add_argument("--step", type=float, default=2.0, help="simulated seconds per step")
    parser.add_argument("--mode", choices=("fallback", "live"), default="fallback")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--plant", default=None)
    parser.add_argument("--fast", action="store_true", help="do not sleep between iterations")
    args = parser.parse_args()

    setup_logging("INFO")
    config = load_config(os.path.join(ROOT, "config.yaml"))
    # Simulation cadence: decide often so a short run produces several decisions.
    config["control"]["decision_period_s"] = 30
    config["control"]["min_decision_interval_s"] = 10
    if args.plant:
        config["control"]["active_plant"] = args.plant
    config["storage"]["telemetry_csv"] = os.path.join(ROOT, "data", "sim_telemetry.csv")
    config["storage"]["decisions_jsonl"] = os.path.join(ROOT, "data", "sim_decisions.jsonl")
    config["storage"]["metrics_jsonl"] = os.path.join(ROOT, "data", "sim_metrics.jsonl")

    if args.mode == "live":
        llm_config = dict(config["llm"])
        if args.base_url:
            llm_config["base_url"] = args.base_url
        client = LlamaClient(llm_config)
        health = client.health()
        print(f"llama-server: {'ok' if health.get('ok') else 'inacessivel'}")
        if not health.get("ok"):
            print("caindo para o modo fallback")
            client = FakeModel()
    else:
        client = FakeModel()

    storage = Storage(config["storage"], history_points=600)
    retriever = Retriever(config["rag"], base_dir=ROOT)
    controller = GreenhouseController(config, client, retriever, storage)
    greenhouse = Greenhouse()

    steps = int((args.minutes * 60) / args.step)
    print(
        f"simulando {args.minutes:.0f} min ({steps} passos de {args.step:.0f} s), "
        f"cultura {controller.plant_key}, modo {args.mode}"
    )

    for index in range(steps):
        observation = greenhouse.step(args.step, controller.last_command.to_dict() if controller.last_command else None)
        controller.on_telemetry(observation)
        if args.fast:
            # Time warp: the controller is driven by a monotonic clock, so shift
            # the last-decision timestamp to keep the simulated cadence instead of
            # waiting for real minutes to pass.
            controller.last_decision_mono -= config["control"]["decision_period_s"]
        controller.tick()
        if not args.fast:
            time.sleep(0.05)
        if index % max(1, int(60 / args.step)) == 0:
            command = controller.last_command
            climate = controller.climate_dict
            print(
                f"t={index * args.step / 60:5.1f} min  T={climate.get('temp_c')}C "
                f"RH={climate.get('rh_pct')}% VPD={climate.get('vpd_kpa')} "
                f"-> {command.diagnosis if command else '-'} "
                f"pump={int(bool(command and command.pump_on))} "
                f"fan={command.fan_pct if command else 0}% "
                f"light={command.light_pct if command else 0}%"
            )

    snapshot = controller.snapshot(light=True)
    print("\n=== resumo ===")
    print(json.dumps(
        {
            "decisions": snapshot["counters"]["decisions"],
            "from_model": snapshot["counters"]["llm_decisions"],
            "fallbacks": snapshot["counters"]["fallback_decisions"],
            "invalid_outputs": snapshot["counters"]["invalid_outputs"],
            "latency": snapshot["latency"],
            "final_climate": {
                key: snapshot["climate"].get(key) for key in ("temp_c", "rh_pct", "vpd_kpa", "pressure_hpa")
            },
            "budget": snapshot["budget"],
            "csv": config["storage"]["telemetry_csv"],
        },
        indent=2,
        ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
