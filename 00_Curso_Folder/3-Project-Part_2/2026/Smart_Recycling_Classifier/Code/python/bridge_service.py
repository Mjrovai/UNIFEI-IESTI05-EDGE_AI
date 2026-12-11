try:
    from arduino.app_utils import App, Bridge
except ImportError:
    from arduino_app_cli_bridge import App, Bridge

CODE_THINKING = 9.0


def register_bridge(state):
    bridge = Bridge()

    def sync_state(sensitivity_pct, _unused=0.0) -> float:
        if sensitivity_pct is not None and float(sensitivity_pct) >= 0.0:
            state.update_sensitivity(float(sensitivity_pct))

        if state.is_busy():
            return CODE_THINKING

        return state.get_last_code()

    bridge.provide("sync_state", sync_state)
    bridge.provide("classify_vision", sync_state)
    return App, bridge

