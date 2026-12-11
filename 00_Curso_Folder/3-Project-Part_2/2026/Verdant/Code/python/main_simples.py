"""Verdant — laço de controle MÍNIMO (entrypoint alternativo).

Este arquivo é o "modo simples" do projeto: 5 módulos do núcleo, nenhuma
extensão. Substitui o main.py completo quando você quer o menor número de peças
possível em execução — por exemplo, para testar a placa ou gravar o vídeo.

    cp python/main.py python/main_full.py.bak
    cp python/main_simples.py python/main.py
    arduino-app-cli app start ~/ArduinoApps/verdant_greenhouse

E para voltar ao completo:

    cp python/main_full.py.bak python/main.py

O que ele faz, em ordem, a cada amostra de telemetria:

  1. deriva o clima (VPD, orvalho, fusão dos sensores, validação cruzada)
  2. quando é hora de decidir, monta o prompt curto e chama o llama-server
  3. valida o JSON; se falhar, pede UM reparo; se falhar de novo, usa a política
  4. passa o comando pelo sanitize (orçamento de água, limites, inibição por falha)
  5. envia 8 inteiros ao MCU e grava a linha no CSV

Sem dashboard, sem RAG, sem function calling, sem métricas de host. Se o modelo
cair, o laço continua com a política determinística; se o MPU cair, o MCU assume.
"""

from __future__ import annotations

import csv
import os
import sys
import tempfile
import time

try:  # runtime do App Lab
    from arduino.app_utils import App, Bridge  # type: ignore

    RUNTIME = True
except Exception:  # noqa: BLE001 - permite rodar/testar fora da placa
    App = None  # type: ignore
    Bridge = None  # type: ignore
    RUNTIME = False

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from agronomy import assess_climate, derive_climate  # noqa: E402
from decision import extract_json, validate_decision  # noqa: E402
from inference import InferenceError, LlamaClient  # noqa: E402
from policy import PumpBudget, ThresholdPolicy, command_args, reconcile_diagnosis, sanitize  # noqa: E402
from prompts import (  # noqa: E402
    RESPONSE_FORMAT_JSON,
    RESPONSE_FORMAT_SCHEMA,
    build_decision_messages,
    response_format_for,
    build_repair_messages,
)
from utils import event_to_dict, telemetry_to_dict, config_get, from_json, get_logger, iso_now, load_config, setup_logging  # noqa: E402

LOG = get_logger("simples")

CSV_FIELDS = ["ts", "temp_c", "rh_pct", "vpd_kpa", "pressure_hpa", "pump_min", "fan_pct", "light_pct", "source", "advice"]


class SimpleLoop:
    """Laço de controle de uma thread: telemetria -> decisão -> atuador -> CSV."""

    def __init__(self, config, client, apply_command, set_thinking, csv_path):
        self.config = config
        self.client = client
        self.apply_command = apply_command
        self.set_thinking = set_thinking
        self.csv_path = csv_path

        control = config.get("control", {}) or {}
        self.period_s = float(control.get("decision_period_s", 60))
        self.min_interval_s = float(control.get("min_decision_interval_s", 20))
        self.guard = control.get("guard", {}) or {}
        self.stale_s = float(self.guard.get("stale_sensor_s", 15))
        self.profile = dict((config.get("plants", {}) or {}).get(str(control.get("active_plant", "tomato")), {}))
        self.profile.setdefault("label", str(control.get("active_plant", "tomato")))

        pump = config_get(config, "actuators.pump", {}) or {}
        self.budget = PumpBudget(float(pump.get("max_minutes_per_hour", 20)))
        self.policy = ThresholdPolicy(config.get("safety", {}) or {}, config.get("actuators", {}) or {}, self.budget)

        self.observation = {}
        self.obs_monotonic = 0.0
        self.climate_dict = {}
        self.assessment = {}
        self.last_decision = 0.0
        self.last_command = None
        self.commands = 0
        self.fallbacks = 0
        self.invalid = 0
        self._csv_ready = self._ensure_csv()

    # -- infraestrutura ---------------------------------------------------
    def _ensure_csv(self) -> bool:
        """Garante o CSV, desviando para /tmp se o caminho não for gravável.

        O App Lab roda este Python num container e a pasta do app pode ser
        somente-leitura; sem o desvio o sistema perde o log em silêncio, que é
        pior do que gravar fora do lugar.
        """
        if self._write_header():
            return True
        fallback = os.path.join(tempfile.gettempdir(), "verdant_telemetry.csv")
        if fallback != self.csv_path:
            LOG.warning("CSV em %s não é gravável; usando %s", self.csv_path, fallback)
            self.csv_path = fallback
            if self._write_header():
                return True
        LOG.error("sem CSV: nenhum caminho gravável para o log de telemetria")
        return False

    def _write_header(self) -> bool:
        try:
            with open(self.csv_path, "w", newline="", encoding="utf-8") as handle:
                csv.DictWriter(handle, fieldnames=CSV_FIELDS).writeheader()
            return True
        except OSError as exc:
            LOG.debug("cabeçalho do CSV falhou em %s: %s", self.csv_path, exc)
            return False

    def _log_csv(self, row: dict) -> None:
        if not self._csv_ready:
            return
        try:
            with open(self.csv_path, "a", newline="", encoding="utf-8") as handle:
                csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore").writerow(row)
        except OSError as exc:
            LOG.error("falha ao escrever o CSV: %s", exc)

    # -- entrada ----------------------------------------------------------
    def on_telemetry(self, payload) -> None:
        """Chamado pelo Bridge quando o MCU publica uma amostra ou um evento."""
        data = payload if isinstance(payload, dict) else from_json(payload)
        if not isinstance(data, dict):
            LOG.warning("telemetria invalida descartada")
            return
        if data.get("event"):
            LOG.info("evento do MCU: %s", data["event"])
            if data["event"] == "advice_request":
                self.last_decision = 0.0  # força a próxima decisão
            return
        self.observation = data
        self.obs_monotonic = time.monotonic()
        climate = derive_climate(data, None, self.guard)
        self.climate_dict = climate.to_dict()
        self.assessment = assess_climate(climate, self.profile)

    # -- decisão ----------------------------------------------------------
    def _ask_model(self):
        """Uma tentativa + um reparo. Devolve (comando, fonte) ou levanta erro."""
        messages = build_decision_messages(self.climate_dict, self.assessment, self.profile, {})
        issues = self.climate_dict.get("issues") or []
        allow_fault = any(i.get("severity") == "critical" for i in issues if isinstance(i, dict))
        try:
            answer = self.client.complete(
                messages, max_tokens=140, response_format=response_format_for(allow_fault)
            )
        except InferenceError as exc:
            if exc.status and 400 <= exc.status < 500:
                # build sem suporte a json_schema: cai para json_object
                answer = self.client.complete(messages, max_tokens=220, response_format=RESPONSE_FORMAT_JSON)
            else:
                raise

        command, errors = validate_decision(
            extract_json(answer.content), self.profile, self.config, self.climate_dict
        )
        if not errors:
            return command
        self.invalid += 1
        LOG.warning("JSON invalido (%s); pedindo reparo", errors[:3])
        repaired = self.client.complete(
            build_repair_messages(messages, answer.content, errors), max_tokens=160, response_format=RESPONSE_FORMAT_JSON
        )
        command, errors = validate_decision(
            extract_json(repaired.content), self.profile, self.config, self.climate_dict
        )
        if errors:
            raise InferenceError(f"resposta invalida apos reparo: {errors[:3]}")
        return command

    def decide(self, trigger: str = "periodic") -> dict:
        """Executa um ciclo completo e devolve o registro do que foi feito."""
        if not self.climate_dict:
            raise RuntimeError("sem telemetria")

        self.set_thinking(True)
        started = time.monotonic()
        try:
            command = self._ask_model()
            source = "llm"
        except (InferenceError, RuntimeError) as exc:
            LOG.warning("modelo indisponivel (%s); politica deterministica assume", exc)
            command = self.policy.evaluate(self.climate_dict, self.assessment)
            source = "fallback"
            self.fallbacks += 1
        finally:
            self.set_thinking(False)

        command = sanitize(command, self.climate_dict, self.config, self.budget)
        command = reconcile_diagnosis(command, self.assessment, self.climate_dict)
        if command.pump_on and command.pump_minutes:
            self.budget.record(command.pump_minutes)
        # Sete inteiros posicionais: o Bridge não desempacota std::string.
        payload = command.to_args()
        try:
            self.apply_command(payload)
        except Exception as exc:  # noqa: BLE001 - Bridge pode estar reiniciando
            LOG.error("falha ao enviar comando ao MCU: %s", exc)

        elapsed_ms = (time.monotonic() - started) * 1000
        self.last_command = command
        self.last_decision = time.monotonic()
        self.commands += 1

        record = {
            "ts": iso_now(),
            "temp_c": self.climate_dict.get("temp_c"),
            "rh_pct": self.climate_dict.get("rh_pct"),
            "vpd_kpa": self.climate_dict.get("vpd_kpa"),
            "pressure_hpa": self.climate_dict.get("pressure_hpa"),
            "pump_min": command.pump_minutes,
            "fan_pct": command.fan_pct,
            "light_pct": command.light_pct,
            "source": source,
            "advice": command.reason[:120],
        }
        self._log_csv(record)
        LOG.info(
            "decisao[%s/%s] %s %s bomba=%smin fan=%s%% luz=%s%% (%.1fs)",
            trigger, source, command.diagnosis, command.severity,
            command.pump_minutes, command.fan_pct, command.light_pct, elapsed_ms / 1000,
        )
        return record

    # -- laço -------------------------------------------------------------
    def tick(self) -> None:
        if not self.observation:
            return
        if time.monotonic() - self.obs_monotonic > self.stale_s:
            return  # sem dado novo: o MCU cuida de si
        since = time.monotonic() - self.last_decision
        if self.last_command is not None and since < self.min_interval_s:
            return
        if self.last_command is None or since >= self.period_s or self.assessment.get("severity") == "alert":
            try:
                self.decide("alerta" if self.assessment.get("severity") == "alert" else "periodico")
            except Exception as exc:  # noqa: BLE001 - o laço não pode morrer
                LOG.exception("ciclo falhou: %s", exc)


def build() -> SimpleLoop:
    config = load_config(os.path.join(BASE_DIR, "config.yaml"))
    setup_logging(str(config_get(config, "app.log_level", "INFO")))
    LOG.info("Verdant modo simples (runtime=%s)", RUNTIME)

    client = LlamaClient(config.get("llm", {}) or {})
    # Descobre o endpoint do llama-server (container != host no App Lab).
    url = client.ensure_reachable()
    health = client.health()
    LOG.info(
        "llama-server: %s em %s", "ok" if health.get("ok") else f"indisponivel ({health.get('status')})", url
    )

    def apply_command(payload: tuple) -> None:
        if RUNTIME:
            Bridge.call("apply_command", *payload)  # type: ignore[union-attr]

    def set_thinking(active: bool) -> None:
        if RUNTIME:
            Bridge.call("thinking", 1 if active else 0)  # type: ignore[union-attr]

    return SimpleLoop(
        config,
        client,
        apply_command,
        set_thinking,
        config_get(config, "storage.telemetry_csv", os.path.join(BASE_DIR, "data", "telemetry.csv")),
    )


def main() -> int:
    loop = build()
    if not RUNTIME:
        print("Runtime do App Lab nao encontrado: rode este arquivo pelo App Lab.")
        return 1

    # MCU -> MPU: 8 floats de telemetria e 1 inteiro de evento (ver bridge_proto).
    # Assinatura explícita: o Bridge inspeciona a aridade do provedor.
    frames = {"count": 0}

    def on_telemetry(t_aht, rh_aht, t_bmp, p_hpa, t_dht, rh_dht, mode, fault) -> None:
        # As 3 primeiras amostras vão para o log cruas: sem isso, "sensor_fault"
        # não diz se o problema é fiação, endereço I2C ou mapeamento do Bridge.
        frames["count"] += 1
        if frames["count"] <= 3:
            # t_dht/rh_dht carregam o diagnóstico do barramento I2C quando o
            # DHT22 está desligado: (dispositivos encontrados, primeiro endereço).
            LOG.info(
                "telemetria bruta #%d: t_aht=%s rh_aht=%s t_bmp=%s p_hpa=%s "
                "i2c_dispositivos=%s i2c_primeiro_endereco=%s mode=%s fault=%s",
                frames["count"], t_aht, rh_aht, t_bmp, p_hpa, t_dht, rh_dht, mode, fault,
            )
        loop.on_telemetry(
            telemetry_to_dict([t_aht, rh_aht, t_bmp, p_hpa, t_dht, rh_dht, mode, fault])
        )

    def on_event(code) -> None:
        loop.on_telemetry(event_to_dict(code))

    Bridge.provide("telemetry", on_telemetry)  # type: ignore[union-attr]
    Bridge.provide("event", on_event)  # type: ignore[union-attr]

    def user_loop() -> None:
        loop.tick()
        time.sleep(0.5)

    print("[verdant] modo simples iniciado; decisoes em data/telemetry.csv")
    App.run(user_loop=user_loop)  # type: ignore[union-attr]
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
