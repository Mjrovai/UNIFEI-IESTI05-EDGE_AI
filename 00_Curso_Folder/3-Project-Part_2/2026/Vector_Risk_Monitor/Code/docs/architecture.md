# Architecture and API reference

## Dual-brain split

| Side | Runs | Why there |
| --- | --- | --- |
| MCU (STM32U585) | Sensor reading every 5 s, debounced button, LEDs and blink alert, matrix animation, safety watchdog | Real-time, never blocked by the model; keeps working if Linux or the model fails |
| MPU (Linux) | `llama-server` (systemd), `main.py` worker, Flask dashboard, SQLite log | Enough RAM and CPU for a 0.8B model; network and storage |

```mermaid
sequenceDiagram
    participant MCU as MCU sketch
    participant PY as main.py (MPU)
    participant LLM as llama-server :8081
    loop every 5 s
        MCU->>PY: push_readings(temp, hum, pressure, water, urgent)
        PY-->>MCU: 1 (ack)
    end
    Note over PY: every 120 s, on big change, or button
    PY->>MCU: set_state(3) thinking
    PY->>LLM: POST /v1/chat/completions (JSON schema)
    LLM-->>PY: {"risk": "...", "reason": "..."} + timings
    Note over PY: Pydantic validation, 1 retry, else rules
    PY->>MCU: set_state(0 | 1 | 2)
    Note over MCU: no verdict for 5 min -> local rules
```

## Bridge RPC functions

| Direction | Function | Arguments | Returns | Notes |
| --- | --- | --- | --- | --- |
| MCU → MPU | `push_readings` | `temp_c: float`, `humidity_pct: float`, `pressure_hpa: float` (station pressure), `standing_water: bool`, `urgent: bool` | `int` 1 | −999 means sensor read failed; `urgent` = button pressed or first push |
| MPU → MCU | `set_state` | `code: int` | — | 0 low, 1 medium, 2 high, 3 thinking, −1 error; registered with `provide_safe` |

## SLM tasks (`python/inference.py`)

| Method | Prompt | Output | Limits |
| --- | --- | --- | --- |
| `SLMClient.classify(reading_text)` | system rule + 3 few-shot examples + one-line reading | `RiskVerdict(risk: low/medium/high, reason: str)` via JSON schema + Pydantic | `max_tokens` 80, 1 retry, raises `InferenceError` |
| `SLMClient.ask(question, context)` | assistant rule + current readings and last verdict | free text, ≤ 3 sentences | `max_tokens` 150 |
| `SLMClient.health()` | — | bool | 5 s timeout |

## HTTP API (Flask, port 7000)

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | `/` | — | dashboard |
| GET | `/healthz` | — | model reachable, MCU seen |
| GET | `/api/status` | — | latest reading, verdict, busy flag, model averages, RAM, SoC temperature |
| GET | `/api/history?n=20` | — | recent verdicts, commands, readings |
| POST | `/api/ask` | `{"question": "..."}` | answer + timings |
| POST | `/api/classify` | `{"temp_c", "humidity_pct", "standing_water", "pressure_hpa"?, "pressure_trend_hpa"?}` | what-if verdict (does not drive actuators) |

## Configuration (`config.yaml`)

| Key | Default | Meaning |
| --- | --- | --- |
| `llm.base_url` | `auto` | host gateway from the container, or a fixed URL |
| `llm.timeout_s` | 90 | per request |
| `llm.max_tokens` / `ask_max_tokens` | 80 / 150 | output caps (latency) |
| `llm.temperature` | 0.2 | low for consistent labels |
| `llm.retries` | 1 | extra attempts on invalid JSON |
| `loop.classify_every_s` | 120 | periodic classification |
| `loop.change_*` | 2 °C, 10 %, 1.5 hPa | change that triggers an early classification |
| `site.altitude_m` | 850 | converts station pressure to sea level (Itajubá) |
| `fallback.hot_c` / `humid_pct` | 25 / 70 | rule thresholds (mirrored in the sketch) |
| `prompts.*` | — | system prompt, few-shot examples, question prompt |
