
from __future__ import annotations

import json
import logging
import time
from typing import Any, Literal

import requests
from pydantic import BaseModel, Field, ValidationError

log = logging.getLogger("inference")


class RiskVerdict(BaseModel):
    
    risk: Literal["low", "medium", "high"]
    reason: str = Field(min_length=3, max_length=200)


class InferenceError(RuntimeError):
    


class SLMClient:
    def __init__(self, base_url: str, cfg: dict[str, Any]):
        self.base_url = base_url
        self.llm = cfg["llm"]
        self.prompts = cfg["prompts"]



    def health(self) -> bool:
        try:
            r = requests.get(f"{self.base_url}/health", timeout=5)
            return r.ok and r.json().get("status") == "ok"
        except (requests.RequestException, ValueError):
            return False

    def _chat(self, messages: list[dict[str, str]], max_tokens: int,
              schema: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
        body: dict[str, Any] = {
            "model": self.llm["model"],
            "messages": messages,
            "temperature": self.llm["temperature"],
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if schema:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "verdict", "schema": schema}}
        t0 = time.time()
        try:
            r = requests.post(f"{self.base_url}/v1/chat/completions", json=body,
                              timeout=self.llm["timeout_s"])
            r.raise_for_status()
            data = r.json()
            text = data["choices"][0]["message"]["content"] or ""
        except requests.Timeout as e:
            raise InferenceError(f"model timeout after {self.llm['timeout_s']} s") from e
        except (requests.RequestException, KeyError, IndexError, ValueError) as e:
            raise InferenceError(f"model call failed: {e}") from e
        t = data.get("timings", {})
        metrics = {
            "latency_s": round(time.time() - t0, 2),
            "prompt_tokens": t.get("prompt_n"),
            "prompt_tps": round(t["prompt_per_second"], 2) if t.get("prompt_per_second") else None,
            "gen_tokens": t.get("predicted_n"),
            "gen_tps": round(t["predicted_per_second"], 2) if t.get("predicted_per_second") else None,
        }
        return text, metrics


    def classify(self, reading_text: str) -> tuple[RiskVerdict, dict[str, Any]]:
     
        messages = [{"role": "system", "content": self.prompts["system"]}]
        for ex in self.prompts["few_shot"]:
            messages += [{"role": "user", "content": ex["user"]},
                         {"role": "assistant", "content": ex["assistant"]}]
        messages.append({"role": "user", "content": reading_text})
        schema = RiskVerdict.model_json_schema()

        last_error = ""
        for attempt in range(1 + self.llm["retries"]):
            text, metrics = self._chat(messages, self.llm["max_tokens"], schema)
            try:
                verdict = RiskVerdict.model_validate(json.loads(_strip_fences(text)))
                metrics["attempts"] = attempt + 1
                return verdict, metrics
            except (json.JSONDecodeError, ValidationError) as e:
                last_error = f"{type(e).__name__}: {text[:120]!r}"
                log.warning("invalid verdict (attempt %d): %s", attempt + 1, last_error)
                messages = messages + [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": 'Invalid. Reply ONLY with JSON like '
                                                '{"risk": "medium", "reason": "..."}'}]
        raise InferenceError(f"no valid JSON after retries ({last_error})")

    def ask(self, question: str, context: str) -> tuple[str, dict[str, Any]]:
      
        messages = [{"role": "system", "content": f"{self.prompts['ask_system']}\n\n{context}"},
                    {"role": "user", "content": question}]
        text, metrics = self._chat(messages, self.llm["ask_max_tokens"])
        return text.strip(), metrics


def _strip_fences(text: str) -> str:

    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if start != -1 and end > start else text.strip()
