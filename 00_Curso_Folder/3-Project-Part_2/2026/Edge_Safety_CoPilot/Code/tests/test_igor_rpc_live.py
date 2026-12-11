"""Teste isolado ao vivo dos endpoints Bridge RPC (Hardware Igor) no UNO Q."""

import json
import sys
import time
import urllib.request

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000"


def http_json(method: str, path: str) -> dict:
    req = urllib.request.Request(f"{BASE_URL}{path}", method=method)
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    print(f"=== Teste Isolado Bridge RPC Igor ({BASE_URL}) ===")

    # 1. Leituras consecutivas de telemetria
    uptimes = []
    for i in range(3):
        t = http_json("GET", "/api/telemetry")
        print(f"[Telemetry #{i + 1}] {json.dumps(t)}")
        raw = t["gas_raw"]
        assert type(raw) is int and 0 <= raw <= 1023, t
        assert t["gas_index"] == min(1023, raw * 132 // 100), t
        assert type(t["echo_ok"]) is bool, t
        if t["echo_ok"]:
            assert 1.5 <= t["distance_cm"] <= 400, t
        else:
            assert t["distance_cm"] == -1, t
        uptimes.append(t["uptime_ms"])
        if i < 2:
            time.sleep(0.5)
    assert uptimes[0] < uptimes[1] < uptimes[2], f"uptime_ms nao avancou: {uptimes}"

    # 2. Ciclo de estados dos LEDs
    for state in ("normal", "warning", "critical"):
        res = http_json("POST", f"/api/led/{state}")
        time.sleep(0.3)
        t = http_json("GET", "/api/telemetry")
        print(f"[LED -> {state}] rpc={res} | telemetry={json.dumps(t)}")
        assert t["led_state"] == state, f"Esperado {state}, obtido {t['led_state']}"

    # 3. Teste nao-bloqueante do buzzer passivo
    res_on = http_json("POST", "/api/buzzer/on")
    time.sleep(0.4)
    t_mid = http_json("GET", "/api/telemetry")
    time.sleep(0.8)
    t_end = http_json("GET", "/api/telemetry")
    print(f"[Buzzer ON] rpc={res_on} | mid={json.dumps(t_mid)} | end={json.dumps(t_end)}")
    assert t_mid["buzzer_active"] is True and t_end["uptime_ms"] > t_mid["uptime_ms"]

    res_off = http_json("POST", "/api/buzzer/off")
    res_norm = http_json("POST", "/api/led/normal")
    time.sleep(0.3)
    t_final = http_json("GET", "/api/telemetry")
    print(f"[Reset] buzzer={res_off} led={res_norm} | final={json.dumps(t_final)}")
    assert t_final["buzzer_active"] is False and t_final["led_state"] == "normal"

    print("PASS: Bridge RPC, sensores e atuadores respondendo sem travar o loop.")


if __name__ == "__main__":
    main()
