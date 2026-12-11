import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PYTHON_DIR = Path(__file__).resolve().parents[1] / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import mouse_sensor
from state import AppState


class TestMouseMotionSensor(unittest.TestCase):
    def test_handle_motion_step_triggers_when_threshold_reached(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state = AppState(log_path=os.path.join(tmpdir, "log.csv"))
            state.update_sensitivity(100)  # delay = 0.10 s
            triggered = threading.Event()

            def fake_classify(**_kwargs):
                triggered.set()
                return {
                    "category": "plastic",
                    "code": 1.0,
                    "latency_ms": 100.0,
                    "reason": "ok",
                }

            classifier = MagicMock()
            classifier.classify.side_effect = fake_classify
            sensor = mouse_sensor.MouseMotionSensor(classifier, state)

            sensor._handle_motion_step(3, 4)
            self.assertTrue(triggered.wait(timeout=1.0))
            classifier.classify.assert_called_once_with(
                source="mouse-sensor",
                non_blocking=True,
            )

    def test_handle_motion_step_respects_continuous_disabled_and_busy(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state = AppState(log_path=os.path.join(tmpdir, "log.csv"))
            classifier = MagicMock()
            sensor = mouse_sensor.MouseMotionSensor(classifier, state)

            state.set_continuous(False)
            sensor._handle_motion_step(10, 10)
            time.sleep(0.15)
            classifier.classify.assert_not_called()

            state.set_continuous(True)
            state.set_busy(True)
            sensor._handle_motion_step(10, 10)
            time.sleep(0.15)
            classifier.classify.assert_not_called()

    def test_brick_tcp_protocol_status_and_move(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state = AppState(log_path=os.path.join(tmpdir, "log.csv"))
            state.update_sensitivity(100)  # delay = 0.10 s
            triggered = threading.Event()
            done = threading.Event()

            def fake_classify(**_kwargs):
                triggered.set()
                return {
                    "category": "paper",
                    "code": 2.0,
                    "latency_ms": 50.0,
                    "reason": "ok",
                }

            classifier = MagicMock()
            classifier.classify.side_effect = fake_classify

            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.bind(("127.0.0.1", 0))
            port = srv.getsockname()[1]
            srv.listen(1)

            def fake_brick() -> None:
                conn, _ = srv.accept()
                conn.sendall(b"STATUS 1\nMOVE 2 2\n")
                done.wait(timeout=2.0)
                conn.close()
                srv.close()

            srv_thread = threading.Thread(target=fake_brick, daemon=True)
            srv_thread.start()

            sensor = mouse_sensor.MouseMotionSensor(classifier, state)
            with patch.object(mouse_sensor, "BRICK_HOST", "127.0.0.1"), patch.object(
                mouse_sensor, "BRICK_PORT", port
            ):
                t = threading.Thread(target=sensor._run_brick_tcp, daemon=True)
                t.start()
                ok = triggered.wait(timeout=1.5)
                done.set()
                sensor.stop()
                t.join(timeout=2.0)

            self.assertTrue(ok)
            self.assertTrue(classifier.classify.called)


if __name__ == "__main__":
    unittest.main()

