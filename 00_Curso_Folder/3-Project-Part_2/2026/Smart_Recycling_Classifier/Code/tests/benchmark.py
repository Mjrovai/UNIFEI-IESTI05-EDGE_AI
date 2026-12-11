import argparse
import base64
import csv
import math
import os
import statistics
import time
from datetime import datetime
from pathlib import Path

import requests

VALID_CATEGORIES = {"plastic", "paper", "glass", "metal", "organic", "reject", "idle"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}

TESTS_DIR = Path(__file__).resolve().parent
IMAGES_DIR = TESTS_DIR / "images"
PROJECT_ROOT = TESTS_DIR.parent
DEFAULT_OUTPUT_CSV = PROJECT_ROOT / "data" / "benchmark_results.csv"


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (pct / 100.0)
    low = math.floor(idx)
    high = math.ceil(idx)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (idx - low)


def summarize(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "median": 0.0, "stdev": 0.0, "min": 0.0, "max": 0.0, "p95": 0.0}
    return {
        "mean": round(statistics.mean(values), 2),
        "median": round(statistics.median(values), 2),
        "stdev": round(statistics.stdev(values), 2) if len(values) > 1 else 0.0,
        "min": round(min(values), 2),
        "max": round(max(values), 2),
        "p95": round(percentile(values, 95.0), 2),
    }


def collect_local_images(base_dir: Path) -> list[tuple[Path, str]]:
    if not base_dir.exists() or not base_dir.is_dir():
        return []
    samples: list[tuple[Path, str]] = []
    for path in sorted(base_dir.rglob("*")):
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
            parent_name = path.parent.name.strip().lower()
            expected = parent_name if parent_name in VALID_CATEGORIES else ""
            samples.append((path, expected))
    return samples


def check_app_health(session: requests.Session, api_base: str) -> dict:
    resp = session.get(f"{api_base}/health", timeout=5.0)
    resp.raise_for_status()
    return resp.json()


def run_upload_call(
    session: requests.Session, api_base: str, image_path: Path, timeout: float
) -> tuple[dict, float]:
    raw_bytes = image_path.read_bytes()
    b64_str = base64.b64encode(raw_bytes).decode("ascii")
    t0 = time.perf_counter()
    resp = session.post(
        f"{api_base}/classify",
        json={"image_base64": b64_str},
        timeout=timeout,
    )
    resp.raise_for_status()
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return resp.json(), wall_ms


def save_csv(rows: list[dict], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "timestamp",
        "run_index",
        "sample",
        "expected_category",
        "predicted_category",
        "correct",
        "item",
        "code",
        "latency_ms",
        "wall_ms",
        "prompt_tps",
        "gen_tps",
        "cpu_temp_c",
        "ram_used_pct",
    ]
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def print_summary(rows: list[dict], output_path: Path) -> None:
    valid_rows = [r for r in rows if r["predicted_category"] not in ("error", "camera_error")]
    latencies = [float(r["latency_ms"]) for r in valid_rows if r["latency_ms"]]
    wall_times = [float(r["wall_ms"]) for r in valid_rows if r["wall_ms"]]
    prompt_tps = [float(r["prompt_tps"]) for r in valid_rows if r["prompt_tps"]]
    gen_tps = [float(r["gen_tps"]) for r in valid_rows if r["gen_tps"]]
    temps = [float(r["cpu_temp_c"]) for r in valid_rows if r["cpu_temp_c"] not in ("", None)]
    rams = [float(r["ram_used_pct"]) for r in valid_rows if r["ram_used_pct"] not in ("", None)]

    lat_s = summarize(latencies)
    wall_s = summarize(wall_times)
    ptps_s = summarize(prompt_tps)
    gtps_s = summarize(gen_tps)

    print("\n================ RESUMO DO BENCHMARK ================")
    print(f"Imagens avaliadas : {len(rows)} (sucesso: {len(valid_rows)}, erros: {len(rows) - len(valid_rows)})")
    print(
        f"Latencia SLM (ms) : media={lat_s['mean']} | mediana={lat_s['median']} | "
        f"dp={lat_s['stdev']} | min={lat_s['min']} | max={lat_s['max']} | p95={lat_s['p95']}"
    )
    print(
        f"Tempo total (ms)  : media={wall_s['mean']} | mediana={wall_s['median']} | "
        f"p95={wall_s['p95']}"
    )
    print(f"Prefill (tok/s)   : media={ptps_s['mean']} | min={ptps_s['min']} | max={ptps_s['max']}")
    print(f"Geracao (tok/s)   : media={gtps_s['mean']} | min={gtps_s['min']} | max={gtps_s['max']}")

    if temps:
        print(f"Temp. MPU (C)     : media={round(statistics.mean(temps), 1)} | max={max(temps)}")
    if rams:
        print(f"Uso de RAM (%)    : media={round(statistics.mean(rams), 1)} | max={max(rams)}")

    labeled = [r for r in rows if r["expected_category"]]
    if labeled:
        hits = sum(1 for r in labeled if r["correct"] is True)
        acc = round((hits / len(labeled)) * 100.0, 2)
        print(f"Acuracia geral    : {hits}/{len(labeled)} ({acc}%)")

    print(f"CSV salvo em      : {output_path}")
    print("=====================================================\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Benchmark do Smart Recycling Classifier utilizando imagens de tests/images/."
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("APP_API_URL", "http://127.0.0.1:7000"),
        help="URL base da aplicacao Flask (padrao: http://127.0.0.1:7000).",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=1,
        help="Numero de execucoes iniciais descartadas para aquecimento (padrao: 1).",
    )
    parser.add_argument(
        "--pause",
        type=float,
        default=1.0,
        help="Pausa em segundos entre iteracoes consecutivas (padrao: 1.0).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_CSV,
        help="Caminho do arquivo CSV de saida.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=185.0,
        help="Timeout HTTP por inferencia em segundos (padrao: 185).",
    )
    args = parser.parse_args()

    samples = collect_local_images(IMAGES_DIR)
    if not samples:
        raise SystemExit(
            f"Nenhuma imagem (.jpg, .jpeg, .png) encontrada dentro de {IMAGES_DIR}"
        )

    api_base = args.api_url.rstrip("/")
    session = requests.Session()

    health = check_app_health(session, api_base)
    print(
        f"[Benchmark] App online -> LLM={health.get('llm_url')} | "
        f"vlm={health.get('vlm_size')} | imagens={len(samples)} em {IMAGES_DIR}",
        flush=True,
    )

    for w in range(1, args.warmup + 1):
        print(f"[Warmup {w}/{args.warmup}] Aquecendo com {samples[0][0].name}...", flush=True)
        run_upload_call(session, api_base, samples[0][0], args.timeout)
        time.sleep(args.pause)

    rows: list[dict] = []
    for idx, (img_path, expected) in enumerate(samples, start=1):
        data, wall_ms = run_upload_call(session, api_base, img_path, args.timeout)
        predicted = data.get("category", "")
        is_correct = (predicted == expected) if expected else ""
        row = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "run_index": idx,
            "sample": str(img_path.relative_to(IMAGES_DIR)),
            "expected_category": expected,
            "predicted_category": predicted,
            "correct": is_correct,
            "item": data.get("item", ""),
            "code": data.get("code", -1.0),
            "latency_ms": data.get("latency_ms", 0.0),
            "wall_ms": wall_ms,
            "prompt_tps": data.get("prompt_tps", 0.0),
            "gen_tps": data.get("gen_tps", 0.0),
            "cpu_temp_c": data.get("cpu_temp_c", ""),
            "ram_used_pct": data.get("ram_used_pct", ""),
        }
        rows.append(row)
        print(
            f"[{idx}/{len(samples)}] {row['sample']} -> esperado={expected or '-'} | "
            f"previsto={predicted} | lat={row['latency_ms']} ms | "
            f"prefill={row['prompt_tps']} tok/s | gen={row['gen_tps']} tok/s | "
            f"temp={row['cpu_temp_c']}C",
            flush=True,
        )
        if idx < len(samples):
            time.sleep(args.pause)

    save_csv(rows, args.output)
    print_summary(rows, args.output)


if __name__ == "__main__":
    main()

