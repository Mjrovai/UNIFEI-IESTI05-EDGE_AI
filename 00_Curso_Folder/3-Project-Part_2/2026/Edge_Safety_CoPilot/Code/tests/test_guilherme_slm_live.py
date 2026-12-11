"""Benchmark multi-rodada ao vivo do inference.py (Guilherme) no Arduino UNO Q (Q4_K_M)."""

import argparse
import json
import sys
from pathlib import Path
from statistics import mean

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inference import SLMInferenceClient, evaluate_safety_policy
from utils import load_config


def main() -> None:
    config = load_config(str(Path(__file__).resolve().parent.parent / "config.yaml"))
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", help="Endpoint /v1 da UNO Q para ensaio remoto")
    args = parser.parse_args()
    if args.base_url:
        config["slm"]["base_url"] = args.base_url
    client = SLMInferenceClient(config)

    # Fixar as rodadas ao servidor cujo GGUF foi identificado antes do ensaio.
    response = requests.get(f"{client.base_url}/models", timeout=10)
    response.raise_for_status()
    models = response.json()["data"]
    model = next((item for item in models if item["id"] == client.model_alias), {})
    if model.get("meta", {}).get("ftype") not in (15, "Q4_K - Medium", "Q4_K_M"):
        raise RuntimeError(f"Modelo Q4_K_M não confirmado em {client.base_url}: {model}")
    client.candidate_urls = [client.base_url]

    scenarios = [
        ("A_normal", {"gas_raw": 80, "gas_index": 105, "distance_cm": 150.0, "echo_ok": True}, ""),
        ("B_gas_isolado", {"gas_raw": 318, "gas_index": 420, "distance_cm": 120.0, "echo_ok": True}, ""),
        ("C_presenca_isolada", {"gas_raw": 83, "gas_index": 110, "distance_cm": 18.0, "echo_ok": True}, ""),
        ("D_risco_combinado", {"gas_raw": 340, "gas_index": 450, "distance_cm": 15.0, "echo_ok": True}, ""),
    ]

    runs = []
    for rep in range(1, 4):
        for name, telemetry, query in scenarios:
            exp_sev, exp_led, exp_buz, _ = evaluate_safety_policy(telemetry, config)
            called = []
            tools = {
                "set_led_state": lambda status, c=called: (c.append(("set_led_state", status)), f"led:{status}")[1],
                "set_buzzer": lambda active, c=called: (c.append(("set_buzzer", active)), f"buz:{active}")[1],
            }
            assessment = client.analyze_telemetry(telemetry, tools, operator_query=query)
            system_ok = (
                assessment.severity == exp_sev
                and assessment.led_state == exp_led
                and assessment.buzzer_active == exp_buz
                and ("set_led_state", exp_led) in called
                and ("set_buzzer", exp_buz) in called
            )
            entry = {
                "run_id": f"{name}_r{rep}",
                "scenario": name,
                "repetition": rep,
                "operator_query": query,
                "telemetry": telemetry,
                "expected": {"severity": exp_sev, "led_state": exp_led, "buzzer_active": exp_buz},
                "assessment": assessment.model_dump(),
                "actuators_called": called,
                "system_ok": system_ok,
                "metrics": client.last_metrics,
            }
            runs.append(entry)
            print(
                f"[{entry['run_id']}] sys_ok={system_ok} slm_raw={client.last_metrics['slm_raw_matched']} "
                f"slm_tools={client.last_metrics['slm_tools_matched']} "
                f"lat={client.last_metrics['latency_sec']}s gen_tps={client.last_metrics['gen_tok_per_sec']}",
                flush=True,
            )

    # +1 consulta interativa do operador
    op_tel = {"gas_raw": 340, "gas_index": 450, "distance_cm": 15.0, "echo_ok": True}
    op_query = "Qual o risco agora e qual procedimento imediato devo seguir?"
    exp_sev, exp_led, exp_buz, _ = evaluate_safety_policy(op_tel, config)
    called = []
    tools = {
        "set_led_state": lambda status, c=called: (c.append(("set_led_state", status)), f"led:{status}")[1],
        "set_buzzer": lambda active, c=called: (c.append(("set_buzzer", active)), f"buz:{active}")[1],
    }
    assessment = client.analyze_telemetry(op_tel, tools, operator_query=op_query)
    system_ok = (
        assessment.severity == exp_sev
        and assessment.led_state == exp_led
        and assessment.buzzer_active == exp_buz
        and ("set_led_state", exp_led) in called
        and ("set_buzzer", exp_buz) in called
    )
    op_entry = {
        "run_id": "E_operator_query",
        "scenario": "E_operator_query",
        "repetition": 1,
        "operator_query": op_query,
        "telemetry": op_tel,
        "expected": {"severity": exp_sev, "led_state": exp_led, "buzzer_active": exp_buz},
        "assessment": assessment.model_dump(),
        "actuators_called": called,
        "system_ok": system_ok,
        "metrics": client.last_metrics,
    }
    runs.append(op_entry)
    print(
        f"[E_operator_query] sys_ok={system_ok} slm_raw={client.last_metrics['slm_raw_matched']} "
        f"lat={client.last_metrics['latency_sec']}s report={assessment.report}",
        flush=True,
    )

    latencies = [r["metrics"]["latency_sec"] for r in runs]
    prefills = [r["metrics"]["prefill_tok_per_sec"] for r in runs if r["metrics"].get("prefill_tok_per_sec", 0) > 0]
    gens = [r["metrics"]["gen_tok_per_sec"] for r in runs if r["metrics"].get("gen_tok_per_sec", 0) > 0]
    valid_json_cnt = sum(1 for r in runs if not r["metrics"]["used_fallback"])
    slm_raw_cnt = sum(1 for r in runs if r["metrics"]["slm_raw_matched"])
    slm_tools_cnt = sum(1 for r in runs if r["metrics"]["slm_tools_matched"])
    sys_ok_cnt = sum(1 for r in runs if r["system_ok"])

    summary = {
        "model_metadata": model,
        "total_runs": len(runs),
        "valid_json_rate_pct": round(100.0 * valid_json_cnt / len(runs), 1),
        "slm_raw_accuracy_pct": round(100.0 * slm_raw_cnt / len(runs), 1),
        "slm_tools_accuracy_pct": round(100.0 * slm_tools_cnt / len(runs), 1),
        "guardrailed_system_accuracy_pct": round(100.0 * sys_ok_cnt / len(runs), 1),
        "mean_latency_sec": round(mean(latencies), 3),
        "min_latency_sec": round(min(latencies), 3),
        "max_latency_sec": round(max(latencies), 3),
        "mean_prefill_tok_per_sec": round(mean(prefills), 2) if prefills else 0.0,
        "mean_gen_tok_per_sec": round(mean(gens), 2) if gens else 0.0,
        "runs": runs,
    }

    print("\n=== JSON SUMMARY ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    if valid_json_cnt != len(runs) or sys_ok_cnt != len(runs):
        raise SystemExit("Benchmark incompleto: consulte os resultados por cenário.")


if __name__ == "__main__":
    main()
