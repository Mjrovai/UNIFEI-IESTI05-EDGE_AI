import csv
import json
import statistics
import time

from pathlib import Path
from datetime import datetime
from inference import analyze
from utils import get_system_metrics

BASE = Path(__file__).resolve().parent

with open(BASE / "config.json") as file:
    CONFIG = json.load(file)

PROFILES = {
    "Lettuce": {
        "temperature_min": 18,
        "temperature_max": 27,
        "humidity_min": 50,
        "humidity_max": 80,
        "light_min": 45
    },
    "Tomato": {
        "temperature_min": 20,
        "temperature_max": 32,
        "humidity_min": 50,
        "humidity_max": 80,
        "light_min": 65
    },
    "Sunflower": {
        "temperature_min": 21,
        "temperature_max": 29,
        "humidity_min": 40,
        "humidity_max": 75,
        "light_min": 90
    }
}

FIELDS = [
    "id",
    "plant",
    "scenario",
    "temperature",
    "humidity",
    "light",
    "expected_lighting",
    "expected_ventilation",
    "ai_lighting",
    "ai_ventilation",
    "final_lighting",
    "final_ventilation",
    "ai_correct",
    "final_correct",
    "corrected",
    "latency_s",
    "retrieval_s",
    "prompt_speed",
    "generation_speed",
    "ram_used_mib",
    "ram_percent",
    "cpu_percent",
    "cpu_temp",
    "swap_percent",
    "rag_score",
    "source",
    "reason",
    "error"
]


def make_cases(profile):

    t = (
        profile["temperature_min"]
        + profile["temperature_max"]
    ) / 2

    h = (
        profile["humidity_min"]
        + profile["humidity_max"]
    ) / 2

    l = min(100, profile["light_min"] + 5)

    return [
        ("Normal", t, h, l, False, False),

        ("Low light", t, h,
         profile["light_min"] - 20, True, False),

        ("High temperature",
         profile["temperature_max"] + 5,
         h, l, False, True),

        ("High temperature and low light",
         profile["temperature_max"] + 5,
         h, profile["light_min"] - 20, True, True),

        ("High humidity", t,
         profile["humidity_max"] + 10,
         l, False, False),

        ("Low temperature",
         profile["temperature_min"] - 5,
         h, l, False, False)
    ]


def show_average(results, field, label, unit):

    values = [
        row[field]
        for row in results
        if isinstance(row.get(field), (int, float))
    ]

    if values:
        print(
            f"{label}: "
            f"{statistics.mean(values):.3f} {unit}"
        )


def main():

    rows = []
    case_id = 0

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    output = BASE / f"benchmark_{stamp}.csv"

    print("=" * 60)
    print("SMART GROW AI - EXPERIMENTAL BENCHMARK")
    print("18 controlled scenarios")
    print("=" * 60, flush=True)

    with open(output, "w", newline="", encoding="utf-8") as file:

        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()

        for plant, profile in PROFILES.items():

            config = {
                **CONFIG,
                **profile,
                "plant": plant
            }

            for case in make_cases(profile):

                case_id += 1

                scenario, temp, hum, light, exp_l, exp_v = case

                row = {
                    "id": case_id,
                    "plant": plant,
                    "scenario": scenario,
                    "temperature": temp,
                    "humidity": hum,
                    "light": light,
                    "expected_lighting": exp_l,
                    "expected_ventilation": exp_v,
                    "error": ""
                }

                print("\n" + "-" * 60)
                print(f"TEST {case_id}/18 | {plant}")
                print(f"Scenario: {scenario}")
                print(f"T={temp} C | H={hum}% | L={light}%")
                print("AI processing...", flush=True)

                try:

                    get_system_metrics()

                    result = analyze(
                        temp, hum, light, config
                    )

                    metrics = get_system_metrics()

                    ai_l = result["lighting"]
                    ai_v = result["ventilation"]

                    # Same validation rules as main.py
                    final_l = light < profile["light_min"]

                    final_v = (
                        temp > profile["temperature_max"]
                    )

                    ai_correct = (
                        ai_l == exp_l and ai_v == exp_v
                    )

                    final_correct = (
                        final_l == exp_l and final_v == exp_v
                    )

                    corrected = (
                        ai_l != final_l or ai_v != final_v
                    )

                    timings = result.get("timings", {})
                    sources = result.get("sources", [])
                    source = sources[0] if sources else {}

                    row.update({
                        "ai_lighting": ai_l,
                        "ai_ventilation": ai_v,
                        "final_lighting": final_l,
                        "final_ventilation": final_v,
                        "ai_correct": ai_correct,
                        "final_correct": final_correct,
                        "corrected": corrected,
                        "latency_s": result["total_latency_s"],
                        "retrieval_s": result["retrieval_time_s"],
                        "prompt_speed": timings.get(
                            "prompt_per_second"
                        ),
                        "generation_speed": timings.get(
                            "predicted_per_second"
                        ),
                        "ram_used_mib": metrics.get("ram_used"),
                        "ram_percent": metrics.get("ram_percent"),
                        "cpu_percent": metrics.get("cpu_percent"),
                        "cpu_temp": metrics.get("cpu_temp"),
                        "swap_percent": metrics.get("swap_percent"),
                        "rag_score": source.get("score"),
                        "source": source.get("source"),
                        "reason": result["reason"]
                    })

                    print(f"Expected: L={exp_l} V={exp_v}")
                    print(f"Original: L={ai_l} V={ai_v}")
                    print(f"Validated: L={final_l} V={final_v}")

                    print(
                        "Original AI: "
                        + ("CORRECT" if ai_correct else "WRONG")
                    )

                    print(
                        "Final decision: "
                        + ("CORRECT" if final_correct else "WRONG")
                    )

                    print(f"Latency: {row['latency_s']} s")
                    print(f"RAG: {row['retrieval_s']} s")

                    speed = row["generation_speed"]

                    if speed is not None:
                        print(f"Generation: {speed:.2f} tokens/s")

                    print(f"RAM: {row['ram_percent']}%")
                    print(f"CPU: {row['cpu_percent']}%")
                    print(f"CPU temperature: {row['cpu_temp']} C")

                except Exception as error:

                    row["error"] = str(error)
                    print(f"ERROR: {error}")

                rows.append(row)

                writer.writerow(row)
                file.flush()

                time.sleep(2)

    valid = [row for row in rows if not row["error"]]

    n = len(valid)

    print("\n" + "=" * 60)
    print("FINAL BENCHMARK RESULTS")
    print("=" * 60)

    print(f"Total tests: {len(rows)}")
    print(f"Successful tests: {n}")
    print(f"Failed tests: {len(rows) - n}")

    if n:

        original = sum(row["ai_correct"] for row in valid)
        final = sum(row["final_correct"] for row in valid)
        corrections = sum(row["corrected"] for row in valid)

        print(
            f"Original AI accuracy: "
            f"{original}/{n} ({100 * original / n:.2f}%)"
        )

        print(
            f"Validated accuracy: "
            f"{final}/{n} ({100 * final / n:.2f}%)"
        )

        print(
            f"Corrected decisions: "
            f"{corrections}/{n} ({100 * corrections / n:.2f}%)"
        )

        print(
            f"Validated success over all tests: "
            f"{final}/{len(rows)} "
            f"({100 * final / len(rows):.2f}%)"
        )

        times = [row["latency_s"] for row in valid]

        print("\nPERFORMANCE")

        print(f"Average latency: {statistics.mean(times):.3f} s")
        print(f"Minimum latency: {min(times):.3f} s")
        print(f"Maximum latency: {max(times):.3f} s")

        show_average(valid, "retrieval_s", "Average RAG time", "s")

        show_average(
            valid, "prompt_speed", "Average prompt speed", "tokens/s"
        )

        show_average(
            valid, "generation_speed",
            "Average generation speed", "tokens/s"
        )

        show_average(
            valid, "ram_used_mib", "Average RAM usage", "MiB"
        )

        show_average(valid, "cpu_percent", "Average CPU usage", "%")

        show_average(
            valid, "cpu_temp", "Average CPU temperature", "C"
        )

        temps = [
            row["cpu_temp"]
            for row in valid
            if isinstance(row.get("cpu_temp"), (int, float))
        ]

        if temps:
            print(f"Maximum sampled CPU temperature: {max(temps)} C")

        print("\nRESULTS BY PLANT")

        for plant in PROFILES:

            group = [row for row in valid if row["plant"] == plant]

            if group:

                correct = sum(row["ai_correct"] for row in group)

                avg = statistics.mean(
                    row["latency_s"] for row in group
                )

                print(
                    f"{plant}: AI accuracy "
                    f"{correct}/{len(group)} "
                    f"| Average latency {avg:.2f} s"
                )

    print(f"\nCSV saved: {output}")
    print("=" * 60, flush=True)


if __name__ == "__main__":
    main()
