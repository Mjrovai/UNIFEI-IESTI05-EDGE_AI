"""HTTP client for the local ``llama-server`` (llama.cpp) on the UNO Q MPU.

Why hand-rolled instead of the ``openai`` SDK:

* the App must start with **zero third-party Python packages**, because App Lab
  installs ``requirements.txt`` from the network and a greenhouse should not
  depend on that succeeding;
* the UNO Q MPU is a 4-core Cortex-A53 with 4 GB shared with the model, so every
  avoided import and dependency is memory and start-up time saved;
* the surface we need is tiny (chat + health + optional embeddings) and
  ``urllib`` covers it.

The client also owns the reliability story: bounded retries for transient
failures and a circuit breaker that stops hammering a dead model server. When
the breaker is open, the control loop falls back to the deterministic policy,
which is exactly the behaviour the assignment asks for.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from utils import get_logger, is_finite, monotonic_ms

LOGGER = get_logger("inference")


class InferenceError(RuntimeError):
    """Raised when the model server cannot answer a request."""

    def __init__(self, message: str, *, retryable: bool = True, status: int = 0):
        super().__init__(message)
        self.retryable = retryable
        self.status = status


@dataclass
class LlmResult:
    """One completed model call, with the telemetry the report needs."""

    content: str
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    prompt_ms: float = 0.0
    predicted_ms: float = 0.0
    prompt_tok_per_s: float = 0.0
    predicted_tok_per_s: float = 0.0
    finish_reason: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    attempts: int = 1
    raw: dict[str, Any] = field(default_factory=dict)

    def to_metrics(self) -> dict[str, Any]:
        return {
            "latency_ms": round(self.latency_ms, 1),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "prompt_ms": round(self.prompt_ms, 1),
            "predicted_ms": round(self.predicted_ms, 1),
            "prompt_tok_per_s": round(self.prompt_tok_per_s, 2),
            "predicted_tok_per_s": round(self.predicted_tok_per_s, 2),
            "finish_reason": self.finish_reason,
            "attempts": self.attempts,
        }


class CircuitBreaker:
    """Tiny consecutive-failure breaker: closed -> open -> (cool down) -> closed."""

    def __init__(self, failures: int = 3, cooldown_s: float = 60.0):
        self.threshold = max(1, int(failures))
        self.cooldown_s = float(cooldown_s)
        self.failures = 0
        self.opened_at = 0.0
        self.rejected = 0

    @property
    def is_open(self) -> bool:
        if self.failures < self.threshold:
            return False
        return (time.monotonic() - self.opened_at) < self.cooldown_s

    def record_success(self) -> None:
        self.failures = 0
        self.opened_at = 0.0

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = time.monotonic()
            LOGGER.warning(
                "circuit breaker OPEN after %d consecutive failures (cooldown %.0fs)",
                self.failures,
                self.cooldown_s,
            )

    def seconds_until_retry(self) -> float:
        if self.failures < self.threshold:
            return 0.0
        return max(0.0, self.cooldown_s - (time.monotonic() - self.opened_at))

    def snapshot(self) -> dict[str, Any]:
        return {
            "failures": self.failures,
            "open": self.is_open,
            "retry_in_s": round(self.seconds_until_retry(), 1),
        }


class LlamaClient:
    """Minimal, dependency-free client for llama.cpp's OpenAI-compatible API."""

    #: Endereços tentados quando o configurado não responde. O caso real é o
    #: App Lab: o Python roda num container, então ``127.0.0.1`` é o próprio
    #: container e não o host onde o ``llama-server`` escuta. O gateway da rede
    #: Docker (normalmente 172.17.0.1 ou 172.19.0.1) e o alias
    #: ``host.docker.internal`` apontam para o host.
    DEFAULT_CANDIDATES = (
        "http://172.17.0.1:8080",
        "http://172.19.0.1:8080",
        "http://host.docker.internal:8080",
        "http://127.0.0.1:8080",
    )

    def __init__(self, llm_config: dict[str, Any]):
        self.base_url = str(llm_config.get("base_url", "http://127.0.0.1:8080")).rstrip("/")
        self.model = str(llm_config.get("model", ""))
        self.timeout = float(llm_config.get("request_timeout_s", 90))
        self.max_retries = int(llm_config.get("max_retries", 1))
        self.temperature = float(llm_config.get("temperature", 0.15))
        self.top_p = float(llm_config.get("top_p", 0.9))
        breaker_cfg = llm_config.get("circuit_breaker", {}) or {}
        self.breaker = CircuitBreaker(
            failures=int(breaker_cfg.get("failures", 3)),
            cooldown_s=float(breaker_cfg.get("cooldown_s", 60)),
        )
        #: Ordem de descoberta: começa pelo configurado, depois os candidatos.
        self.candidates = tuple(llm_config.get("base_url_candidates") or self.DEFAULT_CANDIDATES)
        self.resolved_url = ""
        self.calls = 0
        self.failures = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0

    # -- transport -------------------------------------------------------
    def _post(self, path: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:  # server answered with 4xx/5xx
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:  # pragma: no cover - best effort only
                pass
            retryable = exc.code >= 500 or exc.code == 429
            raise InferenceError(
                f"HTTP {exc.code} from {path}: {detail or exc.reason}",
                retryable=retryable,
                status=exc.code,
            ) from exc
        except urllib.error.URLError as exc:  # connection refused, DNS, timeout
            raise InferenceError(f"cannot reach llama-server at {url}: {exc.reason}") from exc
        except socket.timeout as exc:
            raise InferenceError(f"timeout after {timeout:.0f}s calling {path}") from exc

        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise InferenceError(f"invalid JSON from {path}: {body[:200]}") from exc

    def health(self, timeout: float = 3.0) -> dict[str, Any]:
        """Probe ``/health``; never raises, always returns a status dict."""
        url = f"{self.base_url}/health"
        started = monotonic_ms()
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8", errors="replace") or "{}")
            return {
                "ok": True,
                "status": payload.get("status", "ok"),
                "latency_ms": round(monotonic_ms() - started, 1),
                "slots": payload.get("slots_idle"),
                "base_url": self.base_url,
            }
        except Exception as exc:  # noqa: BLE001 - health must never throw
            return {
                "ok": False,
                "status": "unreachable",
                "error": str(exc)[:200],
                "latency_ms": round(monotonic_ms() - started, 1),
                "base_url": self.base_url,
            }

    def _probe(self, url: str, timeout: float = 1.5) -> bool:
        """True if ``url``/health answers 200 with JSON."""
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8", errors="replace") or "{}")
            return str(payload.get("status", "ok")) in ("ok", "no slot available", "loading model")
        except Exception:  # noqa: BLE001 - probe nunca levanta
            return False

    def ensure_reachable(self, timeout: float = 1.5) -> str:
        """Descobre um endpoint que responda e passa a usá-lo.

        Existe porque o App Lab executa o Python em container: ali ``127.0.0.1``
        é o próprio container, não o host do ``llama-server``. Em vez de exigir
        edição manual de ``config.yaml``, o cliente testa os endereços candidatos
        em ordem e fixa o primeiro que responder. Devolve o escolhido (ou o
        configurado, se nenhum responder — o laço então cai no fallback, que é o
        comportamento correto).
        """
        order: list[str] = [self.base_url]
        for candidate in self.candidates:
            url = str(candidate).rstrip("/")
            if url not in order:
                order.append(url)

        for url in order:
            if self._probe(url, timeout=timeout):
                if url != self.base_url:
                    LOGGER.warning("llama-server alcançável em %s (configurado: %s)", url, self.base_url)
                self.base_url = url
                self.resolved_url = url
                return url
        LOGGER.warning(
            "nenhum endpoint do llama-server respondeu; tentei: %s", ", ".join(order)
        )
        return self.base_url

    # -- chat ------------------------------------------------------------
    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int = 220,
        temperature: float | None = None,
        response_format: dict[str, Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
        timeout: float | None = None,
    ) -> LlmResult:
        """Run one chat completion. Raises :class:`InferenceError` on failure."""
        if self.breaker.is_open:
            self.breaker.rejected += 1
            raise InferenceError(
                f"circuit breaker open, retry in {self.breaker.seconds_until_retry():.0f}s",
                retryable=False,
            )

        payload: dict[str, Any] = {
            "model": self.model or "local",
            "messages": messages,
            "max_tokens": int(max_tokens),
            "temperature": self.temperature if temperature is None else float(temperature),
            "top_p": self.top_p,
            "stream": False,
            # Qwen3.5 on a 0.8B budget must not spend tokens on thinking.
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if response_format:
            payload["response_format"] = response_format
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        timeout = self.timeout if timeout is None else timeout
        attempts = 0
        last_error: InferenceError | None = None
        started = monotonic_ms()

        while attempts <= self.max_retries:
            attempts += 1
            try:
                data = self._post("/v1/chat/completions", payload, timeout)
                result = self._parse(data, monotonic_ms() - started)
                result.attempts = attempts
                self.breaker.record_success()
                self.calls += 1
                self.total_prompt_tokens += result.prompt_tokens
                self.total_completion_tokens += result.completion_tokens
                return result
            except InferenceError as exc:
                last_error = exc
                self.failures += 1
                LOGGER.warning("chat attempt %d/%d failed: %s", attempts, self.max_retries + 1, exc)
                if not exc.retryable:
                    break
                if attempts <= self.max_retries:
                    time.sleep(min(1.0 * attempts, 3.0))

        self.breaker.record_failure()
        assert last_error is not None
        raise last_error

    def _parse(self, data: dict[str, Any], latency_ms: float) -> LlmResult:
        """Normalise a llama.cpp chat response into :class:`LlmResult`."""
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise InferenceError(f"malformed chat response: {str(data)[:200]}")
        try:
            choice = choices[0]
            message = choice.get("message") or {}
        except (AttributeError, IndexError, TypeError) as exc:
            raise InferenceError(f"malformed chat response: {str(data)[:200]}") from exc

        content = message.get("content") or ""
        if isinstance(content, list):  # some builds return content parts
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))

        usage = data.get("usage") or {}
        timings = data.get("timings") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or timings.get("prompt_n") or 0)
        completion_tokens = int(usage.get("completion_tokens") or timings.get("predicted_n") or 0)
        prompt_ms = float(timings.get("prompt_ms") or 0.0)
        predicted_ms = float(timings.get("predicted_ms") or 0.0)

        prompt_rate = float(timings.get("prompt_per_second") or 0.0)
        if not is_finite(prompt_rate) or prompt_rate <= 0:
            prompt_rate = (prompt_tokens / (prompt_ms / 1000.0)) if prompt_ms > 0 else 0.0
        predicted_rate = float(timings.get("predicted_per_second") or 0.0)
        if not is_finite(predicted_rate) or predicted_rate <= 0:
            predicted_rate = (completion_tokens / (predicted_ms / 1000.0)) if predicted_ms > 0 else 0.0

        tool_calls = message.get("tool_calls") or []
        if not isinstance(tool_calls, list):
            tool_calls = []

        return LlmResult(
            content=str(content).strip(),
            model=str(data.get("model") or self.model),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            prompt_ms=prompt_ms,
            predicted_ms=predicted_ms,
            prompt_tok_per_s=prompt_rate,
            predicted_tok_per_s=predicted_rate,
            finish_reason=str(choice.get("finish_reason") or ""),
            tool_calls=tool_calls,
            raw=data,
        )

    # -- embeddings (optional, used only if rag.backend == embeddings) ---
    def embed(self, texts: list[str], timeout: float = 30.0) -> list[list[float]]:
        """Return one embedding vector per input text."""
        data = self._post("/v1/embeddings", {"model": self.model or "local", "input": texts}, timeout)
        entries = data.get("data") or []
        vectors: list[list[float]] = []
        for entry in entries:
            vector = entry.get("embedding") if isinstance(entry, dict) else None
            if not isinstance(vector, list):
                raise InferenceError("embedding response without vector", retryable=False)
            vectors.append([float(x) for x in vector])
        return vectors

    # -- introspection ---------------------------------------------------
    def stats(self) -> dict[str, Any]:
        avg_prompt = (self.total_prompt_tokens / self.calls) if self.calls else 0.0
        avg_completion = (self.total_completion_tokens / self.calls) if self.calls else 0.0
        return {
            "calls": self.calls,
            "failures": self.failures,
            "avg_prompt_tokens": round(avg_prompt, 1),
            "avg_completion_tokens": round(avg_completion, 1),
            "breaker": self.breaker.snapshot(),
        }
