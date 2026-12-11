"""HTTP surface for the dashboard, served by the ``arduino:web_ui`` brick.

The dashboard is deliberately dependency-free (no React, no bundler): a single
HTML page plus vanilla JavaScript polling ``fetch`` endpoints every two seconds.
On a board that is already running a language model, shipping a 300 kB JS bundle
into the browser would be a poor trade.

Every handler is defensive: a failure returns ``{"ok": false, "error": ...}``
instead of a 500, because the dashboard is what the demo video shows and a stack
trace on screen is worse than a greyed-out card.
"""

from __future__ import annotations

from typing import Any, Callable

from utils import get_logger

LOGGER = get_logger("web")


def _safe(handler: Callable[..., Any], *args: Any) -> dict[str, Any]:
    """Run a handler, converting any exception into a JSON error object."""
    try:
        result = handler(*args)
        if isinstance(result, dict):
            return result
        return {"ok": True, "result": result}
    except Exception as exc:  # noqa: BLE001 - the API must never leak a trace
        LOGGER.exception("web handler failed: %s", exc)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register_routes(controller: Any, storage: Any) -> Any:
    """Create the WebUI brick and register every route used by the dashboard.

    Returns the ``WebUI`` instance (or ``None`` when the brick is unavailable),
    so the caller can decide whether to keep going without a UI.
    """
    try:
        from arduino.app_bricks.web_ui import WebUI
    except Exception as exc:  # noqa: BLE001 - optional dependency
        LOGGER.error(
            "web_ui brick unavailable (%s); running headless. "
            "Endpoints and dashboard will be disabled.",
            exc,
        )
        return None

    ui = WebUI()

    def state() -> dict[str, Any]:
        return controller.snapshot()

    def history() -> dict[str, Any]:
        return {
            "ok": True,
            "points": storage.history_points(240),
            "decisions": storage.recent_decisions(8),
        }

    def diagnostics() -> dict[str, Any]:
        return controller.diagnostics()

    def health() -> dict[str, Any]:
        snap = controller.snapshot(light=True)
        return {
            "ok": True,
            "model": snap.get("model"),
            "sensor_stale": snap.get("sensor_stale"),
            "server": controller.client.health(timeout=2.0),
        }

    def ask(question: str) -> dict[str, Any]:
        return controller.answer_question(question)

    def irrigate(minutes: str) -> dict[str, Any]:
        try:
            value = int(float(minutes))
        except (TypeError, ValueError):
            return {"ok": False, "error": "minutes must be a number"}
        return {"ok": True, **controller.request_irrigation(value)}

    def mode(value: str) -> dict[str, Any]:
        return controller.set_mode(value)

    def plant(name: str) -> dict[str, Any]:
        return controller.set_plant(name)

    def plants() -> dict[str, Any]:
        plants_cfg = (controller.config.get("plants", {}) or {})
        return {
            "ok": True,
            "active": controller.plant_key,
            "plants": [
                {
                    "key": key,
                    "label": value.get("label", key),
                    "vpd": [value.get("vpd_min"), value.get("vpd_max")],
                    "temp": [value.get("temp_min"), value.get("temp_max")],
                    "rh": [value.get("rh_min"), value.get("rh_max")],
                }
                for key, value in plants_cfg.items()
            ],
        }

    def knowledge() -> dict[str, Any]:
        return {"ok": True, **controller.retriever.stats()}

    def advice() -> dict[str, Any]:
        return {"ok": True, **controller.request_advice()}

    def look() -> dict[str, Any]:
        """Optional visual inspection (vision.enabled in config.yaml)."""
        return controller.look()

    routes: list[tuple[str, str, Callable[..., Any]]] = [
        ("GET", "/api/state", state),
        ("GET", "/api/history", history),
        ("GET", "/api/diagnostics", diagnostics),
        ("GET", "/api/health", health),
        ("GET", "/api/plants", plants),
        ("GET", "/api/knowledge", knowledge),
        ("GET", "/api/advice", advice),
        ("GET", "/api/look", look),
        ("GET", "/api/ask/{question}", ask),
        ("GET", "/api/irrigate/{minutes}", irrigate),
        ("GET", "/api/mode/{mode}", mode),
        ("GET", "/api/plant/{name}", plant),
    ]

    for method, path, handler in routes:
        try:
            ui.expose_api(method, path, lambda *args, _h=handler: _safe(_h, *args))
            LOGGER.info("route %s %s", method, path)
        except Exception as exc:  # noqa: BLE001 - one bad route must not kill the UI
            LOGGER.error("could not register %s %s: %s", method, path, exc)

    return ui
