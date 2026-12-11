from __future__ import annotations

import re
import time
from typing import Any

import requests
from pydantic import BaseModel

from utils import resolve_llm_base_url

SYSTEM_PROMPT = (
    "Você é o assistente de uma adega. Escreva um relatório em português com "
    "exatamente 2 frases curtas seguindo fielmente os dados recebidos.\n"
    "Regras obrigatórias:\n"
    "- Frase 1: informe o estado e a quantidade exata de garrafas na caixa, "
    "o valor exato da temperatura ambiente medida pelo sensor e se o clima está "
    "ideal, agradável ou não ideal para o consumo de cerveja.\n"
    "- Frase 2: informe sempre o número recomendado de pessoas para consumir essa "
    "quantidade de garrafas, independentemente de a temperatura estar ideal ou não.\n"
    "- Nunca omita nenhum desses 3 dados, não invente valores e nunca diga que "
    "a temperatura ambiente é a temperatura da bebida."
)


class SLMResult(BaseModel):
    ok: bool
    summary: str
    latency_ms: int
    error: str | None = None


def _fmt_pt(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _describe_crate(crate_detected: bool, count: int, capacity: int = 12) -> str:
    if not crate_detected:
        return f"nenhuma caixa foi detectada pela câmera (0 de {capacity} garrafas)"
    if count <= 0:
        return f"a caixa está vazia (0 de {capacity} garrafas)"
    if count >= capacity:
        return f"a caixa está cheia ({count} de {capacity} garrafas)"
    if count == capacity // 2:
        return f"a caixa está pela metade ({count} de {capacity} garrafas)"
    return f"a caixa tem {count} de {capacity} garrafas"


def _describe_climate(temp_c: float | None) -> str:
    if temp_c is None:
        return "indisponível (erro na leitura do sensor), não sendo possível avaliar o clima"
    t = _fmt_pt(temp_c)
    if temp_c >= 24.0:
        return f"alta ({t}°C), logo o clima está ideal para o consumo de cerveja"
    if temp_c >= 18.0:
        return f"amena ({t}°C), logo o clima está agradável para o consumo de cerveja"
    return f"baixa ({t}°C), logo o clima não está ideal para o consumo de cerveja"


def _recommend_people(crate_detected: bool, count: int) -> str:
    if not crate_detected or count <= 0:
        return "0 pessoas (é necessário repor garrafas na caixa)"
    if count <= 2:
        return "1 pessoa"
    min_p = max(1, count // 3)
    max_p = max(1, (count + 1) // 2)
    if min_p == max_p:
        return f"{min_p} pessoas"
    return f"{min_p} a {max_p} pessoas"


def _clean_text(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    return " ".join(cleaned.split()).strip()


class SLMClient:
    def __init__(self, cfg: dict[str, Any]) -> None:
        llm_cfg = cfg.get("llm", {})
        self.enabled = bool(llm_cfg.get("enabled", True))
        self.base_url = resolve_llm_base_url(
            base_url=str(llm_cfg.get("base_url", "auto")),
            port=int(llm_cfg.get("port", 8081)),
        )
        self.chat_endpoint = str(llm_cfg.get("chat_endpoint", "/v1/chat/completions"))
        self.model = str(llm_cfg.get("model", "Qwen3.5-0.8B"))
        self.temperature = float(llm_cfg.get("temperature", 0.1))
        self.max_tokens = int(llm_cfg.get("max_tokens", 80))
        self.timeout_seconds = float(llm_cfg.get("timeout_seconds", 60))
        self.full_count = int(cfg.get("status_rules", {}).get("full_count", 12))
        self.session = requests.Session()

    def _build_user_prompt(
        self, snapshot: dict[str, Any], user_question: str | None = None
    ) -> str:
        crate_detected = bool(snapshot.get("crate_detected", False))
        count = int(snapshot.get("bottle_count", 0))
        temp_c = snapshot.get("temperature_c")
        hum = snapshot.get("humidity_pct")

        crate_txt = _describe_crate(crate_detected, count, self.full_count)
        climate_txt = _describe_climate(temp_c)
        people_txt = _recommend_people(crate_detected, count)

        if user_question:
            hum_txt = f"{_fmt_pt(hum)}%" if hum is not None else "indisponível"
            return (
                f"Dados atuais:\n"
                f"- Caixa: {crate_txt}\n"
                f"- Temperatura ambiente: {climate_txt}\n"
                f"- Umidade: {hum_txt}\n"
                f"- Quantidade recomendada para: {people_txt}\n"
                f"Responda à pergunta mantendo os dados exatos: {user_question}"
            )

        return (
            f"Dados atuais:\n"
            f"- Caixa: {crate_txt}\n"
            f"- Temperatura ambiente: {climate_txt}\n"
            f"- Quantidade recomendada para: {people_txt}\n"
            f"Redija o relatório final em 2 frases contendo obrigatoriamente os 3 itens acima."
        )

    def analyze(
        self, snapshot: dict[str, Any], user_question: str | None = None
    ) -> SLMResult:
        if not self.enabled:
            return SLMResult(ok=False, summary="SLM desativado no config.yaml.", latency_ms=0)

        url = f"{self.base_url}{self.chat_endpoint}"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": self._build_user_prompt(snapshot, user_question)},
            ],
            "temperature": self.temperature,
            "top_p": 0.85,
            "max_tokens": self.max_tokens,
            "stream": False,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
        }

        t0 = time.monotonic()
        try:
            resp = self.session.post(url, json=payload, timeout=self.timeout_seconds)
            resp.raise_for_status()
            data = resp.json()
            raw_content = data["choices"][0]["message"].get("content", "")
            summary = _clean_text(raw_content)
            latency_ms = int((time.monotonic() - t0) * 1000)

            if not summary:
                return SLMResult(
                    ok=False,
                    summary="O servidor SLM retornou uma resposta vazia.",
                    latency_ms=latency_ms,
                    error="empty_response",
                )
            return SLMResult(ok=True, summary=summary, latency_ms=latency_ms, error=None)
        except Exception as exc:
            latency_ms = int((time.monotonic() - t0) * 1000)
            print(f"[SLM][ERR] {exc}", flush=True)
            return SLMResult(
                ok=False,
                summary="Falha ao consultar o servidor SLM local.",
                latency_ms=latency_ms,
                error=str(exc),
            )
