"""Modulo de inferencia local com SLM (4-bit llama-server), Guardrail Deterministico, Pydantic e Function Calling."""

import json
import math
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

import requests
from pydantic import BaseModel, Field, ValidationError

Severity = Literal["low", "medium", "high"]
LedState = Literal["normal", "warning", "critical"]


class SafetyAssessment(BaseModel):
    """Estrutura de saida esperada do SLM para avaliacao de risco."""

    severity: Severity = Field(..., description="low, medium ou high")
    led_state: LedState = Field(..., description="normal, warning ou critical")
    buzzer_active: bool = Field(..., description="True para acionar alarme sonoro")
    report: str = Field(..., description="Parecer tecnico resumido para o operador")


TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "set_led_state",
            "description": "Define o estado visual dos LEDs de seguranca na bancada.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["normal", "warning", "critical"],
                        "description": "normal (azul/seguro), warning (atencao), critical (vermelho/perigo)",
                    }
                },
                "required": ["status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_buzzer",
            "description": "Liga (true) ou desliga (false) o alarme sonoro (buzzer) de emergencia.",
            "parameters": {
                "type": "object",
                "properties": {
                    "active": {
                        "type": "boolean",
                        "description": "true para ligar o alarme, false para desligar",
                    }
                },
                "required": ["active"],
            },
        },
    },
]


SYSTEM_PROMPT = """Voce e o Edge Safety Co-Pilot no Arduino UNO Q. Use as tags de estado para decidir e acionar as ferramentas:
- gas_status="NORMAL" e proximity_status="SEGURA" -> severity="low", led_state="normal", buzzer_active=false.
- Evento isolado (apenas gas_status="ELEVADO" OU apenas proximity_status="ZONA_DE_PERIGO") -> severity="medium", led_state="warning", buzzer_active=false.
- Risco critico (gas_status="CRITICO" OU proximity_status="CRITICA" OU (gas_status="ELEVADO" e proximity_status="ZONA_DE_PERIGO")) -> severity="high", led_state="critical", buzzer_active=true.

Exemplos JSON finais:
{"severity":"low","led_state":"normal","buzzer_active":false,"report":"Bancada segura: gas e distancia em niveis normais."}
{"severity":"medium","led_state":"warning","buzzer_active":false,"report":"Atencao: anomalia isolada detectada; monitorar bancada."}
{"severity":"high","led_state":"critical","buzzer_active":true,"report":"PERIGO CRITICO: proximidade critica, risco combinado ou gas critico; afastar-se imediatamente."}

Chame set_led_state e set_buzzer no primeiro turno como propostas, sem assumir atuacao fisica e responda apenas JSON valido no turno final."""


def _valid_number(value: Any, minimum: float, maximum: float) -> bool:
    return type(value) in (int, float) and minimum <= value <= maximum and math.isfinite(value)


def evaluate_safety_policy(
    telemetry: Dict[str, Any],
    config: Dict[str, Any],
) -> Tuple[Severity, LedState, bool, Dict[str, Any]]:
    """Calcula a politica deterministica de seguranca e tags simbolicas a partir de config.yaml."""
    hw_cfg = config.get("hardware", {})
    gas_cfg = hw_cfg.get("gas_sensor", {})
    prox_cfg = hw_cfg.get("proximity_sensor", {})

    warning_index = float(gas_cfg.get("warning_threshold", 300))
    critical_index = float(gas_cfg.get("critical_threshold", 600))
    danger_cm = float(prox_cfg.get("danger_distance_cm", 30.0))
    critical_cm = float(prox_cfg.get("critical_distance_cm", 15.0))

    gas_index = telemetry.get("gas_index", telemetry.get("gas_ppm"))
    dist_cm = telemetry.get("distance_cm")
    echo_ok = telemetry.get("echo_ok") is True and _valid_number(dist_cm, 1.5, 400)

    if not _valid_number(gas_index, 0, 1023):
        gas_status = "INDISPONIVEL"
    elif gas_index >= critical_index:
        gas_status = "CRITICO"
    elif gas_index >= warning_index:
        gas_status = "ELEVADO"
    else:
        gas_status = "NORMAL"

    critical_near = echo_ok and 0.0 < dist_cm < critical_cm
    near = echo_ok and 0.0 < dist_cm < danger_cm
    if not echo_ok:
        proximity_status = "INDISPONIVEL"
    elif critical_near:
        proximity_status = "CRITICA"
    elif near:
        proximity_status = "ZONA_DE_PERIGO"
    else:
        proximity_status = "SEGURA"
    combined_risk = (gas_status == "ELEVADO") and near

    if gas_status in ("CRITICO", "INDISPONIVEL") or not echo_ok or critical_near or combined_risk:
        expected_severity: Severity = "high"
        expected_led: LedState = "critical"
        expected_buzzer = True
    elif gas_status != "NORMAL" or near or not echo_ok:
        expected_severity = "medium"
        expected_led = "warning"
        expected_buzzer = False
    else:
        expected_severity = "low"
        expected_led = "normal"
        expected_buzzer = False

    tags = {
        "gas_status": gas_status,
        "proximity_status": proximity_status,
        "combined_risk": combined_risk,
        "warning_index": warning_index,
        "critical_index": critical_index,
        "danger_cm": danger_cm,
        "critical_cm": critical_cm,
    }
    return expected_severity, expected_led, expected_buzzer, tags


def _strip_think_and_fences(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.S).strip()
    match = re.search(r"\{.*\}", cleaned, flags=re.S)
    return match.group(0) if match else cleaned


def _resolve_candidate_urls(base_url: str, fallback_url: Optional[str]) -> List[str]:
    in_docker = Path("/.dockerenv").exists()
    raw_urls = [u.rstrip("/") for u in (base_url, fallback_url) if u]
    candidates: List[str] = []
    for url in raw_urls:
        if in_docker and ("127.0.0.1" in url or "localhost" in url):
            docker_url = url.replace("127.0.0.1", "msgpack-rpc-router").replace("localhost", "msgpack-rpc-router")
            if docker_url not in candidates:
                candidates.append(docker_url)
        if url not in candidates:
            candidates.append(url)
    return candidates


class SLMInferenceClient:
    """Cliente HTTP para o llama-server local com Function Calling, Pydantic e Guardrail."""

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        slm_cfg = config.get("slm", {})
        self.base_url: str = slm_cfg.get("base_url", "http://127.0.0.1:8081/v1").rstrip("/")
        self.fallback_base_url: Optional[str] = slm_cfg.get("fallback_base_url")
        self.candidate_urls: List[str] = _resolve_candidate_urls(self.base_url, self.fallback_base_url)
        self.model_alias: str = slm_cfg.get("model_alias", "qwen3.5-0.8b")
        self.temperature: float = float(slm_cfg.get("temperature", 0.1))
        self.max_tokens: int = int(slm_cfg.get("max_tokens", 160))
        self.timeout_sec: int = int(slm_cfg.get("timeout_sec", 45))
        self.last_metrics: Dict[str, Any] = {}

    @staticmethod
    def _apply_safe_actuators(
        tools: Dict[str, Callable[..., Any]],
        led_state: LedState,
        buzzer_active: bool,
    ) -> None:
        if "set_led_state" in tools:
            tools["set_led_state"](led_state)
        if "set_buzzer" in tools:
            tools["set_buzzer"](buzzer_active)

    def _deterministic_fallback(
        self,
        telemetry: Dict[str, Any],
        tools: Dict[str, Callable[..., Any]],
        expected_severity: Severity,
        expected_led: LedState,
        expected_buzzer: bool,
        reason: str,
    ) -> SafetyAssessment:
        gas_index = telemetry.get("gas_index", telemetry.get("gas_ppm"))
        dist_cm = telemetry.get("distance_cm")

        if expected_severity == "high":
            prefix = "Risco critico detectado"
        elif expected_severity == "medium":
            prefix = "Atencao: evento isolado"
        else:
            prefix = "Condicao normal"

        self._apply_safe_actuators(tools, expected_led, expected_buzzer)
        return SafetyAssessment(
            severity=expected_severity,
            led_state=expected_led,
            buzzer_active=expected_buzzer,
            report=f"{prefix} (indice MQ-2={gas_index}, distancia informada={dist_cm} cm). Fallback deterministico ({reason}).",
        )

    def _post_completion(self, url: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        resp = requests.post(
            f"{url}/chat/completions",
            json=payload,
            timeout=self.timeout_sec,
        )
        if resp.status_code == 400 and payload.get("tool_choice") == "none" and "tools" in payload:
            retry_payload = {k: v for k, v in payload.items() if k not in ("tools", "tool_choice")}
            resp = requests.post(
                f"{url}/chat/completions",
                json=retry_payload,
                timeout=self.timeout_sec,
            )
        resp.raise_for_status()
        return resp.json()

    def analyze_telemetry(
        self,
        telemetry: Dict[str, Any],
        tools: Dict[str, Callable[..., Any]],
        operator_query: str = "",
        max_retries: int = 2,
    ) -> SafetyAssessment:
        """Envia telemetria com tags simbolicas ao SLM, aplica guardrail nos atuadores e valida Pydantic."""
        t0 = time.time()
        exp_severity, exp_led, exp_buzzer, tags = evaluate_safety_policy(telemetry, self.config)

        if "INDISPONIVEL" in (tags["gas_status"], tags["proximity_status"]):
            reason = f"Telemetria incompleta: gas={tags['gas_status']}, proximidade={tags['proximity_status']}"
            self.last_metrics = {
                "latency_sec": round(time.time() - t0, 3),
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "prefill_tok_per_sec": 0.0,
                "gen_tok_per_sec": 0.0,
                "tokens_per_sec": 0.0,
                "tool_calls_count": 0,
                "slm_tool_calls": [],
                "slm_tools_matched": False,
                "slm_raw_decision": None,
                "slm_raw_matched": False,
                "guardrail_overrode": True,
                "attempts": 0,
                "used_fallback": True,
                "fallback_reason": reason,
                "endpoint_used": None,
            }
            return self._deterministic_fallback(telemetry, tools, exp_severity, exp_led, exp_buzzer, reason)

        telemetry = dict(telemetry)
        if "gas_ppm" in telemetry:
            telemetry.setdefault("gas_index", telemetry.pop("gas_ppm"))
        user_msg = (
            f"Telemetria: {json.dumps(telemetry, ensure_ascii=False)}\n"
            f"Tags: gas_status={tags['gas_status']}, proximity_status={tags['proximity_status']}, "
            f"combined_risk={str(tags['combined_risk']).lower()}.\n"
        )
        if operator_query:
            user_msg += f"Pergunta do operador: {operator_query}\n"
        user_msg += "Acione as ferramentas e gere o JSON final."
        if operator_query:
            user_msg += (" O campo report deve responder diretamente à pergunta do operador em português, "
                         "em até duas frases, com orientação prudente quando pertinente. "
                         "Não repita apenas a descrição genérica dos exemplos.")

        last_error = "unknown"
        total_prompt_tokens = 0
        total_completion_tokens = 0
        slm_tool_calls: List[Tuple[str, Any]] = []
        actuators_applied = False
        prefill_tps = 0.0
        gen_tps = 0.0
        endpoint_used = self.candidate_urls[0]

        for attempt in range(max_retries + 1):
            endpoint_used = self.candidate_urls[min(attempt, len(self.candidate_urls) - 1)]
            total_prompt_tokens = 0
            total_completion_tokens = 0
            slm_tool_calls = []
            messages: List[Dict[str, Any]] = [
                {"role": "system", "content": SYSTEM_PROMPT + (
                    "\nPara consultas do operador, os exemplos são apenas do formato JSON. "
                    "Responda à pergunta específica no campo report, sem copiar o texto dos exemplos. "
                    "Use os dados do snapshot quando relevantes. Se perguntarem sua identidade, explique "
                    "que você é o assistente local de monitoramento da bancada. "
                    "Não autorize operação, não sugira desligar proteções e não invente medições."
                    if operator_query else ""
                )},
                {"role": "user", "content": user_msg},
            ]
            try:
                final_content: Optional[str] = None
                for step in range(2):
                    payload: Dict[str, Any] = {
                        "model": self.model_alias,
                        "messages": messages,
                        "temperature": self.temperature,
                        "max_tokens": self.max_tokens,
                    }
                    if step == 0:
                        payload["tools"] = TOOL_SCHEMAS
                        payload["tool_choice"] = "auto"
                    else:
                        if operator_query:
                            payload["messages"] = messages + [{"role": "user", "content":
                                "Gere o JSON final. Responda diretamente no campo report à pergunta: "
                                + operator_query + ". Não copie os exemplos; não autorize operação."}]
                        payload["response_format"] = {"type": "json_object"}

                    data = self._post_completion(endpoint_used, payload)
                    usage = data.get("usage", {})
                    total_prompt_tokens += int(usage.get("prompt_tokens", 0))
                    total_completion_tokens += int(usage.get("completion_tokens", 0))
                    timings = data.get("timings", {})
                    if timings:
                        prefill_tps = round(float(timings.get("prompt_per_second", prefill_tps or 0.0)), 2)
                        gen_tps = round(float(timings.get("predicted_per_second", gen_tps or 0.0)), 2)

                    msg = data["choices"][0]["message"]
                    messages.append(msg)
                    tcs = msg.get("tool_calls") or []
                    if not tcs:
                        final_content = msg.get("content", "")
                        break

                    for tc in tcs:
                        fn_name = tc["function"]["name"]
                        raw_args = tc["function"].get("arguments", "{}")
                        fn_args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                        if fn_name == "set_led_state":
                            slm_tool_calls.append(("set_led_state", fn_args.get("status")))
                            tool_out = json.dumps({"policy_led_state": exp_led, "physical_actuation_confirmed": False})
                        elif fn_name == "set_buzzer":
                            slm_tool_calls.append(("set_buzzer", fn_args.get("active")))
                            tool_out = json.dumps({"policy_buzzer_active": exp_buzzer, "physical_actuation_confirmed": False})
                        else:
                            tool_out = json.dumps({"ok": False, "error": f"Unknown tool: {fn_name}"})

                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.get("id", fn_name),
                                "content": tool_out,
                            }
                        )

                    if not actuators_applied:
                        self._apply_safe_actuators(tools, exp_led, exp_buzzer)
                        actuators_applied = True

                if not actuators_applied:
                    self._apply_safe_actuators(tools, exp_led, exp_buzzer)
                    actuators_applied = True

                if not final_content:
                    raise ValueError("SLM nao retornou conteudo JSON final")

                parsed = json.loads(_strip_think_and_fences(final_content))
                raw_assessment = SafetyAssessment(**parsed)

                slm_raw_decision = {
                    "severity": raw_assessment.severity,
                    "led_state": raw_assessment.led_state,
                    "buzzer_active": raw_assessment.buzzer_active,
                }
                slm_raw_matched = (
                    raw_assessment.severity == exp_severity
                    and raw_assessment.led_state == exp_led
                    and raw_assessment.buzzer_active == exp_buzzer
                )
                slm_tools_matched = (
                    ("set_led_state", exp_led) in slm_tool_calls
                    and ("set_buzzer", exp_buzzer) in slm_tool_calls
                    and all((name == "set_led_state" and val == exp_led) or
                            (name == "set_buzzer" and type(val) is bool and val == exp_buzzer)
                            for name, val in slm_tool_calls)
                )

                guardrail_overrode = (not slm_raw_matched) or (bool(slm_tool_calls) and not slm_tools_matched)
                if guardrail_overrode:
                    final_assessment = SafetyAssessment(
                        severity=exp_severity,
                        led_state=exp_led,
                        buzzer_active=exp_buzzer,
                        report=(f"Politica deterministica: {tags['gas_status']} (gas), "
                                f"{tags['proximity_status']} (proximidade); severidade {exp_severity}. "
                                "Avaliacao do modelo divergente; consulte a telemetria atual. "
                                "[Guardrail determinístico aplicado]"),
                    )
                else:
                    final_assessment = raw_assessment

                elapsed = round(time.time() - t0, 3)
                tps = gen_tps if gen_tps > 0 else (round(total_completion_tokens / elapsed, 2) if elapsed > 0 else 0.0)
                self.last_metrics = {
                    "latency_sec": elapsed,
                    "prompt_tokens": total_prompt_tokens,
                    "completion_tokens": total_completion_tokens,
                    "prefill_tok_per_sec": prefill_tps,
                    "gen_tok_per_sec": gen_tps,
                    "tokens_per_sec": tps,
                    "tool_calls_count": len(slm_tool_calls),
                    "slm_tool_calls": slm_tool_calls,
                    "slm_tools_matched": slm_tools_matched,
                    "slm_raw_decision": slm_raw_decision,
                    "slm_raw_matched": slm_raw_matched,
                    "guardrail_overrode": guardrail_overrode,
                    "attempts": attempt + 1,
                    "used_fallback": False,
                    "endpoint_used": endpoint_used,
                }
                return final_assessment
            except (requests.RequestException, OSError, json.JSONDecodeError, ValidationError, ValueError, KeyError) as exc:
                last_error = str(exc)

        if not actuators_applied:
            self._apply_safe_actuators(tools, exp_led, exp_buzzer)
        elapsed = round(time.time() - t0, 3)
        self.last_metrics = {
            "latency_sec": elapsed,
            "prompt_tokens": total_prompt_tokens,
            "completion_tokens": total_completion_tokens,
            "prefill_tok_per_sec": prefill_tps,
            "gen_tok_per_sec": gen_tps,
            "tokens_per_sec": 0.0,
            "tool_calls_count": len(slm_tool_calls),
            "slm_tool_calls": slm_tool_calls,
            "slm_tools_matched": False,
            "slm_raw_decision": None,
            "slm_raw_matched": False,
            "guardrail_overrode": True,
            "attempts": max_retries + 1,
            "used_fallback": True,
            "fallback_reason": last_error,
            "endpoint_used": endpoint_used,
        }
        return self._deterministic_fallback(
            telemetry, tools, exp_severity, exp_led, exp_buzzer, last_error
        )
