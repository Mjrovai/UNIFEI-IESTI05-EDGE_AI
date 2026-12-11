"""Shared test scaffolding.

The suite runs on a workstation (no UNO Q, no llama.cpp, no Bridge). Everything
that touches hardware or the network is replaced by a small fake here, which is
also what lets the demo survive a dead model server: the fakes are the same
shapes the real objects present.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PYTHON_DIR = ROOT / "python"
CONFIG_PATH = ROOT / "config.yaml"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp"

if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

os.environ.setdefault("VERDANT_TEST", "1")


def temp_workspace(prefix: str = "verdant_") -> str:
    """Create a scratch directory inside the repository.

    ``tempfile`` is deliberately not used: the test sandbox may deny writes to
    the OS temp directory, and a failing tearDown would mask real failures.
    """
    import uuid

    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    path = TMP_ROOT / f"{prefix}{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def remove_workspace(path: str) -> None:
    """Best-effort cleanup that never fails a test."""
    import shutil

    shutil.rmtree(path, ignore_errors=True)


class FakeBreaker:
    """Mimics :class:`inference.CircuitBreaker` without the clock."""

    def __init__(self) -> None:
        self.failures = 0
        self.rejected = 0

    def snapshot(self) -> dict[str, Any]:
        return {"failures": self.failures, "open": False, "retry_in_s": 0.0}


class FakeClient:
    """Stand-in for :class:`inference.LlamaClient`.

    ``responses`` is a list of payloads returned in order; an entry may be an
    ``Exception`` instance, which is raised instead. ``tool_calls`` lets a test
    simulate the function-calling loop.
    """

    def __init__(self, responses: list[Any] | None = None, tool_calls: list[list[dict]] | None = None):
        self.responses = list(responses or [])
        self.tool_calls = list(tool_calls or [])
        self.calls = 0
        self.failures = 0
        self.breaker = FakeBreaker()
        self.requests: list[dict[str, Any]] = []
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0

    def complete(self, messages, **kwargs):
        from inference import LlmResult

        self.calls += 1
        self.requests.append({"messages": messages, **kwargs})
        if self.responses:
            payload = self.responses.pop(0)
            if isinstance(payload, Exception):
                self.failures += 1
                raise payload
        else:
            payload = '{"diagnosis":"optimal"}' if "response_format" in kwargs else "ok"

        calls = self.tool_calls.pop(0) if self.tool_calls else []
        return LlmResult(
            content=str(payload),
            model="fake",
            prompt_tokens=120,
            completion_tokens=45,
            latency_ms=4200.0,
            prompt_ms=3000.0,
            predicted_ms=1200.0,
            prompt_tok_per_s=40.0,
            predicted_tok_per_s=37.5,
            finish_reason="stop",
            tool_calls=calls,
            attempts=1,
        )

    def health(self, timeout: float = 3.0) -> dict[str, Any]:
        return {"ok": True, "status": "ok", "latency_ms": 3.0}

    def stats(self) -> dict[str, Any]:
        return {"calls": self.calls, "failures": self.failures, "breaker": self.breaker.snapshot()}

    def embed(self, texts: list[str], timeout: float = 30.0) -> list[list[float]]:
        return [[float(len(text) % 7), 1.0, 0.5] for text in texts]


def make_config(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Load the real config.yaml, then apply dotted-path overrides."""
    from utils import load_config

    config = load_config(str(CONFIG_PATH))
    for dotted, value in (overrides or {}).items():
        node = config
        parts = dotted.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    return config


def good_decision(**overrides: Any) -> dict[str, Any]:
    """A minimal valid decision payload, as the model should return it."""
    payload = {
        "diagnosis": "optimal",
        "severity": "ok",
        "pump_on": False,
        "pump_minutes": 0,
        "fan_on": False,
        "fan_pct": 0,
        "light_on": False,
        "light_pct": 0,
        "advice": "Estufa em faixa ideal, nada a fazer agora.",
        "confidence": 0.8,
    }
    payload.update(overrides)
    return payload


def observation(**overrides: Any) -> dict[str, Any]:
    """A realistic MCU telemetry frame."""
    payload = {
        "fw": "1.0",
        "mode": "auto",
        "t_aht": 24.1,
        "rh_aht": 61.0,
        "t_bmp": 24.4,
        "p_hpa": 1013.2,
        "t_dht": None,
        "rh_dht": None,
        "buttons": 0,
        "pump": 0,
        "fan": 0,
        "light": 0,
        "glyph": 0,
        "fault": "",
        "uptime": 42,
    }
    payload.update(overrides)
    return payload


def dry_observation(**overrides: Any) -> dict[str, Any]:
    """Hot and dry: VPD high, humidity low -> the fallback must irrigate."""
    payload = observation(t_aht=31.0, rh_aht=28.0, t_bmp=31.2, p_hpa=1008.0)
    payload.update(overrides)
    return payload
