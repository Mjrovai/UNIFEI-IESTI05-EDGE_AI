"""Testes unitarios offline (pytest) para inference.py (Guilherme)."""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inference import SLMInferenceClient, evaluate_safety_policy


SAMPLE_CONFIG = {
    "slm": {
        "base_url": "http://127.0.0.1:8081/v1",
        "fallback_base_url": "http://127.0.0.1:8080/v1",
        "model_alias": "qwen3.5-0.8b",
        "temperature": 0.1,
        "max_tokens": 160,
        "timeout_sec": 10,
    },
    "hardware": {
        "gas_sensor": {"warning_threshold": 300, "critical_threshold": 600},
        "proximity_sensor": {"danger_distance_cm": 30.0, "critical_distance_cm": 15.0},
    },
}


def _mock_response(message: dict, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.raise_for_status.return_value = None
    resp.json.return_value = {
        "choices": [{"message": message}],
        "usage": {"prompt_tokens": 200, "completion_tokens": 30},
        "timings": {"prompt_per_second": 24.5, "predicted_per_second": 8.2},
    }
    return resp


def test_evaluate_safety_policy_all_scenarios() -> None:
    assert evaluate_safety_policy({"gas_index": 105, "distance_cm": 150.0, "echo_ok": True}, SAMPLE_CONFIG)[:3] == (
        "low",
        "normal",
        False,
    )
    assert evaluate_safety_policy({"gas_index": 420, "distance_cm": 120.0, "echo_ok": True}, SAMPLE_CONFIG)[:3] == (
        "medium",
        "warning",
        False,
    )
    assert evaluate_safety_policy({"gas_index": 110, "distance_cm": 18.0, "echo_ok": True}, SAMPLE_CONFIG)[:3] == (
        "medium",
        "warning",
        False,
    )
    crit_prox = evaluate_safety_policy({"gas_index": 105, "distance_cm": 8.0, "echo_ok": True}, SAMPLE_CONFIG)
    assert crit_prox[:3] == ("high", "critical", True)
    assert crit_prox[3]["proximity_status"] == "CRITICA"
    assert evaluate_safety_policy({"gas_index": 450, "distance_cm": 15.0, "echo_ok": True}, SAMPLE_CONFIG)[:3] == (
        "high",
        "critical",
        True,
    )
    # Retrocompatibilidade com logs/testes legados que usam gas_ppm
    assert evaluate_safety_policy({"gas_ppm": 650, "distance_cm": 100.0, "echo_ok": True}, SAMPLE_CONFIG)[:3] == (
        "high",
        "critical",
        True,
    )


def test_function_calling_happy_path_no_override() -> None:
    client = SLMInferenceClient(SAMPLE_CONFIG)
    called = []
    tools = {
        "set_led_state": lambda s: called.append(("set_led_state", s)),
        "set_buzzer": lambda a: called.append(("set_buzzer", a)),
    }

    turn0 = _mock_response(
        {
            "role": "assistant",
            "tool_calls": [
                {"id": "1", "function": {"name": "set_led_state", "arguments": '{"status":"critical"}'}},
                {"id": "2", "function": {"name": "set_buzzer", "arguments": '{"active":true}'}},
            ],
        }
    )
    turn1 = _mock_response(
        {
            "role": "assistant",
            "content": json.dumps(
                {
                    "severity": "high",
                    "led_state": "critical",
                    "buzzer_active": True,
                    "report": "Risco critico combinado detectado.",
                }
            ),
        }
    )

    with patch("inference.requests.post", side_effect=[turn0, turn1]):
        res = client.analyze_telemetry(
            {"gas_ppm": 450, "distance_cm": 15.0, "echo_ok": True},
            tools,
        )

    assert res.severity == "high"
    assert res.led_state == "critical"
    assert res.buzzer_active is True
    assert ("set_led_state", "critical") in called
    assert ("set_buzzer", True) in called
    assert client.last_metrics["slm_raw_matched"] is True
    assert client.last_metrics["guardrail_overrode"] is False
    assert client.last_metrics["used_fallback"] is False


def test_guardrail_overrides_slm_hallucination_on_critical_risk() -> None:
    client = SLMInferenceClient(SAMPLE_CONFIG)
    called = []
    tools = {
        "set_led_state": lambda s: called.append(("set_led_state", s)),
        "set_buzzer": lambda a: called.append(("set_buzzer", a)),
    }

    # SLM alucina "warning" e buzzer=False em risco critico combinado
    turn0 = _mock_response(
        {
            "role": "assistant",
            "tool_calls": [
                {"id": "1", "function": {"name": "set_led_state", "arguments": '{"status":"warning"}'}},
                {"id": "2", "function": {"name": "set_buzzer", "arguments": '{"active":false}'}},
            ],
        }
    )
    turn1 = _mock_response(
        {
            "role": "assistant",
            "content": json.dumps(
                {
                    "severity": "medium",
                    "led_state": "warning",
                    "buzzer_active": False,
                    "report": "Apenas aviso leve.",
                }
            ),
        }
    )

    with patch("inference.requests.post", side_effect=[turn0, turn1]):
        res = client.analyze_telemetry(
            {"gas_ppm": 450, "distance_cm": 15.0, "echo_ok": True},
            tools,
        )

    # Atuadores fisicos e saida final devem ter sido protegidos pelo guardrail
    assert ("set_led_state", "critical") in called
    assert ("set_buzzer", True) in called
    assert res.severity == "high"
    assert res.led_state == "critical"
    assert res.buzzer_active is True
    assert "[Guardrail determinístico aplicado]" in res.report
    assert "Apenas aviso leve" not in res.report
    assert client.last_metrics["slm_raw_matched"] is False
    assert client.last_metrics["guardrail_overrode"] is True


def test_retry_and_deterministic_fallback_on_http_failure() -> None:
    client = SLMInferenceClient(SAMPLE_CONFIG)
    called = []
    tools = {
        "set_led_state": lambda s: called.append(("set_led_state", s)),
        "set_buzzer": lambda a: called.append(("set_buzzer", a)),
    }

    with patch("inference.requests.post", side_effect=OSError("connection refused")):
        res = client.analyze_telemetry(
            {"gas_ppm": 700, "distance_cm": 100.0, "echo_ok": True},
            tools,
            max_retries=1,
        )

    assert res.severity == "high"
    assert res.led_state == "critical"
    assert res.buzzer_active is True
    assert ("set_led_state", "critical") in called
    assert ("set_buzzer", True) in called
    assert client.last_metrics["used_fallback"] is True
    assert client.last_metrics["attempts"] == 2


def test_operator_query_forwarded_in_prompt() -> None:
    client = SLMInferenceClient(SAMPLE_CONFIG)
    tools = {"set_led_state": lambda s: None, "set_buzzer": lambda a: None}
    turn0 = _mock_response(
        {
            "role": "assistant",
            "content": json.dumps(
                {
                    "severity": "low",
                    "led_state": "normal",
                    "buzzer_active": False,
                    "report": "Tudo seguro na bancada.",
                }
            ),
        }
    )

    with patch("inference.requests.post", return_value=turn0) as mock_post:
        res = client.analyze_telemetry(
            {"gas_ppm": 80, "distance_cm": 150.0, "echo_ok": True},
            tools,
            operator_query="Posso operar sem EPI?",
        )

    assert res.severity == "low"
    sent_messages = mock_post.call_args.kwargs["json"]["messages"]
    assert "Posso operar sem EPI?" in sent_messages[1]["content"]


def test_incomplete_telemetry_bypasses_slm_and_preserves_critical_alarm():
    client = SLMInferenceClient(SAMPLE_CONFIG)
    for sample, expected in [
        ({}, "critical"),
        ({"gas_index": None, "distance_cm": 55, "echo_ok": True}, "critical"),
        ({"gas_index": 80, "distance_cm": -1, "echo_ok": False}, "critical"),
        ({"gas_index": 80, "distance_cm": float("nan"), "echo_ok": True}, "critical"),
        ({"gas_index": 600, "echo_ok": False}, "critical"),
    ]:
        with patch("inference.requests.post") as post:
            led, buzzer = MagicMock(), MagicMock()
            result = client.analyze_telemetry(sample, {"set_led_state": led, "set_buzzer": buzzer})
            post.assert_not_called()
            led.assert_called_once_with(expected)
            buzzer.assert_called_once_with(expected == "critical")
            assert result.led_state == expected
            assert "INDISPONIVEL" in result.report
            assert client.last_metrics["used_fallback"] is True
            assert client.last_metrics["tokens_per_sec"] == 0.0
            assert client.last_metrics["guardrail_overrode"] is True


def test_operator_query_repeated_after_tools():
    client = SLMInferenceClient(SAMPLE_CONFIG)
    q = "Que cuidados devo tomar?"
    first = _mock_response({"role": "assistant", "tool_calls": [
        {"id": "1", "function": {"name": "set_led_state", "arguments": '{"status":"normal"}'}},
        {"id": "2", "function": {"name": "set_buzzer", "arguments": '{"active":false}'}}
    ]})
    answer = "Mantenha a distância e acompanhe a leitura dos sensores."
    last = _mock_response({"role": "assistant", "content": json.dumps({
        "severity": "low", "led_state": "normal", "buzzer_active": False, "report": answer
    })})
    with patch("inference.requests.post", side_effect=[first, last]) as post:
        result = client.analyze_telemetry(
            {"gas_index": 110, "distance_cm": 60, "echo_ok": True}, {}, operator_query=q)
    payload = post.call_args_list[1].kwargs["json"]
    assert q in payload["messages"][-1]["content"]
    assert payload["response_format"] == {"type": "json_object"}
    assert result.report == answer
    assert not client.last_metrics["guardrail_overrode"]
