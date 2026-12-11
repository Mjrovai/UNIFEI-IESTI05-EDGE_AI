import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from flask import Flask

PYTHON_DIR = Path(__file__).resolve().parents[1] / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from state import AppState
from web.routes import build_blueprint


class TestWebRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.state = AppState(log_path=os.path.join(self._tmpdir.name, "log.csv"))
        self.camera = MagicMock()
        self.camera.active_index = 2
        self.camera.get_latest_jpeg.return_value = b"\xff\xd8\xff\xd9"

        self.classifier = MagicMock()
        self.classifier.classify.return_value = {"category": "plastic", "code": 1.0}

        app = Flask(__name__)
        app.register_blueprint(build_blueprint(self.camera, self.classifier, self.state))
        self.client = app.test_client()

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_health_and_status(self) -> None:
        res_health = self.client.get("/health")
        self.assertEqual(res_health.status_code, 200)
        body = res_health.get_json()
        self.assertEqual(body["status"], "ok")
        self.assertIn("stabilization_delay_sec", body)
        self.assertEqual(body["motion_threshold"], 1.0)

        res_status = self.client.get("/api/status")
        self.assertEqual(res_status.status_code, 200)
        self.assertEqual(res_status.get_json()["category"], "idle")

    def test_continuous_toggle(self) -> None:
        res = self.client.post("/api/continuous", json={"enabled": False})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.get_json()["continuous_enabled"])

        res_toggle = self.client.post("/api/continuous", json={})
        self.assertEqual(res_toggle.status_code, 200)
        self.assertTrue(res_toggle.get_json()["continuous_enabled"])

    def test_snapshot_ok_and_unavailable(self) -> None:
        res_ok = self.client.get("/snapshot")
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.mimetype, "image/jpeg")

        self.camera.get_latest_jpeg.return_value = None
        res_err = self.client.get("/snapshot")
        self.assertEqual(res_err.status_code, 503)

    def test_classify_endpoints(self) -> None:
        res_cam = self.client.post("/classify-camera", json={})
        self.assertEqual(res_cam.status_code, 200)
        self.classifier.classify.assert_called_with(source="web-camera")

        res_up = self.client.post("/classify", json={"image_base64": "YWJj"})
        self.assertEqual(res_up.status_code, 200)
        self.classifier.classify.assert_called_with(
            image_b64="YWJj",
            source="web-upload",
        )


if __name__ == "__main__":
    unittest.main()

