"""
Virtual Garden: main application on the MPU of the UNO Q.

  - Bridge RPC: report() receives every reading from the MCU sketch and returns the alert level.
  - The LEDs follow deterministic alert rules (alerts.py); the language model never decides them.
  - The agent (agent.py) answers questions with tools (tools.py) and a care-guide RAG (rag.py).
  - Flask serves the web dashboard and a JSON API (port 7000, declared in app.yaml).
"""

import socket
import struct
import os
import threading
import time
from collections import deque
import requests
import yaml
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory
from sensors import humidity_to_soil_pct, light_class
from alerts import evaluate
import rag
import agent
import datalog
from tools import make_tools, SCHEMAS as TOOL_SCHEMAS
from arduino.app_utils import *

# ─── Container-aware host discovery ────────────────────────────────
# Inside the App Lab container, 127.0.0.1 is the *container's* loopback,
# not the UNO Q's. The default gateway in /proc/net/route is the host
# as seen from this container, which is where llama-server listens.

def _host_gateway():
    """Return the default gateway IP (the UNO Q host from inside the container)."""
    try:
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                fields = line.strip().split()
                if fields[1] == "00000000" and int(fields[3], 16) & 2:
                    return socket.inet_ntoa(struct.pack("<L", int(fields[2], 16)))
    except OSError:
        pass
    return "127.0.0.1"  # fallback when running outside a container

# ─── Configuration ─────────────────────────────────────────────────
APP_ROOT = Path(__file__).resolve().parent.parent

# Project parameters (thresholds, calibration, endpoints, limits) live in config.yaml.
with open(APP_ROOT / "config.yaml", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)

# Defaults keep the app working with an older config.yaml that has no "llm" section.
LLM_CFG = {"port": 8081, "embed_port": 8082, "model": "qwen3.5-0.8b", "ask_timeout_s": 300, "agent_temperature": 0.3, "max_tokens": 300, "max_steps": 6,
           **CONFIG.get("llm", {})}

LLM_HOST = _host_gateway()
LLM_URL = f"http://{LLM_HOST}:{LLM_CFG['port']}/v1/chat/completions"
LLM_HEALTH_URL = f"http://{LLM_HOST}:{LLM_CFG['port']}/health"
# The agent sends ~1200 tokens (system prompt + tool schemas). On the UNO Q the first
# question after a cache miss reads them at ~10 tokens/s (~2 min), so it needs more time.
ASK_TIMEOUT_S = LLM_CFG["ask_timeout_s"]
FLASK_PORT = 7000   # must match "ports" in app.yaml

# The embedding server (bge-small) runs on the board host, like llama-server.
rag.EMBED_URL = f"http://{LLM_HOST}:{LLM_CFG['embed_port']}/v1/embeddings"

# Data logging. VG_DATA_DIR overrides the folder (the PC preview uses a temporary one so
# simulated data never lands in the project).
LOG_CFG = {"dir": "data", "sensors_csv": "sensors.csv", "commands_jsonl": "commands.jsonl",
           "max_bytes": 5_000_000, **CONFIG.get("logging", {})}
DATA_DIR = Path(os.environ.get("VG_DATA_DIR") or APP_ROOT / LOG_CFG["dir"])
SENSOR_LOG = datalog.SensorLog(DATA_DIR / LOG_CFG["sensors_csv"], LOG_CFG["max_bytes"])
COMMAND_LOG = datalog.CommandLog(DATA_DIR / LOG_CFG["commands_jsonl"], LOG_CFG["max_bytes"])

# ─── Watering (simulated) ──────────────────────────────────────────
# Soil moisture is simulated, so watering adds points to a per-plant offset that is
# added to the simulated soil value and decays a little at every reading.
# Called by the button (via report) and, later, by the agent's activate_watering tool.

_lock = threading.Lock()
water_offset = {}   # plant id -> points added by watering (decays over time)
last_watered = {}   # plant id -> time.monotonic() of the last watering
last_soil = {}      # plant id -> last simulated soil % (with offset)


# State read by the agent's tools (tools.py). "soil" and "watered" are the same dicts as
# last_soil and last_watered above, so they are always current.
STATE = {"latest": None, "soil": last_soil, "watered": last_watered}

# Read by the web dashboard only. HISTORY keeps one point per reading (30 s): 720 points = 6 h.
# ASKS keeps the last questions sent to the agent (command history).
HISTORY = deque(maxlen=720)
ASKS = deque(COMMAND_LOG.tail(50, "ask"), maxlen=50)   # survives a restart
# Lines like the MCU's serial output, rebuilt here from each report() call (the MPU does not
# receive the real serial). Shown in the dashboard so the video can show it next to the LEDs.
SERIAL = deque(maxlen=60)


def _clamp(v, lo=0.0, hi=100.0):
    return max(lo, min(hi, v))


def _send_drop():
    """Ask the MCU to show the watering drop on the LED matrix."""
    try:
        Bridge.call("water_drop")
    except Exception as e:
        print(f"[water] could not reach the MCU: {e}")


def _log_water(plant_idx, source, result):
    COMMAND_LOG.append({"type": "water", "source": source,
                        "plant": CONFIG["plants"][int(plant_idx) % len(CONFIG["plants"])]["id"],
                        "ok": result["ok"], "reason": result["reason"]})


def water_plant(plant_idx, source):
    """Water a plant and log the attempt (see _water_plant for the rules)."""
    result = _water_plant(plant_idx, source)
    _log_water(plant_idx, source, result)
    return result


def _water_plant(plant_idx, source):
    """Water a plant. source is "button" or "agent".
    Guardrails (config.yaml, watering): minimum interval between waterings, and the
    agent may only water when the soil is below max_soil_pct_to_water.
    Returns a dict: {"ok": bool, "reason": str, ...}."""
    cfg = CONFIG["watering"]
    plant = CONFIG["plants"][int(plant_idx) % len(CONFIG["plants"])]
    pid = plant["id"]
    with _lock:
        since = time.monotonic() - last_watered.get(pid, -1e9)
        if since < cfg["min_interval_s"]:
            return {"ok": False, "reason": "too_soon",
                    "wait_s": round(cfg["min_interval_s"] - since)}
        soil_now = last_soil.get(pid)
        if source == "agent" and soil_now is not None \
                and soil_now > cfg["max_soil_pct_to_water"]:
            return {"ok": False, "reason": "soil_not_dry", "soil_pct": round(soil_now)}
        water_offset[pid] = water_offset.get(pid, 0.0) + cfg["boost_pct"]
        last_watered[pid] = time.monotonic()
    print(f"[water] {plant['name']} watered by {source} (+{cfg['boost_pct']} pts)")
    # Not called inline: report() runs inside a Bridge request from the MCU, and a
    # nested MPU->MCU call could block. A short thread sends it after report() returns.
    threading.Thread(target=_send_drop, daemon=True).start()
    return {"ok": True, "reason": "watered", "plant": plant["name"], "source": source}


def _decay_offsets():
    """Called at every reading: watering effect fades, like the soil drying."""
    step = CONFIG["watering"]["decay_pct_per_reading"]
    with _lock:
        for pid in water_offset:
            water_offset[pid] = max(0.0, water_offset[pid] - step)


def report(temp_c, hum_air_pct, hum_soil_raw, ldr_adc, plant_idx, watered):
    """Bridge function called by the sketch every reading period.

    STEP 3: converts the raw values, applies the alert rules of the selected
    plant and returns the alert level. The language model is NOT involved here,
    so the MCU never waits for inference.
    Returns a float: 0 = ok, 1 = attention, 2 = alert, -1 = bad input.
    """
    soil = CONFIG["sensors"]["soil_sim"]
    plants = CONFIG["plants"]
    try:
        soil_pct = humidity_to_soil_pct(hum_soil_raw, soil["dry_humidity_pct"],
                                        soil["wet_humidity_pct"])
        plant = plants[int(plant_idx) % len(plants)]
        _decay_offsets()
        if watered:
            water_plant(plant_idx, "button")
        with _lock:
            soil_pct = _clamp(soil_pct + water_offset.get(plant["id"], 0.0))
            last_soil[plant["id"]] = soil_pct
        light = light_class(float(ldr_adc), CONFIG["light_classes"])
        STATE["latest"] = {"ts": time.monotonic(), "plant_idx": int(plant_idx),
                           "temp_c": float(temp_c), "air_humidity_pct": float(hum_air_pct),
                           "ldr_adc": int(ldr_adc), "light": light}
        temp_cfg = {**CONFIG["temperature"], **plant.get("temperature", {})}   # per-plant override
        level, codes = evaluate(plant, float(temp_c), soil_pct, light,
                                CONFIG["light_classes"], temp_cfg)
        if watered:
            SERIAL.append({"t": round(time.time()), "text": "[btn] watered"})
        SERIAL.append({"t": round(time.time()),
                       "text": f"Reporting: {float(temp_c):.2f}C, {float(hum_air_pct):.2f}%, "
                               f"soil_sim={float(hum_soil_raw):.2f}%, ldr={int(ldr_adc)}, "
                               f"plant={int(plant_idx)}, watered={'yes' if watered else 'no'}"})
        SERIAL.append({"t": round(time.time()), "text": f"[result] level={int(level)}"})
        # Extra fields for the dashboard (the agent's tools ignore them).
        STATE["latest"].update({"wall_ts": time.time(), "plant_id": plant["id"],
                                "soil_pct": soil_pct, "level": int(level), "codes": codes})
        HISTORY.append({"t": round(time.time()), "plant": plant["id"],
                        "temp_c": round(float(temp_c), 1), "air_pct": round(float(hum_air_pct)),
                        "soil_pct": round(soil_pct), "ldr_adc": int(ldr_adc),
                        "light": light, "level": int(level), "codes": codes})
        SENSOR_LOG.append({"timestamp": datalog.now_iso(), "plant": plant["id"],
                           "temp_c": round(float(temp_c), 1),
                           "air_humidity_pct": round(float(hum_air_pct)),
                           "soil_pct": round(soil_pct), "ldr_adc": int(ldr_adc),
                           "light": light, "level": int(level), "alerts": ";".join(codes),
                           "watered": int(bool(watered))})
    except (ValueError, TypeError, KeyError) as e:
        print(f"[report] invalid input or config: {e}")
        return -1.0

    print(f"[report] plant={plant['name']} temp={temp_c} air={hum_air_pct} "
          f"soil_sim={soil_pct:.0f}% light={light} (adc {ldr_adc:.0f}) "
          f"watered={watered} -> level={level} {codes}")
    return float(level)


# ─── Agent tools ───────────────────────────────────────────────────
# The care guide is opened on first use, so the app starts even if the embedding server
# is not up yet; a failure then reaches the model as a tool error (see tools.call).
_guide = None


def _search(question, plant):
    global _guide
    if _guide is None:
        index = rag.Index()
        index.check_model()
        _guide = index
    return rag.search_care_guide(question, plant, index=_guide)


call_tool = make_tools(CONFIG, STATE, _search, water_plant)


# ─── Flask app (off-board interface) ───────────────────────────────

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
flask_app = Flask(__name__, static_folder=str(WEB_DIR), static_url_path="/static")


@flask_app.route("/", methods=["GET"])
def dashboard():
    """Web dashboard (single static page, no external assets: the board may be offline)."""
    return send_from_directory(WEB_DIR, "index.html")


@flask_app.route("/api/state", methods=["GET"])
def state_endpoint():
    """Latest reading + alert level + limits of the selected plant, for the dashboard."""
    latest = STATE["latest"]
    if not latest or "level" not in latest:
        return jsonify({"ready": False, "plants": CONFIG["plants"]}), 200
    plant = CONFIG["plants"][latest["plant_idx"] % len(CONFIG["plants"])]
    temp_cfg = {**CONFIG["temperature"], **plant.get("temperature", {})}
    with _lock:
        watered = {pid: round(time.monotonic() - t) for pid, t in last_watered.items()}
    return jsonify({
        "ready": True,
        "age_s": round(time.monotonic() - latest["ts"]),
        "plant": {"id": plant["id"], "name": plant["name"], "idx": latest["plant_idx"],
                  "soil_min_pct": plant["soil_min_pct"], "light_min": plant["light_min"],
                  "light_max": plant["light_max"], "temperature": temp_cfg},
        "plants": [{"id": p["id"], "name": p["name"]} for p in CONFIG["plants"]],
        "reading": {"temp_c": round(latest["temp_c"], 1),
                    "air_humidity_pct": round(latest["air_humidity_pct"]),
                    "soil_pct": round(latest["soil_pct"]),
                    "ldr_adc": latest["ldr_adc"], "light": latest["light"]},
        "level": latest["level"], "codes": latest["codes"],
        "watered_ago_s": watered,
        "watering": CONFIG["watering"],
        "light_classes": CONFIG["light_classes"],
    }), 200


@flask_app.route("/api/history", methods=["GET"])
def history_endpoint():
    """Last readings (oldest first). ?n=120 limits the count."""
    n = request.args.get("n", default=len(HISTORY), type=int)
    return jsonify(list(HISTORY)[-max(1, n):]), 200


def _board_metrics():
    """Memory, temperature and load of the board. Each value is None if not readable here."""
    mem = temp = None
    try:
        info = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
        mem = {"used_mb": round((info["MemTotal"] - info["MemAvailable"]) / 1024),
               "total_mb": round(info["MemTotal"] / 1024)}
    except (OSError, KeyError, ValueError):
        pass
    try:
        temps = [int(p.read_text()) / 1000 for p in Path("/sys/class/thermal").glob("thermal_zone*/temp")]
        temp = round(max(temps), 1) if temps else None
    except (OSError, ValueError):
        pass
    try:
        load = round(os.getloadavg()[0], 2)
    except OSError:
        load = None
    return {"memory": mem, "temp_c": temp, "load_1min": load}


@flask_app.route("/api/metrics", methods=["GET"])
def metrics_endpoint():
    """Performance numbers for the dashboard: board resources + the agent's last answer."""
    asks = [a for a in ASKS if not a.get("error")]
    last = asks[-1] if asks else None
    return jsonify({
        "board": _board_metrics(),
        "agent": {"answers": len(asks),
                  "last_latency_ms": last["latency_ms"] if last else None,
                  "avg_latency_ms": round(sum(a["latency_ms"] for a in asks) / len(asks)) if asks else None,
                  "last_timings": last.get("timings") if last else None},
    }), 200


@flask_app.route("/api/log.csv", methods=["GET"])
def log_csv_endpoint():
    """Download the sensor log (CSV), for the report and for checking the data."""
    if not SENSOR_LOG.path.exists():
        return jsonify({"error": "no log yet"}), 404
    return send_from_directory(SENSOR_LOG.path.parent, SENSOR_LOG.path.name,
                               mimetype="text/csv", as_attachment=True)


@flask_app.route("/api/serial", methods=["GET"])
def serial_endpoint():
    """Serial-style lines rebuilt from report() (oldest first)."""
    return jsonify(list(SERIAL)), 200


@flask_app.route("/api/asks", methods=["GET"])
def asks_endpoint():
    """Command history: the last questions sent to the agent (newest last)."""
    return jsonify(list(ASKS)), 200

@flask_app.route("/healthz", methods=["GET"])
def healthz():
    try:
        r = requests.get(LLM_HEALTH_URL, timeout=5)
        return jsonify({"flask": "ok", "llm": r.json(), "warmup": WARMUP}), 200
    except Exception as e:
        return jsonify({"flask": "ok", "llm_error": str(e)}), 503

@flask_app.route("/api/tool/<name>", methods=["POST"])
def tool_endpoint(name):
    """Run one agent tool by hand (to test it without the language model)."""
    args = request.get_json(silent=True) or {}
    return jsonify(call_tool(name, args)), 200


# Tool selection wants low randomness (course chapter: temperature 0.3).
AGENT_PARAMS = {"temperature": LLM_CFG["agent_temperature"]}


@flask_app.route("/api/ask", methods=["POST"])
def ask_endpoint():
    """Chat with the agent: {"question": "..."} -> {"answer", "tools", "steps", "latency_ms"}."""
    p = request.get_json(silent=True) or {}
    question = str(p.get("question", "")).strip()
    if not question:
        return jsonify({"error": "missing: question"}), 400
    result = agent.ask(question, url=LLM_URL, call_tool=call_tool, schemas=TOOL_SCHEMAS,
                       system_prompt=agent.load_prompt("system.md"),
                       params=AGENT_PARAMS, timeout=ASK_TIMEOUT_S, model=LLM_CFG["model"],
                       max_tokens=LLM_CFG["max_tokens"], max_steps=LLM_CFG["max_steps"])
    print(f"[ask] {question!r} -> {len(result['tools'])} tool call(s), "
          f"{result['steps']} step(s), {result['latency_ms']} ms")
    record = {"question": question, "answer": result["answer"],
              "tools": [t["name"] for t in result["tools"]], "steps": result["steps"],
              "latency_ms": result["latency_ms"], "timings": result["timings"],
              "calls": result["tools"],      # name, args and result of each call, for the dashboard
              "error": result.get("error")}
    COMMAND_LOG.append({"type": "ask", **record})
    ASKS.append({"t": round(time.time()), **record})
    return jsonify(result), 200


# ─── Prompt-cache warm-up ──────────────────────────────────────────
# The tool schemas + system prompt are ~1100 tokens and llama-server reads ~10 tokens/s on
# the UNO Q, so the first question would wait ~2 min. A background thread waits for the
# server and sends that fixed prefix once. llama-server runs with --parallel 1, so there is
# a single cache: any other call to the model (for example a direct curl) replaces it.
WARMUP = {"state": "waiting", "seconds": None}


def _warm_up_when_ready(max_wait_s=600):
    deadline = time.monotonic() + max_wait_s
    while time.monotonic() < deadline:
        try:
            if requests.get(LLM_HEALTH_URL, timeout=5).json().get("status") == "ok":
                break
        except Exception:
            pass
        time.sleep(5)
    else:
        WARMUP["state"] = "skipped"
        print("[warmup] llama-server did not become ready; skipped")
        return
    WARMUP["state"] = "running"
    try:
        secs = agent.warm_up(url=LLM_URL, schemas=TOOL_SCHEMAS, model=LLM_CFG["model"],
                             system_prompt=agent.load_prompt("system.md"), timeout=ASK_TIMEOUT_S)
        WARMUP.update(state="done", seconds=secs)
        print(f"[warmup] prompt cache ready in {secs} s")
    except Exception as e:
        WARMUP["state"] = "failed"
        print(f"[warmup] failed (the first question will just be slower): {e}")


def run_flask():
    # threaded=True so the dashboard keeps polling the sensors while /api/ask waits for the
    # model. llama-server runs with --parallel 1, so concurrent questions simply queue there.
    flask_app.run(host="0.0.0.0", port=FLASK_PORT, threaded=True)


# ─── Main entry: register Bridge function, start Flask, run loop ──

# Expose the float-returning wrapper to the MCU sketch.
# (The sketch reads the result with rpc.result(float_var), so we MUST
#  return a numeric type, not a dict.)
Bridge.provide("report", report)

# Start Flask in a background thread
threading.Thread(target=run_flask, daemon=True).start()

if not os.environ.get("VG_NO_WARMUP"):      # the tests switch it off
    threading.Thread(target=_warm_up_when_ready, daemon=True).start()

print(f"[init] llama-server target: {LLM_URL}")
print(f"[init] Bridge registered, Flask on :{FLASK_PORT}")


def loop():
    # The main loop is idle. All work is event-driven
    # (Bridge calls from MCU, HTTP requests from Flask).
    time.sleep(1)


App.run(user_loop=loop)