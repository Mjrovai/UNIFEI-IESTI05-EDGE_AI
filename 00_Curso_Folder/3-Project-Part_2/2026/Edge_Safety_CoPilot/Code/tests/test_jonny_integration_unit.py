"""Testes unitarios e de integracao offline (pytest) para hardware.py, utils.py e main.py (Jonny)."""

import csv
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import hardware as hw_mod
from hardware import HardwareInterface
from inference import SLMInferenceClient, _resolve_candidate_urls
from main import EdgeSafetyOrchestrator, create_app
from utils import DataLogger


def _sample_config(tmp_path: Path) -> dict:
    return {
        "slm": {
            "base_url": "http://127.0.0.1:8081/v1",
            "model_alias": "qwen3.5-0.8b",
            "temperature": 0.1,
            "max_tokens": 160,
            "timeout_sec": 10,
        },
        "hardware": {
            "poll_interval_sec": 2.0,
            "fast_loop_sec": 0.5,
            "gas_sensor": {"type": "MQ-2", "warning_threshold": 300, "critical_threshold": 600},
            "proximity_sensor": {"type": "HC-SR04", "danger_distance_cm": 30.0, "critical_distance_cm": 15.0},
        },
        "logging": {
            "csv_path": str(tmp_path / "sensor_log.csv"),
            "commands_path": str(tmp_path / "command_history.json"),
            "metrics_path": str(tmp_path / "performance_metrics.json"),
        },
        "web": {"host": "0.0.0.0", "port": 5000},
    }


def _mock_slm_response(message: dict) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.raise_for_status.return_value = None
    resp.json.return_value = {
        "choices": [{"message": message}],
        "usage": {"prompt_tokens": 220, "completion_tokens": 36},
        "timings": {"prompt_per_second": 12.5, "predicted_per_second": 4.8},
    }
    return resp


def test_hardware_interface_parsing_and_resilience(tmp_path: Path) -> None:
    cfg = _sample_config(tmp_path)
    hw = HardwareInterface(cfg)

    fake_bridge = MagicMock()
    fake_bridge.call.side_effect = [
        json.dumps(
            {
                "gas_raw": 82,
                "gas_index": 108,
                "distance_cm": 24.4,
                "echo_ok": True,
                "led_state": "normal",
                "buzzer_active": False,
                "uptime_ms": 1500,
            }
        ),
        "ok",
        "on",
    ]
    with patch.object(hw_mod, "Bridge", fake_bridge):
        tel = hw.read_sensors()
        assert tel["rpc_ok"] is True
        assert tel["gas_index"] == 108
        assert tel["distance_cm"] == 24.4
        assert tel["echo_ok"] is True
        assert hw.set_led("warning") is True
        assert hw.set_buzzer(True) is True
        assert hw.set_led_state("roxo") is False

    # Falha RPC / JSON invalido nunca deve derrubar a aplicacao
    broken_bridge = MagicMock()
    broken_bridge.call.side_effect = RuntimeError("bridge timeout")
    with patch.object(hw_mod, "Bridge", broken_bridge):
        degraded = hw.read_sensors()
        assert degraded["rpc_ok"] is False
        assert degraded["gas_index"] is None
        assert degraded["echo_ok"] is False
        assert hw.set_led_state("normal") is False
        assert hw.set_buzzer(False) is False

    # Distancia fora da faixa fisica (1.5..400 cm) invalida echo_ok
    out_of_range = HardwareInterface.normalize_telemetry(
        {"gas_raw": 50, "gas_index": 66, "distance_cm": 999.0, "echo_ok": True}
    )
    assert out_of_range["rpc_ok"] is True
    assert out_of_range["echo_ok"] is False
    assert out_of_range["distance_cm"] == -1.0


def test_data_logger_persists_csv_commands_and_metrics(tmp_path: Path) -> None:
    cfg = _sample_config(tmp_path)
    logger = DataLogger(cfg, base_dir=tmp_path)

    tel = {"gas_raw": 340, "gas_index": 450, "distance_cm": 15.0, "echo_ok": True}
    logger.log_sensor_poll(tel, "high", "critical", True, write_csv=True, refresh_metrics=True)
    logger.log_command("fast_reflex", "set_buzzer", {"active": True}, True, tel, "high")
    logger.log_inference(
        "test_run",
        tel,
        {
            "severity": "high",
            "led_state": "critical",
            "buzzer_active": True,
            "report": "Risco critico combinado.",
        },
        {
            "used_fallback": False,
            "slm_raw_matched": True,
            "slm_tools_matched": True,
            "guardrail_overrode": False,
            "latency_sec": 44.2,
            "tokens_per_sec": 4.7,
            "prefill_tok_per_sec": 11.5,
            "gen_tok_per_sec": 4.7,
            "endpoint_used": "http://msgpack-rpc-router:8081/v1",
        },
    )

    with open(tmp_path / "sensor_log.csv", "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2
    assert rows[0]["event_type"] == "telemetry_poll"
    assert rows[1]["event_type"] == "test_run"
    assert rows[1]["severity"] == "high"

    cmds = json.loads((tmp_path / "command_history.json").read_text(encoding="utf-8"))
    assert len(cmds) == 1
    assert cmds[0]["command"] == "set_buzzer"

    metrics = json.loads((tmp_path / "performance_metrics.json").read_text(encoding="utf-8"))
    assert metrics["total_sensor_polls"] == 1
    assert metrics["total_slm_inferences"] == 1
    assert metrics["valid_json_rate_pct"] == 100.0
    assert metrics["mean_latency_sec"] == 44.2
    assert "system_resources" in metrics


def test_orchestrator_reactive_reflex_and_fastapi_endpoints(tmp_path: Path) -> None:
    cfg = _sample_config(tmp_path)
    hw = MagicMock(spec=HardwareInterface)
    hw.last_telemetry = {
        "gas_raw": 80,
        "gas_index": 105,
        "distance_cm": 100.0,
        "echo_ok": True,
        "led_state": "normal",
        "buzzer_active": False,
        "uptime_ms": 100,
        "rpc_ok": True,
        "rpc_error": None,
    }
    hw.last_diag = {"echo_err": "ok", "pulse_us": 3500, "n_ok": 10, "n_no_rise": 0, "a0_mv": 250, "a0_spread": 3, "rpc_ok": True}
    hw.read_diagnostics.return_value = dict(hw.last_diag)
    hw.set_led_state.return_value = True
    hw.set_buzzer.return_value = True

    # Passo 1: Normal -> Passo 2+: Presenca isolada (18 cm) -> reflexo aciona warning imediatamente
    near_sample = {
        "gas_raw": 83,
        "gas_index": 110,
        "distance_cm": 18.0,
        "echo_ok": True,
        "led_state": "warning",
        "buzzer_active": False,
        "uptime_ms": 1100,
        "rpc_ok": True,
        "rpc_error": None,
    }
    seq = [
        dict(hw.last_telemetry),
        {**near_sample, "led_state": "normal", "uptime_ms": 600},
        {**near_sample, "distance_cm": 8.0, "led_state": "warning", "uptime_ms": 850},
    ]
    hw.read_sensors.side_effect = lambda: dict(seq.pop(0)) if seq else dict(near_sample)

    orch = EdgeSafetyOrchestrator(cfg, hw=hw, slm=SLMInferenceClient(cfg), base_dir=tmp_path)
    orch.poll_step(now_monotonic=100.0)
    orch.poll_step(now_monotonic=102.5)
    hw.set_led_state.assert_any_call("warning")
    hw.set_buzzer.assert_any_call(False)

    orch.poll_step(now_monotonic=102.8)
    hw.set_led_state.assert_any_call("critical")
    hw.set_buzzer.assert_any_call(True)

    app = create_app(orch)
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/api/telemetry").status_code == 200
    assert client.get("/api/diag").json()["echo_err"] == "ok"

    # Comandos manuais e pausa nao podem interromper a protecao.
    hw.set_led_state.reset_mock()
    hw.set_buzzer.reset_mock()
    assert client.post("/api/led/normal").status_code == 409
    assert client.post("/api/buzzer/off").status_code == 409
    assert client.post("/api/reactive/off").status_code == 409
    hw.set_led_state.assert_not_called()
    hw.set_buzzer.assert_not_called()
    assert orch.reactive_mode is True

    # /api/ask executa SLM mockado e grava nos 3 arquivos de data/
    turn0 = _mock_slm_response(
        {
            "role": "assistant",
            "tool_calls": [
                {"id": "1", "function": {"name": "set_led_state", "arguments": '{"status":"warning"}'}},
                {"id": "2", "function": {"name": "set_buzzer", "arguments": '{"active":false}'}},
            ],
        }
    )
    turn1 = _mock_slm_response(
        {
            "role": "assistant",
            "content": json.dumps(
                {
                    "severity": "medium",
                    "led_state": "warning",
                    "buzzer_active": False,
                    "report": "Operador proximo a 18 cm; reduzir velocidade.",
                }
            ),
        }
    )
    with patch("inference.requests.post", side_effect=[turn0, turn1]):
        ask_resp = client.post("/api/ask", json={"query": "Posso operar perto agora?"})
    assert ask_resp.status_code == 200
    body = ask_resp.json()
    assert body["assessment"]["severity"] == "medium"
    assert body["assessment"]["led_state"] == "warning"

    hw.set_led_state.reset_mock()
    hw.set_buzzer.reset_mock()
    with patch("inference.requests.post", side_effect=[turn0, turn1]):
        simulated = client.post("/api/evaluate", json={"telemetry_override": {"gas_index": 110, "distance_cm": 20.0, "echo_ok": True}})
    assert simulated.status_code == 200
    assert simulated.json()["evaluation_mode"] == "simulated"
    assert simulated.json()["assessment"]["severity"] == "medium"
    hw.set_led_state.assert_not_called()
    hw.set_buzzer.assert_not_called()
    assert orch.manual_override_until == 0.0
    # 14 cm e critico pela politica atual; nao e uma nova medicao fisica.
    from inference import evaluate_safety_policy
    assert evaluate_safety_policy({"gas_index": 110, "distance_cm": 14.0, "echo_ok": True}, cfg)[:3] == ("high", "critical", True)
    status = client.get("/api/status").json()
    assert status["last_assessment"]["severity"] == "medium"
    assert status["metrics"]["total_slm_inferences"] == 2
    assert client.post("/api/reactive/on").json()["reactive_mode"] is True


def test_docker_candidate_url_priority() -> None:
    with patch("inference.Path.exists", return_value=True):
        urls = _resolve_candidate_urls("http://127.0.0.1:8081/v1", None)
    assert urls == ["http://msgpack-rpc-router:8081/v1", "http://127.0.0.1:8081/v1"]
