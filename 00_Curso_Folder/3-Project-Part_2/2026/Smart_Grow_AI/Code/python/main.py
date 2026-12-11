
from arduino.app_utils import App, Bridge
from inference import analyze
from flask import Flask, render_template, jsonify, request
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from utils import get_system_metrics

import threading
import logging
logging.getLogger("werkzeug").setLevel(logging.ERROR)
import json
import math
import time

BASE = Path(__file__).resolve().parent

with open(BASE / "config.json") as file:
    config = json.load(file)

# Limites experimentais do prototipo
PROFILES = {
    "Lettuce": {
        "temperature_min": 18,
        "temperature_max": 27,
        "humidity_min": 50,
        "humidity_max": 80,
        "light_min": 45
    },
    "Tomato": {
        "temperature_min": 20,
        "temperature_max": 32,
        "humidity_min": 50,
        "humidity_max": 80,
        "light_min": 65
    },
    "Sunflower": {
        "temperature_min": 21,
        "temperature_max": 29,
        "humidity_min": 40,
        "humidity_max": 75,
        "light_min": 90
    }
}

web = Flask(__name__)
lock = threading.Lock()
executor = ThreadPoolExecutor(max_workers=1)

state = {
    "plant": "Lettuce",
    "temperature": None,
    "humidity": None,
    "light": None,
    "raw": None,
    "status": "Iniciando",
    "result": {},
    "history": [],
    "pending": True
}

future = None
job = None
next_analysis = 0


def calibrate_light(raw):
    value = 100 * (raw - 60) / (3830 - 60)
    return round(max(0, min(100, value)), 1)


@web.route("/")
def index():
    return render_template("index.html")


@web.route("/api/state")
def get_state():
    with lock:
        return jsonify({
            **state,
            "limits": PROFILES[state["plant"]]
        })

@web.route("/api/plant", methods=["POST"])
def select_plant():
    plant = request.get_json().get("plant")

    if plant not in PROFILES:
        return jsonify({"error": "Invalid plant"}), 400

    with lock:
        state["plant"] = plant
        state["pending"] = True
        state["result"] = {}
        state["status"] = "Aguardando analise"

    return jsonify({"ok": True})




def save_history(entry):
    try:
        with open(BASE / "history.jsonl", "a") as file:
            file.write(json.dumps(entry) + "\n")

    except Exception as error:
        print(f"History error: {error}", flush=True)


def loop():
    global future, job, next_analysis

    try:
        temp = Bridge.call("get_temperature")
        hum = Bridge.call("get_humidity")
        raw = Bridge.call("get_light")

        if not math.isfinite(temp) or not math.isfinite(hum):
            raise ValueError("Invalid sensor reading")

        light = calibrate_light(raw)

        with lock:
            state["system"] = get_system_metrics()

        with lock:
            state.update({
                "temperature": round(temp, 1),
                "humidity": round(hum, 1),
                "light": light,
                "raw": raw
            })


            plant = state["plant"]
            pending = state["pending"]


        # Verifica se a inferencia terminou
        if future is not None and future.done():

            result = future.result()
            future = None

            # Ignora resultado de uma planta anterior
            if job["plant"] == plant:

                t = job["temperature"]
                h = job["humidity"]
                l = job["light"]

                profile = job["config"]

                lighting = l < profile["light_min"]
                ventilation = t > profile["temperature_max"]

                corrected = (
                    lighting != result["lighting"]
                    or ventilation != result["ventilation"]
                )

                result["original_lighting"] = result["lighting"]
                result["original_ventilation"] = result["ventilation"]

                result["lighting"] = lighting
                result["ventilation"] = ventilation
                result["validation"] = (
                    "corrected" if corrected else "approved"
                )

                humidity_ok = (
                    profile["humidity_min"]
                    <= h <= profile["humidity_max"]
                )

                temperature_ok = (
                    profile["temperature_min"]
                    <= t <= profile["temperature_max"]
                )

                normal = (
                    not lighting
                    and not ventilation
                    and humidity_ok
                    and temperature_ok
                )

                Bridge.call(
                    "set_leds",
                    normal, lighting, ventilation
                )

                Bridge.call("set_matrix", 0 if normal else 2)

                messages = []

                if lighting:
                    messages.append("Iluminacao insuficiente.")

                if ventilation:
                    messages.append("Temperatura elevada.")

                if t < profile["temperature_min"]:
                    messages.append("Temperatura baixa.")

                if not humidity_ok:
                    messages.append("Umidade fora da faixa.")

                if not messages:
                    messages.append("Condicoes adequadas.")

                result["summary"] = " ".join(messages)
                result["normal"] = normal

                entry = {
                    "system": state.get("system", {}).copy(),
		    "time": datetime.now().isoformat(
                        timespec="seconds"
                    ),
                    "plant": plant,
                    "temperature": t,
                    "humidity": h,
                    "light": l,
                    **result
                }

                with lock:
                    state["result"] = result
                    state["status"] = (
                        "Normal" if normal else "Atencao"
                    )
                    state["history"].insert(0, entry)
                    state["history"] = state["history"][:50]

                save_history(entry)

                print("\n" + "=" * 42)
                print(f"SMART GROW AI | {entry['time']}")
                print("=" * 42)

                print(f"Planta: {plant}")
                print(f"Temperatura: {t:.1f} C")
                print(f"Umidade: {h:.1f}%")
                print(f"Luminosidade: {l:.1f}%")

                print("-" * 42)

                print(f"Iluminacao: {'ON' if lighting else 'OFF'}")
                print(f"Ventilacao: {'ON' if ventilation else 'OFF'}")
                print(f"Diagnostico: {result['summary']}")

                print("-" * 42)

                print(f"Latencia: {result['total_latency_s']:.2f} s")
                print(f"Busca RAG: {result['retrieval_time_s']:.3f} s")

                speed = result.get("timings", {}).get(
                    "predicted_per_second", 0
                )

                print(f"Geracao: {speed:.2f} tokens/s")

                if corrected:
                    print("AVISO: Decisao da IA corrigida.")
                else:
                    print("Validacao: OK")

                print("=" * 42, flush=True)

            next_analysis = time.monotonic() + 15

        # Inicia nova analise sem bloquear os sensores
        if future is None and (
            pending or time.monotonic() >= next_analysis
        ):

            active_config = {
                **config,
                **PROFILES[plant],
                "plant": plant
            }

            job = {
                "plant": plant,
                "temperature": temp,
                "humidity": hum,
                "light": light,
                "config": active_config
            }

            with lock:
                state["pending"] = False
                state["status"] = "Processando"

            Bridge.call("set_matrix", 1)

            future = executor.submit(
                analyze,
                temp, hum, light, active_config
            )

    except Exception as error:

        if future is not None and future.done():
            future = None

        next_analysis = time.monotonic() + 15

        print(f"ERROR: {error}", flush=True)

        with lock:
            state["status"] = "Erro"
            state["result"] = {"summary": str(error)}

        try:
            Bridge.call("set_leds", False, False, False)
            Bridge.call("set_matrix", 2)
        except Exception:
            pass

    time.sleep(2)


def run_web():
    web.run(
        host="0.0.0.0",
        port=7000,
        debug=False,
        use_reloader=False
    )


threading.Thread(
    target=run_web,
    daemon=True
).start()

App.run(user_loop=loop)
