import base64
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import requests

PYTHON_DIR = Path(__file__).resolve().parents[1] / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from classifier import VisionClassifier
from config import LLM_MAX_TOKENS, LLM_MODEL, SYSTEM_PROMPT
from metrics import extract_llama_timings
from state import AppState

LLAMA_BASE_URL = os.environ.get("LLAMA_BASE_URL", "http://127.0.0.1:8081").rstrip("/")
RUN_LIVE_LLAMA = os.environ.get("LLAMA_LIVE_TEST", "0") == "1"

# JPEG minimo valido (1x1 pixel cinza) codificado em base64 para teste de integracao
TINY_JPEG_B64 = (
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////"
    "////////////////////////////////////////////wgALCAABAAEBAREA/8QAFAABAAAAAAAA"
    "AAAAAAAAAAAAAP/aAAgBAQABPxA="
)


class TestLlamaServerContract(unittest.TestCase):
    def test_request_payload_matches_llama_server_openai_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state = AppState(log_path=os.path.join(tmpdir, "log.csv"))
            camera = MagicMock()
            camera.get_vlm_frame_base64.return_value = TINY_JPEG_B64
            clf = VisionClassifier(camera, state)

            captured = {}

            def fake_post(url, json=None, timeout=None):
                captured["url"] = url
                captured["json"] = json
                captured["timeout"] = timeout
                resp = MagicMock()
                resp.raise_for_status.return_value = None
                resp.json.return_value = {
                    "choices": [
                        {
                            "message": {
                                "content": '{"item":"none","category":"none","recyclable":false,"reason":"empty"}'
                            }
                        }
                    ],
                    "timings": {"prompt_per_second": 10.0, "predicted_per_second": 5.0},
                }
                return resp

            clf._session.post = fake_post
            clf.classify(source="unit-test")

            payload = captured["json"]
            self.assertEqual(payload["model"], LLM_MODEL)
            self.assertEqual(payload["max_tokens"], LLM_MAX_TOKENS)
            self.assertEqual(payload["temperature"], 0.0)
            self.assertTrue(payload["cache_prompt"])
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            self.assertEqual(payload["messages"][0]["role"], "system")
            self.assertEqual(payload["messages"][0]["content"], SYSTEM_PROMPT)

            user_parts = payload["messages"][1]["content"]
            self.assertEqual(user_parts[1]["type"], "image_url")
            self.assertTrue(
                user_parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
            )


@unittest.skipUnless(
    RUN_LIVE_LLAMA,
    "Definir LLAMA_LIVE_TEST=1 para executar testes ao vivo contra o llama-server.",
)
class TestLlamaServerLive(unittest.TestCase):
    def test_health_endpoint(self) -> None:
        resp = requests.get(f"{LLAMA_BASE_URL}/health", timeout=5)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json().get("status"), "ok")

    def test_models_endpoint_lists_expected_alias(self) -> None:
        resp = requests.get(f"{LLAMA_BASE_URL}/v1/models", timeout=5)
        self.assertEqual(resp.status_code, 200)
        models = [m.get("id", "") for m in resp.json().get("data", [])]
        self.assertTrue(
            any(LLM_MODEL in model_id for model_id in models),
            f"Modelo {LLM_MODEL} nao encontrado em {models}",
        )

    def test_multimodal_completion_returns_parseable_json_and_timings(self) -> None:
        payload = {
            "model": LLM_MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Ignore any human hand or body part. Identify only the waste item shown "
                                "and classify it (plastic, paper, glass, metal, organic, reject, or none). "
                                "Return JSON only."
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{TINY_JPEG_B64}"
                            },
                        },
                    ],
                },
            ],
            "max_tokens": LLM_MAX_TOKENS,
            "temperature": 0.0,
            "cache_prompt": True,
            "response_format": {"type": "json_object"},
        }

        resp = requests.post(
            f"{LLAMA_BASE_URL}/v1/chat/completions",
            json=payload,
            timeout=180,
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        raw_content = data["choices"][0]["message"]["content"]
        code, category, _recyclable, _item, _reason = VisionClassifier.parse_verdict(
            raw_content
        )
        self.assertNotEqual(category, "invalid", f"Saida invalida do VLM: {raw_content}")
        self.assertIn(code, (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0))

        prompt_tps, gen_tps = extract_llama_timings(data)
        self.assertGreater(prompt_tps, 0.0)
        self.assertGreater(gen_tps, 0.0)


if __name__ == "__main__":
    unittest.main()

