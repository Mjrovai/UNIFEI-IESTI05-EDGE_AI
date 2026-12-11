"""Optional multimodal path: look at the plants with a USB camera.

Why this is optional and off by default
---------------------------------------
Vision needs a *second* GGUF with a vision projector (``mmproj``) plus a second
``llama-server`` instance, because a server serves either a text model or a
vision model. On a 4 GB board that competes directly with the 0.8B control model
for RAM, and the control loop must never be starved by it.

So the design keeps vision strictly out of the control path:

* the control loop only reads sensors; it never calls this module;
* ``/api/look`` and the dashboard button call it on demand;
* if the camera, the binary or the vision server is missing, ``look()`` returns
  ``{"available": false, "reason": ...}`` and everything else keeps running.

This is the fourth optimisation technique of the assignment (multimodal input),
implemented and demonstrable, but deliberately not required for the greenhouse to
work.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from inference import InferenceError, LlamaClient
from utils import get_logger, monotonic_ms

LOGGER = get_logger("vision")

# Capture the frame as JPEG on stdout; any tool that supports that works.
DEFAULT_CAPTURE = "fswebcam -q -r 640x480 --jpeg 85 -"

LOOK_PROMPT = (
    "Voce e um agronomo. Olhe a foto de uma planta em estufa e responda em portugues, "
    "em no maximo duas frases, apenas sobre o que e visivel: cor e turgor das folhas, "
    "manchas, pragas, murcha ou solo seco. Se a imagem nao mostrar uma planta, diga "
    "'nao identifico uma planta na imagem'. Nao invente dados de sensores."
)


@dataclass
class LookResult:
    """Outcome of one visual inspection."""

    available: bool = False
    description: str = ""
    reason: str = ""
    latency_ms: float = 0.0
    image_bytes: int = 0
    model: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "description": self.description,
            "reason": self.reason,
            "latency_ms": round(self.latency_ms, 1),
            "image_bytes": self.image_bytes,
            "model": self.model,
        }


class VisionService:
    """Captures a frame and asks a vision model to describe it."""

    def __init__(
        self,
        config: dict[str, Any],
        client: LlamaClient | None = None,
        capture: Callable[[str], bytes] | None = None,
    ):
        self.config = config or {}
        self.enabled = bool(self.config.get("enabled", False))
        self.capture_command = str(self.config.get("capture_command", DEFAULT_CAPTURE))
        self.prompt = str(self.config.get("prompt", LOOK_PROMPT))
        self.max_tokens = int(self.config.get("max_tokens", 120))
        self.timeout_s = float(self.config.get("timeout_s", 90))
        self.model_name = str(self.config.get("model", "vision"))

        vision_cfg = {
            "base_url": self.config.get("base_url", "http://127.0.0.1:8081"),
            "model": self.model_name,
            "request_timeout_s": self.timeout_s,
            "max_retries": 0,
            "temperature": 0.2,
            "circuit_breaker": {"failures": 3, "cooldown_s": 120},
        }
        self.client = client or LlamaClient(vision_cfg)
        self._capture = capture or self._shell_capture
        self.last: LookResult | None = None
        self.calls = 0
        self.failures = 0

    # -- capture ----------------------------------------------------------
    def _shell_capture(self, command: str) -> bytes:
        """Run the capture command and return the JPEG bytes."""
        if not command:
            raise RuntimeError("no capture command configured")
        binary = command.split()[0]
        if shutil.which(binary) is None:
            raise FileNotFoundError(f"capture tool not found: {binary}")
        completed = subprocess.run(  # noqa: S602 - command comes from config.yaml
            command,
            shell=True,
            capture_output=True,
            timeout=15,
        )
        if completed.returncode != 0:
            detail = completed.stderr.decode("utf-8", errors="replace")[:160]
            raise RuntimeError(f"capture failed ({completed.returncode}): {detail}")
        image = completed.stdout
        if len(image) < 512 or not image.startswith(b"\xff\xd8"):
            raise RuntimeError("capture did not return a JPEG")
        return image

    def camera_available(self) -> bool:
        """Cheap check used by the dashboard to grey out the button."""
        if not self.enabled or not self.capture_command:
            return False
        return shutil.which(self.capture_command.split()[0]) is not None

    # -- inference --------------------------------------------------------
    def _vision_messages(self, image: bytes) -> list[dict[str, Any]]:
        encoded = base64.b64encode(image).decode("ascii")
        return [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": self.prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                    },
                ],
            }
        ]

    def look(self, prompt: str | None = None) -> LookResult:
        """Capture one frame and describe it. Never raises."""
        if not self.enabled:
            return LookResult(reason="visao desativada na configuracao (vision.enabled: false)")

        started = monotonic_ms()
        self.calls += 1
        try:
            image = self._capture(self.capture_command)
        except Exception as exc:  # noqa: BLE001 - camera problems are expected
            self.failures += 1
            LOGGER.warning("camera capture failed: %s", exc)
            result = LookResult(reason=f"camera indisponivel: {exc}")
            self.last = result
            return result

        messages = self._vision_messages(image)
        if prompt:
            messages[0]["content"][0]["text"] = str(prompt)

        try:
            reply = self.client.complete(
                messages, max_tokens=self.max_tokens, response_format=None, timeout=self.timeout_s
            )
        except InferenceError as exc:
            self.failures += 1
            LOGGER.warning("vision model failed: %s", exc)
            result = LookResult(
                reason=f"modelo de visao indisponivel: {exc}",
                latency_ms=monotonic_ms() - started,
                image_bytes=len(image),
            )
            self.last = result
            return result

        result = LookResult(
            available=True,
            description=reply.content.strip(),
            latency_ms=monotonic_ms() - started,
            image_bytes=len(image),
            model=self.model_name,
        )
        self.last = result
        LOGGER.info("vision look: %d bytes in %.1fs", len(image), result.latency_ms / 1000)
        return result

    def status(self) -> dict[str, Any]:
        """Diagnostics block for the dashboard."""
        return {
            "enabled": self.enabled,
            "camera_available": self.camera_available(),
            "capture_command": self.capture_command,
            "model": self.model_name,
            "base_url": self.config.get("base_url"),
            "calls": self.calls,
            "failures": self.failures,
            "last": self.last.to_dict() if self.last else None,
        }


def encode_image_for_log(image: bytes) -> str:
    """Small helper used by tests and by ``--save-frame`` style debugging."""
    return json.dumps({"bytes": len(image), "jpeg": image.startswith(b"\xff\xd8")})
