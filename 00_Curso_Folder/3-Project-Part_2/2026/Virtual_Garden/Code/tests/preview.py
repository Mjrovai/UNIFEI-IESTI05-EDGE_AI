"""Preview the web dashboard on a PC, without the UNO Q.

Replaces the board-only `arduino.app_utils` module with a stub and feeds main.report()
with simulated readings (a slow drift, plus a drying/watering cycle), so the dashboard
moves like it would with the sensors connected.

    pip install flask requests pyyaml
    python tests/preview.py            # then open http://localhost:7391
    python tests/preview.py 8080       # other port

The chat needs llama-server (:8081). Without it, /api/ask answers with an error message,
which is also a useful check of the failure path. To use the board's model from the PC:
    LLM_HOST=<board ip> python tests/preview.py
"""
import math
import sys
import time
import types
from pathlib import Path

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 7391

# Simulated readings must not land in the project's data/ folder.
import os  # noqa: E402
import tempfile  # noqa: E402

os.environ.setdefault("VG_DATA_DIR", tempfile.mkdtemp(prefix="vg_preview_"))
PY_DIR = Path(__file__).resolve().parent.parent / "python"
sys.path.insert(0, str(PY_DIR))

# --- stub of the board-only module ---------------------------------------------------
stub = types.ModuleType("arduino.app_utils")


class _Bridge:
    def provide(self, name, fn):
        pass

    def call(self, *args, **kwargs):
        pass


class _App:
    @staticmethod
    def run(user_loop=None):
        pass


stub.Bridge, stub.App = _Bridge(), _App
sys.modules["arduino"] = types.ModuleType("arduino")
sys.modules["arduino.app_utils"] = stub

# --- run Flask on the preview port instead of the one in main.py ---------------------
import flask  # noqa: E402

_orig_run = flask.Flask.run
flask.Flask.run = lambda self, **kw: _orig_run(self, **{**kw, "port": PORT})

import main  # noqa: E402  (starts Flask in a thread)

# Point the chat to a real llama-server (e.g. the board's):  LLM_HOST=192.168.x.y python tests/preview.py
if os.environ.get("LLM_HOST"):
    main.LLM_URL = f"http://{os.environ['LLM_HOST']}:8081/v1/chat/completions"
    main.LLM_HEALTH_URL = f"http://{os.environ['LLM_HOST']}:8081/health"
    print(f">>> chat uses llama-server at {os.environ['LLM_HOST']}:8081")

print(f"\n>>> Dashboard preview: http://localhost:{PORT}\n    Ctrl+C to stop.\n")


def feed(step_s: float = 2.0) -> None:
    """Simulated sensors. The soil dries until the plant needs water, then the 'button'
    waters it; the plant changes every ~3 minutes."""
    i = 0
    soil_raw = 80.0
    while True:
        plant_idx = (i // 90) % 3
        temp = 22.5 + 4.0 * math.sin(i / 25.0)            # 18.5 .. 26.5 C
        light = int(1500 + 1400 * math.sin(i / 40.0))     # 100 .. 2900 ADC
        soil_raw = soil_raw - 0.6 if soil_raw > 32 else 85.0   # dries, then "rain"
        watered = (i % 150 == 149)
        main.report(temp, 55 + 5 * math.sin(i / 30.0), soil_raw, light, plant_idx, watered)
        i += 1
        time.sleep(step_s)


try:
    feed()
except KeyboardInterrupt:
    pass
