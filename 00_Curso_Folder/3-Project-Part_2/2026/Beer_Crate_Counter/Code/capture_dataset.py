#!/usr/bin/env python3
"""
Ferramenta Web para coleta de dataset com câmera USB na Arduino UNO Q.
Salva imagens limpas automaticamente em ~/beer_crate_dataset/<categoria>/.
"""

import io
import os
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

import cv2
from flask import Flask, Response, jsonify, request, send_file

# ── Configurações ───────────────────────────────────────────────────────────
BASE_DIR = Path.home() / "beer_crate_dataset"
CAMERA_INDEX = 0
FRAME_WIDTH = 640
FRAME_HEIGHT = 480
HOST = "0.0.0.0"
PORT = 5050

CATEGORIES = [
    ("vazia_0", "Caixa Vazia (0 garrafas)"),
    ("cheia_12", "Caixa Cheia (12 garrafas)"),
    ("meia_6", "Meia Caixa (6 garrafas)"),
    ("parcial", "Parcial (1 a 11 garrafas)"),
    ("negativo", "Negativo (sem caixa / fundo)"),
]

for folder_name, _ in CATEGORIES:
    (BASE_DIR / folder_name).mkdir(parents=True, exist_ok=True)

# ── Captura contínua em thread separada (evita lag de buffer do OpenCV) ─────
frame_lock = threading.Lock()
latest_raw_frame = None
camera_ready = False


def open_usb_camera() -> cv2.VideoCapture | None:
    """Varre todos os /dev/video* disponíveis e testa MJPG com fallback automático."""
    dev_nodes = sorted(
        Path("/dev").glob("video*"),
        key=lambda p: int(p.name.replace("video", "")) if p.name.replace("video", "").isdigit() else 999,
    )
    indices = [int(p.name.replace("video", "")) for p in dev_nodes if p.name.replace("video", "").isdigit()]
    if CAMERA_INDEX in indices:
        indices.remove(CAMERA_INDEX)
        indices.insert(0, CAMERA_INDEX)

    attempts = [
        (cv2.CAP_V4L2, True, "V4L2+MJPG"),
        (cv2.CAP_ANY, True, "AUTO+MJPG"),
        (cv2.CAP_ANY, False, "AUTO+NATIVO"),
    ]

    for idx in indices:
        for backend, use_mjpg, tag in attempts:
            cap = cv2.VideoCapture(idx, backend)
            if not cap.isOpened():
                cap.release()
                continue
            if use_mjpg:
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            ok, frame = cap.read()
            if ok and frame is not None:
                print(f"[CAM] Câmera USB aberta em /dev/video{idx} ({tag} {FRAME_WIDTH}x{FRAME_HEIGHT})", flush=True)
                return cap
            cap.release()
    return None

def camera_loop() -> None:
    global latest_raw_frame, camera_ready
    cap = None
    fail_count = 0

    while True:
        if cap is None or not cap.isOpened():
            camera_ready = False
            cap = open_usb_camera()
            if cap is None:
                print("[AVISO] Aguardando câmera USB...", flush=True)
                time.sleep(1.0)
                continue
            camera_ready = True
            fail_count = 0

        ok, frame = cap.read()
        if ok and frame is not None:
            fail_count = 0
            with frame_lock:
                latest_raw_frame = frame
        else:
            fail_count += 1
            time.sleep(0.05)
            # Após 10 falhas seguidas (~0.5s), libera e reabre a câmera automaticamente
            if fail_count >= 10:
                print("[AVISO] Perda de sinal ao mover a câmera. Reconectando...", flush=True)
                cap.release()
                cap = None

def draw_guide_overlay(frame):
    """Desenha uma grade guia 4x3 apenas no preview (a foto salva continua limpa)."""
    vis = frame.copy()
    h, w = vis.shape[:2]
    x1, y1 = int(w * 0.12), int(h * 0.12)
    x2, y2 = int(w * 0.88), int(h * 0.88)

    # Borda externa da caixa guia
    cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 255, 120), 2)
    # 3 divisórias verticais (4 colunas)
    for c in range(1, 4):
        x = x1 + int((x2 - x1) * c / 4)
        cv2.line(vis, (x, y1), (x, y2), (0, 255, 120), 1)
    # 2 divisórias horizontais (3 linhas)
    for r in range(1, 3):
        y = y1 + int((y2 - y1) * r / 3)
        cv2.line(vis, (x1, y), (x2, y), (0, 255, 120), 1)
    return vis


def get_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    total = 0
    for folder_name, _ in CATEGORIES:
        n = len(list((BASE_DIR / folder_name).glob("*.jpg")))
        counts[folder_name] = n
        total += n
    counts["total"] = total
    return counts


# ── Servidor Web Flask ──────────────────────────────────────────────────────
app = Flask(__name__)

HTML_PAGE = """<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Dataset Capture — Beer Crate 4×3</title>
  <style>
    body { font: 15px system-ui, sans-serif; max-width: 900px; margin: 1.2rem auto; padding: 0 1rem; background: #f8fafc; color: #0f172a; }
    .layout { display: grid; grid-template-columns: 1.4fr 1fr; gap: 1rem; }
    @media (max-width: 720px) { .layout { grid-template-columns: 1fr; } }
    .card { background: #fff; border: 1px solid #cbd5e1; border-radius: 10px; padding: 1rem; }
    img { width: 100%; border-radius: 8px; background: #000; display: block; }
    select, button { width: 100%; padding: .75rem; font: inherit; border-radius: 8px; margin-top: .5rem; }
    select { border: 1px solid #94a3b8; background: #fff; }
    .btn-snap { background: #16a34a; color: #fff; border: 0; font-weight: 700; font-size: 1.05rem; cursor: pointer; }
    .btn-snap:active { transform: scale(0.98); background: #15803d; }
    .btn-zip { background: #0f172a; color: #fff; border: 0; font-weight: 600; cursor: pointer; margin-top: .8rem; }
    .flash { animation: flashAnim .25s ease; }
    @keyframes flashAnim { 0% { opacity: 0.3; } 100% { opacity: 1; } }
    .status { margin-top: .6rem; padding: .55rem; border-radius: 6px; background: #f1f5f9; font-size: .85rem; min-height: 1.4rem; }
    ul { list-style: none; padding: 0; margin: .6rem 0 0; font-size: .9rem; }
    li { display: flex; justify-content: space-between; padding: .3rem 0; border-bottom: 1px solid #e2e8f0; }
    label.chk { display: flex; align-items: center; gap: .45rem; margin-top: .6rem; font-size: .88rem; cursor: pointer; }
  </style>
</head>
<body>
  <h2>📸 Captura de Dataset — Caixa de Cerveja 4×3</h2>
  <div class="layout">
    <div class="card">
      <img id="stream" src="/video_feed?guide=1" alt="Preview câmera USB">
      <label class="chk">
        <input type="checkbox" id="guide" checked onchange="toggleGuide()">
        Mostrar grade guia 4×3 no preview (não aparece na foto salva)
      </label>
    </div>
    <div class="card">
      <label for="cat"><b>Categoria da foto:</b></label>
      <select id="cat">
        {% for key, label in categories %}
        <option value="{{ key }}">{{ label }}</option>
        {% endfor %}
      </select>

      <button class="btn-snap" id="snapBtn" onclick="capturePhoto()">📸 Tirar Foto (Espaço)</button>
      <div class="status" id="status">Pronto para capturar.</div>

      <h4 style="margin: 1rem 0 .2rem">Fotos salvas em ~/beer_crate_dataset</h4>
      <ul id="counts"></ul>

      <button class="btn-zip" onclick="window.location.href='/download_zip'">📦 Baixar Tudo (.zip para Roboflow)</button>
    </div>
  </div>

  <script>
    function toggleGuide() {
      const g = document.getElementById('guide').checked ? '1' : '0';
      document.getElementById('stream').src = '/video_feed?guide=' + g + '&t=' + Date.now();
    }

    function renderCounts(counts) {
      const ul = document.getElementById('counts');
      ul.innerHTML = '';
      for (const [k, v] of Object.entries(counts)) {
        const li = document.createElement('li');
        li.innerHTML = `<span>${k === 'total' ? '<b>TOTAL</b>' : k}</span><span><b>${v}</b></span>`;
        ul.appendChild(li);
      }
    }

    async function capturePhoto() {
      const btn = document.getElementById('snapBtn');
      const stream = document.getElementById('stream');
      const status = document.getElementById('status');
      const category = document.getElementById('cat').value;

      btn.disabled = true;
      stream.classList.remove('flash');
      void stream.offsetWidth;
      stream.classList.add('flash');

      try {
        const r = await fetch('/capture', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ category })
        });
        const d = await r.json();
        if (d.ok) {
          status.textContent = `✅ Salva: ${d.relative_path}`;
          renderCounts(d.counts);
        } else {
          status.textContent = `❌ Erro: ${d.error}`;
        }
      } catch (e) {
        status.textContent = `❌ Falha de conexão: ${e}`;
      } finally {
        btn.disabled = false;
      }
    }

    document.addEventListener('keydown', (e) => {
      if (e.code === 'Space' && document.activeElement.tagName !== 'SELECT') {
        e.preventDefault();
        capturePhoto();
      }
    });

    fetch('/stats').then(r => r.json()).then(renderCounts);
  </script>
</body>
</html>
"""


@app.route("/")
def index():
    from flask import render_template_string
    return render_template_string(HTML_PAGE, categories=CATEGORIES)


@app.route("/video_feed")
def video_feed():
    show_guide = request.args.get("guide", "1") == "1"

    def gen():
        while True:
            with frame_lock:
                frame = None if latest_raw_frame is None else latest_raw_frame.copy()
            if frame is not None:
                if show_guide:
                    frame = draw_guide_overlay(frame)
                ok, jpg = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                if ok:
                    yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg.tobytes() + b"\r\n"
            time.sleep(0.08)

    return Response(gen(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/capture", methods=["POST"])
def capture():
    payload = request.get_json(silent=True) or {}
    valid_keys = {k for k, _ in CATEGORIES}
    category = payload.get("category", "parcial")
    if category not in valid_keys:
        category = "parcial"

    with frame_lock:
        frame = None if latest_raw_frame is None else latest_raw_frame.copy()

    if frame is None:
        return jsonify({"ok": False, "error": "Câmera sem frame disponível."}), 503

    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    filename = f"{category}_{ts}.jpg"
    out_path = BASE_DIR / category / filename
    cv2.imwrite(str(out_path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 95])

    return jsonify({
        "ok": True,
        "relative_path": f"{category}/{filename}",
        "counts": get_counts(),
    })


@app.route("/stats")
def stats():
    return jsonify(get_counts())


@app.route("/download_zip")
def download_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for img_path in sorted(BASE_DIR.rglob("*.jpg")):
            zf.write(img_path, arcname=img_path.relative_to(BASE_DIR))
    buf.seek(0)
    return send_file(
        buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name="beer_crate_dataset.zip",
    )


if __name__ == "__main__":
    threading.Thread(target=camera_loop, daemon=True).start()
    print(f"[WEB] Salvando fotos em: {BASE_DIR}", flush=True)
    print(f"[WEB] Acesse http://<UNO_Q_IP>:{PORT}/", flush=True)
    app.run(host=HOST, port=PORT, threaded=True, use_reloader=False)
