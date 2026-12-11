from __future__ import annotations

import threading
import time
from typing import Any

from arduino.app_bricks.video_objectdetection import VideoObjectDetection
from arduino.app_utils import App, Bridge
from flask import Flask, jsonify, render_template_string, request

from inference import SLMClient
from utils import (
    FrameStabilizer,
    analyze_crate,
    empty_crate_state,
    load_config,
    parse_dht22,
    save_config,
)

CFG = load_config("config.yaml")
VISION_CFG = CFG.setdefault("vision", {})
HW_CFG = CFG.get("hardware", {})
LLM_CFG = CFG.get("llm", {})
SERVER_CFG = CFG.get("server", {})

BRICK_CONFIDENCE = float(VISION_CFG.get("brick_confidence", 0.15))
DEBOUNCE_SEC = float(VISION_CFG.get("debounce_sec", 0.0))
STREAM_PORT = int(VISION_CFG.get("stream_port", 4912))
CRATE_TIMEOUT_S = float(VISION_CFG.get("crate_timeout_seconds", 3.0))
POLL_INTERVAL_S = float(HW_CFG.get("poll_interval_seconds", 0.15))
DHT_POLL_S = float(HW_CFG.get("dht_poll_seconds", 3.0))
AUTO_ANALYZE = bool(LLM_CFG.get("auto_analyze_on_change", False))

state_lock = threading.Lock()
bridge_lock = threading.Lock()
slm_busy = threading.Event()

stabilizer = FrameStabilizer(int(VISION_CFG.get("min_stable_frames", 3)))
slm_client = SLMClient(CFG)

try:
    detector = VideoObjectDetection(confidence=BRICK_CONFIDENCE, debounce_sec=DEBOUNCE_SEC)
except TypeError:
    detector = VideoObjectDetection(confidence=BRICK_CONFIDENCE)

last_detection_ts = 0.0
last_raw_detections: Any = None
latest_state: dict[str, Any] = {
    **empty_crate_state(CFG),
    "temperature_c": None,
    "humidity_pct": None,
    "llm_summary": "",
    "llm_latency_ms": 0,
    "llm_thinking": False,
    "llm_error": None,
}


def get_calibration_dict() -> dict[str, Any]:
    v = CFG["vision"]
    return {
        "crate_confidence": float(v.get("crate_confidence", 0.45)),
        "bottle_confidence": float(v.get("bottle_confidence", 0.35)),
        "flip_x": bool(v.get("flip_x", False)),
        "flip_y": bool(v.get("flip_y", False)),
        "swap_axes": bool(v.get("swap_axes", False)),
        "inset_left": float(v.get("inset_left", 0.06)),
        "inset_right": float(v.get("inset_right", 0.06)),
        "inset_top": float(v.get("inset_top", 0.06)),
        "inset_bottom": float(v.get("inset_bottom", 0.06)),
    }


def bridge_call(method: str, *args: Any) -> Any:
    """Serializa chamadas RPC ao STM32U585 entre threads."""
    with bridge_lock:
        return Bridge.call(method, *args)


def push_crate_state_to_mcu(state: dict[str, Any]) -> None:
    try:
        bridge_call("set_crate_state", int(state["crate_mask"]), int(state["led_mode"]))
    except Exception as exc:
        print(f"[BRIDGE] Erro em set_crate_state: {exc}", flush=True)


def set_mcu_thinking(active: bool) -> None:
    with state_lock:
        latest_state["llm_thinking"] = bool(active)
    try:
        bridge_call("set_thinking", bool(active))
    except Exception as exc:
        print(f"[BRIDGE] Erro em set_thinking({active}): {exc}", flush=True)


def run_slm_analysis(user_question: str | None = None, reason: str = "manual") -> dict[str, Any]:
    """Executa inferência no Qwen3.5-0.8B sinalizando 'thinking' na coluna 12 da matriz."""
    if slm_busy.is_set():
        return {"ok": False, "error": "Análise SLM já está em andamento."}

    slm_busy.set()
    set_mcu_thinking(True)
    try:
        with state_lock:
            snapshot = dict(latest_state)

        print(
            f"[SLM] Iniciando análise ({reason}) -> garrafas={snapshot['bottle_count']}/12, "
            f"status={snapshot['status']}, T={snapshot['temperature_c']}, H={snapshot['humidity_pct']}",
            flush=True,
        )
        result = slm_client.analyze(snapshot, user_question=user_question)
        payload = result.model_dump()

        with state_lock:
            latest_state["llm_summary"] = result.summary
            latest_state["llm_latency_ms"] = result.latency_ms
            latest_state["llm_error"] = result.error

        print(f"[SLM] ({result.latency_ms} ms) {result.summary}", flush=True)
        return payload
    finally:
        set_mcu_thinking(False)
        slm_busy.clear()


def trigger_slm_async(user_question: str | None = None, reason: str = "button") -> None:
    if slm_busy.is_set():
        return
    threading.Thread(
        target=run_slm_analysis,
        kwargs={"user_question": user_question, "reason": reason},
        daemon=True,
    ).start()


def on_detections(raw_detections: Any) -> None:
    """Callback executado a cada frame recebido do Brick VideoObjectDetection."""
    global last_detection_ts, last_raw_detections
    last_detection_ts = time.monotonic()

    with state_lock:
        last_raw_detections = raw_detections
        state = analyze_crate(raw_detections, CFG)
        latest_state.update(state)

    if stabilizer.update(state):
        dbg = state["debug"]
        print(
            f"[VISION] Estável -> caixa={state['crate_detected']} | "
            f"garrafas={state['bottle_count']}/12 (válidas={dbg['valid_bottles']}, "
            f"colisões={dbg['collisions']}) | mask=0x{state['crate_mask']:03X} | "
            f"led_mode={state['led_mode']} ({state['led_color']})",
            flush=True,
        )
        push_crate_state_to_mcu(state)
        if AUTO_ANALYZE:
            trigger_slm_async(reason="auto_change")


def mcu_poll_loop() -> None:
    """Consulta botão físico (pino 3), DHT22 (pino 2) e timeout sem detecções."""
    last_dht_poll = 0.0
    while True:
        now = time.monotonic()

        try:
            if bridge_call("consume_button"):
                print("[MCU] Botão pressionado -> disparando SLM", flush=True)
                trigger_slm_async(reason="button")
        except Exception as exc:
            print(f"[BRIDGE] Erro em consume_button: {exc}", flush=True)

        if now - last_dht_poll >= DHT_POLL_S:
            last_dht_poll = now
            try:
                raw_dht = bridge_call("read_dht22")
                temp_c, hum = parse_dht22(raw_dht)
                with state_lock:
                    latest_state["temperature_c"] = temp_c
                    latest_state["humidity_pct"] = hum
            except Exception as exc:
                print(f"[BRIDGE] Erro em read_dht22: {exc}", flush=True)

        if last_detection_ts > 0 and (now - last_detection_ts) > CRATE_TIMEOUT_S:
            with state_lock:
                currently_detected = bool(latest_state["crate_detected"])
            if currently_detected:
                empty_state = empty_crate_state(CFG)
                with state_lock:
                    latest_state.update(empty_state)
                stabilizer.reset_to(empty_state)
                push_crate_state_to_mcu(empty_state)
                print("[VISION] Timeout sem detecção -> LED vermelho (sem caixa)", flush=True)

        time.sleep(POLL_INTERVAL_S)


# ── Servidor Flask (Dashboard + Stream ao vivo + Calibração) ─
flask_app = Flask(__name__)

DASHBOARD_HTML = """<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Beer Crate Counter — UNO Q</title>
  <style>
    * { box-sizing: border-box; }
    body { font-family: system-ui, sans-serif; background: #111827; color: #f3f4f6; margin: 0; padding: 18px; }
    .wrap { max-width: 1120px; margin: 0 auto; display: grid; gap: 16px; }
    .cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; }
    .card { background: #1f2937; border-radius: 12px; padding: 16px; }
    .row { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; justify-content: space-between; }
    .badge { padding: 6px 12px; border-radius: 999px; font-weight: 700; text-transform: uppercase; font-size: 13px; }
    .green { background: #15803d; } .yellow { background: #a16207; } .red { background: #b91c1c; }
    .cam-box { position: relative; width: 100%; aspect-ratio: 4/3; background: #030712; border-radius: 10px; overflow: hidden; border: 1px solid #374151; }
    .cam-box iframe { width: 100%; height: 100%; border: 0; display: block; }
    canvas { width: 100%; aspect-ratio: 4/3; background: #030712; border-radius: 10px; border: 1px solid #374151; display: block; }
    .grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; max-width: 300px; margin: 12px auto 0; }
    .slot { aspect-ratio: 1; border-radius: 8px; background: #374151; display: grid; place-items: center; font-weight: 700; font-size: 13px; }
    .slot.on { background: #f59e0b; color: #111827; }
    .calib-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px; margin-top: 10px; }
    label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: #d1d5db; }
    .checks { display: flex; gap: 16px; flex-wrap: wrap; margin: 10px 0; }
    .checks label { flex-direction: row; align-items: center; gap: 6px; cursor: pointer; }
    input[type="text"], input:not([type]) { flex: 1; padding: 10px 12px; border-radius: 8px; border: none; background: #374151; color: #fff; font-size: 14px; }
    button { padding: 9px 12px; border-radius: 8px; border: none; background: #2563eb; color: #fff; cursor: pointer; font-weight: 600; font-size: 13px; }
    button.sec { background: #374151; }
    button.save { background: #15803d; }
    button:disabled { opacity: 0.5; cursor: wait; }
    .muted { color: #9ca3af; font-size: 12px; }
    .summary { white-space: pre-wrap; line-height: 1.5; color: #e5e7eb; min-height: 44px; }
    .legend { display: flex; gap: 12px; flex-wrap: wrap; font-size: 12px; color: #d1d5db; margin-top: 8px; }
    .dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; margin-right: 4px; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card row">
      <div>
        <h2 style="margin:0 0 6px;">Beer Crate Counter (4×3)</h2>
        <div id="metrics">Carregando...</div>
        <div id="diagLine" class="muted" style="margin-top:4px;">Aguardando detecções...</div>
      </div>
      <div id="led" class="badge red">no_crate</div>
    </div>

    <div class="cols">
      <div class="card">
        <div class="row" style="margin-bottom:8px;">
          <strong>Câmera ao Vivo (Bounding Boxes — Porta {{ stream_port }})</strong>
          <div style="display:flex;gap:8px;">
            <button class="sec" onclick="reloadStream()">Recarregar</button>
            <button class="sec" onclick="openStream()">Abrir aba</button>
          </div>
        </div>
        <div class="cam-box">
          <iframe id="camIframe" title="Camera Stream"></iframe>
        </div>
        <div class="muted" style="margin-top:6px;">
          Stream servido pelo Brick VideoObjectDetection em <code id="streamUrlText"></code>.
        </div>
      </div>

      <div class="card">
        <div class="row" style="margin-bottom:8px;">
          <strong>Diagnóstico da Grade 4×3 (Crate + Beer)</strong>
          <span id="collisionWarn" class="muted"></span>
        </div>
        <canvas id="debugCanvas" width="480" height="360"></canvas>
        <div class="legend">
          <span><i class="dot" style="background:#22c55e;"></i>Contabilizada</span>
          <span><i class="dot" style="background:#eab308;"></i>Colisão na célula</span>
          <span><i class="dot" style="background:#ef4444;"></i>Fora da caixa</span>
          <span><i class="dot" style="background:#6b7280;"></i>Confiança baixa</span>
        </div>
      </div>
    </div>

    <div class="cols">
      <div class="card">
        <div style="text-align:center;color:#9ca3af;font-size:13px;">Mapa da Caixa (espelho exato da Matriz 8×13)</div>
        <div id="grid" class="grid"></div>
      </div>

      <div class="card">
        <div class="row">
          <strong>Calibração da Grade em Tempo Real</strong>
          <button class="save" onclick="pushCalibration(true)">Salvar no config.yaml</button>
        </div>
        <div class="checks">
          <label><input type="checkbox" id="flip_x" onchange="pushCalibration(false)"> Espelhar Horizontal (X)</label>
          <label><input type="checkbox" id="flip_y" onchange="pushCalibration(false)"> Espelhar Vertical (Y)</label>
          <label><input type="checkbox" id="swap_axes" onchange="pushCalibration(false)"> Girar 90° (Trocar Eixos)</label>
        </div>
        <div class="calib-grid">
          <label>Confiança Crate: <strong id="v_crate_confidence"></strong>
            <input type="range" id="crate_confidence" min="0.15" max="0.90" step="0.01" oninput="updateRangeLabels(); pushCalibration(false)">
          </label>
          <label>Confiança Beer: <strong id="v_bottle_confidence"></strong>
            <input type="range" id="bottle_confidence" min="0.15" max="0.90" step="0.01" oninput="updateRangeLabels(); pushCalibration(false)">
          </label>
          <label>Margem Esquerda: <strong id="v_inset_left"></strong>
            <input type="range" id="inset_left" min="0.00" max="0.35" step="0.01" oninput="updateRangeLabels(); pushCalibration(false)">
          </label>
          <label>Margem Direita: <strong id="v_inset_right"></strong>
            <input type="range" id="inset_right" min="0.00" max="0.35" step="0.01" oninput="updateRangeLabels(); pushCalibration(false)">
          </label>
          <label>Margem Topo: <strong id="v_inset_top"></strong>
            <input type="range" id="inset_top" min="0.00" max="0.35" step="0.01" oninput="updateRangeLabels(); pushCalibration(false)">
          </label>
          <label>Margem Base: <strong id="v_inset_bottom"></strong>
            <input type="range" id="inset_bottom" min="0.00" max="0.35" step="0.01" oninput="updateRangeLabels(); pushCalibration(false)">
          </label>
        </div>
        <div id="calibMsg" class="muted" style="margin-top:8px;">Ajuste os controles observando o canvas e a matriz física.</div>
      </div>
    </div>

    <div class="card">
      <div class="row" style="margin-bottom:10px;">
        <strong>Relatório SLM (Qwen3.5-0.8B)</strong>
        <button id="btnAnalyze" onclick="analyze()">Analisar agora</button>
      </div>
      <div id="summary" class="summary">Pressione o botão físico (pino 3) ou clique em "Analisar agora".</div>
      <div class="row" style="margin-top:12px;">
        <input id="question" placeholder="Perguntar sobre a caixa ou temperatura..." />
        <button id="btnAsk" onclick="analyze(true)">Enviar</button>
      </div>
    </div>
  </div>

  <script>
    const STREAM_PORT = {{ stream_port }};
    const streamUrl = `http://${window.location.hostname}:${STREAM_PORT}/embed`;
    let calibLoaded = false;

    function reloadStream() {
      document.getElementById('streamUrlText').textContent = streamUrl;
      document.getElementById('camIframe').src = `${streamUrl}?t=${Date.now()}`;
    }
    function openStream() {
      window.open(streamUrl, '_blank');
    }

    const rangeIds = [
      'crate_confidence', 'bottle_confidence',
      'inset_left', 'inset_right', 'inset_top', 'inset_bottom'
    ];
    function updateRangeLabels() {
      rangeIds.forEach(id => {
        document.getElementById('v_' + id).textContent = Number(document.getElementById(id).value).toFixed(2);
      });
    }

    function applyCalibrationToUI(c) {
      if (!c) return;
      document.getElementById('flip_x').checked = !!c.flip_x;
      document.getElementById('flip_y').checked = !!c.flip_y;
      document.getElementById('swap_axes').checked = !!c.swap_axes;
      rangeIds.forEach(id => {
        if (c[id] !== undefined) document.getElementById(id).value = c[id];
      });
      updateRangeLabels();
      calibLoaded = true;
    }

    async function pushCalibration(saveToDisk) {
      const payload = {
        save: !!saveToDisk,
        flip_x: document.getElementById('flip_x').checked,
        flip_y: document.getElementById('flip_y').checked,
        swap_axes: document.getElementById('swap_axes').checked,
      };
      rangeIds.forEach(id => { payload[id] = parseFloat(document.getElementById(id).value); });

      const res = await fetch('/api/calibration', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      document.getElementById('calibMsg').textContent = data.saved
        ? 'Calibração salva em config.yaml!'
        : 'Aplicado ao vivo na memória (clique em "Salvar no config.yaml" para manter após reiniciar).';
      refresh();
    }

    function drawDebug(state) {
      const canvas = document.getElementById('debugCanvas');
      const ctx = canvas.getContext('2d');
      const W = canvas.width, H = canvas.height;
      ctx.clearRect(0, 0, W, H);

      const dbg = state.debug || {};
      const crate = dbg.crate_box;
      const inner = dbg.inner_box;
      const bottles = dbg.bottles || [];

      if (!crate) {
        ctx.fillStyle = '#9ca3af';
        ctx.font = '15px system-ui';
        ctx.textAlign = 'center';
        ctx.fillText('Nenhuma caixa "Crate" detectada acima do limiar.', W / 2, H / 2);
        return;
      }

      // Calcula viewport proporcional em torno da Crate para visualizar bem as garrafas
      const [cx1, cy1, cx2, cy2, cconf] = crate;
      const cw = Math.max(1, cx2 - cx1);
      const ch = Math.max(1, cy2 - cy1);
      const margin = Math.max(cw, ch) * 0.18;
      const vx1 = cx1 - margin, vy1 = cy1 - margin;
      const vw = cw + margin * 2, vh = ch + margin * 2;
      const scale = Math.min((W - 24) / vw, (H - 24) / vh);
      const ox = (W - vw * scale) / 2;
      const oy = (H - vh * scale) / 2;

      const tx = x => ox + (x - vx1) * scale;
      const ty = y => oy + (y - vy1) * scale;

      // Retângulo externo da Crate
      ctx.strokeStyle = '#38bdf8';
      ctx.lineWidth = 2;
      ctx.strokeRect(tx(cx1), ty(cy1), cw * scale, ch * scale);
      ctx.fillStyle = '#38bdf8';
      ctx.font = '12px system-ui';
      ctx.textAlign = 'left';
      ctx.fillText(`Crate ${(cconf * 100).toFixed(0)}%`, tx(cx1) + 4, Math.max(14, ty(cy1) - 4));

      // Grade interna 4x3 (ou 3x4 se swap_axes estiver ativo)
      if (inner) {
        const [ix1, iy1, ix2, iy2] = inner;
        const iw = ix2 - ix1, ih = iy2 - iy1;
        const swap = document.getElementById('swap_axes').checked;
        const cols = swap ? 3 : 4;
        const rows = swap ? 4 : 3;

        ctx.strokeStyle = 'rgba(255,255,255,0.45)';
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 4]);
        ctx.strokeRect(tx(ix1), ty(iy1), iw * scale, ih * scale);
        for (let c = 1; c < cols; c++) {
          const gx = tx(ix1 + (iw * c) / cols);
          ctx.beginPath(); ctx.moveTo(gx, ty(iy1)); ctx.lineTo(gx, ty(iy2)); ctx.stroke();
        }
        for (let r = 1; r < rows; r++) {
          const gy = ty(iy1 + (ih * r) / rows);
          ctx.beginPath(); ctx.moveTo(tx(ix1), gy); ctx.lineTo(tx(ix2), gy); ctx.stroke();
        }
        ctx.setLineDash([]);
      }

      // Garrafas Beer
      const colorMap = {
        mapped: '#22c55e',
        collision: '#eab308',
        outside: '#ef4444',
        low_conf: '#6b7280',
        no_crate: '#6b7280'
      };
      bottles.forEach(b => {
        const col = colorMap[b.status] || '#9ca3af';
        ctx.strokeStyle = col;
        ctx.lineWidth = 1.5;
        ctx.strokeRect(tx(b.x1), ty(b.y1), (b.x2 - b.x1) * scale, (b.y2 - b.y1) * scale);

        ctx.fillStyle = col;
        ctx.beginPath();
        ctx.arc(tx(b.cx), ty(b.cy), 4, 0, Math.PI * 2);
        ctx.fill();

        const lbl = b.cell ? `(${b.cell[0]+1},${b.cell[1]+1}) ${(b.conf*100).toFixed(0)}%` : `${(b.conf*100).toFixed(0)}%`;
        ctx.font = '11px system-ui';
        ctx.fillText(lbl, tx(b.cx) + 6, ty(b.cy) + 4);
      });
    }

    async function refresh() {
      try {
        const res = await fetch('/api/state');
        const s = await res.json();
        if (!calibLoaded && s.calibration) applyCalibrationToUI(s.calibration);

        const t = s.temperature_c !== null ? s.temperature_c.toFixed(1) + ' °C' : '--';
        const h = s.humidity_pct !== null ? s.humidity_pct.toFixed(1) + '%' : '--';
        document.getElementById('metrics').textContent =
          `Garrafas: ${s.bottle_count}/12 | Temp: ${t} | Umidade: ${h}`;

        const dbg = s.debug || {};
        document.getElementById('diagLine').textContent =
          `Brutas -> Crates: ${dbg.raw_crates || 0} | Beers: ${dbg.raw_bottles || 0} | Válidas na caixa: ${dbg.valid_bottles || 0} | Colisões: ${dbg.collisions || 0}`;
        document.getElementById('collisionWarn').textContent =
          (dbg.collisions || 0) > 0 ? `⚠ ${dbg.collisions} colisão(ões): ajuste as margens ou girar 90°` : '';

        const led = document.getElementById('led');
        led.className = 'badge ' + s.led_color;
        led.textContent = `${s.status} (${s.led_color})`;

        const gridEl = document.getElementById('grid');
        gridEl.innerHTML = '';
        s.grid.forEach((row, r) => row.forEach((val, c) => {
          const d = document.createElement('div');
          d.className = 'slot' + (val ? ' on' : '');
          d.textContent = val ? '🍺' : `${r+1},${c+1}`;
          gridEl.appendChild(d);
        }));

        drawDebug(s);

        if (s.llm_summary) {
          document.getElementById('summary').textContent =
            s.llm_summary + (s.llm_latency_ms ? ` (${s.llm_latency_ms} ms)` : '');
        }
        document.getElementById('btnAnalyze').disabled = s.llm_thinking;
        document.getElementById('btnAsk').disabled = s.llm_thinking;
      } catch (e) {}
    }

    async function analyze(withQuestion = false) {
      const q = withQuestion ? document.getElementById('question').value.trim() : '';
      document.getElementById('summary').textContent = 'Consultando Qwen3.5-0.8B...';
      await fetch('/api/analyze', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(q ? {question: q} : {})
      });
      if (withQuestion) document.getElementById('question').value = '';
      refresh();
    }

    reloadStream();
    setInterval(refresh, 350);
    refresh();
  </script>
</body>
</html>"""


@flask_app.route("/")
def index() -> str:
    return render_template_string(DASHBOARD_HTML, stream_port=STREAM_PORT)


@flask_app.route("/api/state", methods=["GET"])
def api_state():
    with state_lock:
        payload = dict(latest_state)
        payload["calibration"] = get_calibration_dict()
        return jsonify(payload)


@flask_app.route("/api/calibration", methods=["POST"])
def api_calibration():
    data = request.get_json(silent=True) or {}
    v = CFG["vision"]

    with state_lock:
        for key in ("flip_x", "flip_y", "swap_axes"):
            if key in data:
                v[key] = bool(data[key])

        for key in (
            "crate_confidence",
            "bottle_confidence",
            "inset_left",
            "inset_right",
            "inset_top",
            "inset_bottom",
        ):
            if key in data:
                v[key] = round(float(data[key]), 3)

        saved = False
        if data.get("save"):
            save_config(CFG, "config.yaml")
            saved = True

        # Reanalisa o último frame imediatamente para refletir na matriz física sem atraso
        if last_raw_detections is not None:
            new_state = analyze_crate(last_raw_detections, CFG)
            latest_state.update(new_state)
            stabilizer.reset_to(new_state)
        else:
            new_state = None

    if new_state is not None:
        push_crate_state_to_mcu(new_state)

    return jsonify({"ok": True, "saved": saved, "calibration": get_calibration_dict()})


@flask_app.route("/api/analyze", methods=["POST"])
def api_analyze():
    data = request.get_json(silent=True) or {}
    question = str(data.get("question", "")).strip() or None
    result = run_slm_analysis(user_question=question, reason="web_api")
    return jsonify(result)


def start_flask() -> None:
    host = str(SERVER_CFG.get("host", "0.0.0.0"))
    port = int(SERVER_CFG.get("port", 5000))
    flask_app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)


detector.on_detect_all(on_detections)


if __name__ == "__main__":
    print(
        f"[APP] Iniciando Beer Crate Counter | brick_conf={BRICK_CONFIDENCE} | "
        f"debounce={DEBOUNCE_SEC} | stream=:{STREAM_PORT}/embed | "
        f"SLM={slm_client.base_url}",
        flush=True,
    )
    push_crate_state_to_mcu(empty_crate_state(CFG))
    set_mcu_thinking(False)

    threading.Thread(target=mcu_poll_loop, daemon=True).start()
    threading.Thread(target=start_flask, daemon=True).start()

    App.run()
