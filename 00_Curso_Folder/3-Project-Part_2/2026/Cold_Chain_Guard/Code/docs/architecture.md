# Arquitetura do Sistema — Cold-Chain Guard

## Visao Geral Dual-Brain (Arduino UNO Q)
1. **Caminho Critico em Tempo Real (STM32U585 MCU — < 100 ms):**
   - Leitura do DHT22 (D2) a cada 2 s e sensor de porta (D3, INPUT_PULLUP, debounce 50 ms).
   - Alarme imediato de porta aberta nos LEDs (D9/D10/D11), matriz 8x13 e dashboard via `Bridge.call("door_alert", ...)` a cada 1 s sem acionar o SLM.
   - Fallback deterministico embarcado caso o Bridge ou MPU falhem.
2. **Caminho Analitico com SLM + RAG (Qualcomm QRB2210 MPU):**
   - RAG hibrido (`bge-small-en-v1.5` em `:8082` + lexico) sobre `kb/vacuum_meat_kb.md`.
   - Structured Output via gramatica GBNF (`json_schema`) em `Qwen3.5-0.8B-Q8_0` (`:8081`) + guardrail deterministico.

## Contrato Bridge RPC
- `evaluate(temp_c, humidity_pct, door_open_int, door_open_sec) -> float` (MCU -> MPU)
- `door_alert(temp_c, humidity_pct, door_open_int, door_open_sec, persist_flag) -> float` (MCU -> MPU)
- `set_risk_visuals(risk_code: int) -> void` (MPU -> MCU)

## Endpoints HTTP (Flask :7000)
- `GET /` — Dashboard web + consulta RAG
- `GET /status` — Status dos servidores (`:8081`, `:8082`) e ultima leitura
- `GET /history?limit=50` — Historico auditavel (`data/verdicts_log.jsonl`)
- `POST /evaluate` — Avaliacao manual via JSON com atuacao fisica na placa
- `POST /ask` — Consulta interativa ao manual tecnico via RAG
