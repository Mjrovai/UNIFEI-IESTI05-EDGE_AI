"""Parsing and strict validation of the model's structured output.

The model is not trusted. Every response goes through :func:`validate_decision`,
which returns both a command and a list of human-readable errors. The control
layer uses those errors to ask for exactly one repair; if the repair also fails,
the deterministic policy takes over. This is the "validation and retry" mechanism
the assignment asks for, and it is fully unit-tested without a model.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from policy import (
    GLYPH_BY_CODE,
    VALID_SEVERITIES,
    ActuatorCommand,
    sanitize,
)
from prompts import DIAGNOSES
from utils import clamp, get_logger, is_finite

LOGGER = get_logger("decision")

_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)
_FENCE = re.compile(r"```(?:json)?", re.IGNORECASE)


def extract_json(text: str) -> dict[str, Any] | None:
    """Pull the first JSON object out of a model response.

    Handles the three failure modes seen in practice: a clean object, an object
    wrapped in a Markdown fence, and an object surrounded by prose.
    """
    if not text or not text.strip():
        return None
    candidate = _FENCE.sub("", text).strip()
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    match = _JSON_BLOCK.search(candidate)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


class _Errors(list):
    """List of validation messages (kept as a list subclass for ergonomics)."""

    def add(self, message: str) -> None:
        self.append(message)


def _as_bool(value: Any, name: str, errors: _Errors) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in ("true", "false", "yes", "no"):
        return value.strip().lower() in ("true", "yes")
    errors.add(f"{name} must be a boolean")
    return False


def _as_int(value: Any, name: str, low: int, high: int, errors: _Errors) -> int:
    if isinstance(value, bool) or not is_finite(value):
        errors.add(f"{name} must be an integer")
        return low
    number = int(round(float(value)))
    if number < low or number > high:
        errors.add(f"{name} must be between {low} and {high}")
        return int(clamp(number, low, high))
    return number


def validate_decision(
    payload: dict[str, Any] | None,
    profile: dict[str, Any],
    config: dict[str, Any],
    climate: dict[str, Any] | None = None,
) -> tuple[ActuatorCommand, list[str]]:
    """Validate a raw decision object into an :class:`ActuatorCommand`.

    Returns ``(command, errors)``. A non-empty ``errors`` list means the caller
    should attempt one repair before falling back. The returned command is always
    usable (clamped), so a partial failure degrades instead of crashing.

    ``climate`` (optional) enables cross-checks against the measured state: um
    modelo de 0,8B às vezes inventa ``sensor_fault`` com os sensores saudáveis, e
    sem essa conferência o glifo de falha aparecia na matriz sem motivo.
    """
    errors = _Errors()
    pump_cfg = (config.get("actuators", {}) or {}).get("pump", {}) or {}
    max_minutes = int(pump_cfg.get("max_on_minutes", 15))

    command = ActuatorCommand(source="llm")

    if not isinstance(payload, dict):
        errors.add("response is not a JSON object")
        return command, errors

    diagnosis = str(payload.get("diagnosis", "")).strip().lower()
    if diagnosis not in DIAGNOSES:
        errors.add(f"diagnosis must be one of {list(DIAGNOSES)}")
        diagnosis = "optimal"
    command.diagnosis = diagnosis
    command.glyph = GLYPH_BY_CODE.get(diagnosis, 0)

    severity = str(payload.get("severity", "")).strip().lower()
    if severity not in VALID_SEVERITIES:
        errors.add("severity must be ok, watch or alert")
        severity = "ok"
    command.severity = severity

    command.pump_on = _as_bool(payload.get("pump_on"), "pump_on", errors)
    command.pump_minutes = _as_int(payload.get("pump_minutes"), "pump_minutes", 0, max_minutes, errors)
    command.fan_on = _as_bool(payload.get("fan_on"), "fan_on", errors)
    command.fan_pct = _as_int(payload.get("fan_pct"), "fan_pct", 0, 100, errors)
    command.light_on = _as_bool(payload.get("light_on"), "light_on", errors)
    command.light_pct = _as_int(payload.get("light_pct"), "light_pct", 0, 100, errors)

    advice = payload.get("advice")
    if not isinstance(advice, str) or not advice.strip():
        errors.add("advice must be a non-empty string")
        advice = ""
    command.reason = advice.strip()[:200]

    confidence = payload.get("confidence")
    if not is_finite(confidence):
        errors.add("confidence must be a number between 0 and 1")
        confidence = 0.5
    # Fora da faixa NÃO é erro: um modelo de 0,8B erra a escala com frequência e
    # rejeitar por 1.2 custaria um ciclo inteiro de reparo (30-60 s). Clampar é
    # mais barato e não muda a decisão de atuação.
    command.confidence = float(clamp(float(confidence), 0.0, 1.0))

    # Cross-field consistency: these are the mistakes a small model actually
    # makes, and each one silently wasted an actuator cycle before validation.
    if command.pump_on and command.pump_minutes <= 0:
        errors.add("pump_on requires pump_minutes >= 1")
        command.pump_minutes = int(pump_cfg.get("min_on_minutes", 1))
    if not command.pump_on and command.pump_minutes > 0:
        errors.add("pump_minutes must be 0 when pump_on is false")
        command.pump_minutes = 0
    if command.fan_on and command.fan_pct < 20:
        errors.add("fan_on requires fan_pct >= 20")
        command.fan_pct = 20
    if not command.fan_on and command.fan_pct > 0:
        errors.add("fan_pct must be 0 when fan_on is false")
        command.fan_pct = 0
    if command.light_on and command.light_pct < 10:
        errors.add("light_on requires light_pct >= 10")
        command.light_pct = 10
    if not command.light_on and command.light_pct > 0:
        errors.add("light_pct must be 0 when light_on is false")
        command.light_pct = 0

    # A model that reports a critical fault must not also command irrigation.
    if command.diagnosis == "sensor_fault" and command.pump_on:
        errors.add("sensor_fault must not irrigate")
        command.pump_on, command.pump_minutes = False, 0

    # E o inverso: não pode declarar falha de sensor quando os sensores estão
    # saudáveis. Sem isso, o glifo de erro aparecia na matriz com leitura boa.
    if climate is not None and command.diagnosis == "sensor_fault":
        issues = climate.get("issues") or []
        critical = [i for i in issues if isinstance(i, dict) and i.get("severity") == "critical"]
        if not critical:
            errors.add("sensor_fault requires a critical sensor issue, but readings are healthy")

    return command, errors


@dataclass
class DecisionOutcome:
    """Everything the report and the dashboard need about one SLM decision."""

    command: ActuatorCommand
    source: str = "llm"  # llm | fallback | safety
    errors: list[str] = field(default_factory=list)
    repairs: int = 0
    prompt_tokens_est: int = 0
    metrics: dict[str, Any] = field(default_factory=dict)
    raw_text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": self.command.to_dict(),
            "source": self.source,
            "errors": self.errors,
            "repairs": self.repairs,
            "prompt_tokens_est": self.prompt_tokens_est,
            "metrics": self.metrics,
        }


def apply_safety(
    command: ActuatorCommand,
    climate: dict[str, Any],
    config: dict[str, Any],
    budget: Any,
) -> ActuatorCommand:
    """Convenience wrapper: run the safety choke point on a decision command."""
    return sanitize(command, climate, config, budget)
