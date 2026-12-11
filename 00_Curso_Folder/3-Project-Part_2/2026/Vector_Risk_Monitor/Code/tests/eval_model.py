#!/usr/bin/env python3
"""Evaluation of the running system (report sections 5.2 and 5.3).

Sends 10 labeled scenarios, N runs each, to the app's what-if endpoint
(/api/classify) and reports accuracy, consistency, JSON validity, fallbacks and
latency. It then summarises the performance metrics logged in data/monitor.db.

Uses only the Python standard library, so it runs on the board or on a laptop
on the same network:

    python3 tests/eval_model.py                       # app on this board
    python3 tests/eval_model.py --url http://172.20.10.6:7000 --runs 5

Output: a Markdown table to paste in the report and data/eval_results.csv.
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import statistics
import time
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (label, temp_c, humidity_pct, pressure_hpa, pressure_trend_hpa, standing_water, expected)
# Expected labels follow the rule given to the model: hot (>25 C) + humid (>70 %) + water = high;
# one of the two = medium; neither = low.
SCENARIOS = [
    ("18 °C, 40 %, 1018 hPa, no water", 18, 40, 1018, None, False, "low"),
    ("22 °C, 60 %, 1013 hPa, no water", 22, 60, 1013, None, False, "low"),
    ("27 °C, 75 %, 1003 hPa falling, no water", 27, 75, 1003, -1.8, False, "medium"),
    ("20 °C, 50 %, 1013 hPa, water", 20, 50, 1013, None, True, "medium"),
    ("31 °C, 88 %, 1009 hPa, water", 31, 88, 1009, None, True, "high"),
    ("26 °C, 72 %, 1004 hPa falling, water", 26, 72, 1004, -1.5, True, "high"),
    ("24 °C, 69 %, 1013 hPa, no water (just below)", 24, 69, 1013, None, False, "low"),
    ("25 °C, 70 %, 1012 hPa, no water (at thresholds)", 25, 70, 1012, None, False, "medium"),
    ("28 °C, 80 %, 1010 hPa, no water", 28, 80, 1010, None, False, "medium"),
    ("35 °C, 30 %, 1015 hPa, no water (hot but dry)", 35, 30, 1015, None, False, "low"),
]


def classify(url: str, s: tuple) -> dict:
    _, t, h, p, trend, water, _ = s
    body = {"temp_c": t, "humidity_pct": h, "pressure_hpa": p, "standing_water": water}
    if trend is not None:
        body["pressure_trend_hpa"] = trend
    req = urllib.request.Request(f"{url}/api/classify", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=300) as r:
        out = json.loads(r.read())
    out["wall_s"] = round(time.time() - t0, 2)
    return out


def db_summary(db: Path) -> str:
    if not db.exists():
        return "(no data/monitor.db found: run this on the board to include logged metrics)"
    con = sqlite3.connect(db)
    rows = con.execute("SELECT latency_s, prompt_tokens, prompt_tps, gen_tps, mem_used_mb, soc_temp_c, source "
                       "FROM verdicts").fetchall()
    con.close()
    model = [r for r in rows if r[6] in ("model", "manual") and r[0] is not None]
    if not model:
        return "(no model verdicts logged yet)"

    def col(i):
        return [r[i] for r in model if r[i] is not None]

    def fmt(v, nd=1):
        return f"{statistics.mean(v):.{nd}f} (min {min(v):.{nd}f}, max {max(v):.{nd}f})" if v else "n/a"

    fallbacks = sum(1 for r in rows if r[6] == "fallback")
    return "\n".join([
        "| Metric | Value (mean, min, max) |", "| --- | --- |",
        f"| Model verdicts logged | {len(model)} (fallbacks: {fallbacks}) |",
        f"| End-to-end classification latency (s) | {fmt(col(0))} |",
        f"| Prompt tokens per classification | {fmt(col(1), 0)} |",
        f"| Prompt processing (tok/s) | {fmt(col(2), 2)} |",
        f"| Generation (tok/s) | {fmt(col(3), 2)} |",
        f"| RAM used, system (MB) | {fmt(col(4), 0)} |",
        f"| SoC temperature (°C) | {fmt(col(5))} |",
    ])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:7000")
    ap.add_argument("--runs", type=int, default=5)
    a = ap.parse_args()

    out_csv = ROOT / "data" / "eval_results.csv"
    out_csv.parent.mkdir(exist_ok=True)
    lines, records = [], []
    total = correct = valid = retries = 0
    latencies: list[float] = []
    print(f"Evaluating {len(SCENARIOS)} scenarios x {a.runs} runs at {a.url} "
          f"(about {len(SCENARIOS) * a.runs * 20 // 60} min on the UNO Q)\n")

    for i, s in enumerate(SCENARIOS, 1):
        labels, ok, val, rt = [], 0, 0, 0
        for run in range(a.runs):
            try:
                r = classify(a.url, s)
            except Exception as e:  # network or server error counts as a failed run
                r = {"risk": "error", "source": f"error: {e}", "wall_s": None}
            labels.append(r["risk"])
            ok += r["risk"] == s[6]
            val += r.get("source") == "manual"           # model answered with valid JSON
            rt += max(0, (r.get("attempts") or 1) - 1)
            if r.get("latency_s") is not None:
                latencies.append(r["latency_s"])
            records.append({"scenario": i, "reading": s[0], "expected": s[6], "run": run + 1,
                            "risk": r["risk"], "source": r.get("source"), "attempts": r.get("attempts"),
                            "latency_s": r.get("latency_s"), "reason": r.get("reason", "")})
            print(f"  [{i:2d}.{run + 1}] expected {s[6]:6s} got {r['risk']:8s} "
                  f"{r.get('latency_s', '-')} s  {r.get('reason', '')[:60]}")
        total += a.runs
        correct += ok
        valid += val
        retries += rt
        counts = ", ".join(f"{k} ×{v}" for k, v in Counter(labels).items())
        lines.append(f"| {i} | {s[0]} | {s[6]} | {counts} | {ok}/{a.runs} | {val}/{a.runs} | {rt} |")

    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(records[0].keys()))
        w.writeheader()
        w.writerows(records)

    print("\n## 5.3 Test scenarios and accuracy\n")
    print("| # | Reading | Expected | Model labels | Correct | Valid JSON | Retries |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    print("\n".join(lines))
    print(f"| **Total** | | | | **{correct}/{total} ({100 * correct / total:.0f} %)** | "
          f"**{valid}/{total} ({100 * valid / total:.0f} %)** | **{retries}** |")
    if latencies:
        print(f"\nLatency per classification: mean {statistics.mean(latencies):.1f} s, "
              f"min {min(latencies):.1f} s, max {max(latencies):.1f} s")
    print("\n## 5.2 Performance metrics (from data/monitor.db)\n")
    print(db_summary(ROOT / "data" / "monitor.db"))
    print(f"\nRaw results: {out_csv}")


if __name__ == "__main__":
    main()
