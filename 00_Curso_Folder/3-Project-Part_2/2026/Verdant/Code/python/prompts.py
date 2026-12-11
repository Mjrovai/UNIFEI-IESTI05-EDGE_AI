"""Prompt construction and the JSON Schema used for structured output.

Design constraints that shaped these files (all measured on the UNO Q, see the
report's Performance section):

* Prefill costs ~0.1 s per token, so **prompt length dominates latency**. The
  decision prompt is deliberately budgeted at roughly 150 tokens: a compact
  system rule set plus one line of numbers.
* A 0.8B model follows short, explicit, enumerated rules far better than a long
  persona. Rules are numbered and mutually exclusive.
* The schema is **flat** (no nested objects). Nested JSON costs extra tokens and
  gives a small model more places to make a mistake, and llama.cpp compiles a
  simpler grammar.
"""

from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# Structured output schema (used with response_format: json_schema)
# ---------------------------------------------------------------------------

DIAGNOSES = (
    "optimal",
    "dry_air",
    "too_hot",
    "too_cold",
    "too_humid",
    "pressure_drop",
    "sensor_fault",
)

DECISION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "diagnosis": {"type": "string", "enum": list(DIAGNOSES)},
        "severity": {"type": "string", "enum": ["ok", "watch", "alert"]},
        "pump_on": {"type": "boolean"},
        "pump_minutes": {"type": "integer"},
        "fan_on": {"type": "boolean"},
        "fan_pct": {"type": "integer"},
        "light_on": {"type": "boolean"},
        "light_pct": {"type": "integer"},
        "advice": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": [
        "diagnosis",
        "severity",
        "pump_on",
        "pump_minutes",
        "fan_on",
        "fan_pct",
        "light_on",
        "light_pct",
        "advice",
        "confidence",
    ],
    "additionalProperties": False,
}

RESPONSE_FORMAT_SCHEMA = {
    "type": "json_schema",
    "json_schema": {"name": "greenhouse_decision", "strict": True, "schema": DECISION_SCHEMA},
}

RESPONSE_FORMAT_JSON = {"type": "json_object"}


def decision_schema(allow_sensor_fault: bool = True) -> dict[str, Any]:
    """Schema de decisão, opcionalmente sem ``sensor_fault`` no enum.

    Um modelo de 0,8B às vezes emite ``sensor_fault`` com os sensores saudáveis.
    Em vez de rejeitar a resposta depois (o que custa um ciclo de reparo de
    30-60 s) ou de deixar o glifo de erro aparecer na matriz, restringimos a
    gramática: sem falha real, o valor não existe no enum e não pode ser gerado.
    """
    import copy

    schema = copy.deepcopy(DECISION_SCHEMA)
    if not allow_sensor_fault:
        schema["properties"]["diagnosis"]["enum"] = [
            item for item in DIAGNOSES if item != "sensor_fault"
        ]
    return schema


def response_format_for(allow_sensor_fault: bool = True) -> dict[str, Any]:
    """``response_format`` correspondente ao schema acima."""
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "greenhouse_decision",
            "strict": True,
            "schema": decision_schema(allow_sensor_fault),
        },
    }


# ---------------------------------------------------------------------------
# Decision prompt (the control loop)
# ---------------------------------------------------------------------------

DIAGNOSIS_RULES = (
    "dry_air = VPD above target; too_humid = VPD too low or RH high; "
    "too_hot/too_cold = temperature out of band; pressure_drop = falling pressure; "
    "sensor_fault = sensors disagree."
)

SYSTEM_DECISION = f"""You are the climate controller of a small greenhouse. Answer with JSON only.
Rules:
1. VPD is the priority: keep it inside the target band.
2. Irrigate (pump) only when the air is dry: VPD high or RH low. Minutes 1-15.
3. Ventilate (fan) when hot or too humid. fan_pct 20-100.
4. Grow light only if asked in the input; never at night.
5. If sensors disagree or are missing, set diagnosis sensor_fault, severity alert, and keep actuators off.
6. advice: one short sentence in Brazilian Portuguese, max 100 characters.
{DIAGNOSIS_RULES}"""


def format_targets(profile: dict[str, Any]) -> str:
    """One compact line with the plant's target bands."""
    return (
        f"targets: VPD {profile.get('vpd_min')}-{profile.get('vpd_max')}kPa, "
        f"T {profile.get('temp_min')}-{profile.get('temp_max')}C, "
        f"RH {profile.get('rh_min')}-{profile.get('rh_max')}%"
    )


def build_decision_messages(
    climate: dict[str, Any],
    assessment: dict[str, Any],
    profile: dict[str, Any],
    ramp: dict[str, Any] | None = None,
    crop_note: str = "",
) -> list[dict[str, str]]:
    """Build the two-message prompt for one control decision.

    ``ramp`` may carry recent trend information ("T+1.2C/10min", "RH-4%/10min"),
    which is usually enough to let the model anticipate instead of react.
    """
    status = assessment.get("status", {})
    issues = climate.get("issues") or []
    issue_codes = ",".join(sorted({str(i.get("code")) for i in issues})) or "none"

    def fmt(value: Any, digits: int = 1, unit: str = "") -> str:
        if value is None:
            return "na"
        try:
            return f"{float(value):.{digits}f}{unit}"
        except (TypeError, ValueError):
            return "na"

    lines = [
        f"plant={profile.get('label', 'plant')} {format_targets(profile)}",
        (
            f"now T={fmt(climate.get('temp_c'))}C RH={fmt(climate.get('rh_pct'), 0)}% "
            f"VPD={fmt(climate.get('vpd_kpa'), 2)}kPa P={fmt(climate.get('pressure_hpa'), 0)}hPa "
            f"trend={climate.get('pressure_trend')}"
        ),
        f"status temp={status.get('temp')} rh={status.get('humidity')} vpd={status.get('vpd')} "
        f"stress={assessment.get('stress_score')} issues={issue_codes}",
    ]
    if ramp:
        trend_bits = [f"{k} {v}" for k, v in ramp.items() if v]
        if trend_bits:
            lines.append("trend " + " ".join(trend_bits))
    if crop_note:
        lines.append(f"note: {crop_note[:160]}")
    lines.append("Return the JSON object.")
    return [
        {"role": "system", "content": SYSTEM_DECISION},
        {"role": "user", "content": "\n".join(lines)},
    ]


def build_repair_messages(
    original_messages: list[dict[str, str]],
    bad_output: str,
    errors: list[str],
) -> list[dict[str, str]]:
    """Second-chance prompt after a validation failure.

    The validator's error list is fed back verbatim: a 0.8B model repairs
    concrete complaints ("pump_minutes must be 0..15") much better than a generic
    "invalid JSON" nudge.
    """
    return [
        *original_messages,
        {"role": "assistant", "content": bad_output[:600]},
        {
            "role": "user",
            "content": "Your JSON failed validation: "
            + "; ".join(errors[:6])
            + ". Reply with the corrected JSON object only, no prose.",
        },
    ]


# ---------------------------------------------------------------------------
# Chat prompt (question answering)
# ---------------------------------------------------------------------------

SYSTEM_CHAT = """You are Verdant, an agronomist assistant in a small greenhouse.
Use the supplied sensor data and care notes. Be concrete and brief: at most 3 sentences.
Answer in Brazilian Portuguese. If the data is missing, say what is missing.
Never invent sensor values. Consult a tool when you need data that is not in the message."""


def build_chat_messages(
    question: str,
    climate: dict[str, Any],
    profile: dict[str, Any],
    snippets: list[dict[str, Any]] | None = None,
    extra: str = "",
) -> list[dict[str, str]]:
    """Build the chat prompt, optionally with retrieved care-sheet snippets."""
    context_lines = [
        f"plants in the greenhouse: {profile.get('label', 'unknown')}",
        format_targets(profile),
        (
            "current readings: "
            f"T={climate.get('temp_c')}C RH={climate.get('rh_pct')}% "
            f"VPD={climate.get('vpd_kpa')}kPa P={climate.get('pressure_hpa')}hPa "
            f"trend={climate.get('pressure_trend')}"
        ),
    ]
    if snippets:
        context_lines.append("care notes:")
        for snippet in snippets[:3]:
            source = snippet.get("source", "note")
            text = str(snippet.get("text", "")).replace("\n", " ")[:300]
            context_lines.append(f"- [{source}] {text}")
    if extra:
        context_lines.append(f"tool results: {extra[:500]}")

    return [
        {"role": "system", "content": SYSTEM_CHAT},
        {"role": "user", "content": "\n".join(context_lines) + f"\n\nquestion: {question}"},
    ]


def estimate_tokens(text: str) -> int:
    """Cheap token estimate (~4 characters per token) for prompt budgeting.

    Used to log and cap prompt size before spending 20+ seconds of prefill; it is
    only a guard, never a billing mechanism.
    """
    return max(1, (len(text) + 3) // 4)
