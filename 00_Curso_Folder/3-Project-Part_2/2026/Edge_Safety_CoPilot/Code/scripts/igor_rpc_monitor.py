import json
import threading
import time
from typing import Any, Dict

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from arduino.app_utils import App, Bridge

web = FastAPI(title="Edge Safety Co-Pilot — Hardware & Bridge RPC Monitor")

HTML_PAGE = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<title>Edge Safety Co-Pilot — Igor Hardware & RPC Monitor</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; max-width: 860px; margin: 28px auto; padding: 0 16px; }
  h1 { color: #38bdf8; margin-bottom: 4px; }
  .sub { color: #94a3b8; font-size: 14px; margin-bottom: 18px; }
  .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
  .card { background: #1e293b; border-radius: 10px; padding: 16px; border: 1px solid #334155; }
  .label { color: #94a3b8; font-size: 13px; }
  .val { font-size: 26px; font-weight: bold; margin-top: 6px; }
  .ok { color: #4ade80; } .warn { color: #facc15; } .crit { color: #f87171; }
  .controls { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 12px; }
  button { border: none; padding: 10px 16px; border-radius: 8px; font-size: 14px; font-weight: 600; cursor: pointer; color: #fff; }
  .btn-blue { background: #2563eb; } .btn-yellow { background: #ca8a04; } .btn-red { background: #dc2626; }
  .btn-off { background: #475569; } .btn-buz-on { background: #ea580c; } .btn-buz-off { background: #334155; }
  .diag-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 10px; font-size: 14px; }
  .diag-box { background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 10px 12px; }
  .diag-hint { margin-top: 6px; font-size: 13px; color: #cbd5e1; line-height: 1.4; }
  pre { background: #020617; border: 1px solid #334155; padding: 12px; border-radius: 8px; margin-top: 14px; overflow-x: auto; }
</style>
</head>
<body>
  <h1>Edge Safety Co-Pilot — Bancada Hardware (Igor)</h1>
  <div class="sub">Arduino UNO Q (STM32U585 Zephyr &lt;-&gt; Bridge RPC &lt;-&gt; Linux FastAPI)</div>
  <div class="grid">
    <div class="card"><div class="label">HC-SR04 (TRIG D6 / ECHO D7)</div><div class="val" id="dist">-- cm</div><div class="label" id="echo">--</div></div>
    <div class="card"><div class="label">MQ-2 Gás (A0)</div><div class="val" id="gas">--</div><div class="label" id="gas_raw">--</div></div>
    <div class="card"><div class="label">LEDs (D4/D5) &amp; Buzzer (D9)</div><div class="val" id="act">--</div><div class="label" id="uptime">--</div></div>
  </div>
  <div class="card" style="margin-top:14px">
    <div class="label"><b>Diagnóstico (HC-SR04 &amp; A0)</b></div>
    <div class="diag-grid">
      <div class="diag-box">
        <div><b>echo_err:</b> <span id="d_err">--</span> | <b>echo_idle:</b> <span id="d_idle">--</span> | <b>d7_pu:</b> <span id="d_pu">--</span> | <b>pulse_us:</b> <span id="d_pulse">--</span></div>
        <div class="label" id="d_cnt" style="margin-top:4px">--</div>
        <div class="diag-hint" id="d_hint">--</div>
      </div>
      <div class="diag-box">
        <div><b>A0 bruto:</b> <span id="d_a0raw">--</span> / 1023 | <b>Tensão:</b> <span id="d_a0mv">--</span> mV | <b>spread:</b> <span id="d_spread">--</span></div>
        <div class="diag-hint" id="d_a0hint">A0 no GND deve ir perto de 0 mV; no 3V3 perto de 3300 mV.</div>
      </div>
    </div>
  </div>
  <div class="card" style="margin-top:14px">
    <div class="label">Teste Manual de Atuadores via Bridge RPC:</div>
    <div class="controls">
      <button class="btn-blue" onclick="setLed('normal')">Normal (Azul)</button>
      <button class="btn-yellow" onclick="setLed('warning')">Warning (Ambos)</button>
      <button class="btn-red" onclick="setLed('critical')">Critical (Vermelho)</button>
      <button class="btn-off" onclick="setLed('off')">LEDs Off</button>
      <button class="btn-buz-on" onclick="setBuzzer('on')">Buzzer ON</button>
      <button class="btn-buz-off" onclick="setBuzzer('off')">Buzzer OFF</button>
    </div>
  </div>
  <pre id="raw">Aguardando telemetria...</pre>
<script>
const ERR_HINTS = {
  ok: "Eco recebido corretamente pelo pino D7 (E20).",
  no_rise: "ECHO nunca sobe: confira TRIG -> UNO D6, ECHO -> A16, UNO D7 -> E20, A24 -> GND e 5V/GND do HC-SR04.",
  stuck_high: "D7 preso em HIGH: confira R4 (C20-C24) e jumper A24 -> GND.",
  out_of_range: "Pulso fora da faixa válida (1.5 a 400 cm)."
};
async function refresh() {
  try {
    const [rt, rd] = await Promise.all([fetch("/api/telemetry"), fetch("/api/diag")]);
    const d = await rt.json();
    const g = await rd.json();
    const distEl = document.getElementById("dist");
    distEl.textContent = d.echo_ok ? d.distance_cm.toFixed(1) + " cm" : "Sem eco";
    distEl.className = "val " + (d.echo_ok && d.distance_cm < 30 ? "crit" : "ok");
    document.getElementById("echo").textContent = "echo_ok: " + d.echo_ok;
    document.getElementById("gas").textContent = d.gas_index + " / 1023 (índice relativo)";
    document.getElementById("gas_raw").textContent = "raw A0: " + d.gas_raw + " / 1023";
    const actEl = document.getElementById("act");
    actEl.textContent = String(d.led_state).toUpperCase() + (d.buzzer_active ? " | BUZ ON" : " | BUZ OFF");
    actEl.className = "val " + (d.led_state === "critical" ? "crit" : (d.led_state === "warning" ? "warn" : "ok"));
    document.getElementById("uptime").textContent = "STM32 uptime: " + d.uptime_ms + " ms";

    const errEl = document.getElementById("d_err");
    errEl.textContent = g.echo_err;
    errEl.className = g.echo_err === "ok" ? "ok" : "crit";
    document.getElementById("d_idle").textContent = g.echo_idle;
    document.getElementById("d_pu").textContent = g.echo_pu;
    document.getElementById("d_pulse").textContent = g.pulse_us;
    document.getElementById("d_cnt").textContent = "ok: " + g.n_ok + " | no_rise: " + g.n_no_rise + " | stuck: " + g.n_stuck;
    let echoHint = ERR_HINTS[g.echo_err] || "";
    if (g.echo_err === "no_rise" && g.echo_pu === 1) {
      echoHint = "D7 está flutuando: confira UNO D7 -> E20, R4 (C20-C24) e A24 -> GND.";
    } else if (g.echo_err === "no_rise" && g.echo_pu === 0) {
      echoHint = "D7 está ligado ao divisor/GND, mas o HC-SR04 não respondeu: confira TRIG -> UNO D6, ECHO -> A16 e 5V/GND do HC-SR04.";
    }
    document.getElementById("d_hint").textContent = echoHint;
    document.getElementById("d_a0raw").textContent = g.a0_raw;
    document.getElementById("d_a0mv").textContent = g.a0_mv;
    document.getElementById("d_spread").textContent = g.a0_spread;
    let a0Hint = "A0 estável (" + g.a0_mv + " mV). Aguarde 2-3 min de aquecimento do MQ-2 e teste gás sem chama.";
    if (g.a0_spread >= 15) {
      a0Hint = "A0 aparenta estar flutuando (ruído 60 Hz alto, spread=" + g.a0_spread + ") — verifique fio em A0, nó do divisor do MQ-2 e GND.";
    } else if (g.a0_mv <= 25) {
      a0Hint = "Divisor/GND ligado em A0, mas sem sinal do MQ-2 (<= 25 mV): verifique 5V do MQ-2 (LED aceso?) e fio no pino AO.";
    }
    document.getElementById("d_a0hint").textContent = a0Hint;

    document.getElementById("raw").textContent = JSON.stringify({telemetry: d, diag: g}, null, 2);
  } catch (e) {
    document.getElementById("raw").textContent = "Erro: " + e;
  }
}
async function setLed(state) {
  await fetch("/api/led/" + state, { method: "POST" });
  await refresh();
}
async function setBuzzer(mode) {
  await fetch("/api/buzzer/" + mode, { method: "POST" });
  await refresh();
}
refresh();
setInterval(refresh, 600);
</script>
</body>
</html>"""


@web.get("/", response_class=HTMLResponse)
def index() -> str:
    return HTML_PAGE


@web.get("/api/telemetry")
def api_telemetry() -> Dict[str, Any]:
    raw = str(Bridge.call("get_telemetry")).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail=f"Invalid MCU telemetry JSON: {raw!r} ({exc})")


@web.get("/api/diag")
def api_diag() -> Dict[str, Any]:
    raw = str(Bridge.call("get_diag")).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail=f"Invalid MCU diag JSON: {raw!r} ({exc})")


@web.post("/api/led/{state}")
def api_led(state: str) -> Dict[str, Any]:
    if state not in {"normal", "warning", "critical", "off"}:
        raise HTTPException(status_code=400, detail=f"Invalid LED state: {state}")
    res = Bridge.call("set_led_state", state)
    return {"ok": True, "led_state": state, "rpc": str(res)}


@web.post("/api/buzzer/{mode}")
def api_buzzer(mode: str) -> Dict[str, Any]:
    if mode not in {"on", "off"}:
        raise HTTPException(status_code=400, detail=f"Invalid buzzer mode: {mode}")
    active = mode == "on"
    res = Bridge.call("set_buzzer", active)
    return {"ok": True, "buzzer_active": active, "rpc": str(res)}


def start_web() -> None:
    uvicorn.run(web, host="0.0.0.0", port=5000, log_level="warning")


threading.Thread(target=start_web, daemon=True).start()


def loop() -> None:
    time.sleep(1.0)


App.run(user_loop=loop)
