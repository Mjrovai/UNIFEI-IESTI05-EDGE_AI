"""The orchestrator: telemetry -> derivation -> decision -> actuators -> logs.

Responsibilities are intentionally narrow per collaborator:

* :mod:`agronomy` derives the climate state (pure functions);
* :mod:`policy` produces the deterministic command and clamps everything;
* :mod:`decision` validates what the model said;
* :mod:`inference` talks to ``llama-server``;
* :mod:`storage` persists;
* this module sequences them, owns the clock and the concurrency.

Concurrency model
-----------------
The Bridge callback (MCU -> MPU), the App's user loop and the web server threads
all run concurrently. State mutation happens under ``self._lock``; model calls
happen **outside** it, because a call can take 30 s and blocking the dashboard
for that long would be a bad user experience. Model calls are serialised by
``self._infer_lock``: llama.cpp serves one request at a time on this board, so a
second concurrent call would just queue and risk a timeout.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Protocol

from agronomy import Climate, assess_climate, derive_climate
from decision import (
    DecisionOutcome,
    extract_json,
    validate_decision,
)
from inference import InferenceError, LlamaClient
from metrics import LatencyTracker, SlidingCounter, host_metrics
from policy import (
    GLYPH_SENSOR_FAULT,
    GLYPH_THINKING,
    ActuatorCommand,
    PumpBudget,
    ThresholdPolicy,
    reconcile_diagnosis,
    sanitize,
)
from prompts import (
    RESPONSE_FORMAT_JSON,
    RESPONSE_FORMAT_SCHEMA,
    response_format_for,
    build_chat_messages,
    build_decision_messages,
    build_repair_messages,
    estimate_tokens,
)
from rag import Retriever
from storage import Storage
from tools import ToolBox, tool_messages
from utils import (
    clamp,
    config_get,
    from_json,
    get_logger,
    is_finite,
    iso_now,
    round_or_none,
)

LOGGER = get_logger("control")


class ActuatorLink(Protocol):
    """What the controller needs from the hardware layer."""

    def apply(self, wire: dict[str, Any]) -> None:
        """Send an actuator command to the MCU."""

    def thinking(self, active: bool) -> None:
        """Tell the MCU to show (or stop showing) the 'thinking' animation."""


class NullLink:
    """Stand-in link used when running off-device (tests, laptop dry runs)."""

    def __init__(self) -> None:
        self.commands: list[dict[str, Any]] = []
        self.thinking_states: list[bool] = []

    def apply(self, wire: dict[str, Any]) -> None:
        self.commands.append(wire)

    def thinking(self, active: bool) -> None:
        self.thinking_states.append(active)


class GreenhouseController:
    """Owns the greenhouse state machine and the decision cadence."""

    GLYPH_THINKING = GLYPH_THINKING

    def __init__(
        self,
        config: dict[str, Any],
        client: LlamaClient,
        retriever: Retriever,
        storage: Storage,
        link: ActuatorLink | None = None,
        vision: Any | None = None,
    ):
        self.config = config
        self.client = client
        self.retriever = retriever
        self.storage = storage
        self.link: ActuatorLink = link or NullLink()
        # Optional multimodal path (python/vision.py). None means the feature is
        # not wired at all; the control loop never calls it either way.
        self.vision = vision

        control_cfg = config.get("control", {}) or {}
        self.sample_period_s = float(control_cfg.get("sample_period_s", 2))
        self.decision_period_s = float(control_cfg.get("decision_period_s", 60))
        self.min_decision_interval_s = float(control_cfg.get("min_decision_interval_s", 20))
        self.pressure_reference_s = float(control_cfg.get("pressure_reference_s", 1800))
        self.pressure_min_age_s = float(control_cfg.get("pressure_min_age_s", 600))
        self.guard = control_cfg.get("guard", {}) or {}
        self.stale_sensor_s = float(self.guard.get("stale_sensor_s", 15))

        self.plant_key = str(control_cfg.get("active_plant", "tomato"))
        # Two independent switches pause the model:
        #   self.mode     - requested from the dashboard (MPU authority)
        #   self.mcu_mode - reported by the firmware (long press on the board)
        # Both are kept so a stale telemetry frame cannot silently re-enable the
        # model after an operator asked for local control.
        self.mode = "auto"  # auto | local
        self.mcu_mode = "auto"
        self._lock = threading.RLock()
        self._infer_lock = threading.Lock()

        pump_cfg = config_get(config, "actuators.pump", {}) or {}
        self.budget = PumpBudget(float(pump_cfg.get("max_minutes_per_hour", 20)))
        self.policy = ThresholdPolicy(
            config.get("safety", {}) or {},
            config.get("actuators", {}) or {},
            self.budget,
        )

        self.observation: dict[str, Any] = {}
        self.observation_mono = 0.0
        self.climate: Climate | None = None
        self.climate_dict: dict[str, Any] = {}
        self.assessment: dict[str, Any] = {}
        self.last_command: ActuatorCommand | None = None
        self.last_outcome: DecisionOutcome | None = None
        self.last_decision_mono = 0.0
        self.last_decision_reason = ""
        self.last_decision_at = ""
        self.button_events = 0
        self._seen_buttons = 0
        self._manual_request = False

        history_points = int(config_get(config, "web.history_points", 240) or 240)
        self._history: deque[dict[str, Any]] = deque(maxlen=max(60, history_points * 2))
        self._pressure_history: deque[tuple[float, float]] = deque(maxlen=4000)
        self._last_metrics_log = 0.0
        self._started = time.time()

        self.latency = LatencyTracker(window=120)
        self.counters = {
            "telemetry": 0,
            "decisions": 0,
            "llm_decisions": 0,
            "fallback_decisions": 0,
            "invalid_outputs": 0,
            "repairs": 0,
            "llm_errors": 0,
            "questions": 0,
            "irrigation_requests": 0,
        }
        self.decision_rate = SlidingCounter(window_s=3600)
        self.toolbox = ToolBox(self)

        LOGGER.info(
            "controller ready: plant=%s decision_period=%.0fs", self.plant_key, self.decision_period_s
        )

    # ------------------------------------------------------------------
    # Profile helpers
    # ------------------------------------------------------------------
    def get_profile(self, name: str | None = None) -> dict[str, Any]:
        """Return the target bands for ``name`` (defaults to the active plant)."""
        key = str(name or self.plant_key).lower()
        plants = self.config.get("plants", {}) or {}
        profile = dict(plants.get(key, {}) or {})
        if not profile:
            return {}
        profile.setdefault("key", key)
        return profile

    @property
    def profile(self) -> dict[str, Any]:
        return self.get_profile()

    def set_plant(self, name: str) -> dict[str, Any]:
        """Switch the active crop (humans pick a plant in the dashboard)."""
        name = str(name).lower()
        with self._lock:
            if not self.get_profile(name):
                return {"ok": False, "error": f"unknown plant {name!r}"}
            self.plant_key = name
            if self.climate is not None:
                self.assessment = assess_climate(self.climate, self.profile)
            LOGGER.info("active plant -> %s", name)
            return {"ok": True, "plant": name, "profile": self.profile}

    def set_mode(self, mode: str) -> dict[str, Any]:
        """``auto`` (MPU + SLM) or ``local`` (MCU-only safety rules)."""
        mode = str(mode).lower()
        if mode not in ("auto", "local"):
            return {"ok": False, "error": "mode must be 'auto' or 'local'"}
        with self._lock:
            self.mode = mode
        LOGGER.warning("control mode -> %s", mode)
        return {"ok": True, "mode": mode}

    # ------------------------------------------------------------------
    # Telemetry ingress
    # ------------------------------------------------------------------
    def on_telemetry(self, payload: Any) -> None:
        """Bridge callback: the MCU published a new observation (or event)."""
        data = from_json(payload) if not isinstance(payload, dict) else payload
        if not isinstance(data, dict):
            LOGGER.warning("discarding malformed telemetry: %.120s", payload)
            return

        with self._lock:
            if data.get("event"):
                self._handle_event(str(data["event"]), data)
                return
            self.observation = data
            self.observation_mono = time.monotonic()
            self.counters["telemetry"] += 1
            self.mcu_mode = str(data.get("mode", self.mcu_mode))
            self.button_events = int(data.get("buttons", self.button_events) or 0)
            self._refresh_state_locked()

    def _handle_event(self, event: str, data: dict[str, Any]) -> None:
        LOGGER.info("MCU event: %s %s", event, {k: v for k, v in data.items() if k != "event"})
        if event == "advice_request":
            self._manual_request = True
        elif event == "mode_change":
            # The board's long press is authoritative for both sides.
            mode = str(data.get("mode", "auto"))
            self.mcu_mode = mode
            self.mode = mode
        elif event == "boot":
            self.observation = {}
            self.last_command = None

    def _refresh_state_locked(self) -> None:
        """Derive the climate state and persist one telemetry row."""
        obs = self.observation
        if not obs:
            return
        climate = derive_climate(obs, self._pressure_reference(), self.guard)
        self.climate = climate
        self.climate_dict = climate.to_dict()
        self.assessment = assess_climate(climate, self.profile)
        self._record_history(climate)
        self.storage.log_telemetry(
            obs,
            self.climate_dict,
            self.last_command.to_dict() if self.last_command else None,
        )

    def _pressure_reference(self) -> float | None:
        """Barometric reading from ``pressure_reference_s`` ago, for the trend."""
        now = time.monotonic()
        if len(self._pressure_history) < 2:
            return None
        best: tuple[float, float] | None = None
        for stamp, value in self._pressure_history:
            age = now - stamp
            if age < self.pressure_min_age_s:
                continue
            target = self.pressure_reference_s
            if best is None or abs(age - target) < abs((now - best[0]) - target):
                best = (stamp, value)
        return best[1] if best else None

    def _record_history(self, climate: Climate) -> None:
        if climate.pressure_hpa is not None:
            self._pressure_history.append((time.monotonic(), float(climate.pressure_hpa)))
        self._history.append(
            {
                "t": time.time(),
                "temp": climate.temp_c,
                "rh": climate.rh_pct,
                "vpd": climate.vpd_kpa,
                "p": climate.pressure_hpa,
            }
        )

    def ramp(self, window_min: float = 10.0) -> dict[str, Any]:
        """Recent deltas, so the model can anticipate instead of only react."""
        now = time.time()
        window = [p for p in self._history if now - p["t"] <= window_min * 60]
        if len(window) < 2:
            return {"dT": None, "dRH": None, "dVPD": None, "label": ""}
        first, last = window[0], window[-1]

        def delta(key: str) -> float | None:
            if is_finite(first.get(key)) and is_finite(last.get(key)):
                return float(last[key]) - float(first[key])
            return None

        d_t, d_rh, d_vpd = delta("temp"), delta("rh"), delta("vpd")
        bits = []
        if d_t is not None and abs(d_t) >= 0.3:
            bits.append(f"T {d_t:+.1f}C/{window_min:.0f}min")
        if d_rh is not None and abs(d_rh) >= 1.0:
            bits.append(f"RH {d_rh:+.0f}%/ {window_min:.0f}min".replace(" ", ""))
        if d_vpd is not None and abs(d_vpd) >= 0.05:
            bits.append(f"VPD {d_vpd:+.2f}kPa/{window_min:.0f}min")
        return {"dT": d_t, "dRH": d_rh, "dVPD": d_vpd, "label": ", ".join(bits)}

    # ------------------------------------------------------------------
    # Decision loop
    # ------------------------------------------------------------------
    def tick(self) -> None:
        """Called repeatedly by ``App.run(user_loop=...)`` (about once a second)."""
        now = time.monotonic()
        if not self.observation:
            return
        if now - self.observation_mono > self.stale_sensor_s:
            # No fresh data: the MCU keeps running its own safety rules.
            if self.counters.get("stale_warned") != int(now // 30):
                self.counters["stale_warned"] = int(now // 30)
                LOGGER.warning(
                    "telemetry stale for %.0fs (MCU holds local control)",
                    now - self.observation_mono,
                )
            return
        if self.mode == "local" or self.mcu_mode == "local":
            return

        if self._should_decide(now):
            trigger = self._consume_trigger(now)
            try:
                self.run_decision(trigger)
            except Exception as exc:  # noqa: BLE001 - the loop must survive anything
                LOGGER.exception("decision cycle failed: %s", exc)
        self._maybe_log_metrics(now)

    def _should_decide(self, now: float) -> bool:
        since = now - self.last_decision_mono
        if self.last_command is None:
            return True
        if self._manual_request or self.button_events > self._seen_buttons:
            return since >= 5.0
        if since < self.min_decision_interval_s:
            return False
        if self.assessment.get("severity") == "alert" and since >= self.min_decision_interval_s:
            return True
        if since >= self.decision_period_s:
            return True
        return self._state_changed_enough()

    def _state_changed_enough(self) -> bool:
        """Early re-decision when the measured state moved beyond a dead band."""
        ramp = self.ramp(10.0)
        d_t = ramp.get("dT")
        d_rh = ramp.get("dRH")
        if is_finite(d_t) and abs(float(d_t)) >= 1.5:
            return True
        if is_finite(d_rh) and abs(float(d_rh)) >= 5.0:
            return True
        return False

    def _consume_trigger(self, now: float) -> str:
        if self._manual_request:
            self._manual_request = False
            self._seen_buttons = self.button_events
            return "manual"
        if self.button_events > self._seen_buttons:
            self._seen_buttons = self.button_events
            return "button"
        if self.last_command is None:
            return "startup"
        if self.assessment.get("severity") == "alert":
            return "alert"
        return "periodic"

    def run_decision(self, trigger: str = "periodic") -> DecisionOutcome:
        """One full decision cycle. Always ends with a command applied."""
        with self._lock:
            if not self.climate_dict:
                raise RuntimeError("no telemetry available yet")
            climate_snapshot = dict(self.climate_dict)
            assessment = dict(self.assessment)
            profile = self.profile
            ramp = self.ramp(10.0)

        self.link.thinking(True)
        started = time.monotonic()
        try:
            outcome = self._ask_model(climate_snapshot, assessment, profile, ramp, trigger)
        except InferenceError as exc:
            LOGGER.warning("model unavailable (%s); using deterministic policy", exc)
            self.counters["llm_errors"] += 1
            outcome = self._fallback(climate_snapshot, assessment, reason=f"model error: {exc}")
        except Exception as exc:  # noqa: BLE001
            LOGGER.exception("unexpected decision failure: %s", exc)
            outcome = self._fallback(climate_snapshot, assessment, reason=f"internal error: {exc}")
        finally:
            self.link.thinking(False)
            end_to_end_ms = (time.monotonic() - started) * 1000.0

        self._apply(outcome, climate_snapshot, assessment, trigger, end_to_end_ms)
        return outcome

    # -- model path ------------------------------------------------------
    def _ask_model(
        self,
        climate: dict[str, Any],
        assessment: dict[str, Any],
        profile: dict[str, Any],
        ramp: dict[str, Any],
        trigger: str,
    ) -> DecisionOutcome:
        crop_note = ""
        snippets = self.retriever.search(f"VPD {profile.get('label', '')} irrigacao")
        if snippets:
            crop_note = str(snippets[0].get("text", ""))[:120]

        messages = build_decision_messages(climate, assessment, profile, ramp, crop_note)
        prompt_est = sum(estimate_tokens(m["content"]) for m in messages)
        if prompt_est > 900:
            LOGGER.warning("prompt is large (%d est. tokens); prefill will dominate latency", prompt_est)

        if not self._infer_lock.acquire(timeout=1.0):
            raise InferenceError("model busy with another request", retryable=False)
        try:
            result = self._chat_with_schema_fallback(
                messages, climate=climate
            )
            command, errors = validate_decision(
                extract_json(result.content), profile, self.config, climate
            )
            repairs = 0
            if errors:
                self.counters["invalid_outputs"] += 1
                LOGGER.warning("invalid decision (%d errors): %s", len(errors), errors[:3])
                repair_messages = build_repair_messages(messages, result.content, errors)
                repaired = self._chat_with_schema_fallback(repair_messages, max_tokens=260)
                command, errors = validate_decision(
                    extract_json(repaired.content), profile, self.config, climate
                )
                repairs = 1
                self.counters["repairs"] += 1
                if errors:
                    LOGGER.warning("repair failed (%s); falling back", errors[:3])
                    outcome = self._fallback(climate, assessment, reason="invalid model output")
                    outcome.errors = errors
                    outcome.repairs = repairs
                    outcome.raw_text = repaired.content[:400]
                    return outcome
                result = repaired
        finally:
            self._infer_lock.release()

        command = sanitize(command, climate, self.config, self.budget)
        command = reconcile_diagnosis(command, assessment, climate)
        self.counters["llm_decisions"] += 1
        return DecisionOutcome(
            command=command,
            source="llm",
            errors=[],
            repairs=repairs,
            prompt_tokens_est=prompt_est,
            metrics={**result.to_metrics(), "trigger": trigger},
            raw_text=result.content[:400],
        )

    def _chat_with_schema_fallback(
        self,
        messages: list[dict[str, Any]],
        max_tokens: int | None = None,
        climate: dict[str, Any] | None = None,
    ):
        """Ask for JSON Schema output; downgrade to ``json_object`` if rejected.

        Not every llama.cpp build accepts ``response_format.json_schema``. The
        first call therefore uses the strict schema (best guarantees), and an
        HTTP 4xx falls back to plain JSON mode, where ``validate_decision`` plus
        the repair prompt provide the guarantees instead.
        """
        limit = max_tokens or int(config_get(self.config, "llm.max_tokens_decision", 140))
        # Sem falha critica real, tira 'sensor_fault' do enum (ver prompts).
        issues = (climate or {}).get("issues") or []
        allow_fault = any(i.get("severity") == "critical" for i in issues if isinstance(i, dict))
        try:
            return self.client.complete(
                messages, max_tokens=limit, response_format=response_format_for(allow_fault)
            )
        except InferenceError as exc:
            if exc.status and 400 <= exc.status < 500:
                LOGGER.warning("json_schema rejected (%s); retrying in json_object mode", exc)
                return self.client.complete(
                    messages, max_tokens=limit, response_format=RESPONSE_FORMAT_JSON
                )
            raise

    # -- deterministic path ----------------------------------------------
    def _fallback(
        self,
        climate: dict[str, Any],
        assessment: dict[str, Any],
        reason: str,
    ) -> DecisionOutcome:
        # Translate "which band is out" into a diagnosis hint, so the fallback
        # reports the measured deviation even when no hard threshold fired. This
        # changes only the reported diagnosis (and the matrix glyph), never the
        # actuation, which stays purely threshold based.
        status = assessment.get("status", {}) or {}
        hint = None
        if status.get("vpd") == "high":
            hint = "dry_air"
        elif status.get("vpd") == "low":
            hint = "too_humid"
        elif status.get("temp") == "high":
            hint = "too_hot"
        elif status.get("temp") == "low":
            hint = "too_cold"

        command = self.policy.evaluate(climate, assessment, diag_hint=hint)
        command.reason = (command.reason + f" [{reason}]").strip()
        command = sanitize(command, climate, self.config, self.budget)
        self.counters["fallback_decisions"] += 1
        return DecisionOutcome(
            command=command,
            source="fallback",
            errors=[reason],
            metrics={"trigger": "fallback"},
        )

    # -- actuation --------------------------------------------------------
    def _apply(
        self,
        outcome: DecisionOutcome,
        climate: dict[str, Any],
        assessment: dict[str, Any],
        trigger: str,
        end_to_end_ms: float,
    ) -> None:
        command = outcome.command
        if command.glyph == GLYPH_THINKING:  # never persist the transient glyph
            command.glyph = 0
        try:
            self.link.apply(command.to_wire())
        except Exception as exc:  # noqa: BLE001 - Bridge hiccups must not kill the loop
            LOGGER.error("failed to send command to MCU: %s", exc)
        if command.pump_on and command.pump_minutes > 0:
            self.budget.record(command.pump_minutes)

        with self._lock:
            self.last_command = command
            self.last_outcome = outcome
            self.last_decision_mono = time.monotonic()
            self.last_decision_reason = trigger
            self.last_decision_at = iso_now()
            self.counters["decisions"] += 1
            self.decision_rate.add()
            self.latency.record(end_to_end_ms, "end_to_end")
            if outcome.metrics.get("latency_ms"):
                self.latency.record(float(outcome.metrics["latency_ms"]), "model")

            record = {
                "trigger": trigger,
                "source": outcome.source,
                "command": command.to_dict(),
                "diagnosis": command.diagnosis,
                "severity": command.severity,
                "advice": command.reason,
                "errors": outcome.errors,
                "repairs": outcome.repairs,
                "prompt_tokens_est": outcome.prompt_tokens_est,
                "metrics": outcome.metrics,
                "end_to_end_ms": round(end_to_end_ms, 1),
                "climate": {
                    k: climate.get(k) for k in ("temp_c", "rh_pct", "vpd_kpa", "pressure_hpa")
                },
                "assessment": {"severity": assessment.get("severity"), "status": assessment.get("status")},
                "raw": outcome.raw_text[:200],
            }
            self.storage.log_decision(record)

        LOGGER.info(
            "decision[%s/%s] %s %s pump=%s(%smin) fan=%s%% light=%s%% (%.1fs)",
            trigger,
            outcome.source,
            command.diagnosis,
            command.severity,
            command.pump_on,
            command.pump_minutes,
            command.fan_pct,
            command.light_pct,
            end_to_end_ms / 1000.0,
        )

    # ------------------------------------------------------------------
    # Manual interactions
    # ------------------------------------------------------------------
    def request_irrigation(self, minutes: int = 5) -> dict[str, Any]:
        """Human (or tool) requested irrigation pulse, subject to all limits."""
        with self._lock:
            if not self.climate_dict:
                return {"accepted": False, "reason": "no telemetry"}
            climate = dict(self.climate_dict)
            profile = self.profile
        self.counters["irrigation_requests"] += 1
        command = ActuatorCommand(
            pump_on=True,
            pump_minutes=int(clamp(minutes, 1, 15)),
            glyph=self.last_command.glyph if self.last_command else 0,
            source="manual",
            reason=f"manual irrigation request ({minutes} min)",
            diagnosis=self.last_command.diagnosis if self.last_command else "optimal",
            severity="watch",
        )
        remaining_before = self.budget.remaining_minutes()
        command = sanitize(command, climate, self.config, self.budget)
        accepted = command.pump_on and command.pump_minutes > 0
        if accepted:
            try:
                self.link.apply(command.to_wire())
            except Exception as exc:  # noqa: BLE001
                LOGGER.error("manual irrigation command failed: %s", exc)
                accepted = False
            if accepted:
                self.budget.record(command.pump_minutes)
                with self._lock:
                    self.last_command = command
        self.storage.log_decision(
            {
                "trigger": "manual_irrigation",
                "source": "manual",
                "command": command.to_dict(),
                "accepted": accepted,
                "budget_remaining_min": round(self.budget.remaining_minutes(), 1),
                "profile": profile.get("label"),
            }
        )
        return {
            "accepted": accepted,
            "minutes": command.pump_minutes,
            "budget_remaining_before_min": round(remaining_before, 1),
            "reason": command.reason,
        }

    def request_advice(self) -> dict[str, Any]:
        """Ask for an out-of-band decision now (dashboard button)."""
        with self._lock:
            self._manual_request = True
        return {"queued": True, "hint": "the next loop iteration will consult the model"}

    def look(self, prompt: str | None = None) -> dict[str, Any]:
        """Optional visual inspection of the plants (on demand only).

        Deliberately *not* part of the control loop: vision needs a second model
        server and would compete for RAM with the controller.
        """
        if self.vision is None:
            return {"available": False, "reason": "visao nao configurada"}
        try:
            result = self.vision.look(prompt)
            payload = result.to_dict()
            self.storage.log_decision(
                {
                    "trigger": "vision",
                    "source": "vision",
                    "description": payload.get("description", "")[:400],
                    "latency_ms": payload.get("latency_ms"),
                    "available": payload.get("available"),
                    "reason": payload.get("reason", ""),
                }
            )
            return payload
        except Exception as exc:  # noqa: BLE001 - a camera must never break the API
            LOGGER.warning("vision look failed: %s", exc)
            return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}

    # -- chat -------------------------------------------------------------
    def answer_question(self, question: str) -> dict[str, Any]:
        """RAG + function calling chat, serialised against the control loop."""
        question = (question or "").strip()
        if not question:
            return {"answer": "", "error": "empty question"}
        self.counters["questions"] += 1

        snippets = self.retriever.search(question)
        with self._lock:
            climate = dict(self.climate_dict)
            profile = self.profile

        messages = build_chat_messages(question, climate, profile, snippets)
        max_tokens = int(config_get(self.config, "llm.max_tokens_chat", 260))
        tool_calls: list[str] = []

        if not self._infer_lock.acquire(timeout=0.5):
            return {
                "answer": "O controlador está ocupado analisando o clima; tente novamente em alguns segundos.",
                "busy": True,
                "sources": snippets,
            }
        try:
            result = self.client.complete(
                messages, max_tokens=max_tokens, tools=self.toolbox.definitions()
            )
            rounds = 0
            while result.tool_calls and rounds < 2:
                rounds += 1
                messages.append(
                    {
                        "role": "assistant",
                        "content": result.content or "",
                        "tool_calls": result.tool_calls,
                    }
                )
                results = []
                for call in result.tool_calls:
                    function = call.get("function") or {}
                    name = str(function.get("name", ""))
                    tool_calls.append(name)
                    results.append(self.toolbox.dispatch(name, function.get("arguments")))
                messages.extend(tool_messages(result.tool_calls, results))
                result = self.client.complete(
                    messages, max_tokens=max_tokens, tools=self.toolbox.definitions()
                )
        except InferenceError as exc:
            LOGGER.warning("chat failed: %s", exc)
            return {
                "answer": "Não consegui consultar o modelo local agora. "
                "Os dados dos sensores continuam disponíveis no painel.",
                "error": str(exc),
                "sources": snippets,
            }
        finally:
            self._infer_lock.release()

        answer = result.content or "Não encontrei informação suficiente para responder."
        self.latency.record(result.latency_ms, "chat")
        self.storage.log_decision(
            {
                "trigger": "chat",
                "source": "llm",
                "question": question[:300],
                "answer": answer[:600],
                "tool_calls": tool_calls,
                "metrics": result.to_metrics(),
            }
        )
        return {
            "answer": answer,
            "tool_calls": tool_calls,
            "sources": snippets,
            "metrics": result.to_metrics(),
        }

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------
    def _maybe_log_metrics(self, now: float) -> None:
        if now - self._last_metrics_log < 30.0:
            return
        self._last_metrics_log = now
        self.storage.log_metrics(
            {
                "host": host_metrics(),
                "inference": self.client.stats(),
                "latency": {
                    "model": self.latency.summary("model"),
                    "chat": self.latency.summary("chat"),
                    "end_to_end": self.latency.summary("end_to_end"),
                },
                "counters": dict(self.counters),
                "decisions_per_hour": self.decision_rate.rate_per_hour(),
            }
        )

    def sensor_age_s(self) -> float | None:
        if not self.observation_mono:
            return None
        return round(time.monotonic() - self.observation_mono, 1)

    def snapshot(self, light: bool = False) -> dict[str, Any]:
        """Everything the dashboard shows, as JSON-safe data."""
        with self._lock:
            age = self.sensor_age_s()
            data: dict[str, Any] = {
                "ok": True,
                "mode": "local" if (self.mode == "local" or self.mcu_mode == "local") else "auto",
                "mpu_mode": self.mode,
                "mcu_mode": self.mcu_mode,
                "uptime_s": round(time.time() - self._started, 0),
                "sensor_age_s": age,
                "sensor_stale": bool(age is not None and age > self.stale_sensor_s) or age is None,
                "climate": self.climate_dict,
                "assessment": self.assessment,
                "plant": {
                    "key": self.plant_key,
                    "label": self.profile.get("label", self.plant_key),
                    "targets": (self.assessment or {}).get("targets", {}),
                },
                "actuators": self.last_command.to_dict() if self.last_command else None,
                "last_decision": {
                    "at": self.last_decision_at,
                    "trigger": self.last_decision_reason,
                    "source": (self.last_outcome.source if self.last_outcome else None),
                    "diagnosis": (self.last_command.diagnosis if self.last_command else None),
                    "severity": (self.last_command.severity if self.last_command else None),
                },
                "model": {
                    "calls": self.client.calls,
                    "breaker": self.client.breaker.snapshot(),
                    "healthy": self.client.breaker.failures == 0,
                },
                "budget": {
                    "remaining_min": round(self.budget.remaining_minutes(), 1),
                    "max_min_per_hour": self.budget.max_minutes_per_hour,
                },
                "history": list(self._history)[-60:] if not light else [],
                "ramp": self.ramp(10.0),
                "counters": dict(self.counters),
                "host": host_metrics(),
                "last_metrics": dict(self.last_outcome.metrics) if self.last_outcome else {},
                "vision": {
                    "enabled": bool(getattr(self.vision, "enabled", False)),
                    "calls": int(getattr(self.vision, "calls", 0)),
                    "failures": int(getattr(self.vision, "failures", 0)),
                    "last": (
                        self.vision.last.to_dict()
                        if getattr(self.vision, "last", None) is not None
                        else None
                    ),
                },
                "latency": {
                    "model": self.latency.summary("model"),
                    "chat": self.latency.summary("chat"),
                    "end_to_end": self.latency.summary("end_to_end"),
                },
                "storage": self.storage.file_summary(),
            }
        if light:
            # Same keys with empty payloads keeps the API contract stable for the
            # tools and the dashboard.
            data["history"] = []
        return data

    def retrieve(self, query: str, top_k: int = 2) -> list[dict[str, Any]]:
        return self.retriever.search(query or "", top_k=top_k)

    def diagnostics(self) -> dict[str, Any]:
        """Bundle used by ``/api/diagnostics`` and by the report's figures."""
        return {
            "snapshot": self.snapshot(light=True),
            "host": host_metrics(),
            "inference": self.client.stats(),
            "rag": self.retriever.stats(),
            "config": {
                "decision_period_s": self.decision_period_s,
                "min_decision_interval_s": self.min_decision_interval_s,
                "sample_period_s": self.sample_period_s,
                "guard": self.guard,
            },
            "decisions": self.storage.recent_decisions(10),
            "server": self.client.health(),
        }
