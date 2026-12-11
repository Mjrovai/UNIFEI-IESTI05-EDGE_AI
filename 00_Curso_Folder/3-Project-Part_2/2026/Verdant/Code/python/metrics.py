"""Host and inference metrics for the report's Performance section.

Everything is read from ``/proc`` and ``/sys``; no third-party monitoring stack
is installed on the board. All functions degrade to ``None`` when a file is
missing (for example when the code is exercised off-device in the test suite).
"""

from __future__ import annotations

import os
import shutil
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Iterable

from utils import get_logger

LOGGER = get_logger("metrics")


def _read_first_line(path: str) -> str | None:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.readline().strip()
    except OSError:
        return None


def read_rss_mb() -> float | None:
    """Resident set size of this process in MiB (from /proc/self/status)."""
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except (OSError, ValueError, IndexError):
        return None
    return None


def read_cpu_temp_c() -> float | None:
    """SoC temperature in Celsius from the thermal zone (millidegrees)."""
    for zone in ("thermal_zone0", "thermal_zone1"):
        raw = _read_first_line(f"/sys/class/thermal/{zone}/temp")
        if raw:
            try:
                return round(int(raw) / 1000.0, 1)
            except ValueError:
                continue
    return None


def read_disk_free_mb(path: str = ".") -> float | None:
    try:
        usage = shutil.disk_usage(path)
        return round(usage.free / (1024.0 * 1024.0), 1)
    except OSError:
        return None


def host_metrics() -> dict[str, Any]:
    """Snapshot of the resources that matter on a 4 GB single-board computer."""
    try:
        load1, load5, load15 = os.getloadavg()
    except (OSError, AttributeError):
        load1 = load5 = load15 = None
    return {
        "rss_mb": read_rss_mb(),
        "cpu_temp_c": read_cpu_temp_c(),
        "disk_free_mb": read_disk_free_mb(),
        "load1": round(load1, 2) if load1 is not None else None,
        "load5": round(load5, 2) if load5 is not None else None,
        "load15": round(load15, 2) if load15 is not None else None,
        "uptime_s": round(time.monotonic(), 0),
        "hostname": os.uname().nodename if hasattr(os, "uname") else "unknown",
    }


def percentile(values: list[float], fraction: float) -> float | None:
    """Nearest-rank percentile without numpy."""
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


@dataclass
class LatencyTracker:
    """Rolling latency statistics for model calls and end-to-end cycles."""

    window: int = 120
    samples: deque[float] = field(default_factory=lambda: deque(maxlen=120))
    by_kind: dict[str, deque[float]] = field(default_factory=dict)

    def record(self, latency_ms: float, kind: str = "decision") -> None:
        if latency_ms is None or latency_ms < 0:
            return
        self.samples.append(float(latency_ms))
        self.by_kind.setdefault(kind, deque(maxlen=self.window)).append(float(latency_ms))

    def summary(self, kind: str | None = None) -> dict[str, Any]:
        values = list(self.by_kind.get(kind, deque())) if kind else list(self.samples)
        if not values:
            return {"count": 0}
        return {
            "count": len(values),
            "mean_ms": round(sum(values) / len(values), 1),
            "p50_ms": round(percentile(values, 0.5) or 0.0, 1),
            "p95_ms": round(percentile(values, 0.95) or 0.0, 1),
            "max_ms": round(max(values), 1),
            "last_ms": round(values[-1], 1),
        }


class SlidingCounter:
    """Count events inside a time window (decisions, timeouts, fallbacks)."""

    def __init__(self, window_s: float = 3600.0):
        self.window_s = float(window_s)
        self._events: deque[float] = deque()

    def add(self, when: float | None = None) -> None:
        self._events.append(time.monotonic() if when is None else when)
        self._prune()

    def _prune(self) -> None:
        cutoff = time.monotonic() - self.window_s
        while self._events and self._events[0] < cutoff:
            self._events.popleft()

    def count(self) -> int:
        self._prune()
        return len(self._events)

    def rate_per_hour(self) -> float:
        self._prune()
        return round(len(self._events) * 3600.0 / self.window_s, 2)


def summarise_latencies(values: Iterable[float]) -> dict[str, Any]:
    """Helper used by the offline experiment scripts."""
    samples = [float(v) for v in values if v is not None]
    if not samples:
        return {"count": 0}
    return {
        "count": len(samples),
        "mean_ms": round(sum(samples) / len(samples), 1),
        "p50_ms": round(percentile(samples, 0.5) or 0.0, 1),
        "p95_ms": round(percentile(samples, 0.95) or 0.0, 1),
    }
