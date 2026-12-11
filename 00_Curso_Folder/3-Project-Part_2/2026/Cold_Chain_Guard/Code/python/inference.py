import json
import os
import re
import socket
import struct
import time
import requests

from rag import MeatRAG

RISK_TO_CODE = {"low": 0.0, "medium": 1.0, "high": 2.0}

SYSTEM_PROMPT = (
    "Voce e um especialista em conservacao de carnes resfriadas embaladas a vacuo. "
    "Use a referencia tecnica fornecida para explicar em linguagem clara o risco de a carne "
    "soltar agua, perder qualidade ou estragar, e indique a acao corretiva. "
    "Evite jargoes como exsudacao ou purge; use 'perda de agua' ou 'acumulo de liquido'. "
    "Responda APENAS o JSON valido no esquema."
)

VERDICT_JSON_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "cold_chain_verdict",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "risk": {"type": "string", "enum": ["low", "medium", "high"]},
                "diagnosis": {"type": "string"},
                "action": {"type": "string"},
            },
            "required": ["risk", "diagnosis", "action"],
            "additionalProperties": False,
        },
    },
}


def discover_host_ip() -> str:
    try:
        with open("/proc/net/route", "r", encoding="utf-8") as f:
            for line in f.readlines()[1:]:
                parts = line.strip().split()
                if len(parts) >= 3 and parts[1] == "00000000":
                    gw_hex = int(parts[2], 16)
                    return socket.inet_ntoa(struct.pack("<L", gw_hex))
    except OSError:
        pass
    return "127.0.0.1"


def resolve_llama_url(host_ip: str, port: int) -> str:
    for host in dict.fromkeys([host_ip, "127.0.0.1"]):
        base = f"http://{host}:{port}"
        try:
            r = requests.get(f"{base}/health", timeout=1.5)
            if r.status_code == 200:
                return f"{base}/v1/chat/completions"
        except requests.RequestException:
            continue
    return f"http://{host_ip}:{port}/v1/chat/completions"


def get_system_metrics() -> dict:
    ram_avail_mb = None
    soc_temp_c = None
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    ram_avail_mb = round(int(line.split()[1]) / 1024.0, 1)
                    break
    except OSError:
        pass

    for zone in (
        "/sys/class/hwmon/hwmon0/temp1_input",
        "/sys/class/thermal/thermal_zone0/temp",
    ):
        if os.path.exists(zone):
            try:
                with open(zone, "r", encoding="utf-8") as f:
                    val = int(f.read().strip())
                    soc_temp_c = round(val / 1000.0 if val > 200 else float(val), 1)
                    break
            except (OSError, ValueError):
                continue

    return {"ram_available_mb": ram_avail_mb, "soc_temp_c": soc_temp_c}


def deterministic_meat_guardrail(
    temp_c: float,
    humidity_pct: float,
    door_open: bool,
    door_open_sec: int,
    thresholds: dict,
) -> tuple:
    t_cfg = thresholds["temp_c"]
    h_cfg = thresholds["humidity_pct"]
    d_cfg = thresholds["door_open_sec"]

    level = 0
    causes = []
    rag_terms = ["carne embalada a vacuo perda de agua"]

    if temp_c is None or temp_c < t_cfg["min_valid"]:
        level = max(level, 2)
        causes.append("falha na leitura do sensor de temperatura")
        rag_terms.append("temperatura fora da faixa acoes corretivas")
    elif temp_c < t_cfg["freeze_high"]:
        level = max(level, 2)
        causes.append(f"risco de congelamento ({temp_c:.1f}°C), podendo romper fibras e fazer a carne soltar agua")
        rag_terms.append("congelamento acidental cristais gelo elevar termostato")
    elif temp_c < t_cfg["freeze_medium"]:
        level = max(level, 1)
        causes.append(f"temperatura proxima do congelamento ({temp_c:.1f}°C)")
        rag_terms.append("congelamento acidental elevar termostato")
    elif temp_c > t_cfg["high"]:
        level = max(level, 2)
        causes.append(f"temperatura em zona de perigo ({temp_c:.1f}°C > 4°C), com risco de perda de agua e deterioracao")
        rag_terms.append("zona de perigo sanitario acima de 4 graus soltar liquido")
    elif temp_c > t_cfg["medium"]:
        level = max(level, 1)
        causes.append(f"temperatura acima da faixa ideal de 0-2°C ({temp_c:.1f}°C)")
        rag_terms.append("faixa termica ideal 0 a 2 graus soltar agua")

    if humidity_pct is not None and humidity_pct >= 0:
        if humidity_pct >= h_cfg["high"]:
            level = max(level, 2)
            causes.append(f"umidade critica ({humidity_pct:.1f}%) com condensacao nos pacotes")
            rag_terms.append("umidade relativa condensacao pacotes")
        elif humidity_pct >= h_cfg["medium"]:
            level = max(level, 1)
            causes.append(f"umidade elevada ({humidity_pct:.1f}%)")
            rag_terms.append("umidade relativa condensacao")

    if level == 0 and not door_open:
        rag_terms.append("faixa termica ideal 0 a 2 graus maturacao")

    if door_open:
        if door_open_sec >= d_cfg["high"]:
            level = max(level, 2)
            causes.append(f"porta aberta ha {door_open_sec}s causando oscilacao termica e perda de agua")
            rag_terms.append("porta aberta oscilacao termica choque termico")
        elif door_open_sec >= d_cfg["medium"]:
            level = max(level, 1)
            causes.append(f"porta aberta ha {door_open_sec}s")
            rag_terms.append("porta aberta oscilacao termica")

    risk = {0: "low", 1: "medium", 2: "high"}[level]
    is_freezing = (temp_c is not None and temp_c >= t_cfg["min_valid"] and temp_c < t_cfg["freeze_medium"])

    if door_open:
        diagnosis = f"Porta da geladeira aberta ha {door_open_sec}s: risco de aquecimento e perda de agua da carne."
        action = "Fechar a porta da geladeira imediatamente."
    elif level == 0:
        diagnosis = "Carne a vacuo na faixa ideal (0-2°C), preservando suculencia e vedacao."
        action = "Manter geladeira fechada e estabilidade termica continua."
    elif is_freezing:
        diagnosis = f"{'Critico' if level == 2 else 'Atencao'}: {', '.join(causes)}."
        action = "Elevar temperatura do termostato para 0-2°C e afastar pacotes da saida de ar frio."
    elif level == 1:
        diagnosis = f"Atencao: {', '.join(causes)}."
        action = "Ajustar termostato para 0-2°C e acompanhar estabilizacao da temperatura."
    else:
        diagnosis = f"Critico: {', '.join(causes)}."
        action = "Reduzir temperatura para 0-2°C e inspecionar pacotes quanto a liquido acumulado."

    verdict = {
        "risk": risk,
        "diagnosis": " ".join(diagnosis.split()[:18]),
        "action": " ".join(action.split()[:14]),
    }
    return verdict, " ".join(rag_terms)


def _extract_json(raw_text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            raise ValueError("JSON ausente na resposta do SLM.")
        return json.loads(m.group(0))


class ColdChainEvaluator:
    def __init__(self, base_dir: str, config: dict):
        self.config = config
        self.slm_cfg = config["slm"]
        self.thresholds = config["thresholds"]
        self.rag_cfg = config.get("rag", {})
        self.host_ip = discover_host_ip()
        self.llm_url = resolve_llama_url(self.host_ip, int(self.slm_cfg["port"]))
        self.rag = MeatRAG(base_dir, self.rag_cfg, self.host_ip)

    def build_door_realtime_record(
        self,
        temp_c: float,
        humidity_pct: float,
        door_open: bool,
        door_open_sec: int,
    ) -> dict:
        """Gera alerta imediato de porta aberta em tempo real, sem chamar o SLM."""
        t0 = time.perf_counter()
        d_cfg = self.thresholds["door_open_sec"]

        if door_open:
            if door_open_sec >= d_cfg["high"]:
                risk = "high"
                diagnosis = f"ALERTA CRITICO: porta aberta ha {door_open_sec}s! Risco de aquecimento e perda de agua da carne."
            elif door_open_sec >= d_cfg["medium"]:
                risk = "medium"
                diagnosis = f"ATENCAO: porta aberta ha {door_open_sec}s. Entrada de ar quente prejudica a carne a vacuo."
            else:
                risk = "medium"
                diagnosis = f"Porta da geladeira aberta ha {door_open_sec}s. Evite oscilacao termica na camara."
            action = "Fechar a porta da geladeira imediatamente."
        else:
            baseline, _ = deterministic_meat_guardrail(
                temp_c=temp_c,
                humidity_pct=humidity_pct,
                door_open=False,
                door_open_sec=0,
                thresholds=self.thresholds,
            )
            risk = baseline["risk"]
            diagnosis = f"Porta fechada apos {door_open_sec}s. {baseline['diagnosis']}"
            action = baseline["action"]

        metrics = get_system_metrics()
        return {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "source": "door_realtime",
            "telemetry": {
                "temp_c": round(float(temp_c), 2),
                "humidity_pct": round(float(humidity_pct), 2),
                "door_open": bool(door_open),
                "door_open_sec": int(door_open_sec),
            },
            "verdict": {
                "risk": risk,
                "diagnosis": " ".join(diagnosis.split()[:18]),
                "action": " ".join(action.split()[:14]),
            },
            "risk_code": RISK_TO_CODE[risk],
            "meta": {
                "engine": "realtime_mcu",
                "rag_mode": "bypass",
                "rag_sources": ["SEC-04"],
                "rag_ms": 0.0,
                "attempts": 0,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "prompt_tps": None,
                "gen_tps": None,
                "ram_available_mb": metrics["ram_available_mb"],
                "soc_temp_c": metrics["soc_temp_c"],
                "error": None,
            },
        }

    def evaluate(
        self,
        temp_c: float,
        humidity_pct: float,
        door_open: bool,
        door_open_sec: int,
        source: str = "bridge",
    ) -> dict:
        t0 = time.perf_counter()
        baseline, rag_query = deterministic_meat_guardrail(
            temp_c=temp_c,
            humidity_pct=humidity_pct,
            door_open=door_open,
            door_open_sec=door_open_sec,
            thresholds=self.thresholds,
        )

        k = int(self.rag_cfg.get("top_k_eval", 1))
        retrieved, rag_mode, rag_ms = self.rag.retrieve(rag_query, k=k)
        rag_context = "\n".join(c["text"] for c in retrieved)
        rag_sources = [c["id"] for c in retrieved]

        sensor_error = temp_c < self.thresholds["temp_c"]["min_valid"]
        user_prompt = (
            f"Referencia tecnica:\n{rag_context}\n\n"
            f"Telemetria:\n"
            f"- temp_c: {'ERRO_SENSOR' if sensor_error else f'{temp_c:.1f}'} C\n"
            f"- humidity_pct: {'ERRO_SENSOR' if humidity_pct < 0 else f'{humidity_pct:.1f}'} %\n"
            f"- door_open: {str(bool(door_open)).lower()} ({int(door_open_sec)}s)\n"
            f"- risk_obrigatorio: {baseline['risk']}\n"
            f"- motivo_base: {baseline['diagnosis']}\n"
            f"- acao_base: {baseline['action']}\n"
            f"Gere JSON com risk='{baseline['risk']}', diagnosis (<=18 palavras) e action coerente com acao_base (<=14 palavras)."
        )

        verdict = None
        engine = "slm+rag" if retrieved else "slm"
        attempts = 0
        max_attempts = 1 + int(self.slm_cfg.get("max_retries", 0))
        last_error = None
        prompt_tps = None
        gen_tps = None

        for attempt in range(1, max_attempts + 1):
            attempts = attempt
            try:
                payload = {
                    "model": self.slm_cfg["model"],
                    "temperature": self.slm_cfg.get("temperature", 0.2),
                    "min_p": self.slm_cfg.get("min_p", 0.05),
                    "max_tokens": self.slm_cfg.get("max_tokens", 80),
                    "response_format": VERDICT_JSON_SCHEMA,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                }
                resp = requests.post(
                    self.llm_url,
                    json=payload,
                    timeout=self.slm_cfg.get("timeout_sec", 55),
                )
                resp.raise_for_status()
                body = resp.json()
                timings = body.get("timings", {})
                if timings.get("prompt_per_second"):
                    prompt_tps = round(float(timings["prompt_per_second"]), 2)
                if timings.get("predicted_per_second"):
                    gen_tps = round(float(timings["predicted_per_second"]), 2)

                parsed = _extract_json(body["choices"][0]["message"]["content"])
                diag = str(parsed.get("diagnosis", "")).strip()
                act = str(parsed.get("action", "")).strip()
                if not diag or not act:
                    raise ValueError("diagnosis/action vazios")

                if temp_c >= self.thresholds["temp_c"]["min_valid"] and temp_c < 0.0:
                    if any(w in act.lower() for w in ("refrigerar", "resfriar", "baixar", "diminuir")):
                        act = baseline["action"]

                verdict = {
                    "risk": baseline["risk"],
                    "diagnosis": " ".join(diag.split()[:18]),
                    "action": " ".join(act.split()[:14]),
                }
                break
            except Exception as exc:
                last_error = str(exc)

        if verdict is None:
            engine = "fallback_python"
            verdict = baseline

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        metrics = get_system_metrics()

        return {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "source": source,
            "telemetry": {
                "temp_c": round(float(temp_c), 2),
                "humidity_pct": round(float(humidity_pct), 2),
                "door_open": bool(door_open),
                "door_open_sec": int(door_open_sec),
            },
            "verdict": verdict,
            "risk_code": RISK_TO_CODE[verdict["risk"]],
            "meta": {
                "engine": engine,
                "rag_mode": rag_mode,
                "rag_sources": rag_sources,
                "rag_ms": rag_ms,
                "attempts": attempts,
                "latency_ms": latency_ms,
                "prompt_tps": prompt_tps,
                "gen_tps": gen_tps,
                "ram_available_mb": metrics["ram_available_mb"],
                "soc_temp_c": metrics["soc_temp_c"],
                "error": last_error if engine == "fallback_python" else None,
            },
        }

    def ask_manual(self, question: str) -> dict:
        t0 = time.perf_counter()
        k = int(self.rag_cfg.get("top_k_ask", 1))
        retrieved, rag_mode, rag_ms = self.rag.retrieve(question, k=k)
        ctx = "\n\n".join(c["text"] for c in retrieved)
        payload = {
            "model": self.slm_cfg["model"],
            "temperature": 0.2,
            "min_p": 0.05,
            "max_tokens": 120,
            "messages": [
                {
                    "role": "system",
                    "content": "Responda em portugues claro, em no maximo 2 frases completas, usando APENAS o contexto tecnico sobre carnes embaladas a vacuo. Cite os codigos [SEC-XX].",
                },
                {"role": "user", "content": f"Contexto:\n{ctx}\n\nPergunta: {question}"},
            ],
        }
        resp = requests.post(self.llm_url, json=payload, timeout=120)
        resp.raise_for_status()
        body = resp.json()
        answer = re.sub(
            r"<think>.*?</think>", "", body["choices"][0]["message"]["content"], flags=re.DOTALL
        ).strip()
        timings = body.get("timings", {})
        return {
            "question": question,
            "answer": answer,
            "sources": [c["id"] for c in retrieved],
            "rag_mode": rag_mode,
            "rag_ms": rag_ms,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "prompt_tps": round(float(timings.get("prompt_per_second", 0.0)), 2),
            "gen_tps": round(float(timings.get("predicted_per_second", 0.0)), 2),
        }
