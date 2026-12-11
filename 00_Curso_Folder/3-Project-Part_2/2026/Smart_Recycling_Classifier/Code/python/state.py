import csv
import os
import threading
from datetime import datetime

from config import (
    DEFAULT_CONTINUOUS,
    DEFAULT_SENSITIVITY_PCT,
    FIXED_MOTION_THRESHOLD,
    LOG_CSV_PATH,
    MAX_STABILIZATION_DELAY_SEC,
    MIN_STABILIZATION_DELAY_SEC,
)


def sensitivity_to_stabilization_delay(sensitivity_pct: float) -> float:
    clamped = max(1.0, min(100.0, float(sensitivity_pct)))
    ratio = (100.0 - clamped) / 99.0
    return round(
        MIN_STABILIZATION_DELAY_SEC
        + ratio * (MAX_STABILIZATION_DELAY_SEC - MIN_STABILIZATION_DELAY_SEC),
        2,
    )


class AppState:
    def __init__(self, log_path: str = LOG_CSV_PATH) -> None:
        self._lock = threading.Lock()
        self._log_path = log_path
        self._continuous_enabled = DEFAULT_CONTINUOUS
        self._sensitivity_pct = int(DEFAULT_SENSITIVITY_PCT)
        self._motion_threshold = float(FIXED_MOTION_THRESHOLD)
        self._stabilization_delay_sec = sensitivity_to_stabilization_delay(
            self._sensitivity_pct
        )
        self._last_motion = 0.0
        self._mouse_connected = False

        self._status = {
            "code": 0.0,
            "category": "idle",
            "category_label": "Aguardando",
            "recyclable": False,
            "item": "--",
            "reason": "Sistema pronto. Posicione o resíduo sobre o sensor do mouse ou use o botão manual.",
            "latency_ms": 0.0,
            "prompt_tps": 0.0,
            "gen_tps": 0.0,
            "cpu_temp_c": None,
            "ram_used_mb": None,
            "ram_used_pct": None,
            "source": "init",
            "timestamp": "--:--:--",
            "busy": False,
            "continuous_enabled": DEFAULT_CONTINUOUS,
            "sensitivity_pct": self._sensitivity_pct,
            "motion_threshold": self._motion_threshold,
            "stabilization_delay_sec": self._stabilization_delay_sec,
            "last_motion": 0.0,
            "mouse_connected": False,
        }
        self._ensure_log_header()

    def _ensure_log_header(self) -> None:
        os.makedirs(os.path.dirname(self._log_path) or ".", exist_ok=True)
        if not os.path.exists(self._log_path):
            with open(self._log_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(
                    [
                        "timestamp",
                        "source",
                        "sensitivity_pct",
                        "stabilization_delay_sec",
                        "item",
                        "category",
                        "recyclable",
                        "code",
                        "latency_ms",
                        "prompt_tps",
                        "gen_tps",
                        "cpu_temp_c",
                        "ram_used_pct",
                        "reason",
                    ]
                )

    def get_status(self) -> dict:
        with self._lock:
            data = dict(self._status)
            data["continuous_enabled"] = self._continuous_enabled
            data["sensitivity_pct"] = self._sensitivity_pct
            data["motion_threshold"] = self._motion_threshold
            data["stabilization_delay_sec"] = self._stabilization_delay_sec
            data["last_motion"] = self._last_motion
            data["mouse_connected"] = self._mouse_connected
            return data

    def is_busy(self) -> bool:
        with self._lock:
            return bool(self._status.get("busy", False))

    def set_busy(self, busy: bool) -> None:
        with self._lock:
            self._status["busy"] = bool(busy)

    def is_continuous(self) -> bool:
        with self._lock:
            return self._continuous_enabled

    def set_continuous(self, enabled: bool | None = None) -> bool:
        with self._lock:
            if enabled is None:
                self._continuous_enabled = not self._continuous_enabled
            else:
                self._continuous_enabled = bool(enabled)
            self._status["continuous_enabled"] = self._continuous_enabled
            return self._continuous_enabled

    def update_sensitivity(self, sensitivity_pct: float) -> float:
        clamped_int = max(1, min(100, int(round(float(sensitivity_pct)))))
        delay_sec = sensitivity_to_stabilization_delay(clamped_int)
        with self._lock:
            self._sensitivity_pct = clamped_int
            self._stabilization_delay_sec = delay_sec
            self._status["sensitivity_pct"] = clamped_int
            self._status["stabilization_delay_sec"] = delay_sec
        return delay_sec

    def get_motion_threshold(self) -> float:
        with self._lock:
            return self._motion_threshold

    def get_stabilization_delay(self) -> float:
        with self._lock:
            return self._stabilization_delay_sec

    def update_motion(self, value: float) -> None:
        with self._lock:
            self._last_motion = round(float(value), 2)
            self._status["last_motion"] = self._last_motion

    def set_mouse_connected(self, connected: bool) -> None:
        with self._lock:
            self._mouse_connected = bool(connected)
            self._status["mouse_connected"] = self._mouse_connected

    def get_last_code(self) -> float:
        with self._lock:
            code = self._status.get("code", 0.0)
            return float(code if code is not None else 0.0)

    def update_result(self, result: dict) -> dict:
        now_str = datetime.now().strftime("%H:%M:%S")
        iso_ts = datetime.now().isoformat(timespec="seconds")

        with self._lock:
            result["timestamp"] = now_str
            result["busy"] = False
            result["continuous_enabled"] = self._continuous_enabled
            result["sensitivity_pct"] = self._sensitivity_pct
            result["motion_threshold"] = self._motion_threshold
            result["stabilization_delay_sec"] = self._stabilization_delay_sec
            result["last_motion"] = self._last_motion
            result["mouse_connected"] = self._mouse_connected
            self._status.update(result)
            snapshot = dict(self._status)

        try:
            with open(self._log_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(
                    [
                        iso_ts,
                        snapshot.get("source", ""),
                        snapshot.get("sensitivity_pct", 0),
                        snapshot.get("stabilization_delay_sec", 0.0),
                        snapshot.get("item", ""),
                        snapshot.get("category", ""),
                        snapshot.get("recyclable", False),
                        snapshot.get("code", -1.0),
                        snapshot.get("latency_ms", 0.0),
                        snapshot.get("prompt_tps", 0.0),
                        snapshot.get("gen_tps", 0.0),
                        snapshot.get("cpu_temp_c", ""),
                        snapshot.get("ram_used_pct", ""),
                        snapshot.get("reason", ""),
                    ]
                )
        except OSError as exc:
            print(f"[Log-ERR] Falha ao gravar CSV: {exc}", flush=True)

        return snapshot

