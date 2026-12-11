import sys
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from bridge_service import register_bridge
from camera import CameraService
from classifier import VisionClassifier
from config import FLASK_HOST, FLASK_PORT, LLM_URL
from mouse_sensor import MouseMotionSensor
from state import AppState
from web import create_app


def main() -> None:
    print(
        f"[Init] Classificador de Reciclagem iniciado -> LLM={LLM_URL}",
        flush=True,
    )

    state = AppState()
    camera = CameraService(state)
    classifier = VisionClassifier(camera, state)
    mouse_sensor = MouseMotionSensor(classifier, state)
    app_runner, _bridge = register_bridge(state)

    camera.start()
    mouse_sensor.start()

    flask_app = create_app(camera, classifier, state)
    web_thread = threading.Thread(
        target=lambda: flask_app.run(
            host=FLASK_HOST,
            port=FLASK_PORT,
            debug=False,
            use_reloader=False,
            threaded=True,
        ),
        daemon=True,
    )
    web_thread.start()

    try:
        app_runner.run(user_loop=lambda: None)
    finally:
        mouse_sensor.stop()


if __name__ == "__main__":
    main()

