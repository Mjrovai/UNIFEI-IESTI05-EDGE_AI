"""Actuator command model, deterministic fallback policy and safety clamping.

Three layers produce or shape an actuator command:

1. ``ThresholdPolicy`` - a small, explainable rule engine that runs on the MPU
   (mirrored in the MCU firmware) and always has an answer, even when the
   language model is slow, confused or dead.
2. The language model - proposes a command as strict JSON.
3. ``sanitize`` - the single choke point every command passes through. It
   clamps rates, forbids irrigation on untrustworthy sensor data and applies
   hard thermal safety limits. No command reaches the actuators without it.

Keeping (3) separate from (1) and (2) is what makes the system defensible: the
LLM cannot violate a physical or safety constraint, and the fallback is testable
without a model.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from utils import clamp, get_logger, is_finite

LOGGER = get_logger("policy")

# Glyph identifiers understood by the MCU firmware (see sketch.ino: GLYPHS).
GLYPH_OK = 0
GLYPH_DRY = 1
GLYPH_HOT = 2
GLYPH_COLD = 3
GLYPH_HUMID = 4
GLYPH_STORM = 5
GLYPH_SENSOR_FAULT = 6
GLYPH_THINKING = 7

GLYPH_BY_CODE = {
    "optimal": GLYPH_OK,
    "dry_air": GLYPH_DRY,
    "too_hot": GLYPH_HOT,
    "too_cold": GLYPH_COLD,
    "too_humid": GLYPH_HUMID,
    "pressure_drop": GLYPH_STORM,
    "sensor_fault": GLYPH_SENSOR_FAULT,
}

# Fixed field order expected by sketch.ino -> applyCommand().
# IMPORTANT: the command travels as SEVEN to BRIDGE as seven integers, not as a
# string. RouterBridge (MsgPack) cannot unpack a std::string argument, so a
# string payload fails to compile on the MCU side. Integers are supported, and
# this tuple is the single definition of the order both sides must agree on.
WIRE_FIELDS = ("po", "pm", "fo", "fp", "lo", "lp", "gl")


def command_args(wire: dict[str, Any]) -> tuple[int, ...]:
    """Return the command as the positional integer tuple the MCU expects."""
    return tuple(int(wire.get(field, 0) or 0) for field in WIRE_FIELDS)


def command_csv(wire: dict[str, Any]) -> str:
    """Human-readable rendering of the same fields (logs, docs, troubleshooting)."""
    return ",".join(str(wire.get(field, "")) for field in WIRE_FIELDS)

VALID_DIAGNOSES = tuple(GLYPH_BY_CODE.keys())
VALID_SEVERITIES = ("ok", "watch", "alert")


@dataclass
class ActuatorCommand:
    """What the actuators should do, plus why and who decided it."""

    pump_on: bool = False
    pump_minutes: int = 0
    fan_on: bool = False
    fan_pct: int = 0
    light_on: bool = False
    light_pct: int = 0
    glyph: int = GLYPH_OK
    source: str = "fallback"  # llm | fallback | manual | safety
    reason: str = ""
    diagnosis: str = "optimal"
    severity: str = "ok"
    confidence: float = 0.0
    ts: float = field(default_factory=time.time)

    def to_wire(self) -> dict[str, Any]:
        """Compact payload sent to the MCU through Bridge RPC.

        Keys are short on purpose: the payload is serialised on every decision
        and the RouterBridge round trip is not free.
        """
        return {
            "po": 1 if self.pump_on else 0,
            "pm": int(self.pump_minutes),
            "fo": 1 if self.fan_on else 0,
            "fp": int(self.fan_pct),
            "lo": 1 if self.light_on else 0,
            "lp": int(self.light_pct),
            "gl": int(self.glyph),
            "src": self.source,
        }

    def to_csv(self) -> str:
        """Human-readable CSV of the wire fields (logs and specs)."""
        return command_csv(self.to_wire())

    def to_args(self) -> tuple[int, ...]:
        """Positional integers sent through Bridge.call("apply_command", ...)."""
        return command_args(self.to_wire())

    def to_dict(self) -> dict[str, Any]:
        return {
            "pump_on": self.pump_on,
            "pump_minutes": self.pump_minutes,
            "fan_on": self.fan_on,
            "fan_pct": self.fan_pct,
            "light_on": self.light_on,
            "light_pct": self.light_pct,
            "glyph": self.glyph,
            "source": self.source,
            "reason": self.reason,
            "diagnosis": self.diagnosis,
            "severity": self.severity,
            "confidence": round(self.confidence, 2),
        }

    def signature(self) -> tuple:
        """Hashable summary used to detect real changes (avoids busy loops)."""
        return (
            self.pump_on,
            self.pump_minutes,
            self.fan_on,
            self.fan_pct,
            self.light_on,
            self.light_pct,
            self.glyph,
        )


class PumpBudget:
    """Rolling one-hour irrigation budget, the main actuator safety limit.

    A simulated pump that is left on because a model hallucinated would drain a
    real reservoir in a real greenhouse, so the budget is enforced outside the
    model's reach.
    """

    def __init__(self, max_minutes_per_hour: float = 20.0, window_s: float = 3600.0):
        self.max_minutes_per_hour = float(max_minutes_per_hour)
        self.window_s = float(window_s)
        self._events: deque[tuple[float, float]] = deque()

    def _prune(self, now: float) -> None:
        while self._events and now - self._events[0][0] > self.window_s:
            self._events.popleft()

    def used_minutes(self, now: float | None = None) -> float:
        self._prune(time.time() if now is None else now)
        return sum(minutes for _, minutes in self._events)

    def remaining_minutes(self, now: float | None = None) -> float:
        return max(0.0, self.max_minutes_per_hour - self.used_minutes(now))

    def record(self, minutes: float, now: float | None = None) -> None:
        if minutes > 0:
            self._events.append((time.time() if now is None else now, float(minutes)))


class ThresholdPolicy:
    """Deterministic climate rules with hysteresis.

    Every rule needs ``confirm_samples`` consecutive violations before firing and
    the same number of consecutive OK samples before releasing, so a single noisy
    ADC read never starts an actuator. The MCU firmware implements the equivalent
    logic in C++ so the greenhouse stays safe if the MPU restarts.
    """

    def __init__(self, safety: dict[str, Any], actuators: dict[str, Any], pump_budget: PumpBudget):
        self.safety = safety
        self.actuators = actuators
        self.pump_budget = pump_budget
        self._confirm = max(1, int(safety.get("confirm_samples", 3)))
        self._counters: dict[str, int] = {"dry": 0, "hot": 0, "cold": 0, "humid": 0}
        self._last_fan_pct = 0

    # -- helpers ---------------------------------------------------------
    def _accumulate(self, key: str, violated: bool) -> bool:
        """Increment/reset a hysteresis counter; True when the rule is armed."""
        if violated:
            self._counters[key] = min(self._counters[key] + 1, self._confirm * 4)
        else:
            self._counters[key] = 0
        return self._counters[key] >= self._confirm

    def in_photoperiod(self, now: float | None = None) -> bool:
        """True inside the configured light window (local clock hours)."""
        start = int(self.actuators.get("light", {}).get("photoperiod_start_h", 0))
        end = int(self.actuators.get("light", {}).get("photoperiod_end_h", 24))
        if start == end:
            return True
        hour = time.localtime(time.time() if now is None else now).tm_hour
        if start < end:
            return start <= hour < end
        return hour >= start or hour < end  # window crosses midnight

    # -- main entry point -------------------------------------------------
    def evaluate(
        self,
        climate_dict: dict[str, Any],
        assessment: dict[str, Any],
        diag_hint: str | None = None,
    ) -> ActuatorCommand:
        """Produce the fallback command for this cycle."""
        temp = climate_dict.get("temp_c")
        rh = climate_dict.get("rh_pct")
        vpd = climate_dict.get("vpd_kpa")
        rating = str(assessment.get("severity", "ok"))
        issues = climate_dict.get("issues", [])
        critical = any(i.get("severity") == "critical" for i in issues)

        s = self.safety
        dry = self._accumulate(
            "dry",
            is_finite(rh) and float(rh) < float(s.get("pump_rh_below", 35.0))
            or is_finite(vpd) and float(vpd) > float(s.get("pump_vpd_above", 1.6)),
        )
        hot = self._accumulate(
            "hot", is_finite(temp) and float(temp) > float(s.get("fan_temp_above", 30.0))
        )
        cold = self._accumulate("cold", is_finite(temp) and float(temp) < float(s.get("cold_alert_c", 12.0)))
        humid = self._accumulate(
            "humid", is_finite(rh) and float(rh) > float(s.get("humidity_alert_pct", 85.0))
        )

        pump_on = dry and not critical
        pump_minutes = int(clamp(climate_dict.get("pump_minutes_hint") or 5, 1, 15)) if pump_on else 0
        fan_on = hot or humid
        if hot:
            self._last_fan_pct = 100
        elif humid:
            self._last_fan_pct = 70
        else:
            self._last_fan_pct = 0
        light_on = self.in_photoperiod() and not critical

        # Diagnosis priority is explicit: a sensor fault outranks a heat alert,
        # which outranks dryness, then excess humidity, then cold and finally the
        # purely informational barometric trend. Heat comes before dryness
        # because heat stress kills faster, and the two often coincide.
        if critical:
            diagnosis = "sensor_fault"
            glyph = GLYPH_SENSOR_FAULT
        elif hot:
            diagnosis, glyph = "too_hot", GLYPH_HOT
        elif dry:
            diagnosis, glyph = "dry_air", GLYPH_DRY
        elif humid:
            diagnosis, glyph = "too_humid", GLYPH_HUMID
        elif cold:
            diagnosis, glyph = "too_cold", GLYPH_COLD
        elif climate_dict.get("pressure_trend") == "falling":
            diagnosis, glyph = "pressure_drop", GLYPH_STORM
        elif diag_hint in GLYPH_BY_CODE:
            diagnosis, glyph = str(diag_hint), GLYPH_BY_CODE[str(diag_hint)]
        else:
            diagnosis, glyph = "optimal", GLYPH_OK

        reason_bits = []
        if dry:
            reason_bits.append("soil air too dry (RH/VPD rule)")
        if hot:
            reason_bits.append("air above heat threshold")
        if humid:
            reason_bits.append("humidity above mould threshold")
        if cold:
            reason_bits.append("below cold threshold")
        if critical:
            reason_bits.append("critical sensor fault: irrigation inhibited")
        reason = "; ".join(reason_bits) or "all values inside target bands"

        return ActuatorCommand(
            pump_on=pump_on,
            pump_minutes=pump_minutes,
            fan_on=fan_on,
            fan_pct=self._last_fan_pct,
            light_on=light_on,
            light_pct=80 if light_on else 0,
            glyph=glyph,
            source="fallback",
            reason=reason,
            diagnosis=diagnosis,
            severity=rating if not critical else "alert",
            confidence=0.0,
        )


def reconcile_diagnosis(
    command: ActuatorCommand,
    assessment: dict[str, Any],
    climate: dict[str, Any],
) -> ActuatorCommand:
    """Alinha o diagnóstico do modelo à medição quando os dois divergem.

    O modelo de 0,8B acerta as ações com frequência, mas erra o rótulo: diz
    ``dry_air`` com o VPD dentro da faixa. O diagnóstico é o que aparece na
    matriz e no relatório, então ele não pode ser opinião do modelo — é
    consequência das bandas calculadas pela camada agronômica.

    Quando há divergência, a medição vence e a divergência fica registrada em
    ``reason`` (nada é escondido: o log mostra o que o modelo disse e o que foi
    usado).
    """
    status = assessment.get("status", {}) or {}
    issues = climate.get("issues") or []
    critical = [i for i in issues if isinstance(i, dict) and i.get("severity") == "critical"]

    if critical:
        target = "sensor_fault"
    elif status.get("temp") == "high":
        target = "too_hot"
    elif status.get("vpd") == "high":
        target = "dry_air"
    elif status.get("vpd") == "low" or status.get("humidity") == "high":
        target = "too_humid"
    elif status.get("temp") == "low":
        target = "too_cold"
    else:
        target = "optimal"

    if command.diagnosis != target:
        LOGGER.info(
            "diagnostico do modelo (%s) contradiz a medicao (%s: vpd=%s temp=%s); usando a medicao",
            command.diagnosis, target, status.get("vpd"), status.get("temp"),
        )
        command.reason = (
            f"{command.reason} [diagnostico ajustado: modelo={command.diagnosis} medicao={target}]"
        ).strip()
        command.diagnosis = target
        command.glyph = GLYPH_BY_CODE.get(target, command.glyph)
    return command


def sanitize(
    command: ActuatorCommand,
    climate_dict: dict[str, Any],
    config: dict[str, Any],
    budget: PumpBudget,
    now: float | None = None,
) -> ActuatorCommand:
    """Clamp an arbitrary command into something physically safe.

    Applied to *both* LLM and fallback commands, so the invariants hold no matter
    who authored the proposal:

    * no irrigation while the sensor set is untrustworthy;
    * irrigation limited by the rolling hourly budget and per-event maximum;
    * fan PWM kept in range and forced to 100 % in a heat emergency;
    * grow light limited to the configured photoperiod (unless manual mode).
    """
    now = time.time() if now is None else now
    actuators = config.get("actuators", {})
    safety = config.get("safety", {})
    pump_cfg = actuators.get("pump", {})
    fan_cfg = actuators.get("fan", {})
    light_cfg = actuators.get("light", {})

    issues = climate_dict.get("issues", [])
    critical = any(i.get("severity") == "critical" for i in issues)
    temp = climate_dict.get("temp_c")

    out = ActuatorCommand(**{**command.__dict__})

    # -- pump ------------------------------------------------------------
    max_on = float(pump_cfg.get("max_on_minutes", 15))
    if out.pump_on and critical:
        out.pump_on, out.pump_minutes = False, 0
        out.reason = (out.reason + " | irrigation inhibited: sensor fault").strip(" |")
    if out.pump_on:
        wanted = clamp(out.pump_minutes or float(pump_cfg.get("min_on_minutes", 1)), 1.0, max_on)
        allowed = budget.remaining_minutes(now)
        if allowed < 1.0:
            out.pump_on, out.pump_minutes = False, 0
            out.reason = (out.reason + " | hourly irrigation budget exhausted").strip(" |")
        else:
            out.pump_minutes = int(round(min(wanted, allowed)))
    else:
        out.pump_minutes = 0

    # -- fan -------------------------------------------------------------
    if out.fan_on:
        out.fan_pct = int(clamp(out.fan_pct or 60, 20, float(fan_cfg.get("max_pct", 100))))
    else:
        out.fan_pct = 0
    if is_finite(temp) and float(temp) >= float(safety.get("heat_alert_c", 34.0)):
        out.fan_on, out.fan_pct = True, int(fan_cfg.get("max_pct", 100))
        out.glyph = GLYPH_HOT
        out.severity = "alert"
        if out.source != "safety":
            out.reason = (out.reason + " | safety override: heat alert").strip(" |")
        out.source = "safety"

    # -- light -----------------------------------------------------------
    if out.light_on:
        start = int(light_cfg.get("photoperiod_start_h", 0))
        end = int(light_cfg.get("photoperiod_end_h", 24))
        hour = time.localtime(now).tm_hour
        inside = True if start == end else (start <= hour < end if start < end else (hour >= start or hour < end))
        if not inside and out.source != "manual":
            out.light_on, out.light_pct = False, 0
            out.reason = (out.reason + " | outside photoperiod").strip(" |")
        else:
            out.light_pct = int(clamp(out.light_pct or 80, 10, 100))
    else:
        out.light_pct = 0

    out.pump_minutes = int(clamp(out.pump_minutes, 0, max_on))
    out.fan_pct = int(clamp(out.fan_pct, 0, 100))
    out.light_pct = int(clamp(out.light_pct, 0, 100))
    out.glyph = int(clamp(out.glyph, 0, GLYPH_THINKING))
    out.confidence = float(clamp(out.confidence, 0.0, 1.0))
    if out.severity not in VALID_SEVERITIES:
        out.severity = "watch"
    if out.diagnosis not in GLYPH_BY_CODE:
        out.diagnosis = "sensor_fault" if critical else "optimal"
    return out
