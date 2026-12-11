"""Funcoes auxiliares de configuracao, logging CSV/JSON e metricas de sistema."""

import csv
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any, Dict, List, Optional, Tuple

import yaml

CSV_HEADERS = [
    "timestamp",
    "event_type",
    "gas_raw",
    "gas_index",
    "distance_cm",
    "echo_ok",
    "severity",
    "led_state",
    "buzzer_active",
    "guardrail_overrode",
    "used_fallback",
    "latency_sec",
    "tokens_per_sec",
    "report",
]


def resolve_config_path(path: str = "config.yaml") -> Path:
    """Localiza o arquivo config.yaml no diretorio atual ou nos diretorios do projeto."""
    candidate = Path(path)
    if candidate.exists():
        return candidate.resolve()
    here = Path(__file__).resolve().parent
    for parent in (here, here.parent, Path.cwd()):
        alt = parent / candidate.name
        if alt.exists():
            return alt.resolve()
    return candidate


def load_config(path: str = "config.yaml") -> Dict[str, Any]:
    """Carrega parametros do arquivo YAML."""
    resolved = resolve_config_path(path)
    with open(resolved, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def utc_now_iso() -> str:
    """Retorna timestamp ISO-8601 em UTC com precisao de segundos."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def collect_system_resources() -> Dict[str, Any]:
    """Coleta uso de RAM, load average de CPU e temperatura do SoC via sysfs/procfs."""
    ram_total_mb: Optional[float] = None
    ram_used_mb: Optional[float] = None
    ram_pct: Optional[float] = None
    cpu_load_1m: Optional[float] = None
    soc_temp_c: Optional[float] = None

    try:
        meminfo: Dict[str, int] = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0].endswith(":"):
                    meminfo[parts[0][:-1]] = int(parts[1])
        total_kb = meminfo.get("MemTotal")
        avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree"))
        if total_kb and avail_kb is not None and total_kb > 0:
            used_kb = max(0, total_kb - avail_kb)
            ram_total_mb = round(total_kb / 1024.0, 1)
            ram_used_mb = round(used_kb / 1024.0, 1)
            ram_pct = round(100.0 * used_kb / total_kb, 1)
    except OSError:
        pass

    try:
        with open("/proc/loadavg", "r", encoding="utf-8") as f:
            cpu_load_1m = round(float(f.read().split()[0]), 2)
    except (OSError, ValueError, IndexError):
        pass

    try:
        temps: List[float] = []
        for tz in sorted(Path("/sys/class/thermal").glob("thermal_zone*/temp")):
            raw = tz.read_text(encoding="utf-8").strip()
            val = float(raw) / 1000.0
            if 0.0 < val < 140.0:
                temps.append(val)
        if temps:
            soc_temp_c = round(max(temps), 1)
    except (OSError, ValueError):
        pass

    return {
        "ram_used_mb": ram_used_mb,
        "ram_total_mb": ram_total_mb,
        "ram_pct": ram_pct,
        "cpu_load_1m": cpu_load_1m,
        "soc_temp_c": soc_temp_c,
    }


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp_path, path)


def _safe_load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


class DataLogger:
    """Gerencia persistencia em sensor_log.csv, command_history.json e performance_metrics.json."""

    def __init__(
        self,
        config: Dict[str, Any],
        base_dir: Optional[Path] = None,
        max_commands: int = 500,
    ) -> None:
        self.base_dir = Path(base_dir) if base_dir is not None else Path.cwd()
        log_cfg = config.get("logging", {})
        self.csv_path = self._resolve_path(log_cfg.get("csv_path", "data/sensor_log.csv"))
        self.commands_path = self._resolve_path(log_cfg.get("commands_path", "data/command_history.json"))
        self.metrics_path = self._resolve_path(log_cfg.get("metrics_path", "data/performance_metrics.json"))
        self.max_commands = max_commands
        self._lock = threading.Lock()

        for p in (self.csv_path, self.commands_path, self.metrics_path):
            p.parent.mkdir(parents=True, exist_ok=True)

        self._ensure_csv_header()

        loaded_cmds = _safe_load_json(self.commands_path, [])
        self._commands: List[Dict[str, Any]] = loaded_cmds if isinstance(loaded_cmds, list) else []

        loaded_metrics = _safe_load_json(self.metrics_path, {})
        self._metrics: Dict[str, Any] = self._init_metrics_state(loaded_metrics)
        self._persist_metrics_locked()
        if not self.commands_path.exists():
            _atomic_write_json(self.commands_path, self._commands)

    def _resolve_path(self, rel_or_abs: str) -> Path:
        p = Path(rel_or_abs)
        return p if p.is_absolute() else (self.base_dir / p)

    def _ensure_csv_header(self) -> None:
        if not self.csv_path.exists() or self.csv_path.stat().st_size == 0:
            with open(self.csv_path, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(CSV_HEADERS)

    @staticmethod
    def _init_metrics_state(existing: Any) -> Dict[str, Any]:
        base: Dict[str, Any] = {
            "updated_at": utc_now_iso(),
            "total_sensor_polls": 0,
            "total_slm_inferences": 0,
            "valid_json_count": 0,
            "valid_json_rate_pct": 0.0,
            "slm_raw_match_count": 0,
            "slm_raw_accuracy_pct": 0.0,
            "slm_tools_match_count": 0,
            "slm_tools_accuracy_pct": 0.0,
            "guardrail_overrides_count": 0,
            "fallback_count": 0,
            "mean_latency_sec": 0.0,
            "min_latency_sec": 0.0,
            "max_latency_sec": 0.0,
            "mean_prefill_tok_per_sec": 0.0,
            "mean_gen_tok_per_sec": 0.0,
            "latencies_sec": [],
            "prefill_tps_list": [],
            "gen_tps_list": [],
            "system_resources": collect_system_resources(),
            "recent_inferences": [],
        }
        if isinstance(existing, dict):
            for k in base:
                if k in existing and type(existing[k]) is type(base[k]):
                    base[k] = existing[k]
        return base

    def _append_csv_locked(self, row: List[Any]) -> None:
        self._ensure_csv_header()
        with open(self.csv_path, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(row)

    def _recompute_rates_locked(self) -> None:
        n = self._metrics["total_slm_inferences"]
        if n > 0:
            self._metrics["valid_json_rate_pct"] = round(100.0 * self._metrics["valid_json_count"] / n, 1)
            self._metrics["slm_raw_accuracy_pct"] = round(100.0 * self._metrics["slm_raw_match_count"] / n, 1)
            self._metrics["slm_tools_accuracy_pct"] = round(100.0 * self._metrics["slm_tools_match_count"] / n, 1)
        lats = [float(x) for x in self._metrics["latencies_sec"] if float(x) >= 0]
        if lats:
            self._metrics["mean_latency_sec"] = round(mean(lats), 3)
            self._metrics["min_latency_sec"] = round(min(lats), 3)
            self._metrics["max_latency_sec"] = round(max(lats), 3)
        prefills = [float(x) for x in self._metrics["prefill_tps_list"] if float(x) > 0]
        gens = [float(x) for x in self._metrics["gen_tps_list"] if float(x) > 0]
        if prefills:
            self._metrics["mean_prefill_tok_per_sec"] = round(mean(prefills), 2)
        if gens:
            self._metrics["mean_gen_tok_per_sec"] = round(mean(gens), 2)

    def _persist_metrics_locked(self) -> None:
        self._metrics["updated_at"] = utc_now_iso()
        self._metrics["system_resources"] = collect_system_resources()
        self._recompute_rates_locked()
        _atomic_write_json(self.metrics_path, self._metrics)

    def log_sensor_poll(
        self,
        telemetry: Dict[str, Any],
        severity: str,
        led_state: str,
        buzzer_active: bool,
        write_csv: bool = True,
        refresh_metrics: bool = False,
        event_type: str = "telemetry_poll",
    ) -> None:
        """Registra leitura fisica periodica no CSV e atualiza contador de polls."""
        with self._lock:
            self._metrics["total_sensor_polls"] += 1
            if write_csv:
                self._append_csv_locked([
                    utc_now_iso(),
                    event_type,
                    telemetry.get("gas_raw"),
                    telemetry.get("gas_index", telemetry.get("gas_ppm")),
                    telemetry.get("distance_cm"),
                    telemetry.get("echo_ok"),
                    severity,
                    led_state,
                    buzzer_active,
                    "",
                    "",
                    "",
                    "",
                    "",
                ])
            if refresh_metrics:
                self._persist_metrics_locked()

    def log_command(
        self,
        source: str,
        command: str,
        arguments: Any,
        result_ok: bool,
        telemetry: Optional[Dict[str, Any]] = None,
        severity: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Persiste comando enviado a atuadores em command_history.json."""
        tel = telemetry or {}
        entry = {
            "timestamp": utc_now_iso(),
            "source": source,
            "command": command,
            "arguments": arguments,
            "result_ok": bool(result_ok),
            "gas_index": tel.get("gas_index", tel.get("gas_ppm")),
            "distance_cm": tel.get("distance_cm"),
            "severity": severity,
        }
        with self._lock:
            self._commands.append(entry)
            if len(self._commands) > self.max_commands:
                self._commands = self._commands[-self.max_commands:]
            _atomic_write_json(self.commands_path, self._commands)
        return entry

    def log_inference(
        self,
        event_type: str,
        telemetry: Dict[str, Any],
        assessment: Dict[str, Any],
        metrics: Dict[str, Any],
        operator_query: str = "",
    ) -> None:
        """Persiste resultado de inferencia SLM no CSV e atualiza performance_metrics.json."""
        with self._lock:
            self._append_csv_locked([
                utc_now_iso(),
                event_type,
                telemetry.get("gas_raw"),
                telemetry.get("gas_index", telemetry.get("gas_ppm")),
                telemetry.get("distance_cm"),
                telemetry.get("echo_ok"),
                assessment.get("severity"),
                assessment.get("led_state"),
                assessment.get("buzzer_active"),
                metrics.get("guardrail_overrode"),
                metrics.get("used_fallback"),
                metrics.get("latency_sec"),
                metrics.get("tokens_per_sec"),
                assessment.get("report"),
            ])

            used_fallback = bool(metrics.get("used_fallback", False))
            self._metrics["total_slm_inferences"] += 1
            if not used_fallback:
                self._metrics["valid_json_count"] += 1
            else:
                self._metrics["fallback_count"] += 1

            if metrics.get("slm_raw_matched"):
                self._metrics["slm_raw_match_count"] += 1
            if metrics.get("slm_tools_matched"):
                self._metrics["slm_tools_match_count"] += 1
            if metrics.get("guardrail_overrode"):
                self._metrics["guardrail_overrides_count"] += 1

            lat = metrics.get("latency_sec")
            if isinstance(lat, (int, float)) and lat >= 0:
                self._metrics["latencies_sec"].append(round(float(lat), 3))
            ptps = metrics.get("prefill_tok_per_sec")
            if isinstance(ptps, (int, float)) and ptps > 0:
                self._metrics["prefill_tps_list"].append(round(float(ptps), 2))
            gtps = metrics.get("gen_tok_per_sec")
            if isinstance(gtps, (int, float)) and gtps > 0:
                self._metrics["gen_tps_list"].append(round(float(gtps), 2))

            self._metrics["recent_inferences"].append({
                "timestamp": utc_now_iso(),
                "event_type": event_type,
                "operator_query": operator_query,
                "gas_index": telemetry.get("gas_index", telemetry.get("gas_ppm")),
                "distance_cm": telemetry.get("distance_cm"),
                "severity": assessment.get("severity"),
                "led_state": assessment.get("led_state"),
                "buzzer_active": assessment.get("buzzer_active"),
                "latency_sec": lat,
                "tokens_per_sec": metrics.get("tokens_per_sec"),
                "guardrail_overrode": metrics.get("guardrail_overrode"),
                "used_fallback": used_fallback,
                "endpoint_used": metrics.get("endpoint_used"),
                "report": assessment.get("report"),
            })
            self._metrics["recent_inferences"] = self._metrics["recent_inferences"][-30:]
            self._persist_metrics_locked()

    def get_metrics_snapshot(self) -> Dict[str, Any]:
        """Retorna copia resumida das metricas para exibicao em API/CLI."""
        with self._lock:
            snap = dict(self._metrics)
            snap["system_resources"] = collect_system_resources()
            snap.pop("latencies_sec", None)
            snap.pop("prefill_tps_list", None)
            snap.pop("gen_tps_list", None)
            return snap

    def get_recent_commands(self, limit: int = 15) -> List[Dict[str, Any]]:
        """Retorna os ultimos comandos registrados."""
        with self._lock:
            return list(self._commands[-limit:])
