> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 2**
>
> - **Equipe:** Henrique Souza Santos e Guilherme Faria Landim
> - **Professor:** Marcelo José Rovai
> - **Vídeo (apresentação + demonstração):** https://youtu.be/ia_48DRTRzE
> - **Relatório e especificações técnicas:** [Report/Vector_Risk_Monitor_Report.pdf](Report/Vector_Risk_Monitor_Report.pdf)
> - **Repositório original dos alunos:** https://github.com/henriquesouzasantos/IESTI05-Final-Project
> - **Código:** pasta [Code/](Code/). Os comandos abaixo devem ser executados a partir dela.

---

# Vector Risk Monitor — GenAI at the Edge with the Arduino UNO Q

IESTI05 Edge AI Engineering · Part 2 Final Project · UNIFEI

A household node that estimates the risk of dengue mosquito (_Aedes aegypti_)
breeding. The UNO Q's MCU reads temperature, humidity, atmospheric pressure and a
"standing water seen" button. A small language model (Qwen3.5-0.8B) on the board's Linux
side classifies the risk as **low / medium / high** with a short reason. The MCU
then shows the verdict on three LEDs and the LED matrix, and blinks the red LED
when the risk becomes high. Everything runs on the board; no cloud.

Authors
Henrique Souza Santos

Guilherme Faria Landim

## How it works

```
 MCU (STM32U585, real time)                    MPU (Debian Linux)
 ┌──────────────────────────┐  push_readings  ┌─────────────────────────────┐  HTTP   ┌────────────────────┐
 │ DHT22  BMP280  button     │ ──────────────▶ │ main.py  (Bridge, worker,   │ ──────▶ │ llama-server :8081 │
 │                           │                 │          Flask :7000)       │         │ Qwen3.5-0.8B Q8_0  │
 │ 3 LEDs   LED matrix       │ ◀────────────── │ inference.py (JSON schema,  │ ◀────── │ (systemd service)  │
 │ watchdog + local rules    │    set_state    │   Pydantic, retry, rules)   │  JSON   └────────────────────┘
 └──────────────────────────┘                 └─────────────────────────────┘
```

1. Every 5 s the MCU sends a reading through Bridge RPC (`push_readings`).
2. The Python worker classifies it every 120 s, or at once when a value changes a lot or the water button is pressed. While the model runs it sends `set_state(3)`, and the MCU animates a "thinking" pattern.
3. `inference.py` asks llama-server for JSON constrained by a schema, then validates it with Pydantic. An invalid reply gets one retry. If the model still fails, the rule-based fallback decides.
4. The verdict goes back with `set_state(0|1|2)`: the green, yellow or red LED and a ✓ / ! / X on the matrix. On high, the red LED blinks three times first.
5. If the MPU sends nothing for 5 minutes (app or model down), the MCU applies the same thresholds by itself and marks the matrix with a corner dot.

**Optimization technique:** structured output (JSON-schema-constrained decoding, Pydantic validation, retry and fallback).

## Hardware

| Part                                      | Qty | Notes                        |
| ----------------------------------------- | --- | ---------------------------- |
| Arduino UNO Q 4 GB                        | 1   |                              |
| DHT22 temperature/humidity sensor         | 1   |
| GY-BMPE280                                | 1   | I2C pressure sensor          |
| Push button                               | 1   | "standing water seen" toggle |
| LEDs red, yellow, green + 4K7 Ω resistors | 3   | risk indicator               |
| Onboard LED matrix                        | —   | status icon                  |

Pin table and wiring: [docs/wiring.md](Code/docs/wiring.md). Full report and technical specifications: [Report/Vector_Risk_Monitor_Report.pdf](Report/Vector_Risk_Monitor_Report.pdf). Architecture and RPC/API reference: [docs/architecture.md](Code/docs/architecture.md).

## Install

On the UNO Q, with `llama.cpp` built in `~/llama.cpp` and the model in `~/models`:

```bash
# 1. Model as a service (survives reboot)
sudo cp services/llama-server.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now llama-server
./tests/smoke_llm.sh            # health + one structured classification

# 2. The app
cp -r vector-risk-monitor ~/ArduinoApps/
cd ~/ArduinoApps/vector-risk-monitor
./tools/vendor_deps.sh          # Python deps into python/vendor (container needs no internet)
arduino-app-cli app start .
arduino-app-cli app logs . --follow
```

Dashboard: `http://<board-ip>:7000`.

## Usage

- **Dashboard:** live readings, current risk and reason, model metrics, recent verdicts, and a box to ask questions in natural language.
- **Button:** toggles "standing water seen" and forces a new classification.
- **API** (from any machine on the network):

```bash
curl http://<board-ip>:7000/api/status
curl -X POST http://<board-ip>:7000/api/classify -H "Content-Type: application/json" \
     -d '{"temp_c": 30.1, "humidity_pct": 85, "standing_water": true}'
curl -X POST http://<board-ip>:7000/api/ask -H "Content-Type: application/json" \
     -d '{"question": "Should I worry about mosquitoes today?"}'
```

All parameters (endpoint, intervals, thresholds, prompts) are in `config.yaml`.

## Data and metrics

`data/monitor.db` (SQLite) stores:

| Table      | Contents                                                                                                                |
| ---------- | ----------------------------------------------------------------------------------------------------------------------- |
| `readings` | one row every 30 s                                                                                                      |
| `verdicts` | risk, reason, source (model / fallback / manual), latency, prompt and generation tokens and tok/s, RAM, SoC temperature |
| `commands` | questions and what-if requests from the API                                                                             |

`data/app.log` keeps the application log.

## Tests

```bash
python3 -m unittest discover tests     # offline: JSON parsing, retry, server down, rules
./tests/smoke_llm.sh                   # on the board: llama-server reachable and answering JSON
python3 tests/eval_model.py            # on the board, app running: 10 scenarios x 5 runs,
                                       # accuracy / valid JSON / latency table + logged metrics
```

## Known issues

- On some networks (e.g. a phone hotspot) the App Lab container cannot reach PyPI; that is why dependencies are vendored with `tools/vendor_deps.sh` and `requirements.txt` is left empty.
- The 0.8B model is not always consistent between runs; the schema, validation and fallback limit the impact.
- Classification takes about 10–30 s, most of it reading the prompt.
- Pressure is converted to sea level with a fixed altitude (`site.altitude_m` in `config.yaml`); set it for your location.
- The pressure trend needs 30 minutes of readings before it appears in the prompt.
- If the DHT22 fails, the BME280 (if fitted) supplies temperature and humidity; with a BMP280 only temperature is backed up.

## Credits

- Course textbook: M. Rovai, _Generative AI at the Edge_ (dengue risk classifier, Bridge and systemd patterns).
- llama.cpp, Qwen3.5 (Alibaba), Arduino App Lab and `Arduino_RouterBridge`.
