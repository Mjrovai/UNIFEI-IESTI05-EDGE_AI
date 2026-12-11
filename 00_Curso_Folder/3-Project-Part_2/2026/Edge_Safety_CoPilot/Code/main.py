"""Orquestrador principal do Edge Safety Co-Pilot (Dual-Loop Reativo + FastAPI + CLI)."""

import argparse
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

import requests
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from hardware import VALID_LED_STATES, HardwareInterface
from inference import SLMInferenceClient, evaluate_safety_policy
from utils import DataLogger, collect_system_resources, load_config, resolve_config_path, utc_now_iso

try:
    from arduino.app_utils import App  # type: ignore
except ImportError:
    App = None  # type: ignore


class AskRequest(BaseModel):
    """Payload de pergunta do operador em linguagem natural."""

    query: str


class EvaluateRequest(BaseModel):
    """Payload opcional para avaliacao sob demanda ou cenario controlado."""

    query: str = ""
    telemetry_override: Optional[Dict[str, Any]] = None
    event_type: str = "manual_eval"
    hold_sec: float = 6.0


DASHBOARD_HTML = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Edge Safety Co-Pilot — Arduino UNO Q</title>
<style>
  :root { color-scheme: dark; }
  body { font-family: system-ui, -apple-system, sans-serif; background: #0b1120; color: #e2e8f0; max-width: 1080px; margin: 20px auto; padding: 0 16px 32px; }
  h1 { color: #38bdf8; margin: 0 0 4px; font-size: 24px; }
  .header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 16px; }
  .sub { color: #94a3b8; font-size: 13px; }
  .badges { display: flex; gap: 8px; flex-wrap: wrap; }
  .badge { padding: 5px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; border: 1px solid #334155; background: #1e293b; }
  .b-ok { color: #4ade80; border-color: #166534; background: #052e16; }
  .b-warn { color: #facc15; border-color: #854d0e; background: #422006; }
  .b-crit { color: #f87171; border-color: #991b1b; background: #450a0a; }
  .b-info { color: #38bdf8; border-color: #075985; background: #082f49; }
  .grid3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; }
  .grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 12px; margin-top: 12px; }
  .card { background: #1e293b; border-radius: 10px; padding: 14px 16px; border: 1px solid #334155; }
  .label { color: #94a3b8; font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; }
  .val { font-size: 26px; font-weight: 700; margin: 6px 0 4px; }
  .small { color: #cbd5e1; font-size: 13px; }
  .ok { color: #4ade80; } .warn { color: #facc15; } .crit { color: #f87171; }
  .report-box { background: #0f172a; border-left: 4px solid #38bdf8; padding: 12px; border-radius: 6px; margin-top: 8px; font-size: 15px; line-height: 1.45; }
  .ask-row { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
  input[type=text] { flex: 1; min-width: 220px; background: #0f172a; color: #f8fafc; border: 1px solid #475569; border-radius: 8px; padding: 10px 12px; font-size: 14px; }
  button { border: none; padding: 9px 14px; border-radius: 8px; font-size: 13px; font-weight: 600; cursor: pointer; color: #fff; background: #2563eb; }
  button:disabled { opacity: 0.55; cursor: not-allowed; }
  .btn-green { background: #16a34a; } .btn-yellow { background: #ca8a04; } .btn-red { background: #dc2626; }
  .btn-slate { background: #475569; } .btn-orange { background: #ea580c; }
  .controls { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
  .kv { display: grid; grid-template-columns: repeat(auto-fit, minmax(135px, 1fr)); gap: 8px; margin-top: 8px; }
  .kv-item { background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 8px 10px; }
  .kv-num { font-size: 17px; font-weight: 700; margin-top: 2px; }
  table { width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 12px; }
  th, td { border-bottom: 1px solid #334155; padding: 6px 6px; text-align: left; }
  th { color: #94a3b8; }
  .progress { height: 6px; background: #0f172a; border-radius: 999px; overflow: hidden; margin-top: 8px; display: none; }
  .progress.active { display: block; }
  .progress-bar { height: 100%; width: 45%; background: linear-gradient(90deg, #0284c7, #38bdf8); animation: slide 1.4s infinite ease-in-out; }
  @keyframes slide { 0% { transform: translateX(-100%); } 100% { transform: translateX(260%); } }
</style>
</head>
<body>
  <div class="header">
    <div>
      <h1>Edge Safety Co-Pilot — Arduino UNO Q</h1>
      <div class="sub">Dual-Brain Offline (STM32U585 Zephyr ↔ Bridge RPC ↔ FastAPI + Qwen3.5-0.8B Q4_K_M)</div>
    </div>
    <div class="badges">
      <span class="badge b-ok" id="badge_reactive">REATIVO ATIVO</span>
      <span class="badge b-info" id="badge_slm">SLM PRONTO</span>
    </div>
  </div>

  <div class="grid3">
    <div class="card">
      <div class="label">HC-SR04 Proximidade (D6 / D7)</div>
      <div class="val" id="dist">-- cm</div>
      <div class="small" id="prox_meta">--</div>
    </div>
    <div class="card">
      <div class="label">MQ-2 Gás / Fumaça (A0)</div>
      <div class="val" id="gas">--</div>
      <div class="small" id="gas_meta">--</div>
    </div>
    <div class="card">
      <div class="label">Atuadores &amp; Estado Físico</div>
      <div class="val" id="act">--</div>
      <div class="small" id="act_meta">--</div>
    </div>
  </div>

  <div class="card" style="margin-top:12px">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
      <div class="label">Co-Piloto SLM (Qwen3.5-0.8B Q4_K_M + Function Calling + Guardrail)</div>
      <div class="small" id="slm_timing">--</div>
    </div>
    <div class="progress" id="slm_progress"><div class="progress-bar"></div></div>
    <div class="report-box" id="slm_report">Aguardando primeira avaliação do modelo local...</div>
    <div class="report-box" id="operator_box" style="border-left-color:#4ade80" aria-live="polite">
      <div class="label">Resposta à pergunta do operador</div>
      <div id="operator_question" class="small" style="margin-top:5px"></div>
      <div id="operator_answer" style="white-space:pre-wrap">Envie uma pergunta para obter uma resposta específica.</div>
      <div id="operator_meta" class="small" style="margin-top:5px"></div>
    </div>
    <div class="ask-row">
      <input type="text" id="ask_input" placeholder="Pergunte ao Co-Piloto (ex.: Posso operar sem exaustor agora?)" onkeydown="if(event.key==='Enter') askCopilot();">
      <button id="btn_ask" onclick="askCopilot()">Perguntar ao Co-Piloto</button>
      <button class="btn-slate" id="btn_eval" onclick="evalNow()">Reavaliar Agora</button>
    </div>
  </div>

  <div class="grid2">
    <div class="card">
      <div class="label">Métricas &amp; Recursos da UNO Q</div>
      <div class="kv">
        <div class="kv-item"><div class="label">Polls / Inferências</div><div class="kv-num" id="m_counts">0 / 0</div></div>
        <div class="kv-item"><div class="label">JSON Válido / Sistema</div><div class="kv-num" id="m_json">--</div></div>
        <div class="kv-item"><div class="label">Latência Média</div><div class="kv-num" id="m_lat">--</div></div>
        <div class="kv-item"><div class="label">Throughput Gen</div><div class="kv-num" id="m_tps">--</div></div>
        <div class="kv-item"><div class="label">RAM Linux</div><div class="kv-num" id="m_ram">--</div></div>
        <div class="kv-item"><div class="label">CPU Load / SoC °C</div><div class="kv-num" id="m_cpu">--</div></div>
      </div>
    </div>
    <div class="card">
      <div class="label">Diagnóstico Elétrico (D7 / A0)</div>
      <div class="small" id="diag_line" style="margin-top:6px">--</div>
      <p class="small">Atuadores controlados somente pela política reativa. Avaliações simuladas não atuam no hardware.</p>
    </div>
  </div>

  <div class="card" style="margin-top:12px">
    <div class="label">Últimos Comandos Enviados ao MCU (command_history.json)</div>
    <table>
      <thead><tr><th>Hora (UTC)</th><th>Origem</th><th>Comando</th><th>Argumentos</th><th>OK</th></tr></thead>
      <tbody id="cmd_rows"></tbody>
    </table>
  </div>

<script>
async function refreshStatus() {
  try {
    const r = await fetch("/api/status");
    const s = await r.json();
    const t = s.telemetry || {};
    const tags = s.tags || {};
    const diag = s.diag || {};
    const m = s.metrics || {};
    const res = m.system_resources || {};
    const a = s.last_assessment || {};

    const distEl = document.getElementById("dist");
    distEl.textContent = t.echo_ok ? t.distance_cm.toFixed(1) + " cm" : "Sem eco";
    distEl.className = "val " + (tags.proximity_status === "CRITICA" ? "crit" : ((tags.proximity_status === "ZONA_DE_PERIGO" || !t.echo_ok) ? "warn" : "ok"));
    document.getElementById("prox_meta").textContent = "Status: " + (tags.proximity_status || "--") + " | echo_ok: " + t.echo_ok;

    const gasEl = document.getElementById("gas");
    gasEl.textContent = t.gas_index !== null && t.gas_index !== undefined ? (t.gas_index + " / 1023") : "Indisponível";
    gasEl.className = "val " + (tags.gas_status === "CRITICO" ? "crit" : (tags.gas_status === "ELEVADO" ? "warn" : "ok"));
    document.getElementById("gas_meta").textContent = "Status: " + (tags.gas_status || "--") + " | raw A0: " + t.gas_raw;

    const actEl = document.getElementById("act");
    actEl.textContent = String(t.led_state || "--").toUpperCase() + (t.buzzer_active ? " | BUZ ON" : " | BUZ OFF");
    actEl.className = "val " + (t.led_state === "critical" ? "crit" : (t.led_state === "warning" ? "warn" : "ok"));
    document.getElementById("act_meta").textContent = "Uptime MCU: " + (t.uptime_ms || 0) + " ms | RPC: " + (t.rpc_ok ? "OK" : t.rpc_error);

    const bReact = document.getElementById("badge_reactive");
    if (s.manual_override_remaining_sec > 0) {
      bReact.textContent = "TESTE MANUAL (" + s.manual_override_remaining_sec.toFixed(0) + "s)";
      bReact.className = "badge b-warn";
    } else if (s.reactive_mode) {
      bReact.textContent = "REATIVO ATIVO";
      bReact.className = "badge b-ok";
    } else {
      bReact.textContent = "REATIVO PAUSADO";
      bReact.className = "badge b-crit";
    }

    const bSlm = document.getElementById("badge_slm");
    const prog = document.getElementById("slm_progress");
    if (s.slm_busy) {
      bSlm.textContent = "SLM ANALISANDO (" + (s.slm_elapsed_sec || 0).toFixed(0) + "s)...";
      bSlm.className = "badge b-warn";
      prog.className = "progress active";
    } else {
      bSlm.textContent = "SLM PRONTO";
      bSlm.className = "badge b-info";
      prog.className = "progress";
    }

    if (a.report) {
      const lm = s.last_slm_metrics || {};
      const gNote = lm.guardrail_overrode ? " | Guardrail ativo" : "";
      const fNote = lm.used_fallback ? " | Fallback determinístico" : "";
      document.getElementById("slm_report").textContent = "[Avaliação de snapshot, não estado atual] [" + String(a.severity || "").toUpperCase() + "] " + a.report;
      document.getElementById("slm_timing").textContent =
        "Latência: " + (lm.latency_sec || 0) + "s | Gen: " + (lm.tokens_per_sec || 0) + " tok/s" + gNote + fNote;
    }

    document.getElementById("m_counts").textContent = (m.total_sensor_polls || 0) + " / " + (m.total_slm_inferences || 0);
    document.getElementById("m_json").textContent = (m.valid_json_rate_pct || 0) + "% (" + (m.slm_raw_accuracy_pct || 0) + "% SLM)";
    document.getElementById("m_lat").textContent = (m.mean_latency_sec || 0) + " s";
    document.getElementById("m_tps").textContent = (m.mean_gen_tok_per_sec || 0) + " tok/s";
    document.getElementById("m_ram").textContent = res.ram_used_mb ? (res.ram_used_mb + " / " + res.ram_total_mb + " MB") : "--";
    document.getElementById("m_cpu").textContent = (res.cpu_load_1m ?? "--") + " / " + (res.soc_temp_c ?? "--") + "°C";

    document.getElementById("diag_line").textContent =
      "echo_err=" + (diag.echo_err || "--") + " | pulse=" + (diag.pulse_us ?? "--") + " us | ok=" + (diag.n_ok ?? "--") +
      " | no_rise=" + (diag.n_no_rise ?? "--") + " | A0=" + (diag.a0_mv ?? "--") + " mV (spread=" + (diag.a0_spread ?? "--") + ")";

    const tbody = document.getElementById("cmd_rows");
    const cmds = (s.recent_commands || []).slice().reverse().slice(0, 8);
    tbody.innerHTML = cmds.map(c =>
      "<tr><td>" + String(c.timestamp || "").slice(11, 19) + "</td><td>" + c.source + "</td><td>" +
      c.command + "</td><td><code>" + JSON.stringify(c.arguments) + "</code></td><td>" +
      (c.result_ok ? "OK" : "ERRO") + "</td></tr>"
    ).join("");
  } catch (e) {
    document.getElementById("slm_timing").textContent = "Erro ao atualizar painel: " + e;
  }
}

async function askCopilot() {
  const inp = document.getElementById("ask_input");
  const q = inp.value.trim();
  const btn = document.getElementById("btn_ask");
  if (!q || btn.disabled) return;
  const answer = document.getElementById("operator_answer");
  const meta = document.getElementById("operator_meta");
  document.getElementById("operator_question").textContent = "Pergunta: " + q;
  answer.textContent = "Consulta enviada. Aguardando o modelo local (pode haver uma avaliação automática em andamento)...";
  meta.textContent = "";
  btn.disabled = true;
  btn.textContent = "Aguardando resposta...";
  try {
    const response = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "HTTP " + response.status);
    if (!data.assessment || !data.assessment.report) throw new Error("Resposta sem parecer");
    answer.textContent = data.assessment.report;
    const m = data.metrics || {};
    meta.textContent = "Snapshot da consulta | " + (m.latency_sec ?? "--") + " s de inferência | " +
      (m.used_fallback ? "Fallback determinístico (modelo não respondeu)" : m.guardrail_overrode ? "Parecer corrigido pelo guardrail" : "Resposta do SLM local");
    if (inp.value.trim() === q) inp.value = "";
    await refreshStatus();
  } catch (e) {
    answer.textContent = "Falha ao consultar: " + e.message;
    meta.textContent = "Tente novamente; o controle reativo continua independente.";
  } finally {
    btn.disabled = false;
    btn.textContent = "Perguntar ao Co-Piloto";
  }
}

async function evalNow() {
  document.getElementById("btn_eval").disabled = true;
  try {
    await fetch("/api/evaluate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: "", event_type: "manual_eval" })
    });
    await refreshStatus();
  } finally {
    document.getElementById("btn_eval").disabled = false;
  }
}

async function setLed(state) { await fetch("/api/led/" + state, { method: "POST" }); await refreshStatus(); }
async function setBuzzer(mode) { await fetch("/api/buzzer/" + mode, { method: "POST" }); await refreshStatus(); }
async function setReactive(mode) { await fetch("/api/reactive/" + mode, { method: "POST" }); await refreshStatus(); }

refreshStatus();
setInterval(refreshStatus, 1000);
</script>
</body>
</html>"""


class EdgeSafetyOrchestrator:
    """Coordena o reflexo fisico continuo (~0.5s), o worker SLM e a persistencia."""

    def __init__(
        self,
        config: Dict[str, Any],
        hw: Optional[HardwareInterface] = None,
        slm: Optional[SLMInferenceClient] = None,
        logger: Optional[DataLogger] = None,
        base_dir: Optional[Path] = None,
    ) -> None:
        self.config = config
        self.hw = hw or HardwareInterface(config)
        self.slm = slm or SLMInferenceClient(config)
        self.logger = logger or DataLogger(config, base_dir=base_dir)

        hw_cfg = config.get("hardware", {})
        self.poll_interval_sec: float = max(0.5, float(hw_cfg.get("poll_interval_sec", 2.0)))
        self.fast_loop_sec: float = float(hw_cfg.get("fast_loop_sec", 0.25))
        self.auto_slm_interval_sec: float = float(config.get("slm", {}).get("auto_eval_interval_sec", 90.0))

        self._state_lock = threading.Lock()
        self._slm_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._slm_wake = threading.Event()
        self._threads: list[threading.Thread] = []

        self.reactive_mode: bool = True
        self.manual_override_until: float = 0.0
        self.telemetry: Dict[str, Any] = dict(self.hw.last_telemetry)
        self.diag: Dict[str, Any] = dict(self.hw.last_diag)
        self.tags: Dict[str, Any] = {
            "gas_status": "INDISPONIVEL",
            "proximity_status": "INDISPONIVEL",
            "combined_risk": False,
        }
        self._applied_led: Optional[str] = None
        self._applied_buzzer: Optional[bool] = None
        self._last_regime: Optional[tuple[str, str, bool]] = None
        self._last_slm_regime: Optional[tuple[str, str, bool]] = None
        self._pending_regime_eval: Optional[tuple[Dict[str, Any], str, tuple[str, str, bool]]] = None

        self._last_csv_poll_time: float = 0.0
        self._poll_counter: int = 0
        self._no_echo_streak: int = 0
        self.slm_busy: bool = False
        self.slm_started_at: Optional[float] = None
        self.slm_current_reason: str = ""
        self.last_assessment: Optional[Dict[str, Any]] = None
        self.last_slm_metrics: Optional[Dict[str, Any]] = None
        self.last_slm_time: float = 0.0

    def poll_step(self, now_monotonic: Optional[float] = None) -> Dict[str, Any]:
        """Executa um ciclo do loop rapido: le sensores, aplica reflexo reativo e registra CSV."""
        now = time.monotonic() if now_monotonic is None else now_monotonic
        tel = self.hw.read_sensors()
        diag = self.hw.read_diagnostics()
        exp_sev, exp_led, exp_buz, tags = evaluate_safety_policy(tel, self.config)

        with self._state_lock:
            self.telemetry = tel
            self.diag = diag
            self.tags = tags
            reactive = self.reactive_mode
            prev_led = self._applied_led
            prev_buz = self._applied_buzzer
            if tel.get("echo_ok"):
                self._no_echo_streak = 0
            else:
                self._no_echo_streak += 1

        if reactive:
            need_led = (prev_led != exp_led) or (tel.get("rpc_ok") and tel.get("led_state") != exp_led)
            need_buz = (prev_buz != exp_buz) or (tel.get("rpc_ok") and tel.get("buzzer_active") != exp_buz)
            if need_led:
                ok_led = self.hw.set_led_state(exp_led)
                if prev_led != exp_led:
                    self.logger.log_command(
                        "fast_reflex",
                        "set_led_state",
                        {"status": exp_led},
                        ok_led,
                        tel,
                        exp_sev,
                    )
                with self._state_lock:
                    self._applied_led = exp_led if ok_led else None
            if need_buz:
                ok_buz = self.hw.set_buzzer(exp_buz)
                if prev_buz != exp_buz:
                    self.logger.log_command(
                        "fast_reflex",
                        "set_buzzer",
                        {"active": exp_buz},
                        ok_buz,
                        tel,
                        exp_sev,
                    )
                with self._state_lock:
                    self._applied_buzzer = exp_buz if ok_buz else None

        self._poll_counter += 1
        should_write_csv = (now - self._last_csv_poll_time) >= self.poll_interval_sec or self._last_csv_poll_time == 0.0
        if should_write_csv:
            self._last_csv_poll_time = now
        self.logger.log_sensor_poll(
            tel,
            exp_sev,
            exp_led,
            exp_buz,
            write_csv=should_write_csv,
            refresh_metrics=(self._poll_counter % 10 == 0),
        )

        if tel.get("rpc_ok"):
            regime = (tags["gas_status"], tags["proximity_status"], bool(tags["combined_risk"]))
            with self._state_lock:
                if self._last_regime is None or regime != self._last_regime:
                    reason = f"regime_change:{tags['gas_status']}_{tags['proximity_status']}"
                    self._pending_regime_eval = (dict(tel), reason, regime)
                    self._slm_wake.set()
                self._last_regime = regime

        return tel

    def set_manual_led(self, state: str, hold_sec: float = 8.0) -> bool:
        """Comandos manuais nao podem substituir a politica nem escrever no MCU."""
        return False

    def set_manual_buzzer(self, active: bool, hold_sec: float = 8.0) -> bool:
        """O loop reativo e o unico escritor de atuadores na aplicacao."""
        return False

    def set_reactive_mode(self, enabled: bool) -> bool:
        """Modo reativo permanece ativo; pausa nao disponivel pela API."""
        return True

    def evaluate_now(
        self,
        query: str = "",
        telemetry_override: Optional[Dict[str, Any]] = None,
        event_type: str = "slm_eval",
        hold_sec: float = 6.0,
    ) -> Dict[str, Any]:
        """Executa avaliacao completa do SLM com Function Calling, Guardrail e persistencia."""
        is_controlled = telemetry_override is not None
        with self._slm_lock:
            with self._state_lock:
                self.slm_busy = True
                self.slm_started_at = time.time()
                self.slm_current_reason = event_type

            try:
                if is_controlled:
                    tel_for_slm = dict(telemetry_override or {})
                else:
                    fresh = self.hw.read_sensors()
                    tel_for_slm = fresh

                exp_sev, _, _, tags = evaluate_safety_policy(tel_for_slm, self.config)
                regime = (tags["gas_status"], tags["proximity_status"], bool(tags["combined_risk"]))

                # Function calling propoe estados; nao escreve no MCU. A telemetria
                # simulada nunca pode substituir a leitura fisica do loop rapido.
                def _tool_led(status: str) -> dict:
                    return {"mode": "advisory", "proposed_led": status, "physical_actuation": False}

                def _tool_buzzer(active: bool) -> dict:
                    return {"mode": "advisory", "proposed_buzzer": active, "physical_actuation": False}

                tools = {"set_led_state": _tool_led, "set_buzzer": _tool_buzzer}
                assessment = self.slm.analyze_telemetry(tel_for_slm, tools, operator_query=query)
                assessment_dict = assessment.model_dump()
                metrics_dict = dict(self.slm.last_metrics)
                metrics_dict["evaluation_mode"] = "simulated" if is_controlled else "live_snapshot"
                metrics_dict["physical_actuation"] = False
                if is_controlled:
                    event_type = "simulated:" + event_type

                self.logger.log_inference(
                    event_type,
                    tel_for_slm,
                    assessment_dict,
                    metrics_dict,
                    operator_query=query,
                )

                with self._state_lock:
                    if not is_controlled:
                        self.last_assessment = assessment_dict
                        self.last_slm_metrics = metrics_dict
                        self.last_slm_time = time.monotonic()
                        self._last_slm_regime = regime

                return {
                    "evaluation_mode": "simulated" if is_controlled else "live_snapshot",
                    "telemetry": tel_for_slm,
                    "assessment": assessment_dict,
                    "metrics": metrics_dict,
                }
            finally:
                with self._state_lock:
                    self.slm_busy = False
                    self.slm_started_at = None
                    self.slm_current_reason = ""

    def get_status_snapshot(self) -> Dict[str, Any]:
        """Retorna estado consolidado para o dashboard e API /api/status."""
        with self._state_lock:
            now = time.monotonic()
            manual_rem = max(0.0, round(self.manual_override_until - now, 1))
            elapsed = round(time.time() - self.slm_started_at, 1) if self.slm_started_at else 0.0
            snap = {
                "timestamp": utc_now_iso(),
                "reactive_mode": self.reactive_mode,
                "manual_override_remaining_sec": manual_rem,
                "telemetry": dict(self.telemetry),
                "tags": dict(self.tags),
                "diag": dict(self.diag),
                "slm_busy": self.slm_busy,
                "slm_elapsed_sec": elapsed,
                "slm_current_reason": self.slm_current_reason,
                "last_assessment": dict(self.last_assessment) if self.last_assessment else None,
                "last_slm_metrics": dict(self.last_slm_metrics) if self.last_slm_metrics else None,
            }
        snap["metrics"] = self.logger.get_metrics_snapshot()
        snap["recent_commands"] = self.logger.get_recent_commands(limit=15)
        return snap

    def _fast_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.poll_step()
            except Exception:
                pass
            self._stop_event.wait(self.fast_loop_sec)

    def _slm_worker_loop(self) -> None:
        while not self._stop_event.is_set():
            self._slm_wake.wait(timeout=5.0)
            self._slm_wake.clear()
            if self._stop_event.is_set():
                break

            with self._state_lock:
                pending = self._pending_regime_eval
                self._pending_regime_eval = None
                reactive = self.reactive_mode
                last_slm_time = self.last_slm_time
                last_slm_regime = self._last_slm_regime
                tel_snap = dict(self.telemetry)

            if not reactive:
                continue

            now = time.monotonic()
            if pending is not None:
                _, reason, regime = pending
                if last_slm_regime != regime or (now - last_slm_time) >= self.auto_slm_interval_sec:
                    self.evaluate_now(event_type=reason)
                continue

            if tel_snap.get("rpc_ok") and (last_slm_time == 0.0 or (now - last_slm_time) >= self.auto_slm_interval_sec):
                self.evaluate_now(event_type="periodic_slm")

    def start_background_loops(self) -> None:
        """Inicia as threads de reflexo fisico e avaliacao SLM assincrona."""
        if self._threads:
            return
        self.poll_step()
        t_fast = threading.Thread(target=self._fast_loop, name="fast-reflex-loop", daemon=True)
        t_slm = threading.Thread(target=self._slm_worker_loop, name="slm-worker-loop", daemon=True)
        self._threads = [t_fast, t_slm]
        t_fast.start()
        t_slm.start()

    def stop_background_loops(self) -> None:
        """Sinaliza parada limpa das threads de fundo."""
        self._stop_event.set()
        self._slm_wake.set()
        for t in self._threads:
            t.join(timeout=2.0)
        self._threads.clear()


def create_app(orchestrator: EdgeSafetyOrchestrator) -> FastAPI:
    """Cria a aplicacao FastAPI conectada ao orquestrador."""
    app = FastAPI(title="Edge Safety Co-Pilot — Arduino UNO Q")

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return DASHBOARD_HTML

    @app.get("/api/status")
    def api_status() -> Dict[str, Any]:
        return orchestrator.get_status_snapshot()

    @app.get("/api/telemetry")
    def api_telemetry() -> Dict[str, Any]:
        tel = orchestrator.hw.read_sensors()
        with orchestrator._state_lock:
            orchestrator.telemetry = tel
        if not tel.get("rpc_ok"):
            raise HTTPException(status_code=502, detail=f"MCU telemetry unavailable: {tel.get('rpc_error')}")
        return {
            "gas_raw": tel["gas_raw"],
            "gas_index": tel["gas_index"],
            "distance_cm": tel["distance_cm"],
            "echo_ok": tel["echo_ok"],
            "led_state": tel["led_state"],
            "buzzer_active": tel["buzzer_active"],
            "uptime_ms": tel["uptime_ms"],
        }

    @app.get("/api/diag")
    def api_diag() -> Dict[str, Any]:
        diag = orchestrator.hw.read_diagnostics()
        with orchestrator._state_lock:
            orchestrator.diag = diag
        if not diag.get("rpc_ok"):
            raise HTTPException(status_code=502, detail=f"MCU diag unavailable: {diag.get('rpc_error')}")
        return {k: v for k, v in diag.items() if k not in ("rpc_ok", "rpc_error")}

    @app.post("/api/led/{state}")
    def api_led(state: str) -> Dict[str, Any]:
        norm = state.strip().lower()
        if norm not in VALID_LED_STATES:
            raise HTTPException(status_code=400, detail=f"Invalid LED state: {state}")
        raise HTTPException(status_code=409, detail="Atuacao manual desabilitada; politica reativa tem prioridade.")

    @app.post("/api/buzzer/{mode}")
    def api_buzzer(mode: str) -> Dict[str, Any]:
        norm = mode.strip().lower()
        if norm not in {"on", "off"}:
            raise HTTPException(status_code=400, detail=f"Invalid buzzer mode: {mode}")
        raise HTTPException(status_code=409, detail="Atuacao manual desabilitada; politica reativa tem prioridade.")

    @app.post("/api/reactive/{mode}")
    def api_reactive(mode: str) -> Dict[str, Any]:
        norm = mode.strip().lower()
        if norm not in {"on", "off"}:
            raise HTTPException(status_code=400, detail=f"Invalid reactive mode: {mode}")
        if norm == "off":
            raise HTTPException(status_code=409, detail="O modo reativo nao pode ser pausado pela API.")
        enabled = orchestrator.set_reactive_mode(True)
        return {"ok": True, "reactive_mode": enabled}

    @app.post("/api/ask")
    def api_ask(req: AskRequest) -> Dict[str, Any]:
        query = req.query.strip()
        if not query:
            raise HTTPException(status_code=400, detail="Pergunta vazia")
        return orchestrator.evaluate_now(query=query, event_type="operator_ask")

    @app.post("/api/evaluate")
    def api_evaluate(req: Optional[EvaluateRequest] = None) -> Dict[str, Any]:
        body = req or EvaluateRequest()
        return orchestrator.evaluate_now(
            query=body.query.strip(),
            telemetry_override=body.telemetry_override,
            event_type=body.event_type,
            hold_sec=body.hold_sec,
        )

    return app


def run_cli(server_url: str) -> None:
    """Interface interativa de terminal para consultar telemetria e perguntar ao Co-Piloto."""
    base = server_url.rstrip("/")
    print(f"=== Edge Safety Co-Pilot CLI ({base}) ===")
    print("Comandos: 'status', 'reactive on', 'sair' ou digite uma pergunta para o SLM.\n")

    while True:
        try:
            line = input("operador> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nEncerrando CLI.")
            break
        if not line:
            continue
        low = line.lower()
        if low in {"sair", "exit", "quit"}:
            break
        try:
            if low == "status":
                data = requests.get(f"{base}/api/status", timeout=5).json()
                tel = data.get("telemetry", {})
                m = data.get("metrics", {})
                a = data.get("last_assessment") or {}
                print(
                    f"  Sensores: gas_index={tel.get('gas_index')} (raw={tel.get('gas_raw')}), "
                    f"dist={tel.get('distance_cm')} cm (echo_ok={tel.get('echo_ok')}), "
                    f"LED={tel.get('led_state')}, buzzer={tel.get('buzzer_active')}"
                )
                print(
                    f"  Metricas: polls={m.get('total_sensor_polls')}, slm_runs={m.get('total_slm_inferences')}, "
                    f"lat_media={m.get('mean_latency_sec')}s, RAM={m.get('system_resources', {}).get('ram_used_mb')} MB"
                )
                if a:
                    print(f"  Ultimo Parecer [{a.get('severity')}]: {a.get('report')}")
            elif low == "reactive on":
                mode = low.split()[1]
                res = requests.post(f"{base}/api/reactive/{mode}", timeout=5).json()
                print(f"  Modo reativo: {res.get('reactive_mode')}")
            else:
                print("  Consultando Co-Piloto SLM (aguarde ~45s)...", flush=True)
                res = requests.post(f"{base}/api/ask", json={"query": line}, timeout=180).json()
                a = res.get("assessment", {})
                met = res.get("metrics", {})
                print(
                    f"  [{str(a.get('severity', '')).upper()}] LED={a.get('led_state')} | "
                    f"Buzzer={a.get('buzzer_active')} | Lat={met.get('latency_sec')}s | "
                    f"Guardrail={met.get('guardrail_overrode')}"
                )
                print(f"  Parecer: {a.get('report')}")
        except Exception as exc:
            print(f"  Erro de comunicacao com {base}: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Edge Safety Co-Pilot (Arduino UNO Q)")
    parser.add_argument("--config", default="config.yaml", help="Caminho para config.yaml")
    parser.add_argument("--cli", action="store_true", help="Inicia terminal interativo conectado ao servidor")
    parser.add_argument("--server-url", default="http://127.0.0.1:5000", help="URL do servidor no modo --cli")
    args = parser.parse_args()

    if args.cli:
        run_cli(args.server_url)
        return

    cfg_path = resolve_config_path(args.config)
    config = load_config(str(cfg_path))
    base_dir = cfg_path.parent

    orchestrator = EdgeSafetyOrchestrator(config=config, base_dir=base_dir)
    web_app = create_app(orchestrator)

    web_cfg = config.get("web", {})
    host = str(web_cfg.get("host", "0.0.0.0"))
    port = int(web_cfg.get("port", 5000))

    print(
        f"Edge Safety Co-Pilot ativo (SLM: {config['slm']['base_url']}, "
        f"Web: http://{host}:{port}, Data: {base_dir / 'data'})"
    )

    if App is not None:
        started = {"done": False}

        def _app_loop() -> None:
            if not started["done"]:
                started["done"] = True
                orchestrator.start_background_loops()
            time.sleep(1.0)

        threading.Thread(
            target=lambda: uvicorn.run(web_app, host=host, port=port, log_level="warning"),
            daemon=True,
        ).start()
        App.run(user_loop=_app_loop)
    else:
        orchestrator.start_background_loops()
        uvicorn.run(web_app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
