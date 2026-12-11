"""Tests for the llama-server client, using a stub HTTP server on localhost.

These tests cover the reliability behaviour that matters in the greenhouse: a
transient 500 is retried, a 400 is not, and a dead server trips the breaker
instead of being hammered 1800 times an hour.
"""

from __future__ import annotations

import json
import threading
import unittest
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import support  # noqa: F401

from inference import CircuitBreaker, InferenceError, LlamaClient


class StubHandler(BaseHTTPRequestHandler):
    """Serves the queued responses; falls back to a healthy completion."""

    queue: deque = deque()
    requests: list = []

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8") if length else "{}"
        StubHandler.requests.append({"path": self.path, "body": json.loads(body)})

        if self.path == "/v1/embeddings":
            self._send(200, {"data": [{"embedding": [0.1, 0.2, 0.3]}]})
            return

        if StubHandler.queue:
            status, payload = StubHandler.queue.popleft()
            self._send(status, payload)
            return
        self._send(
            200,
            {
                "model": "qwen",
                "choices": [
                    {"message": {"content": '{"diagnosis":"optimal"}'}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 150, "completion_tokens": 60},
                "timings": {"prompt_ms": 15000.0, "predicted_ms": 10000.0, "prompt_n": 150, "predicted_n": 60},
            },
        )

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"status": "ok"})
            return
        self._send(404, {"error": "not found"})

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:  # silence the test output
        return


class LlamaClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        StubHandler.queue.clear()
        StubHandler.requests.clear()
        self.config = {
            "base_url": f"http://127.0.0.1:{self.port}",
            "model": "qwen-test",
            "max_retries": 1,
            "temperature": 0.1,
            "circuit_breaker": {"failures": 3, "cooldown_s": 60},
        }
        self.client = LlamaClient(self.config)

    # -- happy path -------------------------------------------------------
    def test_completion_is_parsed_with_timings(self) -> None:
        result = self.client.complete([{"role": "user", "content": "hi"}], max_tokens=100)
        self.assertIn("diagnosis", result.content)
        self.assertEqual(result.prompt_tokens, 150)
        self.assertEqual(result.completion_tokens, 60)
        self.assertGreaterEqual(result.latency_ms, 0.0)
        self.assertAlmostEqual(result.prompt_tok_per_s, 10.0, places=1)
        self.assertAlmostEqual(result.predicted_tok_per_s, 6.0, places=1)
        self.assertEqual(result.finish_reason, "stop")
        self.assertEqual(self.client.calls, 1)

    def test_request_payload_is_openai_compatible(self) -> None:
        self.client.complete([{"role": "user", "content": "hi"}], max_tokens=90)
        sent = StubHandler.requests[-1]["body"]
        self.assertEqual(sent["model"], "qwen-test")
        self.assertEqual(sent["max_tokens"], 90)
        self.assertFalse(sent["stream"])
        self.assertFalse(sent["chat_template_kwargs"]["enable_thinking"])
        self.assertEqual(sent["messages"][0]["content"], "hi")

    def test_response_format_is_forwarded(self) -> None:
        self.client.complete(
            [{"role": "user", "content": "hi"}],
            response_format={"type": "json_object"},
        )
        self.assertEqual(StubHandler.requests[-1]["body"]["response_format"], {"type": "json_object"})

    def test_tools_are_forwarded(self) -> None:
        tools = [{"type": "function", "function": {"name": "get_climate", "parameters": {}}}]
        self.client.complete([{"role": "user", "content": "hi"}], tools=tools)
        sent = StubHandler.requests[-1]["body"]
        self.assertEqual(sent["tools"], tools)
        self.assertEqual(sent["tool_choice"], "auto")

    def test_tool_calls_are_exposed(self) -> None:
        StubHandler.queue.append(
            (
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {"name": "get_climate", "arguments": "{}"},
                                    }
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
            )
        )
        result = self.client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(len(result.tool_calls), 1)
        self.assertEqual(result.tool_calls[0]["function"]["name"], "get_climate")

    def test_health_ok(self) -> None:
        health = self.client.health()
        self.assertTrue(health["ok"])
        self.assertEqual(health["status"], "ok")

    def test_embeddings(self) -> None:
        vectors = self.client.embed(["a", "b"])
        self.assertEqual(vectors, [[0.1, 0.2, 0.3]])

    # -- failure handling -------------------------------------------------
    def test_transient_five_hundred_is_retried(self) -> None:
        StubHandler.queue.append((500, {"error": "boom"}))
        result = self.client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(result.attempts, 2)
        self.assertEqual(len(StubHandler.requests), 2)

    def test_bad_request_is_not_retried(self) -> None:
        StubHandler.queue.append((400, {"error": "unsupported response_format"}))
        with self.assertRaises(InferenceError) as ctx:
            self.client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(ctx.exception.status, 400)
        self.assertFalse(ctx.exception.retryable)
        self.assertEqual(len(StubHandler.requests), 1)

    def test_malformed_json_body_raises(self) -> None:
        client = LlamaClient({**self.config, "max_retries": 0})
        StubHandler.queue.append((200, {"unexpected": True}))
        with self.assertRaises(InferenceError):
            client.complete([{"role": "user", "content": "hi"}])

    def test_connection_refused_raises(self) -> None:
        client = LlamaClient({"base_url": "http://127.0.0.1:1", "max_retries": 0, "request_timeout_s": 2})
        with self.assertRaises(InferenceError):
            client.complete([{"role": "user", "content": "hi"}])

    def test_health_failure_is_reported_not_raised(self) -> None:
        client = LlamaClient({"base_url": "http://127.0.0.1:1", "request_timeout_s": 1})
        health = client.health(timeout=1.0)
        self.assertFalse(health["ok"])
        self.assertEqual(health["status"], "unreachable")

    def test_circuit_breaker_opens_after_threshold(self) -> None:
        # One HTTP attempt per call, so three calls mean three real failures.
        client = LlamaClient({**self.config, "max_retries": 0})
        for _ in range(3):
            StubHandler.queue.append((500, {"error": "boom"}))
            with self.assertRaises(InferenceError):
                client.complete([{"role": "user", "content": "hi"}])
        self.assertTrue(client.breaker.is_open)
        before = len(StubHandler.requests)
        with self.assertRaises(InferenceError) as ctx:
            client.complete([{"role": "user", "content": "hi"}])
        self.assertIn("circuit breaker", str(ctx.exception))
        self.assertEqual(len(StubHandler.requests), before)  # no HTTP call was made

    def test_stats_accumulate(self) -> None:
        self.client.complete([{"role": "user", "content": "hi"}])
        stats = self.client.stats()
        self.assertEqual(stats["calls"], 1)
        self.assertEqual(stats["avg_prompt_tokens"], 150.0)

    # -- descoberta de endpoint (container != host no App Lab) -------------
    def test_ensure_reachable_keeps_a_working_endpoint(self) -> None:
        self.assertEqual(self.client.ensure_reachable(), f"http://127.0.0.1:{self.port}")

    def test_ensure_reachable_switches_to_a_live_candidate(self) -> None:
        client = LlamaClient(
            {
                **self.config,
                "base_url": "http://127.0.0.1:1",  # morto
                "base_url_candidates": [f"http://127.0.0.1:{self.port}"],
            }
        )
        self.assertEqual(client.ensure_reachable(), f"http://127.0.0.1:{self.port}")
        self.assertTrue(client.health()["ok"])

    def test_ensure_reachable_reports_when_nothing_answers(self) -> None:
        client = LlamaClient(
            {"base_url": "http://127.0.0.1:1", "base_url_candidates": ["http://127.0.0.1:2"]}
        )
        self.assertEqual(client.ensure_reachable(), "http://127.0.0.1:1")
        self.assertFalse(client.health()["ok"])


class CircuitBreakerTests(unittest.TestCase):
    def test_starts_closed(self) -> None:
        self.assertFalse(CircuitBreaker(3, 60).is_open)

    def test_opens_and_reports_retry_delay(self) -> None:
        breaker = CircuitBreaker(2, 60)
        breaker.record_failure()
        breaker.record_failure()
        self.assertTrue(breaker.is_open)
        self.assertGreater(breaker.seconds_until_retry(), 0)

    def test_success_resets(self) -> None:
        breaker = CircuitBreaker(1, 60)
        breaker.record_failure()
        breaker.record_success()
        self.assertFalse(breaker.is_open)
        self.assertEqual(breaker.failures, 0)


if __name__ == "__main__":
    unittest.main()
