/* Verdant dashboard logic.
 *
 * Polling, not WebSockets: the control loop already competes with the model for
 * the single llama.cpp slot, and a 2 s poll of a few hundred bytes is cheaper
 * and far more robust than keeping a socket alive across an MPU restart.
 *
 * Every fetch is wrapped so a restarting app shows "sem dados" instead of
 * freezing the page with a broken promise.
 */

const REFRESH_MS = 2000;
const CHART_POINTS = 120;

const state = {
  history: [],
  timer: null,
  lastOk: 0,
};

const $ = (id) => document.getElementById(id);

function fmt(value, digits = 1, unit = "") {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "--";
  return Number(value).toFixed(digits) + unit;
}

async function getJSON(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function chipClass(status) {
  const map = { ok: "ok", watch: "watch", alert: "alert", low: "low", high: "high", borderline_low: "low", borderline_high: "high" };
  return map[status] || "unknown";
}

function setChip(el, text, status) {
  el.textContent = text;
  el.className = "chip " + chipClass(status);
}

function setLamp(id, on) {
  const lamp = document.querySelector(`#${id} .lamp`);
  if (lamp) lamp.classList.toggle("on", !!on);
}

/* ------------------------------------------------------------------ state */
function render(snapshot) {
  const climate = snapshot.climate || {};
  const assessment = snapshot.assessment || {};
  const status = assessment.status || {};
  const targets = (snapshot.plant || {}).targets || {};
  const actuators = snapshot.actuators || {};

  $("temp").textContent = fmt(climate.temp_c, 1);
  $("rh").textContent = fmt(climate.rh_pct, 0);
  $("vpd").textContent = fmt(climate.vpd_kpa, 2);
  $("pressure").textContent = fmt(climate.pressure_hpa, 0);

  setChip($("temp-status"), status.temp || "--", status.temp);
  setChip($("rh-status"), status.humidity || "--", status.humidity);
  setChip($("vpd-status"), status.vpd || "--", status.vpd);
  setChip($("p-trend"), climate.pressure_trend || "--", climate.pressure_trend === "falling" ? "watch" : "ok");

  if (targets.temp_c) $("temp-target").textContent = `alvo ${targets.temp_c[0]}-${targets.temp_c[1]} C`;
  if (targets.rh_pct) $("rh-target").textContent = `alvo ${targets.rh_pct[0]}-${targets.rh_pct[1]} %`;
  if (targets.vpd_kpa) $("vpd-target").textContent = `alvo ${targets.vpd_kpa[0]}-${targets.vpd_kpa[1]} kPa`;
  $("dew").textContent = climate.dew_point_c !== null && climate.dew_point_c !== undefined
    ? `orvalho ${fmt(climate.dew_point_c, 1)} C` : "";

  /* actuators */
  $("pump-state").textContent = actuators.pump_on ? `ligada ${actuators.pump_minutes} min` : "desligada";
  setLamp("act-pump", actuators.pump_on);
  $("fan-state").textContent = `${actuators.fan_pct || 0} %`;
  setLamp("act-fan", (actuators.fan_pct || 0) > 0);
  $("light-state").textContent = `${actuators.light_pct || 0} %`;
  setLamp("act-light", (actuators.light_pct || 0) > 0);

  const budget = snapshot.budget || {};
  $("pump-budget").textContent = budget.remaining_min !== undefined
    ? `orcamento: ${budget.remaining_min} de ${budget.max_min_per_hour} min/h` : "";

  /* mode + badges */
  const mode = snapshot.mode || "auto";
  const modeBadge = $("mode-badge");
  modeBadge.textContent = mode === "auto" ? "auto (SLM)" : "local (MCU)";
  modeBadge.className = "badge " + (mode === "auto" ? "badge-ok" : "badge-watch");
  document.querySelectorAll("[data-mode]").forEach((button) => {
    button.classList.toggle("active", button.dataset.mode === mode);
  });

  const model = snapshot.model || {};
  $("model-badge").textContent = model.breaker && model.breaker.open
    ? `modelo: pausado ${model.breaker.retry_in_s}s` : "modelo: ok";

  const age = snapshot.sensor_age_s;
  $("age-badge").textContent = age === null || age === undefined ? "sensores: --" : `sensores: ${age}s`;
  $("age-badge").className = "badge " + (snapshot.sensor_stale ? "badge-alert" : "");

  document.querySelectorAll(".card").forEach((card) => card.classList.toggle("stale", !!snapshot.sensor_stale));

  /* last decision */
  const decision = snapshot.last_decision || {};
  $("advice").textContent = actuators.reason || "sem recomendacao ainda";
  $("diagnosis").textContent = actuators.diagnosis || "--";
  $("severity").textContent = decision.severity || "--";
  $("trigger").textContent = decision.trigger || "--";
  $("decision-at").textContent = (decision.at || "--").replace("T", " ");
  $("decision-source").textContent = decision.source || "--";
  $("decision-source").className = "badge " + (decision.source === "llm" ? "badge-ok" : "badge-watch");

  const latency = snapshot.latency || {};
  $("llm-latency").textContent = latency.model && latency.model.mean_ms !== undefined
    ? `${(latency.model.mean_ms / 1000).toFixed(1)} s (p95 ${(latency.model.p95_ms / 1000).toFixed(1)} s)` : "--";
  $("e2e-latency").textContent = latency.end_to_end && latency.end_to_end.mean_ms !== undefined
    ? `${(latency.end_to_end.mean_ms / 1000).toFixed(1)} s` : "--";
  $("confidence").textContent = actuators.confidence !== undefined ? fmt(actuators.confidence, 2) : "--";

  /* diagnostics */
  const counters = snapshot.counters || {};
  const host = snapshot.host || {};
  const lastMetrics = snapshot.last_metrics || {};
  $("diag-count").textContent = `${counters.decisions || 0} (${counters.llm_decisions || 0} pelo SLM)`;
  $("diag-fallback").textContent = String(counters.fallback_decisions || 0);
  $("diag-sensors").textContent = (climate.sources && climate.sources.temp) || "--";
  $("diag-rss").textContent = host.rss_mb !== null && host.rss_mb !== undefined ? `${host.rss_mb} MB` : "--";
  $("diag-soc").textContent = host.cpu_temp_c !== null && host.cpu_temp_c !== undefined
    ? `${host.cpu_temp_c} C` : "n/d neste host";
  $("tok-rate").textContent = lastMetrics.predicted_tok_per_s
    ? `${fmt(lastMetrics.predicted_tok_per_s, 1)} tok/s` : "--";
  $("plant-label").textContent = (snapshot.plant || {}).label || "--";
}

/* ---------------------------------------------------------------- history */
function drawChart(points) {
  const canvas = $("chart");
  const ctx = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  ctx.clearRect(0, 0, width, height);

  if (!points || points.length < 2) {
    ctx.fillStyle = "#8fa79a";
    ctx.font = "13px sans-serif";
    ctx.fillText("coletando amostras...", 16, height / 2);
    return;
  }

  const series = [
    { key: "temp", color: "#f5b83d" },
    { key: "rh", color: "#5aa9f5" },
    { key: "vpd", color: "#46d17d" },
  ];

  ctx.strokeStyle = "#2a3630";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i += 1) {
    const y = (height / 4) * i;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }

  series.forEach((s) => {
    const values = points.map((p) => p[s.key]).filter((v) => v !== null && v !== undefined);
    if (values.length < 2) return;
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    ctx.beginPath();
    ctx.strokeStyle = s.color;
    ctx.lineWidth = 2;
    points.forEach((point, index) => {
      const value = point[s.key];
      if (value === null || value === undefined) return;
      const x = (index / (points.length - 1)) * width;
      const y = height - ((value - min) / span) * (height - 24) - 12;
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  });

  $("chart-note").textContent = `${points.length} amostras (2 s cada)`;
}

/* -------------------------------------------------------------------- chat */
async function ask(question) {
  const log = $("chat-log");
  const mine = document.createElement("p");
  mine.className = "msg user";
  mine.textContent = question;
  log.appendChild(mine);

  const thinking = document.createElement("p");
  thinking.className = "msg bot";
  thinking.textContent = "consultando o modelo local...";
  log.appendChild(thinking);
  log.scrollTop = log.scrollHeight;

  const started = performance.now();
  try {
    const data = await getJSON(`/api/ask/${encodeURIComponent(question)}`);
    thinking.textContent = data.answer || data.error || "sem resposta";
    thinking.className = data.error ? "msg bot err" : "msg bot";
    if (data.tool_calls && data.tool_calls.length) {
      const tools = document.createElement("p");
      tools.className = "muted";
      tools.textContent = `ferramentas: ${data.tool_calls.join(", ")}`;
      log.appendChild(tools);
    }
    $("chat-note").textContent = `resposta em ${((performance.now() - started) / 1000).toFixed(1)} s`;
  } catch (error) {
    thinking.textContent = `falha: ${error.message}`;
    thinking.className = "msg bot err";
  }
  log.scrollTop = log.scrollHeight;
}

/* ----------------------------------------------------------------- actions */
async function act(path, note) {
  try {
    const data = await getJSON(path);
    if (note) note.textContent = JSON.stringify(data).slice(0, 160);
    return data;
  } catch (error) {
    if (note) note.textContent = `falha: ${error.message}`;
    return null;
  }
}

function bindActions() {
  document.querySelectorAll("[data-mode]").forEach((button) => {
    button.addEventListener("click", () => act(`/api/mode/${button.dataset.mode}`, $("mode-note")));
  });

  document.querySelectorAll("[data-irrigate]").forEach((button) => {
    button.addEventListener("click", () => act(`/api/irrigate/${button.dataset.irrigate}`, $("pump-budget")));
  });

  $("btn-advice").addEventListener("click", () => act("/api/advice", $("chat-note")));

  const lookButton = $("btn-look");
  if (lookButton) {
    lookButton.addEventListener("click", async () => {
      const out = $("vision-result");
      out.textContent = "capturando e consultando o modelo de visao...";
      const data = await act("/api/look");
      if (!data) {
        out.textContent = "falha ao consultar a visao";
        return;
      }
      out.textContent = data.available
        ? `${data.description} (${(data.latency_ms / 1000).toFixed(1)} s)`
        : `indisponivel: ${data.reason || "sem detalhes"}`;
    });
  }

  $("chat-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const input = $("chat-input");
    const question = input.value.trim();
    if (!question) return;
    input.value = "";
    ask(question);
  });

  document.querySelectorAll("[data-plant]").forEach(() => {});
}

async function loadPlants() {
  try {
    const data = await getJSON("/api/plants");
    const holder = $("plant-buttons");
    holder.innerHTML = "";
    (data.plants || []).forEach((plant) => {
      const button = document.createElement("button");
      button.className = "btn btn-small" + (plant.key === data.active ? " active" : "");
      button.textContent = plant.label;
      button.addEventListener("click", async () => {
        await act(`/api/plant/${plant.key}`, $("chat-note"));
        document.querySelectorAll("#plant-buttons .btn").forEach((b) => b.classList.remove("active"));
        button.classList.add("active");
      });
      holder.appendChild(button);
    });
  } catch (error) {
    $("chat-note").textContent = "nao foi possivel listar as culturas";
  }
}

async function loadKnowledge() {
  try {
    const data = await getJSON("/api/knowledge");
    $("diag-kb").textContent = `${data.chunks} trechos (${data.backend})`;
  } catch (error) {
    $("diag-kb").textContent = "--";
  }
}

/* -------------------------------------------------------------------- loop */
async function tick() {
  try {
    const snapshot = await getJSON("/api/state");
    state.lastOk = Date.now();
    render(snapshot);
  } catch (error) {
    $("age-badge").textContent = "sensores: sem conexao";
    $("age-badge").className = "badge badge-alert";
  }
  try {
    const history = await getJSON("/api/history");
    drawChart((history.points || []).slice(-CHART_POINTS));
  } catch (error) {
    /* chart keeps the last good frame */
  }
}

function start() {
  bindActions();
  loadPlants();
  loadKnowledge();
  tick();
  state.timer = setInterval(tick, REFRESH_MS);
}

document.addEventListener("DOMContentLoaded", start);
