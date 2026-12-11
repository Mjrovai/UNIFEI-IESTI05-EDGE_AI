"""Function calling: the tools the language model may invoke during a chat.

The agent loop is deliberately kept for *conversation* only. The control loop
never lets the model roam: it receives one frozen snapshot and must answer with a
single JSON object. This split is a deliberate safety and latency decision:

* tool-calling rounds multiply the number of model calls, and each call costs
  ~4.5 s of generation plus ~0.1 s per prompt token on the UNO Q;
* a chat user accepts a 15 s answer, a control loop does not.

The tools are thin adapters over the controller's read-only state, plus one
guarded actuator request. Every result is JSON-serialisable and small, because
tool results are appended to the prompt and cost prefill time.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from utils import get_logger, round_or_none

LOGGER = get_logger("tools")

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_climate",
            "description": (
                "Current greenhouse readings: temperature, relative humidity, VPD, "
                "pressure, dew point and sensor health."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_plant_profile",
            "description": "Target VPD, temperature and humidity bands for a crop.",
            "parameters": {
                "type": "object",
                "properties": {
                    "plant": {
                        "type": "string",
                        "enum": ["tomato", "basil", "lettuce"],
                        "description": "Crop identifier.",
                    }
                },
                "required": ["plant"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_care_notes",
            "description": "Search the local care sheets for guidance about a topic.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Topic, e.g. 'watering' or 'VPD'."}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_history",
            "description": "Recent trend of the last ~10 minutes (temperature and humidity ramp).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_irrigation",
            "description": (
                "Ask for a short irrigation pulse. The request is subject to the hourly "
                "water budget and to the safety rules; it may be refused."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "minutes": {
                        "type": "integer",
                        "description": "Pulse length in minutes, 1 to 15.",
                    }
                },
                "required": ["minutes"],
            },
        },
    },
]


class ToolBox:
    """Dispatches tool calls to the controller.

    ``context`` is duck-typed and only needs the methods used below, which keeps
    this module free of an import cycle with :mod:`control` and makes it trivial
    to test with a stub.
    """

    def __init__(self, context: Any):
        self.context = context
        self.calls: list[str] = []
        self._handlers: dict[str, Callable[..., dict[str, Any]]] = {
            "get_climate": self._get_climate,
            "get_plant_profile": self._get_plant_profile,
            "get_care_notes": self._get_care_notes,
            "get_history": self._get_history,
            "request_irrigation": self._request_irrigation,
        }

    def definitions(self) -> list[dict[str, Any]]:
        return TOOL_DEFINITIONS

    # -- individual tools -------------------------------------------------
    def _get_climate(self, **_kwargs: Any) -> dict[str, Any]:
        snap = self.context.snapshot(light=True)
        climate = snap.get("climate", {})
        return {
            "temp_c": climate.get("temp_c"),
            "rh_pct": climate.get("rh_pct"),
            "vpd_kpa": climate.get("vpd_kpa"),
            "pressure_hpa": climate.get("pressure_hpa"),
            "pressure_trend": climate.get("pressure_trend"),
            "dew_point_c": climate.get("dew_point_c"),
            "severity": snap.get("assessment", {}).get("severity"),
            "status": snap.get("assessment", {}).get("status"),
            "issues": [issue.get("code") for issue in climate.get("issues", [])],
            "sensor_age_s": snap.get("sensor_age_s"),
        }

    def _get_plant_profile(self, plant: str = "tomato", **_kwargs: Any) -> dict[str, Any]:
        profile = self.context.get_profile(plant)
        if not profile:
            return {"error": f"unknown plant {plant!r}"}
        return {
            "plant": plant,
            "label": profile.get("label", plant),
            "vpd_kpa": [profile.get("vpd_min"), profile.get("vpd_max")],
            "temp_c": [profile.get("temp_min"), profile.get("temp_max")],
            "rh_pct": [profile.get("rh_min"), profile.get("rh_max")],
        }

    def _get_care_notes(self, query: str = "", **_kwargs: Any) -> dict[str, Any]:
        snippets = self.context.retrieve(query)[:2]
        return {
            "query": query,
            "notes": [
                {"source": s.get("source"), "text": str(s.get("text", ""))[:240]} for s in snippets
            ],
        }

    def _get_history(self, **_kwargs: Any) -> dict[str, Any]:
        ramp = self.context.ramp()
        return {
            "window_minutes": 10,
            "temperature_delta_c": round_or_none(ramp.get("dT"), 2),
            "humidity_delta_pct": round_or_none(ramp.get("dRH"), 2),
            "vpd_delta_kpa": round_or_none(ramp.get("dVPD"), 3),
        }

    def _request_irrigation(self, minutes: Any = 5, **_kwargs: Any) -> dict[str, Any]:
        try:
            requested = int(minutes)
        except (TypeError, ValueError):
            requested = 5
        return self.context.request_irrigation(requested)

    # -- dispatch ---------------------------------------------------------
    def dispatch(self, name: str, arguments: Any) -> dict[str, Any]:
        """Execute a tool by name, never raising: errors become tool results."""
        handler = self._handlers.get(name)
        if handler is None:
            return {"error": f"unknown tool {name!r}"}
        if isinstance(arguments, str):
            try:
                parsed = json.loads(arguments) if arguments.strip() else {}
            except json.JSONDecodeError:
                parsed = {}
        elif isinstance(arguments, dict):
            parsed = arguments
        else:
            parsed = {}
        self.calls.append(name)
        LOGGER.info("tool call: %s(%s)", name, parsed)
        try:
            return handler(**parsed)
        except Exception as exc:  # noqa: BLE001 - a tool must not break the chat
            LOGGER.warning("tool %s failed: %s", name, exc)
            return {"error": f"{type(exc).__name__}: {exc}"}


def tool_messages(tool_calls: list[dict[str, Any]], results: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Build the ``role: tool`` messages the chat template expects."""
    messages: list[dict[str, str]] = []
    for call, result in zip(tool_calls, results):
        call_id = str(call.get("id") or call.get("function", {}).get("name") or "call")
        messages.append(
            {
                "role": "tool",
                "tool_call_id": call_id,
                "name": str(call.get("function", {}).get("name", "")),
                "content": json.dumps(result, ensure_ascii=False),
            }
        )
    return messages
