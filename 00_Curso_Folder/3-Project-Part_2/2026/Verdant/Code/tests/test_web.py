"""Tests for the HTTP surface, with the App Lab WebUI brick stubbed out.

The real brick only exists on the board, so the import is satisfied with a tiny
fake module. That is enough to prove the routes, the JSON shapes and the error
containment, which is what the dashboard depends on.
"""

from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest

import support  # noqa: F401


class FakeWebUI:
    """Records registrations instead of opening sockets."""

    instances: list["FakeWebUI"] = []

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], object] = {}
        FakeWebUI.instances.append(self)

    def expose_api(self, method: str, path: str, handler) -> None:  # noqa: ANN001
        self.routes[(method, path)] = handler

    def send_message(self, *_args, **_kwargs) -> None:  # pragma: no cover - not used
        return None


def install_fake_brick() -> None:
    """Register stub packages so ``from arduino.app_bricks.web_ui import WebUI`` works."""
    arduino = types.ModuleType("arduino")
    bricks = types.ModuleType("arduino.app_bricks")
    web_ui = types.ModuleType("arduino.app_bricks.web_ui")
    web_ui.WebUI = FakeWebUI
    arduino.app_bricks = bricks
    bricks.web_ui = web_ui
    sys.modules["arduino"] = arduino
    sys.modules["arduino.app_bricks"] = bricks
    sys.modules["arduino.app_bricks.web_ui"] = web_ui


install_fake_brick()

from control import GreenhouseController  # noqa: E402
from rag import Retriever  # noqa: E402
from storage import Storage  # noqa: E402
from web import register_routes  # noqa: E402


class RouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_dir = support.temp_workspace("web_")
        overrides = {
            "storage.data_dir": cls.tmp_dir,
            "storage.telemetry_csv": cls.tmp_dir + "/telemetry.csv",
            "storage.decisions_jsonl": cls.tmp_dir + "/decisions.jsonl",
            "storage.metrics_jsonl": cls.tmp_dir + "/metrics.jsonl",
        }
        cls.config = support.make_config(overrides)
        cls.storage = Storage(cls.config["storage"])
        cls.client = support.FakeClient(responses=[json.dumps(support.good_decision())])
        cls.retriever = Retriever(cls.config["rag"], base_dir=str(support.ROOT))
        cls.controller = GreenhouseController(
            cls.config, cls.client, cls.retriever, cls.storage
        )
        cls.controller.on_telemetry(support.observation())
        cls.ui = register_routes(cls.controller, cls.storage)

    @classmethod
    def tearDownClass(cls) -> None:
        support.remove_workspace(cls.tmp_dir)

    def test_all_routes_are_registered(self) -> None:
        routes = self.ui.routes
        for path in (
            "/api/state",
            "/api/history",
            "/api/diagnostics",
            "/api/health",
            "/api/plants",
            "/api/knowledge",
            "/api/advice",
            "/api/ask/{question}",
            "/api/irrigate/{minutes}",
            "/api/mode/{mode}",
            "/api/plant/{name}",
        ):
            self.assertIn(("GET", path), routes)

    def test_state_route(self) -> None:
        payload = self.ui.routes[("GET", "/api/state")]()
        self.assertIn("climate", payload)
        self.assertEqual(payload["mode"], "auto")

    def test_history_route(self) -> None:
        payload = self.ui.routes[("GET", "/api/history")]()
        self.assertIn("points", payload)
        self.assertIsInstance(payload["points"], list)

    def test_plants_route_lists_crops(self) -> None:
        payload = self.ui.routes[("GET", "/api/plants")]()
        keys = {plant["key"] for plant in payload["plants"]}
        self.assertEqual(keys, {"tomato", "basil", "lettuce"})
        self.assertEqual(payload["active"], "tomato")

    def test_knowledge_route(self) -> None:
        payload = self.ui.routes[("GET", "/api/knowledge")]()
        self.assertEqual(payload["backend"], "bm25")

    def test_ask_route_returns_an_answer(self) -> None:
        payload = self.ui.routes[("GET", "/api/ask/{question}")]("devo irrigar?")
        self.assertIn("answer", payload)

    def test_irrigate_route_validates_input(self) -> None:
        bad = self.ui.routes[("GET", "/api/irrigate/{minutes}")]("abc")
        self.assertFalse(bad["ok"])
        good = self.ui.routes[("GET", "/api/irrigate/{minutes}")]("3")
        self.assertIn("accepted", good)

    def test_mode_route(self) -> None:
        payload = self.ui.routes[("GET", "/api/mode/{mode}")]("local")
        self.assertTrue(payload["ok"])
        self.ui.routes[("GET", "/api/mode/{mode}")]("auto")

    def test_handler_exception_becomes_json_error(self) -> None:
        def boom() -> dict:
            raise RuntimeError("kaboom")

        from web import _safe

        payload = _safe(boom)
        self.assertFalse(payload["ok"])
        self.assertIn("kaboom", payload["error"])

    def test_non_dict_result_is_wrapped(self) -> None:
        from web import _safe

        self.assertEqual(_safe(lambda: 42), {"ok": True, "result": 42})

    def test_health_route_reports_model(self) -> None:
        payload = self.ui.routes[("GET", "/api/health")]()
        self.assertTrue(payload["ok"])
        self.assertIn("server", payload)


if __name__ == "__main__":
    unittest.main()
