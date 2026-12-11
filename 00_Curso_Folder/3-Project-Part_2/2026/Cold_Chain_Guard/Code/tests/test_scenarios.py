#!/usr/bin/env python3
"""Suite de testes funcionais e de desempenho do Cold-Chain Guard (IESTI05)."""
import argparse
import json
import sys
import time
import urllib.request

SCENARIOS = [
    {"name": "LOW (Faixa ideal 0-2C)", "payload": {"temp_c": 1.2, "humidity_pct": 70.0, "door_open": False, "door_open_sec": 0}, "expected_risk": "low", "expected_sec": "SEC-01"},
    {"name": "MEDIUM (Acima de 2C)", "payload": {"temp_c": 3.2, "humidity_pct": 76.0, "door_open": False, "door_open_sec": 0}, "expected_risk": "medium", "expected_sec": "SEC-01"},
    {"name": "HIGH (Zona perigo >4C)", "payload": {"temp_c": 6.5, "humidity_pct": 82.0, "door_open": False, "door_open_sec": 0}, "expected_risk": "high", "expected_sec": "SEC-03"},
    {"name": "HIGH (Congelamento <-1C)", "payload": {"temp_c": -1.6, "humidity_pct": 70.0, "door_open": False, "door_open_sec": 0}, "expected_risk": "high", "expected_sec": "SEC-02"},
    {"name": "HIGH (Falha sensor)", "payload": {"temp_c": -99.0, "humidity_pct": -1.0, "door_open": False, "door_open_sec": 0}, "expected_risk": "high", "expected_sec": None},
]


def http_json(url: str, payload=None, timeout: int = 130) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base-url", default="http://127.0.0.1:7000")
    p.add_argument("--skip-ask", action="store_true")
    args = p.parse_args()
    base = args.base_url.rstrip("/")

    st = http_json(f"{base}/status", timeout=10)
    print(f"status={st.get('status')} | llm={st.get('llm_url')} | emb={st.get('emb_url')} | chunks={st.get('rag_chunks')}\n")

    rows, passed = [], 0
    for sc in SCENARIOS:
        t0 = time.perf_counter()
        try:
            res = http_json(f"{base}/evaluate", sc["payload"], timeout=120)
            el = round(time.perf_counter() - t0, 1)
            risk = res["verdict"]["risk"]
            meta = res["meta"]
            srcs = meta.get("rag_sources") or []
            ok = (risk == sc["expected_risk"]) and (sc["expected_sec"] is None or sc["expected_sec"] in srcs)
            passed += int(ok)
            rows.append((sc["name"], "PASS" if ok else "FAIL", risk, meta.get("engine"), el, meta.get("prompt_tps"), meta.get("gen_tps"), meta.get("ram_available_mb"), meta.get("soc_temp_c")))
            print(f"[{'PASS' if ok else 'FAIL'}] {sc['name']} -> {risk} ({meta.get('engine')}, {el}s) | {res['verdict']['action']}")
        except Exception as exc:
            rows.append((sc["name"], "FAIL", "-", "err", 0, None, None, None, None))
            print(f"[FAIL] {sc['name']} -> {exc}")

    print("\nCenario                   | Res  | Risk   | Motor           | Lat(s) | P/G tok/s   | RAM/SoC")
    print("-" * 92)
    for r in rows:
        tps = f"{r[5]}/{r[6]}" if r[5] else "-"
        hw = f"{r[7]}MB/{r[8]}C" if r[7] else "-"
        print(f"{r[0]:<25} | {r[1]:<4} | {r[2]:<6} | {str(r[3]):<15} | {str(r[4]):<6} | {tps:<11} | {hw}")

    if not args.skip_ask:
        ans = http_json(f"{base}/ask", {"question": "Por que a carne embalada a vacuo solta agua quando a porta fica aberta?"}, timeout=130)
        print(f"\n[/ask] Fontes={ans.get('sources')} ({ans.get('latency_ms')}ms)\nResposta: {ans.get('answer')}")

    print(f"\nResultado final: {passed}/{len(SCENARIOS)} cenarios aprovados.")
    return 0 if passed == len(SCENARIOS) else 1


if __name__ == "__main__":
    sys.exit(main())
