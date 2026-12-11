"""Tests for the optional vision path.

The camera and the vision server are both absent on the test machine, which is
exactly the situation the code must degrade from. Capture is injected, so the
happy path is tested without a real webcam.
"""

from __future__ import annotations

import base64
import json
import unittest

import support  # noqa: F401

from inference import InferenceError
from vision import VisionService

JPEG_BYTES = b"\xff\xd8" + b"\x00" * 800 + b"\xff\xd9"


class VisionDisabledTests(unittest.TestCase):
    def test_disabled_by_default(self) -> None:
        service = VisionService({"enabled": False}, client=support.FakeClient())
        result = service.look()
        self.assertFalse(result.available)
        self.assertIn("desativada", result.reason)
        self.assertEqual(service.calls, 0)

    def test_status_reports_unavailable_camera(self) -> None:
        service = VisionService({"enabled": True, "capture_command": "definitely-not-a-binary -"}, client=support.FakeClient())
        status = service.status()
        self.assertTrue(status["enabled"])
        self.assertFalse(status["camera_available"])


class VisionCaptureTests(unittest.TestCase):
    def test_capture_failure_degrades(self) -> None:
        def broken(_command: str) -> bytes:
            raise FileNotFoundError("fswebcam not found")

        service = VisionService(
            {"enabled": True, "model": "vl"}, client=support.FakeClient(), capture=broken
        )
        result = service.look()
        self.assertFalse(result.available)
        self.assertIn("camera indisponivel", result.reason)
        self.assertEqual(service.failures, 1)

    def test_non_jpeg_payload_is_rejected(self) -> None:
        service = VisionService({"enabled": True}, client=support.FakeClient(), capture=lambda _c: b"x" * 600)
        # The injected capture bypasses validation, so force the shell path check.
        with self.assertRaises(RuntimeError):
            service._shell_capture("cmd /c echo notanimage")


class VisionInferenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = support.FakeClient(responses=["Folhas verdes e túrgidas, sem manchas."])
        self.service = VisionService(
            {"enabled": True, "model": "vl-test", "max_tokens": 80},
            client=self.client,
            capture=lambda _command: JPEG_BYTES,
        )

    def test_successful_look(self) -> None:
        result = self.service.look()
        self.assertTrue(result.available)
        self.assertIn("túrgidas", result.description)
        self.assertEqual(result.image_bytes, len(JPEG_BYTES))
        self.assertEqual(result.model, "vl-test")
        self.assertGreaterEqual(result.latency_ms, 0.0)

    def test_payload_is_openai_multimodal(self) -> None:
        self.service.look()
        messages = self.client.requests[-1]["messages"]
        parts = messages[0]["content"]
        self.assertEqual(parts[0]["type"], "text")
        self.assertEqual(parts[1]["type"], "image_url")
        data_url = parts[1]["image_url"]["url"]
        self.assertTrue(data_url.startswith("data:image/jpeg;base64,"))
        decoded = base64.b64decode(data_url.split(",", 1)[1])
        self.assertEqual(decoded, JPEG_BYTES)

    def test_custom_prompt_overrides_default(self) -> None:
        self.service.look("Descreva apenas o solo.")
        self.assertEqual(self.client.requests[-1]["messages"][0]["content"][0]["text"], "Descreva apenas o solo.")

    def test_model_failure_is_reported_not_raised(self) -> None:
        client = support.FakeClient(responses=[InferenceError("vision server down")])
        service = VisionService(
            {"enabled": True}, client=client, capture=lambda _command: JPEG_BYTES
        )
        result = service.look()
        self.assertFalse(result.available)
        self.assertIn("modelo de visao indisponivel", result.reason)
        self.assertEqual(service.failures, 1)

    def test_status_after_look(self) -> None:
        self.service.look()
        status = self.service.status()
        self.assertEqual(status["calls"], 1)
        self.assertTrue(status["last"]["available"])
        json.dumps(status)  # must be serialisable for the API


if __name__ == "__main__":
    unittest.main()
