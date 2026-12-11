"""Shared helpers for the tests: import path, config, and a scripted fake llama-server.

Run all tests from the app folder (virtual_garden/):

    python -m unittest discover -s tests -v
"""
import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP / "python"))
CONFIG = yaml.safe_load((APP / "config.yaml").read_text(encoding="utf-8"))
PLANTS = {p["id"]: p for p in CONFIG["plants"]}


def temp_cfg(plant):
    """Temperature limits of a plant, as main.report() builds them (default + override)."""
    return {**CONFIG["temperature"], **plant.get("temperature", {})}


def free_port_url():
    """URL of a port where nothing listens (to test 'server down')."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}/v1/chat/completions"


# ----- reply builders (OpenAI chat format, plus the llama-server "timings" block) -----
def text_reply(content, timings=None):
    return {"choices": [{"message": {"role": "assistant", "content": content}}],
            "timings": timings or {"prompt_n": 10, "prompt_ms": 1000.0, "cache_n": 100,
                                   "predicted_n": 5, "predicted_ms": 1000.0}}


def tool_reply(name, arguments="{}", call_id="call_1"):
    """A reply where the model asks for one tool. `arguments` is the raw JSON string."""
    return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}]}}],
        "timings": {"prompt_n": 20, "prompt_ms": 2000.0, "cache_n": 0,
                    "predicted_n": 10, "predicted_ms": 2000.0}}


class FakeLLM:
    """A llama-server that answers each POST with the next item of `script`.

    An item is a reply dict (HTTP 200) or a (status, payload) tuple. `delay` makes every
    answer slow (timeout tests). `requests` keeps the JSON bodies it received.
    """

    def __init__(self, script=(), delay=0.0):
        self.script = list(script)
        self.requests = []
        self.delay = delay
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, status, payload):
                data = json.dumps(payload).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass   # the client gave up (timeout test)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(body)
                if outer.delay:
                    time.sleep(outer.delay)
                item = outer.script.pop(0) if outer.script else text_reply("(script ended)")
                status, payload = item if isinstance(item, tuple) else (200, item)
                self._send(status, payload)

            def do_GET(self):
                self._send(200, {"status": "ok"})

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{port}/v1/chat/completions"
        self.health_url = f"http://127.0.0.1:{port}/health"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
