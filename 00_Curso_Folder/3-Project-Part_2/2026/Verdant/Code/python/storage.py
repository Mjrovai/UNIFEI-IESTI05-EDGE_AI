"""Persistence: telemetry CSV, decisions and metrics JSONL, plus in-memory history.

Design notes
------------
* CSV for telemetry: human-inspectable, opens in any spreadsheet, and cheap to
  append on the MPU (no database process competing for the 4 GB of RAM).
* JSONL for decisions and metrics: one self-describing record per line, so a
  crash truncates at most the last line and ``jq``/``pandas`` read it directly.
* All writes go through a lock because the web server thread and the control
  loop thread both touch these files.
"""

from __future__ import annotations

import csv
import json
import os
import tempfile
import threading
import time
from collections import deque
from typing import Any, Iterable

from utils import ensure_dir, get_logger, iso_now, is_finite, round_or_none

LOGGER = get_logger("storage")

TELEMETRY_FIELDS = [
    "ts",
    "temp_c",
    "rh_pct",
    "vpd_kpa",
    "pressure_hpa",
    "pressure_trend",
    "dew_point_c",
    "t_aht",
    "rh_aht",
    "t_bmp",
    "p_hpa",
    "t_dht",
    "rh_dht",
    "pump_on",
    "pump_minutes",
    "fan_pct",
    "light_pct",
    "severity",
    "issues",
]


class Storage:
    """Owns every file the App writes, and the rolling history for the dashboard."""

    def __init__(self, config: dict[str, Any], history_points: int = 240):
        self.config = config or {}
        data_dir = str(self.config.get("data_dir", "data"))
        ensure_dir(data_dir)
        for key in ("telemetry_csv", "decisions_jsonl", "metrics_jsonl"):
            path = str(self.config.get(key, ""))
            if path:
                ensure_dir(os.path.dirname(path) or ".")
        self.telemetry_path = str(self.config.get("telemetry_csv", os.path.join(data_dir, "telemetry.csv")))
        self.decisions_path = str(self.config.get("decisions_jsonl", os.path.join(data_dir, "decisions.jsonl")))
        self.metrics_path = str(self.config.get("metrics_jsonl", os.path.join(data_dir, "metrics.jsonl")))
        self.max_rows = int(self.config.get("max_telemetry_rows", 20000))
        self._lock = threading.Lock()
        self._rows = 0
        self.history: deque[dict[str, Any]] = deque(maxlen=max(10, int(history_points)))
        self._decisions: deque[dict[str, Any]] = deque(maxlen=100)
        self._ensure_header()

    # -- telemetry -------------------------------------------------------
    def _ensure_header(self) -> None:
        if os.path.exists(self.telemetry_path):
            try:
                with open(self.telemetry_path, "r", encoding="utf-8") as handle:
                    self._rows = max(0, sum(1 for _ in handle) - 1)
                return
            except OSError:
                # Existe mas não é um CSV legível (diretório, permissão, dono
                # errado): cai no fluxo de criação/desvio abaixo.
                LOGGER.warning("CSV existente ilegível em %s; tentando recriar", self.telemetry_path)
        if self._write_header():
            return
        # O caminho configurado não é gravável (caso real: o App Lab roda o
        # Python num container e a pasta do app pode ser somente-leitura).
        # Em vez de perder o log, cai para o diretório temporário.
        fallback = os.path.join(tempfile.gettempdir(), "verdant_telemetry.csv")
        if fallback != self.telemetry_path:
            LOGGER.warning("CSV em %s não é gravável; usando %s", self.telemetry_path, fallback)
            self.telemetry_path = fallback
            ensure_dir(os.path.dirname(fallback) or ".")
            if not self._write_header():
                LOGGER.error("também não consegui escrever em %s; seguindo sem CSV", fallback)

    def _write_header(self) -> bool:
        try:
            with open(self.telemetry_path, "w", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerow(TELEMETRY_FIELDS)
            return True
        except OSError as exc:
            LOGGER.error("cannot create telemetry file %s: %s", self.telemetry_path, exc)
            return False

    def log_telemetry(
        self,
        observation: dict[str, Any],
        climate: dict[str, Any],
        command: dict[str, Any] | None = None,
        ts: str | None = None,
    ) -> dict[str, Any]:
        """Append one row, returning the flat record also kept in memory."""
        command = command or {}
        issues = ",".join(str(i.get("code")) for i in climate.get("issues", [])) if climate.get("issues") else ""
        record = {
            "ts": ts or iso_now(),
            "epoch": round(time.time(), 3),
            "temp_c": round_or_none(climate.get("temp_c"), 2),
            "rh_pct": round_or_none(climate.get("rh_pct"), 1),
            "vpd_kpa": round_or_none(climate.get("vpd_kpa"), 3),
            "pressure_hpa": round_or_none(climate.get("pressure_hpa"), 1),
            "pressure_trend": climate.get("pressure_trend", "unknown"),
            "dew_point_c": round_or_none(climate.get("dew_point_c"), 2),
            "t_aht": round_or_none(observation.get("t_aht"), 2),
            "rh_aht": round_or_none(observation.get("rh_aht"), 1),
            "t_bmp": round_or_none(observation.get("t_bmp"), 2),
            "p_hpa": round_or_none(observation.get("p_hpa"), 1),
            "t_dht": round_or_none(observation.get("t_dht"), 2),
            "rh_dht": round_or_none(observation.get("rh_dht"), 1),
            "pump_on": 1 if command.get("pump_on") else 0,
            "pump_minutes": int(command.get("pump_minutes") or 0),
            "fan_pct": int(command.get("fan_pct") or 0),
            "light_pct": int(command.get("light_pct") or 0),
            "severity": command.get("severity", "ok"),
            "issues": issues,
        }
        with self._lock:
            try:
                with open(self.telemetry_path, "a", newline="", encoding="utf-8") as handle:
                    writer = csv.DictWriter(handle, fieldnames=TELEMETRY_FIELDS, extrasaction="ignore")
                    writer.writerow({key: record.get(key, "") for key in TELEMETRY_FIELDS})
                self._rows += 1
                if self.max_rows and self._rows > self.max_rows:
                    self._rotate()
            except OSError as exc:
                LOGGER.error("telemetry write failed: %s", exc)
            self.history.append(
                {
                    "t": record["epoch"],
                    "temp": record["temp_c"],
                    "rh": record["rh_pct"],
                    "vpd": record["vpd_kpa"],
                    "p": record["pressure_hpa"],
                }
            )
        return record

    def _rotate(self) -> None:
        """Move the CSV aside when it grows past ``max_telemetry_rows``."""
        try:
            backup = f"{self.telemetry_path}.1"
            if os.path.exists(backup):
                os.remove(backup)
            os.replace(self.telemetry_path, backup)
            self._ensure_header()
            self._rows = 1
            LOGGER.info("telemetry rotated to %s", backup)
        except OSError as exc:
            LOGGER.error("telemetry rotation failed: %s", exc)

    # -- decisions and metrics -------------------------------------------
    def _append_jsonl(self, path: str, payload: dict[str, Any]) -> None:
        with self._lock:
            try:
                with open(path, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
            except OSError as exc:
                LOGGER.error("write failed for %s: %s", path, exc)

    def log_decision(self, payload: dict[str, Any]) -> None:
        """Persist one decision (command, source, validation errors, metrics)."""
        record = {**payload, "ts": payload.get("ts") or iso_now()}
        self._append_jsonl(self.decisions_path, record)
        with self._lock:
            self._decisions.append(record)

    def log_metrics(self, payload: dict[str, Any]) -> None:
        self._append_jsonl(self.metrics_path, {**payload, "ts": payload.get("ts") or iso_now()})

    def recent_decisions(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._decisions)[-limit:][::-1]

    def history_points(self, limit: int = 240) -> list[dict[str, Any]]:
        with self._lock:
            return list(self.history)[-limit:]

    def file_summary(self) -> dict[str, Any]:
        """Sizes and row counts, shown on the dashboard diagnostics card."""

        def size_of(path: str) -> int:
            try:
                return os.path.getsize(path)
            except OSError:
                return 0

        return {
            "telemetry_rows": self._rows,
            "telemetry_kb": round(size_of(self.telemetry_path) / 1024, 1),
            "decisions_kb": round(size_of(self.decisions_path) / 1024, 1),
            "metrics_kb": round(size_of(self.metrics_path) / 1024, 1),
        }


def safe_round(value: Any, digits: int = 2) -> Any:
    """Round floats for JSON output, leaving anything else untouched."""
    return round(value, digits) if is_finite(value) else value


def summarise_history(points: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Min/max/mean per numeric series, used in the report's result tables."""
    series = ("temp", "rh", "vpd", "p")
    out: dict[str, Any] = {}
    data = list(points)
    for key in series:
        values = [p[key] for p in data if is_finite(p.get(key))]
        if values:
            out[key] = {
                "min": round(min(values), 2),
                "max": round(max(values), 2),
                "mean": round(sum(values) / len(values), 2),
                "n": len(values),
            }
    return out
