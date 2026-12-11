import json
import time
import subprocess
import urllib.request

from pathlib import Path
from datetime import datetime

APP_DIR = Path(__file__).resolve().parent
API_URL = "http://127.0.0.1:7000/api/state"

CHECK_INTERVAL = 10
MAX_FAILURES = 3
STARTUP_WAIT = 60


def log(message):
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def check_application():

    try:
        with urllib.request.urlopen(
            API_URL, timeout=5
        ) as response:

            state = json.load(response)

        status = state.get("status", "")
        result = state.get("result") or {}

        summary = str(
            result.get("summary", "")
        ).lower()

        rpc_errors = (
            "timed out",
            "bridge",
            "utf-8",
            "get_temperature",
            "get_humidity",
            "get_light",
            "set_leds",
            "set_matrix"
        )

        if status.lower() == "erro":

            if any(error in summary for error in rpc_errors):
                return False, summary

        return True, status

    except Exception as error:
        return False, str(error)


def restart_application():

    log("Reiniciando Smart Grow AI")

    try:
        subprocess.run(
            ["arduino-app-cli", "app", "stop", "."],
            cwd=APP_DIR,
            timeout=120,
            check=False
        )

        time.sleep(5)

        subprocess.run(
            ["arduino-app-cli", "app", "start", "."],
            cwd=APP_DIR,
            timeout=120,
            check=True
        )

        log("Comando de inicializacao concluido")

    except Exception as error:
        log(f"Falha na reinicializacao: {error}")

    time.sleep(STARTUP_WAIT)


def main():

    failures = 0

    log("Smart Grow AI Watchdog iniciado")

    time.sleep(STARTUP_WAIT)

    while True:

        healthy, message = check_application()

        if healthy:

            if failures:
                log("Comunicacao recuperada")

            failures = 0

        else:

            failures += 1

            log(
                f"Falha {failures}/{MAX_FAILURES}: "
                f"{message}"
            )

            if failures >= MAX_FAILURES:

                restart_application()

                failures = 0

        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
