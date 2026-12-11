"""Vector Risk Monitor - MPU side.

- Bridge: the MCU pushes sensor readings (push_readings); we send back the
  risk state (set_state) that drives the LEDs and the LED matrix.
- Worker thread: classifies a reading every N seconds, or sooner when a
  reading changes or the water button is pressed.
- Flask (port 7000): dashboard, status/history API, natural-language questions
  and manual what-if classification.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import sys
# Dependencies are vendored in python/vendor (see tools/vendor_deps.sh), so the app
# installs and runs with no internet access inside the App Lab container.
sys.path.insert(0, str(Path(__file__).resolve().parent / "vendor"))
from flask import Flask, jsonify, request  # noqa: E402

from arduino.app_utils import App, Bridge  # noqa: E402
from inference import InferenceError, SLMClient  # noqa: E402
from utils import (DataStore, Reading, llm_base_url, load_config, prompt_text,  # noqa: E402
                   rule_based_risk, sea_level_pressure, setup_logging, significant_change,
                   system_stats)

CFG = load_config()
log = setup_logging(CFG["storage"]["log_file"])
store = DataStore(CFG["storage"]["db"])
slm = SLMClient(llm_base_url(CFG), CFG)
RISK_CODE = {"low": 0, "medium": 1, "high": 2}
THINKING, MODEL_ERROR = 3, -1

pressure_hist: deque[tuple[float, float]] = deque()   # (ts, sea-level hPa) for the trend
llm_lock = threading.Lock()      # llama-server runs one request at a time (--parallel 1)
wake = threading.Event()
state: dict[str, Any] = {
    "reading": None, "classified_reading": None, "last_classify_ts": 0.0,
    "urgent": False, "verdict": None, "busy": False, "last_store_ts": 0.0,
}


# ---------- Bridge ----------

def mcu_set_state(code: int) -> None:
    try:
        Bridge.call("set_state", code)
    except Exception as e:                       # MCU busy or Bridge down: keep the app alive
        log.error("set_state(%s) failed: %s", code, e)


def pressure_trend(ts: float, p: float | None) -> float | None:
    """Change in sea-level pressure over about the last hour (None until 30 min of data)."""
    if p is None:
        return None
    pressure_hist.append((ts, p))
    while pressure_hist and ts - pressure_hist[0][0] > 3600:
        pressure_hist.popleft()
    t0, p0 = pressure_hist[0]
    return round(p - p0, 1) if ts - t0 >= 1800 else None


def push_readings(temp_c: float, humidity_pct: float, pressure_hpa: float,
                  standing_water: bool, urgent: bool) -> int:
    """Called by the MCU every 5 s. Must return quickly: the MCU waits for it."""
    now = time.time()
    p = None if pressure_hpa <= -900 else round(
        sea_level_pressure(float(pressure_hpa), CFG["site"]["altitude_m"]), 1)
    r = Reading(
        temp_c=None if temp_c <= -900 else round(float(temp_c), 1),
        humidity_pct=None if humidity_pct <= -900 else round(float(humidity_pct), 1),
        pressure_hpa=p,
        standing_water=bool(standing_water),
        ts=now,
        pressure_trend_hpa=pressure_trend(now, p),
    )
    if r.temp_c is None:
        log.warning("temperature read failed (DHT22 and GY sensor)")
    if r.pressure_hpa is None:
        log.warning("pressure read failed (GY-BMP/BME280 disconnected?)")
    state["reading"] = r
    if urgent or significant_change(state["classified_reading"], r, CFG):
        state["urgent"] = True
        wake.set()
    if r.ts - state["last_store_ts"] >= 30 or urgent:
        store.add_reading(r)
        state["last_store_ts"] = r.ts
    return 1


Bridge.provide("push_readings", push_readings)


# ---------- classification ----------

def classify(reading: Reading, source_label: str = "model") -> dict[str, Any]:
    """Ask the model; on failure use the rules. Returns the verdict record."""
    with llm_lock:
        state["busy"] = True
        try:
            verdict, metrics = slm.classify(prompt_text(reading, CFG))
            record = {"risk": verdict.risk, "reason": verdict.reason, "source": source_label, **metrics}
        except InferenceError as e:
            log.error("model failed, using rules: %s", e)
            risk = rule_based_risk(reading, CFG)
            record = {"risk": risk, "reason": f"Rule-based fallback ({e})", "source": "fallback"}
        finally:
            state["busy"] = False
    record.update(system_stats())
    store.add_verdict(reading, record)
    log.info("[%s] %s -> %s (%s) %.1f s", record["source"], reading.describe(),
             record["risk"], record["reason"], record.get("latency_s") or 0)
    return record


def worker() -> None:
    while True:
        wake.wait(timeout=1.0)
        wake.clear()
        r = state["reading"]
        if r is None:
            continue
        due = time.time() - state["last_classify_ts"] >= CFG["loop"]["classify_every_s"]
        if not (state["urgent"] or due):
            continue
        state["urgent"] = False
        state["last_classify_ts"] = time.time()
        mcu_set_state(THINKING)
        record = classify(r)
        state["verdict"] = record
        state["classified_reading"] = r
        mcu_set_state(RISK_CODE.get(record["risk"], MODEL_ERROR))


# ---------- HTTP ----------

app = Flask(__name__)
DASHBOARD = (Path(__file__).parent / "dashboard.html").read_text(encoding="utf-8")


def reading_dict(r: Reading | None) -> dict[str, Any] | None:
    return None if r is None else {**r.__dict__, "text": r.describe()}


@app.get("/")
def dashboard():
    return DASHBOARD


@app.get("/healthz")
def healthz():
    ok = slm.health()
    return jsonify(llm=ok, mcu_seen=state["reading"] is not None), (200 if ok else 503)


@app.get("/api/status")
def api_status():
    return jsonify(reading=reading_dict(state["reading"]), verdict=state["verdict"],
                   busy=state["busy"], model=store.model_averages(), system=system_stats())


@app.get("/api/history")
def api_history():
    n = min(int(request.args.get("n", 20)), 200)
    return jsonify(verdicts=store.recent("verdicts", n), commands=store.recent("commands", n),
                   readings=store.recent("readings", n))


@app.post("/api/ask")
def api_ask():
    q = (request.get_json(silent=True) or {}).get("question", "").strip()
    if not q:
        return jsonify(error="send {'question': '...'}"), 400
    r, v = state["reading"], state["verdict"]
    context = (f"Current readings: {r.describe() if r else 'none yet'}. "
               f"Last verdict: {v['risk'] + ' - ' + v['reason'] if v else 'none yet'}.")
    t0 = time.time()
    try:
        with llm_lock:
            answer, metrics = slm.ask(q, context)
    except InferenceError as e:
        return jsonify(error=str(e)), 503
    store.add_command("ask", q, answer, round(time.time() - t0, 2))
    return jsonify(answer=answer, **metrics)


@app.post("/api/classify")
def api_classify():
    """What-if classification from another machine; does not change the actuators."""
    d = request.get_json(silent=True) or {}
    try:
        p, trend = d.get("pressure_hpa"), d.get("pressure_trend_hpa")
        r = Reading(float(d["temp_c"]), float(d["humidity_pct"]),
                    float(p) if p is not None else None, bool(d["standing_water"]), time.time(),
                    float(trend) if trend is not None else None)
    except (KeyError, TypeError, ValueError):
        return jsonify(error="send temp_c, humidity_pct, standing_water "
                             "(optional: pressure_hpa at sea level, pressure_trend_hpa)"), 400
    record = classify(r, source_label="manual")
    store.add_command("classify", r.describe(), f"{record['risk']}: {record['reason']}",
                      record.get("latency_s") or 0)
    return jsonify(record)


# ---------- start ----------

threading.Thread(target=worker, daemon=True, name="worker").start()
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=7000, threaded=True),
                 daemon=True, name="flask").start()
log.info("Vector Risk Monitor started; LLM at %s (healthy=%s)", slm.base_url, slm.health())


def loop() -> None:
    time.sleep(1)


App.run(user_loop=loop)
