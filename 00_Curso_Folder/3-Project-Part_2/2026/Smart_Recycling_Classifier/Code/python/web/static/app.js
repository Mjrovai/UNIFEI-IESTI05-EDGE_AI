let isContinuousEnabled = true;
let isBusy = false;
let frameTimer = null;

const CATEGORY_LABELS = {
  idle: "AGUARDANDO",
  plastic: "PLÁSTICO",
  paper: "PAPEL",
  glass: "VIDRO",
  metal: "METAL",
  organic: "ORGÂNICO",
  reject: "REJEITO",
  error: "ERRO",
  camera_error: "ERRO DE CÂMERA",
  invalid: "INVÁLIDO",
};

function mapMatrixIcon(category) {
  switch (category) {
    case "plastic":
      return "PL (Plástico)";
    case "paper":
      return "PA (Papel)";
    case "glass":
      return "VD (Vidro)";
    case "metal":
      return "MT (Metal)";
    case "organic":
      return "OR (Orgânico)";
    case "reject":
      return "X (Rejeito)";
    case "idle":
      return "• (Aguardando)";
    default:
      return "? (Erro)";
  }
}

function stopCameraPolling() {
  if (frameTimer !== null) {
    clearTimeout(frameTimer);
    frameTimer = null;
  }
}

function scheduleNextFrame() {
  if (isBusy || frameTimer !== null) return;
  frameTimer = setTimeout(() => {
    frameTimer = null;
    if (isBusy) return;
    const loader = new Image();
    loader.onload = () => {
      if (!isBusy) {
        const preview = document.getElementById("livePreview");
        if (preview) preview.src = loader.src;
        scheduleNextFrame();
      }
    };
    loader.onerror = () => {
      if (!isBusy) {
        frameTimer = setTimeout(() => {
          frameTimer = null;
          scheduleNextFrame();
        }, 800);
      }
    };
    loader.src = "/snapshot?t=" + Date.now();
  }, 150);
}

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function renderContinuousButton(enabled) {
  isContinuousEnabled = !!enabled;
  const btn = document.getElementById("btnContinuous");
  const label = document.getElementById("contVal");
  if (btn) {
    btn.textContent = isContinuousEnabled
      ? "Disparo por Mouse: ATIVADO"
      : "Disparo por Mouse: DESATIVADO";
    btn.className = isContinuousEnabled ? "toggle-on" : "toggle-off";
  }
  if (label) {
    label.textContent = isContinuousEnabled ? "ATIVADO" : "DESATIVADO";
  }
}

function renderStatus(data) {
  const wasBusy = isBusy;
  isBusy = !!data.busy;

  if (isBusy) {
    stopCameraPolling();
  } else if (wasBusy || frameTimer === null) {
    scheduleNextFrame();
  }

  const category = (data.category || "idle").toLowerCase();
  const badge = document.getElementById("categoryBadge");

  if (badge) {
    const labelText =
      data.category_label || CATEGORY_LABELS[category] || category.toUpperCase();
    badge.textContent = isBusy ? "PROCESSANDO..." : labelText;
    const knownClasses = [
      "plastic",
      "paper",
      "glass",
      "metal",
      "organic",
      "reject",
      "idle",
    ];
    badge.className =
      "badge " + (knownClasses.includes(category) ? category : "other");
  }

  setText("itemVal", data.item || "--");
  setText("reasonBox", data.reason || "--");

  const recyclableEl = document.getElementById("recyclableVal");
  if (recyclableEl) {
    if (category === "idle") {
      recyclableEl.textContent = "--";
    } else {
      recyclableEl.textContent = data.recyclable
        ? "SIM (Reciclável)"
        : "NÃO (Não reciclável)";
    }
  }

  setText(
    "matrixVal",
    isBusy ? "■ ■ ■ (Processando)" : mapMatrixIcon(category)
  );
  setText("latencyVal", data.latency_ms ? data.latency_ms + " ms" : "--");
  setText("sourceVal", data.source || "--");
  setText("timeVal", data.timestamp || "--");

  const sensPct =
    typeof data.sensitivity_pct === "number" ? data.sensitivity_pct : 50;
  const delaySec =
    typeof data.stabilization_delay_sec === "number"
      ? data.stabilization_delay_sec.toFixed(2)
      : "--";
  setText("sensitivityVal", `${sensPct}% (captura: ${delaySec}s)`);

  const sensBar = document.getElementById("sensitivityBar");
  if (sensBar) {
    sensBar.style.width = `${Math.max(1, Math.min(100, sensPct))}%`;
  }

  const mouseEl = document.getElementById("mouseStatusVal");
  if (mouseEl) {
    const connected = !!data.mouse_connected;
    mouseEl.textContent = connected ? "Conectado" : "Desconectado";
    mouseEl.className = connected ? "pill-ok" : "pill-warn";
  }

  const btnAnalyze = document.getElementById("btnAnalyze");
  if (btnAnalyze) btnAnalyze.disabled = isBusy;

  if (typeof data.continuous_enabled === "boolean") {
    renderContinuousButton(data.continuous_enabled);
  }
}

async function pollStatus() {
  try {
    const res = await fetch("/api/status");
    if (res.ok) {
      renderStatus(await res.json());
    }
  } catch (_) {}
}

async function toggleContinuous() {
  const btn = document.getElementById("btnContinuous");
  if (btn) btn.disabled = true;
  try {
    const res = await fetch("/api/continuous", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: !isContinuousEnabled }),
    });
    const data = await res.json();
    renderContinuousButton(data.continuous_enabled);
    setText(
      "statusMsg",
      data.continuous_enabled
        ? "Disparo automático pelo sensor do mouse ativado."
        : "Disparo automático desativado (somente botão manual)."
    );
  } catch (_) {
    setText("statusMsg", "Falha ao alterar modo de disparo.");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function analyzeCamera() {
  isBusy = true;
  stopCameraPolling();
  const btn = document.getElementById("btnAnalyze");
  if (btn) btn.disabled = true;
  setText(
    "statusMsg",
    "Captura pausada. Classificando resíduo no Qwen3.5-0.8B..."
  );
  try {
    const res = await fetch("/classify-camera", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    renderStatus(await res.json());
    setText(
      "statusMsg",
      "Classificação concluída. Captura da câmera retomada."
    );
  } catch (e) {
    isBusy = false;
    scheduleNextFrame();
    setText("statusMsg", "Erro na classificação: " + e);
  } finally {
    if (btn) btn.disabled = false;
  }
}

function analyzeUpload(event) {
  const file = event.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = async () => {
    isBusy = true;
    stopCameraPolling();
    const payload = {
      image_base64: reader.result.split(",")[1],
    };
    const btn = document.getElementById("btnAnalyze");
    if (btn) btn.disabled = true;
    setText("statusMsg", "Captura pausada. Analisando imagem enviada...");
    try {
      const res = await fetch("/classify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      renderStatus(await res.json());
      setText(
        "statusMsg",
        "Análise concluída. Captura da câmera retomada."
      );
    } catch (e) {
      isBusy = false;
      scheduleNextFrame();
      setText("statusMsg", "Erro no envio: " + e);
    } finally {
      if (btn) btn.disabled = false;
      event.target.value = "";
    }
  };
  reader.readAsDataURL(file);
}

document.addEventListener("DOMContentLoaded", () => {
  const btnAnalyze = document.getElementById("btnAnalyze");
  const btnContinuous = document.getElementById("btnContinuous");
  const fileInput = document.getElementById("fileInput");

  if (btnAnalyze) btnAnalyze.addEventListener("click", analyzeCamera);
  if (btnContinuous) btnContinuous.addEventListener("click", toggleContinuous);
  if (fileInput) fileInput.addEventListener("change", analyzeUpload);

  pollStatus();
  setInterval(pollStatus, 2000);
  scheduleNextFrame();
});

