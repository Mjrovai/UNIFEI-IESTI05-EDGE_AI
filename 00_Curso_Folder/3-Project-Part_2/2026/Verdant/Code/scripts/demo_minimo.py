#!/usr/bin/env python3
"""Banco de testes mínimo do Verdant: exercita o laço de decisão SEM hardware.

Por que existe: o bring-up do App Lab depende de containers, Bridge e sketch.
Este script não depende de nada disso — ele injeta observações no controlador de
verdade (agronomy + policy + decision + inference) e imprime o que o sistema
decidiria, com a latência real de cada chamada ao modelo.

Serve para três coisas ao mesmo tempo:
  1. provar que o caminho crítico funciona na placa, hoje;
  2. medir latência de decisão por cenário (números do relatório);
  3. gerar a tela que você filma no vídeo, caso o App Lab não suba.

Uso na placa:

    cd ~/ArduinoApps/verdant_greenhouse
    python3 scripts/demo_minimo.py --mode live          # modelo de verdade
    python3 scripts/demo_minimo.py --mode fallback      # sem modelo (testa a política)

Saída: uma tabela por cenário + resumo com p50/p95.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))

from control import GreenhouseController  # noqa: E402
from inference import InferenceError, LlamaClient  # noqa: E402
from rag import Retriever  # noqa: E402
from storage import Storage  # noqa: E402
from utils import config_get, load_config, setup_logging  # noqa: E402


def observation(**overrides) -> dict:
    """Moldura de telemetria igual à que o firmware publica."""
    frame = {
        "fw": "demo",
        "mode": "auto",
        "t_aht": 23.5,
        "rh_aht": 64.0,
        "t_bmp": 23.7,
        "p_hpa": 1013.0,
        "t_dht": None,
        "rh_dht": None,
        "buttons": 0,
        "pump": 0,
        "fan": 0,
        "light": 0,
        "glyph": 0,
        "fault": "",
        "uptime": 60,
    }
    frame.update(overrides)
    return frame


# Cinco cenários que cobrem as decisões possíveis.
CENARIOS = [
    ("ideal", observation(), "faixa boa: deve manter tudo desligado"),
    ("seco", observation(t_aht=31.0, rh_aht=26.0, t_bmp=31.2), "VPD alto: deve irrigar"),
    ("quente", observation(t_aht=33.5, rh_aht=55.0, t_bmp=33.7), "calor: deve ventilar 100%"),
    ("umido", observation(t_aht=21.0, rh_aht=92.0, t_bmp=21.1), "UR alta: deve ventilar ~70%"),
    ("falha_sensor", observation(t_aht=22.0, t_bmp=29.0), "sensores divergem: nao pode irrigar"),
]


class ModeloAusente:
    """Stand-in do cliente quando se quer testar só a política determinística."""

    def __init__(self) -> None:
        self.calls = 0
        self.failures = 0
        self.breaker = type("B", (), {"failures": 0, "snapshot": staticmethod(lambda: {})})()

    def complete(self, *_a, **_k):
        self.calls += 1
        self.failures += 1
        raise InferenceError("modo fallback: modelo desligado de proposito")

    def health(self, timeout: float = 3.0):
        return {"ok": False, "status": "desligado (modo fallback)", "latency_ms": 0.0}

    def stats(self):
        return {"calls": self.calls, "failures": self.failures, "breaker": {}}

    def embed(self, texts, timeout: float = 30.0):
        return [[0.0] for _ in texts]


def main() -> int:
    parser = argparse.ArgumentParser(description="Teste do laço de decisão sem hardware")
    parser.add_argument("--mode", choices=("live", "fallback"), default="live")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--plant", default=None, help="tomate (padrao), basil ou lettuce")
    args = parser.parse_args()

    setup_logging("WARNING")
    config = load_config(os.path.join(ROOT, "config.yaml"))
    if args.plant:
        config["control"]["active_plant"] = args.plant
    # Não poluir os dados reais: este script grava em arquivos próprios.
    config["storage"] = {
        "data_dir": os.path.join(ROOT, "data"),
        "telemetry_csv": os.path.join(ROOT, "data", "demo_telemetry.csv"),
        "decisions_jsonl": os.path.join(ROOT, "data", "demo_decisions.jsonl"),
        "metrics_jsonl": os.path.join(ROOT, "data", "demo_metrics.jsonl"),
    }

    if args.mode == "live":
        llm = dict(config["llm"])
        if args.base_url:
            llm["base_url"] = args.base_url
        client = LlamaClient(llm)
        health = client.health()
        if not health.get("ok"):
            print(f"ERRO: llama-server inacessivel em {llm['base_url']}")
            print("      suba o servidor ou rode com --mode fallback")
            return 2
        print(f"modelo OK ({health.get('latency_ms')} ms) · {llm.get('model')}")
    else:
        client = ModeloAusente()
        print("modo fallback: testando a política determinística (sem modelo)")

    storage = Storage(config["storage"])
    retriever = Retriever(config["rag"], base_dir=ROOT)
    controller = GreenhouseController(config, client, retriever, storage)
    print(f"cultura: {controller.plant_key} · perfil: {controller.profile.get('label')}\n")

    latencias: list[float] = []
    print(f"{'cenario':<14}{'fonte':<9}{'diagnostico':<20}{'sev':<6}{'bomba':<7}{'fan':<5}{'luz':<5}{'lat':>7}  aviso")
    print("-" * 110)

    for nome, frame, _descricao in CENARIOS:
        # A política usa histerese de 3 amostras (é o que impede um pico de ruído
        # de ligar a bomba). No uso real são 6 s de operação; aqui aquecemos os
        # contadores diretamente para não gastar 3 chamadas de modelo por cenário.
        for _ in range(3):
            controller.on_telemetry(frame)
            controller.policy.evaluate(controller.climate_dict, controller.assessment)
        started = time.monotonic()
        try:
            outcome = controller.run_decision(trigger=f"demo:{nome}")
        except Exception as exc:  # noqa: BLE001 - um cenário não derruba os outros
            print(f"{nome:<14}ERRO: {exc}")
            continue
        elapsed = (time.monotonic() - started) * 1000
        latencias.append(elapsed)
        command = outcome.command
        pump = f"{command.pump_minutes}min" if command.pump_on else "-"
        print(
            f"{nome:<14}{outcome.source:<9}{command.diagnosis:<20}{command.severity:<6}"
            f"{pump:<7}{command.fan_pct:<5}{command.light_pct:<5}{elapsed / 1000:>6.1f}s  "
            f"{command.reason[:46]}"
        )

    print("-" * 110)
    if latencias:
        order = sorted(latencias)
        p50 = order[len(order) // 2]
        p95 = order[min(len(order) - 1, int(len(order) * 0.95))]
        print(
            f"latencias: p50={p50 / 1000:.1f}s  p95={p95 / 1000:.1f}s  "
            f"media={statistics.mean(latencias) / 1000:.1f}s  n={len(latencias)}"
        )
    if client.calls:
        print(f"chamadas ao modelo: {client.calls} · metricas: {json.dumps(client.stats(), ensure_ascii=False)}")
    print(f"decisoes gravadas em {config['storage']['decisions_jsonl']}")
    print("reabra com: tail -n 5 data/demo_decisions.jsonl | python3 -m json.tool --json-lines")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
