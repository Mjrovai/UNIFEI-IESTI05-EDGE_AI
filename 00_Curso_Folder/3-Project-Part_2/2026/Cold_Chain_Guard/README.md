> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 2**
>
> - **Autor:** Gustavo de Oliveira Lopes (projeto individual)
> - **Professor:** Marcelo José Rovai
> - **Vídeo (demonstração):** https://youtu.be/bh2K1ettkmA
> - **Relatório e especificações técnicas:** [Report/Cold_Chain_Guard_Report.pdf](Report/Cold_Chain_Guard_Report.pdf)
> - **Repositório original do aluno:** https://github.com/ogustavolopes/cold-chain-guard
> - **Código:** pasta [Code/](Code/). Os comandos abaixo devem ser executados a partir dela.

---

# Cold-Chain Guard — Monitor Inteligente de Carnes Embaladas a Vácuo (Arduino UNO Q)

Projeto final da Parte 2 de **IESTI05 — Edge AI Engineering (UNIFEI)** rodando 100% localmente no **Arduino UNO Q 4 GB** (QRB2210 MPU + STM32U585 MCU).

## 1. Caso de Uso
Monitoramento de geladeira de carnes resfriadas embaladas a vácuo para evitar perda de água, congelamento acidental (`< -1,0 °C`) e exposição à zona de perigo (`> 4,0 °C`):
- **Tempo real no MCU (`< 100 ms`):** alarme imediato de porta aberta nos LEDs, matriz 8×13 e dashboard (sem depender do SLM).
- **SLM + RAG local:** `Qwen3.5-0.8B` (`Q8_0`) + `bge-small-en-v1.5` sobre `kb/vacuum_meat_kb.md`, com **Structured Output (GBNF `json_schema`)** e *guardrail* determinístico.
- **Auditoria offline:** logs em `data/telemetry_log.csv` e `data/verdicts_log.jsonl` (latência, `prompt_tps`, `gen_tps`, RAM e SoC °C).

## 2. Equipe
- **Integrante 1:** Gustavo Lopes

## 3. Hardware e Pinagem (3.3 V)
| Componente | Pinagem no Arduino UNO Q |
| :--- | :--- |
| **DHT22** | `VCC -> 3.3V`, `GND -> GND`, `DATA -> D2` (+ pull-up `10 kΩ`) |
| **Botão (Porta)** | `D3` (`INPUT_PULLUP`) e `GND` (`LOW` = aberta) |
| **LEDs (R / Y / G)** | `D9` (Vermelho), `D10` (Amarelo), `D11` (Verde) + `220 Ω -> GND` |
| **Matriz 8×13** | Onboard (`Arduino_LED_Matrix.h`) |

## 4. Limiares (Carnes a Vácuo)
- **Temperatura:** Ideal `0,0` a `2,0 °C` | Atenção `-1,0` a `< 0,0 °C` ou `> 2,0` a `4,0 °C` | Crítico `< -1,0 °C` ou `> 4,0 °C`
- **Umidade:** Atenção `>= 80%` | Crítico `>= 88%`
- **Porta Aberta:** Alerta imediato no MCU | Atenção `>= 20 s` | Crítico `>= 45 s`

## 5. Instalação e Execução
```bash
sudo cp services/llama-server.service services/llama-embed.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now llama-server llama-embed
arduino-app-cli app start ~/ArduinoApps/cold-chain-guard
```
