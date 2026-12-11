#!/usr/bin/env python3
"""Benchmark the local llama-server and produce the numbers the report needs.

Run this ON THE UNO Q (or over SSH) once ``llama-server`` is up:

    python3 scripts/benchmark.py --base-url http://127.0.0.1:8080

It measures, in this order:

1. **Prefill cost vs prompt length.** Prefill is the dominant term on this board
   (~0.1 s per token), so the report's latency budget depends on it.
2. **Output formats.** plain text vs ``json_object`` vs ``json_schema``: is the
   strict schema supported by this build, and what does it cost?
3. **End-to-end decision latency** using the real prompt from ``prompts.py``,
   with the validation outcome, p50/p95 and generation rate.
4. **Host resources** during the run (RSS, SoC temperature) if /proc is available.

Outputs ``docs/benchmark_results.csv`` and prints a Markdown table that can be
pasted straight into the report, replacing the ⟨MEDIR⟩ placeholders.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "python"))

from agronomy import assess_climate, derive_climate  # noqa: E402
from decision import extract_json, validate_decision  # noqa: E402
from inference import InferenceError, LlamaClient  # noqa: E402
from metrics import host_metrics  # noqa: E402
from prompts import (  # noqa: E402
    RESPONSE_FORMAT_JSON,
    RESPONSE_FORMAT_SCHEMA,
    build_decision_messages,
    estimate_tokens,
)
from utils import config_get, load_config  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILLER = (
    "The greenhouse controller keeps the vapour pressure deficit inside the target band "
    "by irrigating and ventilating in short pulses. "
)


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def make_prompt(target_tokens: int) -> list[dict[str, str]]:
    text = "Data: "
    while estimate_tokens(text) < target_tokens:
        text += FILLER
    return [{"role": "user", "content": text[: target_tokens * 4]}]


def bench_prefill(client: LlamaClient, lengths: list[int], runs: int) -> list[dict]:
    rows = []
    for target in lengths:
        messages = make_prompt(target)
        latencies, prefill_rates, gen_rates = [], [], []
        prompt_tokens = completion_tokens = 0
        for _ in range(runs):
            try:
                result = client.complete(messages, max_tokens=12, response_format=None)
            except InferenceError as exc:
                print(f"  ! prompt {target}: {exc}")
                continue
            latencies.append(result.latency_ms)
            if result.prompt_tok_per_s:
                prefill_rates.append(result.prompt_tok_per_s)
            if result.predicted_tok_per_s:
                gen_rates.append(result.predicted_tok_per_s)
            prompt_tokens = result.prompt_tokens
            completion_tokens = result.completion_tokens
        if not latencies:
            continue
        rows.append(
            {
                "experiment": "prefill",
                "prompt_est_tokens": target,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "runs": len(latencies),
                "latency_p50_ms": round(percentile(latencies, 0.5), 1),
                "latency_p95_ms": round(percentile(latencies, 0.95), 1),
                "prefill_tok_s": round(statistics.mean(prefill_rates), 2) if prefill_rates else 0,
                "gen_tok_s": round(statistics.mean(gen_rates), 2) if gen_rates else 0,
            }
        )
        print(
            f"  prompt ~{target:4d} tok -> {rows[-1]['latency_p50_ms']:8.0f} ms "
            f"(prefill {rows[-1]['prefill_tok_s']:5.1f} tok/s, gen {rows[-1]['gen_tok_s']:4.1f} tok/s)"
        )
    return rows


def bench_formats(client: LlamaClient, runs: int) -> list[dict]:
    """Compare plain text, json_object and json_schema for the same task."""
    rows = []
    variants = [
        ("plain", None),
        ("json_object", RESPONSE_FORMAT_JSON),
        ("json_schema", RESPONSE_FORMAT_SCHEMA),
    ]
    messages = [
        {"role": "system", "content": "You are a greenhouse controller. Answer with JSON only."},
        {
            "role": "user",
            "content": "T=31C RH=28% VPD=2.4kPa target VPD 0.5-1.2. "
            "Return diagnosis, severity, pump_on, pump_minutes, fan_on, fan_pct, "
            "light_on, light_pct, advice, confidence.",
        },
    ]
    for name, response_format in variants:
        latencies, valid, errors = [], 0, 0
        for _ in range(runs):
            try:
                result = client.complete(
                    messages, max_tokens=200, response_format=response_format
                )
            except InferenceError as exc:
                print(f"  {name}: failed ({exc})")
                errors += 1
                continue
            latencies.append(result.latency_ms)
            payload = extract_json(result.content)
            _command, validation_errors = validate_decision(payload, {"label": "Tomate"}, {"actuators": {"pump": {"max_on_minutes": 15}}})
            if not validation_errors:
                valid += 1
        attempts = len(latencies) + errors
        if attempts == 0:
            continue
        rows.append(
            {
                "experiment": "response_format",
                "format": name,
                "runs": attempts,
                "errors": errors,
                "valid_json_rate": round(valid / attempts, 3),
                "latency_p50_ms": round(percentile(latencies, 0.5), 1) if latencies else 0,
                "latency_p95_ms": round(percentile(latencies, 0.95), 1) if latencies else 0,
            }
        )
        print(
            f"  {name:12s} -> valido {rows[-1]['valid_json_rate'] * 100:5.1f}% "
            f"p50 {rows[-1]['latency_p50_ms']:7.0f} ms, erros {errors}"
        )
    return rows


def bench_decision(client: LlamaClient, config: dict, runs: int) -> list[dict]:
    """The real control-loop task: real prompt, real validation, repeated."""
    profile = dict(config.get("plants", {}).get("tomato", {}))
    profile.setdefault("label", "Tomate")
    scenarios = {
        "seco_quente": {"t_aht": 31.5, "rh_aht": 28.0, "t_bmp": 31.7, "p_hpa": 1009.0},
        "ideal": {"t_aht": 23.0, "rh_aht": 65.0, "t_bmp": 23.2, "p_hpa": 1013.0},
        "umido_frio": {"t_aht": 17.0, "rh_aht": 88.0, "t_bmp": 17.1, "p_hpa": 1011.0},
    }
    guard = config.get("control", {}).get("guard", {})
    rows = []
    for name, observation in scenarios.items():
        observation = {**observation, "firmware_state": "ok"}
        climate = derive_climate(observation, None, guard)
        assessment = assess_climate(climate, profile)
        messages = build_decision_messages(climate.to_dict(), assessment, profile, {"label": ""})
        tokens = sum(estimate_tokens(m["content"]) for m in messages)
        latencies, valid, gen_rates, repairs = [], 0, [], 0
        for _ in range(runs):
            try:
                result = client.complete(messages, max_tokens=220, response_format=RESPONSE_FORMAT_SCHEMA)
            except InferenceError:
                try:
                    result = client.complete(messages, max_tokens=220, response_format=RESPONSE_FORMAT_JSON)
                except InferenceError as exc:
                    print(f"  {name}: {exc}")
                    continue
            latencies.append(result.latency_ms)
            if result.predicted_tok_per_s:
                gen_rates.append(result.predicted_tok_per_s)
            command, errors = validate_decision(extract_json(result.content), profile, config)
            if not errors:
                valid += 1
            else:
                repairs += 1
        if not latencies:
            continue
        rows.append(
            {
                "experiment": "decision",
                "scenario": name,
                "prompt_est_tokens": tokens,
                "runs": len(latencies),
                "valid_rate": round(valid / len(latencies), 3),
                "repairs_needed": repairs,
                "latency_p50_ms": round(percentile(latencies, 0.5), 1),
                "latency_p95_ms": round(percentile(latencies, 0.95), 1),
                "gen_tok_s": round(statistics.mean(gen_rates), 2) if gen_rates else 0,
            }
        )
        print(
            f"  {name:12s} prompt ~{tokens:3d} tok -> p50 {rows[-1]['latency_p50_ms']:7.0f} ms, "
            f"JSON valido {rows[-1]['valid_rate'] * 100:5.1f}%, reparos {repairs}"
        )
    return rows


def write_csv(rows: list[dict], path: str) -> None:
    if not rows:
        return
    fields = sorted({key for row in rows for key in row})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nCSV salvo em {path}")


def print_markdown(rows: list[dict]) -> None:
    for experiment in ("prefill", "response_format", "decision"):
        subset = [row for row in rows if row.get("experiment") == experiment]
        if not subset:
            continue
        print(f"\n### {experiment}\n")
        fields = [key for key in subset[0] if key != "experiment"]
        print("| " + " | ".join(fields) + " |")
        print("|" + "---|" * len(fields))
        for row in subset:
            print("| " + " | ".join(str(row.get(field, "")) for field in fields) + " |")


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark the local llama-server for the Verdant report")
    parser.add_argument("--base-url", default=None, help="default: llm.base_url from config.yaml")
    parser.add_argument("--config", default=os.path.join(ROOT, "config.yaml"))
    parser.add_argument("--runs", type=int, default=3, help="repetitions per measurement (default 3)")
    parser.add_argument("--out", default=os.path.join(ROOT, "docs", "benchmark_results.csv"))
    parser.add_argument("--skip", default="", help="comma list: prefill,formats,decision")
    args = parser.parse_args()

    config = load_config(args.config)
    llm_config = dict(config.get("llm", {}))
    if args.base_url:
        llm_config["base_url"] = args.base_url
    client = LlamaClient(llm_config)

    health = client.health()
    if not health.get("ok"):
        print(f"llama-server inacessivel em {llm_config['base_url']}: {health.get('error')}")
        print("Inicie o servico:  sudo systemctl start llama-server && curl http://127.0.0.1:8080/health")
        return 2
    print(f"llama-server ok ({health.get('latency_ms')} ms)")
    print(f"host: {json.dumps(host_metrics(), ensure_ascii=False)}")
    print(f"modelo: {llm_config.get('model')}  |  runs por medicao: {args.runs}\n")

    skip = {item.strip() for item in args.skip.split(",") if item.strip()}
    rows: list[dict] = []

    if "prefill" not in skip:
        print("[1/3] custo de prefill vs tamanho do prompt")
        rows.extend(bench_prefill(client, [50, 100, 150, 300, 600, 1300], args.runs))

    if "formats" not in skip:
        print("\n[2/3] formato de saida (texto, json_object, json_schema)")
        rows.extend(bench_formats(client, args.runs))

    if "decision" not in skip:
        print("\n[3/3] latencia da decisao real (prompt do laco de controle)")
        rows.extend(bench_decision(client, config, args.runs))

    if rows:
        rows.append({"experiment": "host", **{k: v for k, v in host_metrics().items() if v is not None}})
        write_csv(rows, args.out)
        print_markdown(rows)
        print(
            "\nCopie os valores acima para os placeholders do relatorio "
            "(docs/Team_1_Final_Report.pdf -> secao 5)."
        )
    print(f"\ntotais do cliente: {json.dumps(client.stats(), ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
