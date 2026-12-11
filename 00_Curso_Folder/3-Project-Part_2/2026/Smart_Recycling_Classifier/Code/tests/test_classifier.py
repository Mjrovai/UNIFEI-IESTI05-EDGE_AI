import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PYTHON_DIR = Path(__file__).resolve().parents[1] / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from classifier import VisionClassifier
from state import AppState


class TestVisionClassifier(unittest.TestCase):
    def test_parse_verdict_valid_json(self) -> None:
        raw = '{"item":"aluminum can","category":"metal","recyclable":true,"reason":"clean soda can"}'
        code, category, recyclable, item, reason = VisionClassifier.parse_verdict(raw)
        self.assertEqual(code, 4.0)
        self.assertEqual(category, "metal")
        self.assertTrue(recyclable)
        self.assertEqual(item, "aluminum can")
        self.assertEqual(reason, "clean soda can")

    def test_parse_verdict_contamination_override(self) -> None:
        raw = '{"item":"pizza box","category":"paper","recyclable":true,"reason":"greasy food stain"}'
        code, category, recyclable, _item, _reason = VisionClassifier.parse_verdict(raw)
        self.assertEqual(code, 6.0)
        self.assertEqual(category, "reject")
        self.assertFalse(recyclable)

    def test_parse_verdict_ignores_human_only(self) -> None:
        raw = '{"item":"human hand","category":"organic","recyclable":false,"reason":"person fingers"}'
        code, category, recyclable, item, _reason = VisionClassifier.parse_verdict(raw)
        self.assertEqual(code, 0.0)
        self.assertEqual(category, "idle")
        self.assertFalse(recyclable)
        self.assertEqual(item, "Nenhum resíduo")

    def test_parse_verdict_ignores_none_category(self) -> None:
        raw = '{"item":"empty table","category":"none","recyclable":false,"reason":"no waste visible"}'
        code, category, recyclable, _item, _reason = VisionClassifier.parse_verdict(raw)
        self.assertEqual(code, 0.0)
        self.assertEqual(category, "idle")
        self.assertFalse(recyclable)

    def test_parse_verdict_keeps_waste_held_by_hand(self) -> None:
        raw = '{"item":"hand holding plastic bottle","category":"plastic","recyclable":true,"reason":"clear PET bottle"}'
        code, category, recyclable, _item, _reason = VisionClassifier.parse_verdict(raw)
        self.assertEqual(code, 1.0)
        self.assertEqual(category, "plastic")
        self.assertTrue(recyclable)

    def test_parse_verdict_invalid_output(self) -> None:
        code, category, recyclable, _item, _reason = VisionClassifier.parse_verdict("resposta sem sentido")
        self.assertEqual(code, -1.0)
        self.assertEqual(category, "invalid")
        self.assertFalse(recyclable)

    def test_classify_camera_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state = AppState(log_path=os.path.join(tmpdir, "log.csv"))
            camera = MagicMock()
            camera.get_vlm_frame_base64.return_value = None
            clf = VisionClassifier(camera, state)

            result = clf.classify(source="mouse-sensor")
            self.assertEqual(result["code"], -1.0)
            self.assertEqual(result["category"], "camera_error")
            self.assertFalse(state.is_busy())

    @patch("classifier.read_cpu_temp_c", return_value=59.0)
    @patch("classifier.read_ram_usage", return_value=(1100.0, 55.0))
    def test_classify_success_mocked_http(self, _mock_ram, _mock_temp) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state = AppState(log_path=os.path.join(tmpdir, "log.csv"))
            camera = MagicMock()
            camera.get_vlm_frame_base64.return_value = "ZmFrZV9qcGVn"
            clf = VisionClassifier(camera, state)

            mock_resp = MagicMock()
            mock_resp.raise_for_status.return_value = None
            mock_resp.json.return_value = {
                "choices": [
                    {
                        "message": {
                            "content": '{"item":"glass jar","category":"glass","recyclable":true,"reason":"clean glass container"}'
                        }
                    }
                ],
                "timings": {"prompt_per_second": 15.0, "predicted_per_second": 6.5},
            }
            clf._session.post = MagicMock(return_value=mock_resp)

            result = clf.classify(source="web-camera")
            self.assertEqual(result["code"], 3.0)
            self.assertEqual(result["category"], "glass")
            self.assertEqual(result["prompt_tps"], 15.0)
            self.assertEqual(result["gen_tps"], 6.5)
            self.assertFalse(state.is_busy())

    def test_classify_http_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state = AppState(log_path=os.path.join(tmpdir, "log.csv"))
            camera = MagicMock()
            camera.get_vlm_frame_base64.return_value = "ZmFrZV9qcGVn"
            clf = VisionClassifier(camera, state)
            clf._session.post = MagicMock(side_effect=RuntimeError("connection refused"))

            result = clf.classify(source="web-camera")
            self.assertEqual(result["code"], -1.0)
            self.assertEqual(result["category"], "error")
            self.assertIn("connection refused", result["reason"])
            self.assertFalse(state.is_busy())


if __name__ == "__main__":
    unittest.main()

