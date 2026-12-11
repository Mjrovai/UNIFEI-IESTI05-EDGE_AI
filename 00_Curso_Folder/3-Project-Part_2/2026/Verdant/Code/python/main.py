"""Verdant - Smart Greenhouse Assistant. Application entry point.

This file is the only place that knows about both worlds: the Arduino App Lab
runtime (Bridge + App loop + WebUI brick) and the pure-Python domain code. All
the interesting logic lives in the sibling modules and is unit-tested off-device.

Run: App Lab (Run button) or ``arduino-app-cli app start ~/ArduinoApps/verdant_greenhouse``
"""

from __future__ import annotations

import os
import queue
import sys
import time

# ---------------------------------------------------------------------------
# Imports from the App Lab runtime. They are imported defensively so that the
# module graph can be imported (and tested) on a laptop without an UNO Q.
# ---------------------------------------------------------------------------
try:
    from arduino.app_utils import App, Bridge  # type: ignore

    RUNTIME_AVAILABLE = True
except Exception:  # noqa: BLE001 - off-device dry run / unit tests
    App = None  # type: ignore
    Bridge = None  # type: ignore
    RUNTIME_AVAILABLE = False

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from control import GreenhouseController  # noqa: E402
from inference import LlamaClient  # noqa: E402
from policy import command_args  # noqa: E402
from rag import Retriever  # noqa: E402
from storage import Storage  # noqa: E402
from utils import event_to_dict, telemetry_to_dict, config_get, get_logger, load_config, setup_logging  # noqa: E402
from vision import VisionService  # noqa: E402

CONFIG_PATH = os.path.join(BASE_DIR, "config.yaml")

class BridgeLink:
    """Actuator link that talks to the MCU through RouterBridge.

    Commands are queued and flushed by the App's user loop instead of being sent
    from whichever thread produced them (the web server thread, for manual
    irrigation). RouterBridge calls are made from a single thread, which keeps the
    RPC ordering predictable and avoids re-entrancy surprises in the router.
    """

    def __init__(self) -> None:
        self._outbox: "queue.Queue[tuple[str, object]]" = queue.Queue(maxsize=64)
        self.sent = 0
        self.dropped = 0
        self.last_error: str = ""

    # -- producer side (any thread) --------------------------------------
    def apply(self, wire: dict) -> None:
        # Sete inteiros posicionais: RouterBridge não desempacota std::string.
        self._push("apply_command", command_args(wire))

    def thinking(self, active: bool) -> None:
        self._push("thinking", (1 if active else 0,))

    def _push(self, name: str, args: tuple) -> None:
        try:
            self._outbox.put_nowait((name, args))
        except queue.Full:
            # Dropping a stale command is better than blocking the control loop.
            self.dropped += 1

    # -- consumer side (App loop thread) --------------------------------
    def flush(self) -> None:
        while True:
            try:
                name, args = self._outbox.get_nowait()
            except queue.Empty:
                return
            try:
                if Bridge is not None:
                    Bridge.call(name, *args)
                self.sent += 1
            except Exception as exc:  # noqa: BLE001 - hardware may be rebooting
                self.last_error = str(exc)
                print(f"[verdant] bridge call {name} failed: {exc}")


def build_controller() -> tuple[GreenhouseController, BridgeLink, str]:
    """Compose the object graph from ``config.yaml``."""
    config = load_config(CONFIG_PATH)
    logger = setup_logging(str(config_get(config, "app.log_level", "INFO")))
    logger.info("=" * 68)
    logger.info(
        "Verdant %s starting (runtime=%s)",
        config_get(config, "app.version", "dev"),
        "app-lab" if RUNTIME_AVAILABLE else "off-device",
    )

    # App Lab may start the process from python/, so every data path from
    # config.yaml is anchored on the app root instead of the current directory.
    storage_config = dict(config.get("storage", {}) or {})
    for key in ("data_dir", "telemetry_csv", "decisions_jsonl", "metrics_jsonl"):
        path = storage_config.get(key)
        if path and not os.path.isabs(str(path)):
            storage_config[key] = os.path.join(BASE_DIR, str(path))
    logger.info("data files in %s", storage_config.get("data_dir"))

    client = LlamaClient(config.get("llm", {}) or {})
    storage = Storage(
        storage_config,
        history_points=int(config_get(config, "web.history_points", 240) or 240),
    )
    retriever = Retriever(config.get("rag", {}) or {}, client=client, base_dir=BASE_DIR)
    link = BridgeLink()
    vision = VisionService(config.get("vision", {}) or {})
    logger.info(
        "visao: %s (modelo %s)",
        "ativa" if vision.enabled else "desligada (vision.enabled: false)",
        vision.model_name,
    )
    controller = GreenhouseController(config, client, retriever, storage, link, vision)

    health = client.health()
    if health.get("ok"):
        logger.info("llama-server reachable in %.0f ms", health.get("latency_ms", 0))
    else:
        # O App Lab roda este Python num container: 127.0.0.1 ali é o container.
        # ensure_reachable testa o gateway da rede Docker e host.docker.internal
        # antes de desistir, para não exigir edição manual de config.yaml.
        url = client.ensure_reachable()
        health = client.health()
        if health.get("ok"):
            logger.info("llama-server encontrado em %s (descoberta automática)", url)
        else:
            logger.warning(
                "llama-server NOT reachable (%s). The system will start in fallback mode "
                "until it comes back.",
                health.get("error", health.get("status")),
            )
    return controller, link, str(config_get(config, "app.name", "Verdant"))


def main() -> int:
    controller, link, _name = build_controller()
    web_ui = None
    try:
        from web import register_routes

        web_ui = register_routes(controller, controller.storage)
    except Exception as exc:  # noqa: BLE001
        print(f"[verdant] dashboard disabled: {exc}")

    if not RUNTIME_AVAILABLE:
        print("[verdant] App Lab runtime not found: nothing to run. Start it from App Lab.")
        return 1

    # MCU -> MPU: 8 floats de telemetria e 1 inteiro de evento (ver bridge_proto).
    # Assinatura explícita: o Bridge inspeciona a aridade do provedor.
    def on_telemetry(t_aht, rh_aht, t_bmp, p_hpa, t_dht, rh_dht, mode, fault) -> None:
        controller.on_telemetry(
            telemetry_to_dict([t_aht, rh_aht, t_bmp, p_hpa, t_dht, rh_dht, mode, fault])
        )

    def on_event(code) -> None:
        controller.on_telemetry(event_to_dict(code))

    Bridge.provide("telemetry", on_telemetry)
    Bridge.provide("event", on_event)

    def loop() -> None:
        """App Lab calls this repeatedly; it must not block for long."""
        link.flush()
        controller.tick()
        time.sleep(1.0)

    print("[verdant] App.run() starting; dashboard at the address shown by App Lab")
    App.run(user_loop=loop)  # type: ignore[union-attr]
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
