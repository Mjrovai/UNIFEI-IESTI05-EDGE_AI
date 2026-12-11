"""Interface de hardware com o STM32 via Bridge RPC (ou proxy HTTP opcional)."""

import json
import math
import os
import threading
from typing import Any, Dict, Optional

import requests

try:
    from arduino.app_utils import Bridge  # type: ignore
except ImportError:  # Execucao fora do container Arduino UNO Q (ex.: testes locais)
    Bridge = None  # type: ignore

VALID_LED_STATES = frozenset({"normal", "warning", "critical", "off"})


def _safe_int(value: Any, minimum: int, maximum: int) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        iv = int(value)
    except (TypeError, ValueError):
        return None
    return iv if minimum <= iv <= maximum else None


def _safe_float(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        fv = float(value)
    except (TypeError, ValueError):
        return None
    return fv if math.isfinite(fv) else None


class HardwareInterface:
    """Abstrai leitura de sensores e acionamento de atuadores no MCU STM32U585."""

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        hw_cfg = config.get("hardware", {})
        self.bridge_http_url: Optional[str] = (
            os.environ.get("UNO_BRIDGE_URL") or hw_cfg.get("bridge_http_url")
        )
        if self.bridge_http_url:
            self.bridge_http_url = str(self.bridge_http_url).rstrip("/")
        self.rpc_timeout_sec: float = float(hw_cfg.get("rpc_timeout_sec", 4.0))
        self._rpc_lock = threading.Lock()
        self.last_telemetry: Dict[str, Any] = self._degraded_telemetry("Nao inicializado")
        self.last_diag: Dict[str, Any] = {"rpc_ok": False, "rpc_error": "Nao inicializado"}

    @staticmethod
    def _degraded_telemetry(error: str) -> Dict[str, Any]:
        return {
            "gas_raw": None,
            "gas_index": None,
            "distance_cm": -1.0,
            "echo_ok": False,
            "led_state": "normal",
            "buzzer_active": False,
            "uptime_ms": 0,
            "rpc_ok": False,
            "rpc_error": error,
        }

    def _call_rpc(self, method: str, *args: Any) -> Any:
        if Bridge is None:
            raise RuntimeError("Bridge RPC indisponivel neste ambiente")
        with self._rpc_lock:
            return Bridge.call(method, *args)

    def _http_json(self, method: str, path: str) -> Dict[str, Any]:
        if not self.bridge_http_url:
            raise RuntimeError("bridge_http_url nao configurado")
        resp = requests.request(
            method,
            f"{self.bridge_http_url}{path}",
            timeout=self.rpc_timeout_sec,
        )
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict):
            raise ValueError(f"Resposta HTTP inesperada em {path}: {type(data).__name__}")
        return data

    @staticmethod
    def _parse_payload(raw: Any) -> Dict[str, Any]:
        if isinstance(raw, dict):
            return dict(raw)
        text = str(raw).strip()
        if not text:
            raise ValueError("Resposta RPC vazia")
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError(f"JSON RPC nao e objeto: {type(parsed).__name__}")
        return parsed

    @classmethod
    def normalize_telemetry(cls, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Valida e normaliza campos vindos do firmware STM32."""
        gas_raw = _safe_int(payload.get("gas_raw"), 0, 1023)
        raw_index = payload.get("gas_index", payload.get("gas_ppm"))
        gas_index = _safe_int(raw_index, 0, 1023)
        if gas_index is None and gas_raw is not None:
            gas_index = min(1023, (gas_raw * 132) // 100)

        dist_val = _safe_float(payload.get("distance_cm"))
        raw_echo_ok = payload.get("echo_ok") is True
        echo_ok = bool(raw_echo_ok and dist_val is not None and 1.5 <= dist_val <= 400.0)
        distance_cm = round(dist_val, 1) if (echo_ok and dist_val is not None) else -1.0

        led_raw = str(payload.get("led_state", "normal")).strip().lower()
        led_state = led_raw if led_raw in VALID_LED_STATES else "normal"
        buzzer_active = bool(payload.get("buzzer_active", False))

        try:
            uptime_ms = max(0, int(payload.get("uptime_ms", 0)))
        except (TypeError, ValueError):
            uptime_ms = 0

        if gas_raw is None and gas_index is None:
            return cls._degraded_telemetry("Campos de gas ausentes ou fora da faixa 0-1023")

        return {
            "gas_raw": gas_raw,
            "gas_index": gas_index,
            "distance_cm": distance_cm,
            "echo_ok": echo_ok,
            "led_state": led_state,
            "buzzer_active": buzzer_active,
            "uptime_ms": uptime_ms,
            "rpc_ok": True,
            "rpc_error": None,
        }

    def read_sensors(self) -> Dict[str, Any]:
        """Retorna telemetria atual validada dos sensores (gas e proximidade)."""
        try:
            if Bridge is not None:
                raw = self._call_rpc("get_telemetry")
                payload = self._parse_payload(raw)
            elif self.bridge_http_url:
                payload = self._http_json("GET", "/api/telemetry")
            else:
                raise RuntimeError("Sem Bridge RPC ou bridge_http_url configurado")
            normalized = self.normalize_telemetry(payload)
            self.last_telemetry = normalized
            return dict(normalized)
        except Exception as exc:
            degraded = self._degraded_telemetry(str(exc))
            self.last_telemetry = degraded
            return dict(degraded)

    def read_diagnostics(self) -> Dict[str, Any]:
        """Retorna diagnostico eletrico de D7 (HC-SR04) e A0 (MQ-2) sem propagar erro."""
        try:
            if Bridge is not None:
                raw = self._call_rpc("get_diag")
                payload = self._parse_payload(raw)
            elif self.bridge_http_url:
                payload = self._http_json("GET", "/api/diag")
            else:
                raise RuntimeError("Sem Bridge RPC ou bridge_http_url configurado")
            payload["rpc_ok"] = True
            payload["rpc_error"] = None
            self.last_diag = payload
            return dict(payload)
        except Exception as exc:
            degraded = {"rpc_ok": False, "rpc_error": str(exc)}
            self.last_diag = degraded
            return dict(degraded)

    def set_led_state(self, state: str) -> bool:
        """Define o estado visual dos LEDs (normal, warning, critical ou off)."""
        norm_state = str(state).strip().lower()
        if norm_state not in VALID_LED_STATES:
            return False
        try:
            if Bridge is not None:
                res = str(self._call_rpc("set_led_state", norm_state)).strip().lower()
                return res in ("ok", norm_state, "true", "1")
            if self.bridge_http_url:
                data = self._http_json("POST", f"/api/led/{norm_state}")
                return bool(data.get("ok", False))
            return False
        except Exception:
            return False

    def set_led(self, state: str) -> bool:
        """Alias de conveniencia para set_led_state."""
        return self.set_led_state(state)

    def set_buzzer(self, active: bool) -> bool:
        """Liga (True) ou desliga (False) o buzzer passivo bitonal no STM32."""
        target = bool(active)
        try:
            if Bridge is not None:
                res = str(self._call_rpc("set_buzzer", target)).strip().lower()
                expected = "on" if target else "off"
                return res in (expected, "ok", "true", "1")
            if self.bridge_http_url:
                mode = "on" if target else "off"
                data = self._http_json("POST", f"/api/buzzer/{mode}")
                return bool(data.get("ok", False))
            return False
        except Exception:
            return False
