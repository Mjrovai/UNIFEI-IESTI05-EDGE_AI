"""
cold-chain-guard: Monitor Inteligente de Carnes Embaladas a Vacuo no Arduino UNO Q.
Arquitetura Dual-Brain + RAG Hibrido + Structured Output (GBNF) + Flask (:7000).
"""
import csv
import json
import os
import threading
import time
import yaml
from flask import Flask, jsonify, render_template_string, request
from arduino.app_utils import App, Bridge

from inference import ColdChainEvaluator

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config.yaml")

with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)

DATA_DIR = os.path.join(BASE_DIR, CONFIG["logging"]["data_dir"])
CSV_PATH = os.path.join(BASE_DIR, CONFIG["logging"]["csv_file"])
JSONL_PATH = os.path.join(BASE_DIR, CONFIG["logging"]["jsonl_file"])
os.makedirs(DATA_DIR, exist_ok=True)

evaluator = ColdChainEvaluator(BASE_DIR, CONFIG)
state_lock = threading.Lock()
latest_record = None
manual_hold_until = 0.0
manual_risk_code = 0.0

CSV_HEADERS = [
    "timestamp",
    "source",
    "temp_c",
    "humidity_pct",
    "door_open",
    "door_open_sec",
    "risk",
    "diagnosis",
    "action",
    "engine",
    "rag_mode",
    "rag_sources",
    "rag_ms",
    "attempts",
    "latency_ms",
    "prompt_tps",
    "gen_tps",
    "ram_available_mb",
    "soc_temp_c",
]


def persist_record(record: dict) -> None:
    t = record["telemetry"]
    v = record["verdict"]
    m = record["meta"]

    file_exists = os.path.exists(CSV_PATH)
    with open(CSV_PATH, "a", newline="", encoding="utf-8") as cf:
        writer = csv.DictWriter(cf, fieldnames=CSV_HEADERS)
        if not file_exists:
            writer.writeheader()
        writer.writerow(
            {
                "timestamp": record["timestamp"],
                "source": record["source"],
                "temp_c": t["temp_c"],
                "humidity_pct": t["humidity_pct"],
                "door_open": t["door_open"],
                "door_open_sec": t["door_open_sec"],
                "risk": v["risk"],
                "diagnosis": v["diagnosis"],
                "action": v["action"],
                "engine": m["engine"],
                "rag_mode": m["rag_mode"],
                "rag_sources": ",".join(m.get("rag_sources") or []),
                "rag_ms": m["rag_ms"],
                "attempts": m["attempts"],
                "latency_ms": m["latency_ms"],
                "prompt_tps": m["prompt_tps"],
                "gen_tps": m["gen_tps"],
                "ram_available_mb": m["ram_available_mb"],
                "soc_temp_c": m["soc_temp_c"],
            }
        )

    with open(JSONL_PATH, "a", encoding="utf-8") as jf:
        jf.write(json.dumps(record, ensure_ascii=False) + "\n")


def process_evaluation(
    temp_c: float,
    humidity_pct: float,
    door_open: bool,
    door_open_sec: int,
    source: str,
) -> dict:
    global latest_record
    record = evaluator.evaluate(
        temp_c=float(temp_c),
        humidity_pct=float(humidity_pct),
        door_open=bool(door_open),
        door_open_sec=int(door_open_sec),
        source=source,
    )
    with state_lock:
        latest_record = record
        persist_record(record)

    v = record["verdict"]
    m = record["meta"]
    print(
        f"[{source}] T={temp_c:.1f}C H={humidity_pct:.1f}% door={door_open}({door_open_sec}s) "
        f"-> {v['risk'].upper()} ({m['engine']}/{m['rag_mode']} {m['rag_sources']}, {m['latency_ms']}ms)"
    )
    return record



def bridge_door_alert(temp_c, humidity_pct, door_open, door_open_sec, persist_flag) -> float:
    global latest_record
    record = evaluator.build_door_realtime_record(
        temp_c=float(temp_c),
        humidity_pct=float(humidity_pct),
        door_open=bool(int(door_open)),
        door_open_sec=int(door_open_sec),
    )
    with state_lock:
        latest_record = record
        if int(persist_flag) == 1:
            persist_record(record)
    if int(persist_flag) == 1:
        print(
            f"[door_realtime] door={bool(int(door_open))}({int(door_open_sec)}s) "
            f"-> {record['verdict']['risk'].upper()} (sem SLM)"
        )
    return float(record["risk_code"])


def bridge_evaluate(temp_c, humidity_pct, door_open, door_open_sec) -> float:
    if time.time() < manual_hold_until:
        return float(manual_risk_code)
    record = process_evaluation(
        temp_c=temp_c,
        humidity_pct=humidity_pct,
        door_open=bool(int(door_open)),
        door_open_sec=int(door_open_sec),
        source="bridge",
    )
    return float(record["risk_code"])


app = Flask(__name__)

DASHBOARD_HTML = """<!doctype html>
<html lang="pt-br">
<head>
  <meta charset="utf-8">
  <title>Cold-Chain Guard — Carnes a Vácuo (UNO Q)</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 920px; margin: 24px auto; padding: 0 16px; background: #0f172a; color: #e2e8f0; }
    .card { background: #1e293b; border-radius: 10px; padding: 16px 20px; margin-bottom: 16px; }
    .badge { display: inline-block; padding: 5px 12px; border-radius: 999px; font-weight: 700; text-transform: uppercase; font-size: 12px; }
    .low { background: #16a34a; color: #fff; }
    .medium { background: #d97706; color: #fff; }
    .high { background: #dc2626; color: #fff; }
    .tag { display: inline-block; padding: 3px 8px; border-radius: 6px; background: #334155; font-size: 12px; color: #93c5fd; margin-left: 6px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-top: 12px; }
    .metric { background: #0f172a; padding: 12px; border-radius: 8px; }
    .label { font-size: 12px; color: #94a3b8; }
    .value { font-size: 20px; font-weight: 700; margin-top: 4px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 8px; border-bottom: 1px solid #334155; }
    .ask-row { display: flex; gap: 8px; margin-top: 8px; }
    input[type=text] { flex: 1; padding: 10px; border-radius: 8px; border: 1px solid #334155; background: #0f172a; color: #e2e8f0; }
    button { padding: 10px 16px; border-radius: 8px; border: none; background: #2563eb; color: #fff; font-weight: 600; cursor: pointer; }
    button:disabled { opacity: 0.5; cursor: wait; }
  </style>
</head>
<body>
  <h1>🥩❄️ Cold-Chain Guard — Carnes Embaladas a Vácuo</h1>
  <p class="label">Faixa ótima: <strong>0,0 °C a 2,0 °C</strong> (máx. legal 4,0 °C) · Controle de Perda de Água &amp; Alarme de Porta em Tempo Real</p>
  <div class="card" id="status-card">Carregando status...</div>

  <div class="card">
    <h3>📚 Consultar Manual Técnico (RAG Local)</h3>
    <div class="ask-row">
      <input id="q-input" type="text" placeholder="Ex.: Por que a carne embalada a vácuo solta água quando a porta fica aberta?" />
      <button id="q-btn" onclick="askManual()">Perguntar</button>
    </div>
    <div id="q-out" style="margin-top:12px;font-size:14px;color:#cbd5e1;"></div>
  </div>

  <div class="card">
    <h3>Histórico Recente</h3>
    <table>
      <thead><tr><th>Hora</th><th>Temp</th><th>Umid</th><th>Porta</th><th>Risco</th><th>RAG / Motor</th><th>Perf</th></tr></thead>
      <tbody id="history-body"></tbody>
    </table>
  </div>

  <script>
    async function refresh() {
      const s = await fetch('/status').then(r => r.json());
      const card = document.getElementById('status-card');
      if (!s.latest) {
        card.innerHTML = '<p>Aguardando primeira leitura do MCU ou teste em <code>/evaluate</code>...</p>';
      } else {
        const d = s.latest;
        const r = d.verdict.risk;
        const srcs = (d.meta.rag_sources || []).join(', ') || '-';
        card.innerHTML = `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
            <div>
              <span class="badge ${r}">${r}</span>
              <span class="tag">${d.meta.engine} · ${d.meta.rag_mode} [${srcs}]</span>
            </div>
            <span class="label">${d.timestamp} · ${d.meta.latency_ms} ms (${d.meta.prompt_tps ?? '-'} / ${d.meta.gen_tps ?? '-'} tok/s)</span>
          </div>
          <p><strong>Diagnóstico:</strong> ${d.verdict.diagnosis}</p>
          <p><strong>Ação:</strong> ${d.verdict.action}</p>
          <div class="grid">
            <div class="metric"><div class="label">Temperatura</div><div class="value">${d.telemetry.temp_c} °C</div></div>
            <div class="metric"><div class="label">Umidade</div><div class="value">${d.telemetry.humidity_pct} %</div></div>
            <div class="metric"><div class="label">Porta</div><div class="value">${d.telemetry.door_open ? 'ABERTA (' + d.telemetry.door_open_sec + 's)' : 'FECHADA'}</div></div>
            <div class="metric"><div class="label">RAM Livre / SoC</div><div class="value">${d.meta.ram_available_mb ?? '-'} MB / ${d.meta.soc_temp_c ?? '-'} °C</div></div>
          </div>`;
      }
      const h = await fetch('/history?limit=10').then(r => r.json());
      const tbody = document.getElementById('history-body');
      tbody.innerHTML = h.items.slice().reverse().map(x => `
        <tr>
          <td>${x.timestamp.slice(11, 19)}</td>
          <td>${x.telemetry.temp_c}°C</td>
          <td>${x.telemetry.humidity_pct}%</td>
          <td>${x.telemetry.door_open ? x.telemetry.door_open_sec + 's' : 'Fechada'}</td>
          <td><span class="badge ${x.verdict.risk}">${x.verdict.risk}</span></td>
          <td>${x.meta.engine} [${(x.meta.rag_sources || []).join(',')}]</td>
          <td>${x.meta.latency_ms}ms (${x.meta.gen_tps ?? '-'} t/s)</td>
        </tr>`).join('');
    }

    async function askManual() {
      const inp = document.getElementById('q-input');
      const btn = document.getElementById('q-btn');
      const out = document.getElementById('q-out');
      const q = inp.value.trim();
      if (!q) return;
      btn.disabled = true;
      out.innerHTML = 'Consultando base RAG + Qwen3.5-0.8B...';
      try {
        const res = await fetch('/ask', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({question: q})
        }).then(r => r.json());
        if (res.error) {
          out.innerHTML = `<span style="color:#f87171;">Erro: ${res.error}</span>`;
        } else {
          out.innerHTML = `<p>${res.answer}</p><div class="label">Fontes: [${res.sources.join(', ')}] · modo: ${res.rag_mode} (RAG ${res.rag_ms} ms) · total: ${res.latency_ms} ms · ${res.prompt_tps}/${res.gen_tps} tok/s</div>`;
        }
      } catch (e) {
        out.innerHTML = `<span style="color:#f87171;">Falha na consulta: ${e}</span>`;
      }
      btn.disabled = false;
    }

    refresh();
    setInterval(refresh, 1500);
  </script>
</body>
</html>"""


@app.route("/", methods=["GET"])
def index():
    return render_template_string(DASHBOARD_HTML)


@app.route("/status", methods=["GET"])
def status():
    with state_lock:
        return jsonify(
            {
                "status": "ok",
                "llm_url": evaluator.llm_url,
                "emb_url": evaluator.rag.emb_url,
                "rag_chunks": len(evaluator.rag.chunks),
                "latest": latest_record,
            }
        )


@app.route("/history", methods=["GET"])
def history():
    limit = min(int(request.args.get("limit", 50)), 500)
    items = []
    if os.path.exists(JSONL_PATH):
        with state_lock:
            with open(JSONL_PATH, "r", encoding="utf-8") as jf:
                lines = jf.readlines()[-limit:]
        for line in lines:
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return jsonify({"count": len(items), "items": items})


@app.route("/evaluate", methods=["POST"])
def evaluate_http():
    global manual_hold_until, manual_risk_code
    data = request.get_json(silent=True) or {}
    try:
        temp_c = float(data["temp_c"])
        humidity_pct = float(data["humidity_pct"])
        door_open = bool(data.get("door_open", False))
        door_open_sec = int(data.get("door_open_sec", 0))
    except (KeyError, TypeError, ValueError) as exc:
        return jsonify({"error": f"Payload invalido: {exc}"}), 400

    record = process_evaluation(
        temp_c=temp_c,
        humidity_pct=humidity_pct,
        door_open=door_open,
        door_open_sec=door_open_sec,
        source="http",
    )
    manual_risk_code = float(record["risk_code"])
    manual_hold_until = time.time() + 45.0
    try:
        Bridge.call("set_risk_visuals", int(record["risk_code"]))
    except Exception as exc:
        print(f"[bridge push warn] {exc}")
    return jsonify(record)


@app.route("/ask", methods=["POST"])
def ask_manual():
    data = request.get_json(silent=True) or {}
    question = str(data.get("question", "")).strip()
    if not question:
        return jsonify({"error": "Campo 'question' obrigatorio."}), 400
    try:
        return jsonify(evaluator.ask_manual(question))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


def run_flask():
    app.run(
        host=CONFIG["flask"]["host"],
        port=int(CONFIG["flask"]["port"]),
        threaded=True,
        use_reloader=False,
    )


def loop():
    time.sleep(0.5)


Bridge.provide("evaluate", bridge_evaluate)
Bridge.provide("door_alert", bridge_door_alert)
threading.Thread(target=run_flask, daemon=True).start()

print(f"[init] llama-server target: {evaluator.llm_url}")
print(f"[init] embedding target:    {evaluator.rag.emb_url} ({len(evaluator.rag.chunks)} chunks)")
print(f"[init] Bridge 'evaluate' registered, Flask on :{CONFIG['flask']['port']}")

App.run(user_loop=loop)
