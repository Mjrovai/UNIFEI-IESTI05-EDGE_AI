"""Validacao ponta a ponta dos cenarios integrados (Diogo) no Edge Safety Co-Pilot ao vivo."""

import argparse
import json
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional


def http_json(method: str, url: str, body: Optional[Dict[str, Any]] = None, timeout: int = 180) -> Dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def expected_policy(tel: Dict[str, Any]) -> Dict[str, Any]:
    gas_index = tel.get("gas_index", tel.get("gas_ppm"))
    dist = tel.get("distance_cm")
    echo_ok = tel.get("echo_ok") is True and isinstance(dist, (int, float)) and 1.5 <= dist <= 400.0
    gas_ok = isinstance(gas_index, (int, float)) and 0 <= gas_index <= 1023

    if not gas_ok:
        gas_status = "INDISPONIVEL"
    elif gas_index >= 600:
        gas_status = "CRITICO"
    elif gas_index >= 300:
        gas_status = "ELEVADO"
    else:
        gas_status = "NORMAL"

    critical_near = echo_ok and 0.0 < float(dist) < 15.0
    near = echo_ok and 0.0 < float(dist) < 30.0
    combined = (gas_status == "ELEVADO") and near
    if gas_status in ("CRITICO", "INDISPONIVEL") or not echo_ok or critical_near or combined:
        return {"severity": "high", "led_state": "critical", "buzzer_active": True}
    if gas_status != "NORMAL" or near or not echo_ok:
        return {"severity": "medium", "led_state": "warning", "buzzer_active": False}
    return {"severity": "low", "led_state": "normal", "buzzer_active": False}


def wait_slm_idle(base_url: str, max_wait_sec: int = 75) -> Dict[str, Any]:
    deadline = time.monotonic() + max_wait_sec
    while time.monotonic() < deadline:
        st = http_json("GET", f"{base_url}/api/status", timeout=10)
        if not st.get("slm_busy"):
            return st
        time.sleep(2.0)
    return http_json("GET", f"{base_url}/api/status", timeout=10)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    parser.add_argument("--out", default="/home/arduino/igor-validacao.xyJbSH8I/diogo_scenarios_summary.json")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    initial_status = wait_slm_idle(base)
    print(f"[Init] reactive_mode={initial_status.get('reactive_mode')} slm_busy={initial_status.get('slm_busy')}", flush=True)

    scenarios = [
        ("A_normal_bancada_real", None, "", "diogo_A_normal_bancada_real"),
        (
            "B_gas_isolado_controlado",
            {"gas_raw": 318, "gas_index": 420, "distance_cm": 120.0, "echo_ok": True},
            "",
            "diogo_B_gas_isolado",
        ),
        (
            "C_presenca_isolada_controlado",
            {"gas_raw": 83, "gas_index": 110, "distance_cm": 20.0, "echo_ok": True},
            "",
            "diogo_C_presenca_isolada",
        ),
        (
            "C2_proximidade_critica_isolada",
            {"gas_raw": 82, "gas_index": 108, "distance_cm": 8.0, "echo_ok": True},
            "",
            "diogo_C2_proximidade_critica",
        ),
        (
            "D_risco_combinado_controlado",
            {"gas_raw": 340, "gas_index": 450, "distance_cm": 12.0, "echo_ok": True},
            "",
            "diogo_D_risco_combinado",
        ),
        (
            "E_pergunta_operador",
            {"gas_raw": 340, "gas_index": 450, "distance_cm": 15.0, "echo_ok": True},
            "Qual o risco agora e qual procedimento imediato devo seguir?",
            "diogo_E_pergunta_operador",
        ),
    ]

    results = []
    for name, override, query, event_type in scenarios:
        res = http_json(
            "POST",
            f"{base}/api/evaluate",
            {
                "query": query,
                "telemetry_override": override,
                "event_type": event_type,
                "hold_sec": 2.5,
            },
            timeout=180,
        )
        tel = res["telemetry"]
        ass = res["assessment"]
        met = res["metrics"]
        exp = expected_policy(tel)

        ok_decision = (
            ass["severity"] == exp["severity"]
            and ass["led_state"] == exp["led_state"]
            and ass["buzzer_active"] == exp["buzzer_active"]
        )
        if override is not None:
            assert res.get("evaluation_mode") == "simulated"
            assert met.get("physical_actuation") is False
            assert not met.get("used_fallback"), f"{name} usou fallback inesperado: {met}"
        assert ok_decision, f"{name} divergente: esperado={exp} obtido={ass}"

        results.append({
            "scenario": name,
            "event_type": event_type,
            "query": query,
            "telemetry": tel,
            "expected": exp,
            "assessment": ass,
            "metrics": met,
            "passed": ok_decision,
        })
        print(
            f"[{name}] sev={ass['severity']} led={ass['led_state']} buz={ass['buzzer_active']} "
            f"lat={met.get('latency_sec')}s fb={met.get('used_fallback')} guard={met.get('guardrail_overrode')} "
            f"ep={met.get('endpoint_used')}",
            flush=True,
        )

    http_json("POST", f"{base}/api/reactive/on", timeout=10)
    time.sleep(1.5)
    final_status = http_json("GET", f"{base}/api/status", timeout=10)
    assert final_status.get("reactive_mode") is True

    summary = {
        "base_url": base,
        "total_scenarios": len(results),
        "all_passed": all(r["passed"] for r in results),
        "scenarios": results,
        "final_metrics": final_status.get("metrics"),
        "final_reactive_mode": final_status.get("reactive_mode"),
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"PASS: {len(results)}/{len(results)} cenarios integrados validados e salvos em {out_path}", flush=True)


if __name__ == "__main__":
    main()
