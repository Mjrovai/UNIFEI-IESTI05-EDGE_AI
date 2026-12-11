# Especificações Técnicas — Edge Safety Co-Pilot (`IESTI05`)

**Disciplina:** IESTI05 — MACHINE LEARNING SYSTEMS ENGENEERING

**Projeto:** Edge Safety Co-Pilot (Sistema Embarcado de Monitoramento e Sinalização Offline)

**Plataforma:** Arduino UNO Q (MPU Qualcomm QRB2210 4× Cortex-A53 / 4 GB RAM + MCU STM32U585 / Zephyr RTOS)

**Modelo de IA Local:** `Qwen3.5-0.8B` quantizado em 4-bit (`Q4_K_M`, 579.615.840 bytes em disco / 772.845.888 parâmetros) via `llama.cpp` (`llama-server :8081`)

**Grupo:** Grupo Guilherme

**Equipe:** DIOGO ABREU DA SILVA (2025009690) - GUILHERME GAMA (2026008473) - IGOR DA SILVA DIAS (2024003736) - JONNY MARCUS SANTOS MILITAO (2024011970)

---

## 1. Visão Geral da Arquitetura

O sistema segue uma arquitetura **Dual-Brain** híbrida executada 100% na borda, combinando atuação determinística imediata com raciocínio contextual via Small Language Model (SLM):

1. **Camada de Tempo Real (MCU STM32U585 / Zephyr):** Amostra o sensor de gás/fumaça **MQ-2** (`A0`) e o sensor ultrassônico **HC-SR04** (`D6`/`D7`) a cada `120 ms`, aplica filtragem mediana de 3 amostras no eco, controla os **LEDs (`D4`, `D5`, RGB `LED3`/`LED4`, Matriz 8×13)** e gera alarme sonoro bitonal via `k_timer` no **buzzer passivo (`D9`/`GND`; `D10` somente alternativa não adotada no esquema)**, expondo chamadas RPC via `Arduino_RouterBridge`.
2. **Camada de Orquestração e Reflexo (MPU Linux / Python):** O script `main.py` executa dois loops concorrentes: um **loop rápido (`0,25 s`)** que busca reação física rápida na bancada (`reactive_mode`: `>= 30 cm` Azul `normal`, `15 ≤ d < 30 cm` Azul+Vermelho `warning`, `< 15 cm` Vermelho `critical` + Buzzer ON), e um **worker assíncrono** que consulta o SLM local, registra logs contínuos em `data/` e serve o dashboard web FastAPI (`:5000`) e o terminal interativo (`--cli`).

![Arquitetura Dual-Brain do Edge Safety Co-Pilot](arquitetura_edge_safety_copilot.svg)

---

## 2. Lista Completa de Componentes (BOM)

| Item | Quantidade | Componente / Especificação | Função no Sistema | Origem / Kit |
| :--- | :---: | :--- | :--- | :--- |
| 1 | 1× | **Arduino UNO Q** (QRB2210 + STM32U585) + Cabo USB-C | Processamento dual-brain (Linux Debian + Zephyr RTOS) | Kit IESTI05 |
| 2 | 1× | **Sensor de Gás/Fumaça MQ-2** (saída analógica `AO`) | Detecção relativa de gás inflamável / fumaça (índice `0–1023`) | Aquisição externa |
| 3 | 1× | **Sensor Ultrassônico HC-SR04** (`TRIG` / `ECHO`, 5 V) | Medição de proximidade do operador (`1,5–400,0 cm`) | Aquisição externa |
| 4 | 2× | **LEDs difusos 5 mm** (1× Azul, 1× Vermelho) | Sinalização visual local (`normal`, `warning`, `critical`) | Kit IESTI05 |
| 5 | 1× | **Buzzer Passivo Eletromagnético** (5 V) | Alarme sonoro bitonal (`2500 Hz` / `1667 Hz`) em risco crítico | Kit IESTI05 |
| 6 | 6× | **Resistores de 4,7 kΩ** (`R1` a `R6`) | Divisores `5 V -> 2,5 V` (`A0`, `D7`) e limitação de LEDs (`D4`, `D5`) | Kit IESTI05 |
| 7 | 1× | **Resistor de 1 kΩ** (`R7`) | Limitação de corrente em série com o buzzer (`D9`) | Kit IESTI05 |
| 8 | 1× | **Protoboard 830 pontos** | Montagem física dos divisores resistivos e barramento | Kit IESTI05 |
| 9 | ~15–20 | **Jumpers Macho-Macho e Macho-Fêmea** | Interligação entre sensores, protoboard e headers da UNO Q | Kit IESTI05 |

---

## 3. Tabela Completa de Pinagem e Segurança Elétrica

A MCU **STM32U585** opera em lógica de **3,3 V**, não tolerando entrada direta de **5,0 V** nos pinos de entrada padrão. Toda saída de 5 V (`AO` do MQ-2 e `ECHO` do HC-SR04) foi reduzida com divisores resistivos dedicados.

| Componente | Pino do Módulo | Pino Físico UNO Q | Furo Protoboard | Tipo / Direção | Nível Elétrico & Proteção |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Barramento** | `+` / `-` | `5V` / `GND` | Trilhos `+` / `-` | Alimentação DC | `5,0 V` regulado e referência `GND` comum |
| **MQ-2 (Gás)** | `VCC` / `GND` | Trilho `+` / `-` | Barramento | Alimentação | `5,0 V` (~150 mA aquecedor interno) |
| **MQ-2 (Gás)** | `AO` (Analógico) | **`A0`** (`PA4` / `ADC1_CH9`) | Nó `E7` | Entrada Analógica | Divisor `R1=4,7 kΩ` / `R2=4,7 kΩ` (`5,0 V -> 2,50 V`) |
| **HC-SR04** | `VCC` / `GND` | Trilho `+` / `-` | Barramento | Alimentação | `5,0 V` DC |
| **HC-SR04** | `TRIG` | **`D6`** | Direto | Saída Digital | Pulso de `12 µs` em `3,3 V` (TTL válido `>= 2,0 V`) |
| **HC-SR04** | `ECHO` | **`D7`** | Nó `E20` | Entrada Digital | Divisor `R3=4,7 kΩ` (`B16–B20`) / `R4=4,7 kΩ` (`C20–C24 -> A24 GND`) |
| **LED Azul** | Ânodo `+` / Cátodo `-` | **`D4`** / `GND` | `E32` / Trilho `-` | Saída Digital | `3,3 V` com resistor série `R5=4,7 kΩ` (`~0,26 mA`) |
| **LED Vermelho** | Ânodo `+` / Cátodo `-` | **`D5`** / `GND` | `E41` / Trilho `-` | Saída Digital | `3,3 V` com resistor série `R6=4,7 kΩ` (`~0,30 mA`) |
| **Buzzer Passivo** | `+` / `-` | **`D9`** / `GND` | `E50` / `A56` | Saída `k_timer` | Resistor série `R7=1 kΩ` (limitação série; corrente real depende da impedância) |
| **Onboard UNO Q** | `LED3`, `LED4`, Matriz 8×13 | Internos STM32 | Integrados | Saída Digital | Espelhamento visual dos estados (`normal`, `warning`, `critical`, `off`) |

### Dimensionamento dos Divisores e Compensação de Escala

```text
1. Divisor de tensão em ECHO (D7) e AO (A0):
   V_pino = 5,0 V × (4,7 kΩ / (4,7 kΩ + 4,7 kΩ)) = 2,50 V   (< 3,30 V máx. e > 2,31 V V_IH)

2. Compensação em firmware do índice MQ-2 (sketch/sketch.ino):
   gas_index = min(1023, (gas_raw * 132) / 100)
   (restaura escala relativa 0–1023 após divisão 5,0 V -> 2,5 V sobre ADC de 3,3 V)
```

### Esquema elétrico da montagem

![Esquema elétrico — ligação simples do buzzer](esquema_eletrico.svg)

*Figura 2 — Esquema das conexões da bancada.*

### Registro Fotográfico da Bancada Montada

![Sensores MQ-2 e HC-SR04 posicionados na bancada](evidencias/fotos_bancada/sensores_mq2_hcsr04.jpg)

![Divisores resistivos na protoboard](evidencias/fotos_bancada/protoboard_divisores_tensao.jpg)

![Alimentação 5V/GND e entrada ECHO na protoboard](evidencias/fotos_bancada/protoboard_alimentacao_echo.jpg)

![Pinagem digital no Arduino UNO Q com LED azul ativo](evidencias/fotos_bancada/unoq_pinagem_digital_led_azul.jpg)

---

## 4. Instalação, Setup e Execução

### Reprodução do ambiente a partir de uma instalação limpa

1. Preparar a UNO Q com Debian e Arduino App Lab conforme o [manual oficial](https://docs.arduino.cc/tutorials/uno-q/user-manual). Criar um aplicativo `edge-safety-copilot` no App Lab com sketch e Python, copiar `sketch/` e os quatro módulos Python e configurar a imagem/container com as dependências de `requirements.txt`. A instalação inicial pode requerer internet; a inferência e operação local não requerem nuvem.
2. No Linux da placa, instalar as ferramentas de compilação (Git, CMake, compilador C/C++ e dependências do projeto). Obter uma versão de llama.cpp compatível com Qwen3.5 e com as opções do script, seguindo [instruções de build](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md). Exemplo de build CPU:

```bash
cd /home/arduino
git clone https://github.com/ggml-org/llama.cpp.git
cd llama.cpp
git checkout e5cd6e34ba1070a3e39c49d2388d7f188ef4fe35
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release -j 4 --target llama-server
```

3. Obter o GGUF de mesmo nome no [repositório de quantização bartowski](https://huggingface.co/bartowski/Qwen_Qwen3.5-0.8B-GGUF/blob/main/Qwen_Qwen3.5-0.8B-Q4_K_M.gguf), uma fonte pública compatível com o nome documentado. Exemplo:

```bash
mkdir -p /home/arduino/models
cd /home/arduino/models
curl -fL -o Qwen_Qwen3.5-0.8B-Q4_K_M.gguf \
  https://huggingface.co/bartowski/Qwen_Qwen3.5-0.8B-GGUF/resolve/main/Qwen_Qwen3.5-0.8B-Q4_K_M.gguf
sha256sum Qwen_Qwen3.5-0.8B-Q4_K_M.gguf
```

4. Conferir a integridade do arquivo GGUF com SHA-256. No ensaio de 10/12/2026, o arquivo na placa tinha 579.615.840 bytes e SHA-256 `fb044e93939a70469c905781334f5de1e6c8b608ced6cbc8c9249bd4127d9526`; o servidor reportou `Q4_K - Medium`, 772.845.888 parâmetros e contexto de 2048 tokens. O commit instalado de llama.cpp era `e5cd6e34ba1070a3e39c49d2388d7f188ef4fe35`. A correspondência binária com a fonte pública deve ser conferida no download.
5. Iniciar com `scripts/start_llama_q4.sh` e seguir a implantação do item 4.3. Restringir as portas 5000 e 8081 à rede de bancada confiável; não expor o protótipo à internet. A API não possui autenticação de produção.


### 4.1 Firmware STM32 (`sketch/`)

1. Abrir o app `edge-safety-copilot` no **Arduino App Lab** ou utilizar `arduino-app-cli` com o perfil `arduino:zephyr:unoq` definido em `sketch/sketch.yaml` (bibliotecas `MsgPack 0.4.2`, `DebugLog 0.8.4`, `ArxContainer 0.7.0`, `ArxTypeTraits 0.3.1`).
2. Compilar e gravar `sketch/sketch.ino` no STM32U585.

### 4.2 Servidor SLM Local 4-bit (`llama-server :8081`)

Na partição Linux (Debian) do Arduino UNO Q, o modelo `Qwen_Qwen3.5-0.8B-Q4_K_M.gguf` (579,6 MB em disco (552,8 MiB)) é servido localmente via `scripts/start_llama_q4.sh` (registrado no `@reboot` do `crontab`, ou via `docs/llama-server-q4.service` em `/etc/systemd/system/`):

```bash
/home/arduino/llama.cpp/build/bin/llama-server \
  -m /home/arduino/models/Qwen_Qwen3.5-0.8B-Q4_K_M.gguf \
  --alias qwen3.5-0.8b \
  --host 0.0.0.0 --port 8081 \
  --threads 4 --parallel 1 --ctx-size 2048 \
  --jinja --reasoning off --reasoning-budget 0
```

Verificação de saúde na placa: `curl -sf http://127.0.0.1:8081/health` deve retornar `{"status":"ok"}`.

### 4.3 Aplicação Python (`hardware.py`, `inference.py`, `utils.py`, `main.py`)

**Na UNO Q (container App Lab `/home/arduino/ArduinoApps/edge-safety-copilot`):**

1. Copiar `config.yaml` para `/app/config.yaml` e `/app/python/config.yaml`.
2. Copiar `hardware.py`, `inference.py`, `utils.py` e `main.py` para `/app/python/` (sem copiar `requirements.txt`, pois o container já possui `fastapi`, `uvicorn`, `pydantic`, `pyyaml`, `requests` e `arduino.app_utils` pré-instalados e `/run.sh` tenta instalar dependências online se detectar `requirements.txt`).
3. Reiniciar o container: `docker restart edge-safety-copilot-main-1`. O dashboard web fica disponível em `http://<IP_DA_PLACA>:5000`.

**Em ambiente local / desenvolvimento / CLI (`--cli`):**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Iniciar servidor completo (ou conectar CLI ao servidor da placa):
python main.py --config config.yaml
python main.py --cli --server-url http://IP_DA_PLACA:5000
```

**Execução dos testes automatizados:**

```bash
.venv/bin/python -m pytest -v tests/test_inference_unit.py tests/test_jonny_integration_unit.py tests/test_safety.py
```

---

## 5. Documentação das APIs, Módulos e Funções

### 5.1 Contrato Bridge RPC (`sketch/sketch.ino`)

| Método RPC (`Bridge.provide`) | Parâmetros | Retorno | Comportamento |
| :--- | :--- | :--- | :--- |
| `get_telemetry` | *(nenhum)* | `String` (JSON) | Retorna `gas_raw`, `gas_index`, `distance_cm`, `echo_ok`, `led_state`, `buzzer_active`, `uptime_ms` (buffer duplo seguro para stack de 500 bytes). Após 3 timeouts seguidos do HC-SR04, publica `echo_ok=false` e `distance_cm=-1.0`. |
| `get_diag` | *(nenhum)* | `String` (JSON) | Retorna `echo_err` (`ok`/`no_rise`/`stuck_high`/`out_of_range`), `echo_idle`, `echo_pu`, `pulse_us`, `n_ok`, `n_no_rise`, `n_stuck`, `a0_raw`, `a0_mv`, `a0_spread`. |
| `set_led_state` | `String status` | `String` (`ok`/`invalid`) | Aplica estado `normal` (Azul), `warning` (Azul+Vermelho), `critical` (Vermelho) ou `off` nos LEDs externos, RGB e Matriz 8×13. |
| `set_buzzer` | `bool active` | `String` (`on`/`off`) | Liga/desliga alarme bitonal não bloqueante (`k_timer` alternando `2500 Hz` / `1667 Hz` a cada `250 ms`). |

### 5.2 Módulos Python

#### `hardware.py` (`HardwareInterface`)

- `read_sensors() -> Dict[str, Any]`: lê `get_telemetry` via `Bridge.call` (ou `bridge_http_url`), valida faixas físicas (`0..1023` para gás, `1.5..400.0 cm` para distância) e em falhas retorna payload degradado (`rpc_ok=False`) sem interromper o sistema.
- `read_diagnostics() -> Dict[str, Any]`: lê `get_diag` com tratamento de exceções.
- `set_led_state(state: str) -> bool` (alias `set_led`): envia comando validado (`normal`, `warning`, `critical`, `off`).
- `set_buzzer(active: bool) -> bool`: aciona ou silencia o buzzer passivo.

#### `inference.py` (`SLMInferenceClient`, `SafetyAssessment`, `evaluate_safety_policy`)

- `evaluate_safety_policy(telemetry, config)`: calcula política determinística (`low`/`normal`/`False`, `medium`/`warning`/`False` ou `high`/`critical`/`True`) e tags simbólicas (`gas_status`, `proximity_status`, `combined_risk`).
- `SLMInferenceClient.analyze_telemetry(telemetry, tools, operator_query="", max_retries=2) -> SafetyAssessment`:
  - Se gás ou proximidade estiverem `INDISPONIVEL`, exige estado crítico e desvia imediatamente para `_deterministic_fallback()` sem chamar o SLM.
  - Turno 0 envia telemetria + tags com `TOOL_SCHEMAS` (`set_led_state`, `set_buzzer`); Turno 1 envia respostas `role="tool"` e força `response_format={"type": "json_object"}`.
  - Valida o JSON final com Pydantic (`SafetyAssessment`), aplica **Guardrail Determinístico** caso haja divergência no Turno 0 ou Turno 1, substituindo também o parecer divergente por texto determinístico, e preenche `self.last_metrics` (latência, tokens, prefill/gen tok/s, override, fallback).
  - Dentro do Docker (`/.dockerenv`), prioriza `http://msgpack-rpc-router:8081/v1` antes de `127.0.0.1:8081/v1`.

#### `utils.py` (`load_config`, `collect_system_resources`, `DataLogger`)

- `load_config(path)`: localiza e carrega `config.yaml` mesmo quando executado de subdiretórios.
- `collect_system_resources()`: lê `/proc/meminfo`, `/proc/loadavg` e `/sys/class/thermal/thermal_zone*/temp` (`ram_used_mb`, `ram_total_mb`, `ram_pct`, `cpu_load_1m`, `soc_temp_c`).
- `DataLogger`: persiste de forma *thread-safe* e atômica `data/sensor_log.csv`, `data/command_history.json` (até 500 comandos) e `data/performance_metrics.json`.

#### `main.py` (`EdgeSafetyOrchestrator`, `create_app`, `run_cli`)

- `EdgeSafetyOrchestrator`: coordena o **loop rápido reativo (`0,25 s`)** (reflexo imediato com filtragem de eco no firmware e 3 faixas: `>= 30 cm` Azul, `15 ≤ d < 30 cm` Azul+Vermelho, `< 15 cm` Vermelho + Buzzer) e o **worker assíncrono do SLM** (disparado no boot, em mudanças de regime ou a cada `90 s`), sem permitir pausa pela API. Apenas o loop rápido escreve nos atuadores; Function Calling é consultivo. Telemetria inválida exige estado crítico e buzzer ligado, quando a comunicação com MCU permite.
- Endpoints REST (`0.0.0.0:5000`):
  - `GET /`: Dashboard Web HTML escuro com atualização a cada `1 s`, barra de progresso durante inferência SLM, pergunta do operador com resposta separada do parecer automático, indicação de espera/fallback e histórico de comandos.
  - `GET /api/status`: Snapshot completo (telemetria, tags, diagnóstico, estado do SLM, último `SafetyAssessment`, métricas acumuladas, recursos e comandos).
  - `GET /api/telemetry` e `GET /api/diag`: Proxies diretos de telemetria e diagnóstico do STM32.
  - `POST /api/ask`: Recebe `{"query": "..."}` e executa inferência contextual do SLM sobre a bancada atual.
  - `POST /api/evaluate`: Executa avaliação sob demanda ou com `telemetry_override` para simulação sem atuação física. O retorno identifica `evaluation_mode` e `physical_actuation=false`; avaliações simuladas não substituem o parecer da bancada.
  - `POST /api/led/{state}`, `POST /api/buzzer/{mode}`, `POST /api/reactive/{mode}`: Comandos manuais e pausa do modo reativo retornam HTTP 409; `reactive/on` confirma modo ativo. `hold_sec` é aceito apenas por compatibilidade e não suspende a proteção.

---

## 6. Parâmetros de Configuração (`config.yaml`)

```yaml
slm:
  base_url: "http://127.0.0.1:8081/v1"
  model_alias: "qwen3.5-0.8b"
  temperature: 0.1
  max_tokens: 160
  timeout_sec: 150  # por chamada HTTP, incluindo prefill no início a frio

hardware:
  poll_interval_sec: 2.0
  gas_sensor:
    type: "MQ-2"
    warning_threshold: 300
    critical_threshold: 600
  proximity_sensor:
    type: "HC-SR04"
    danger_distance_cm: 30.0
    critical_distance_cm: 15.0

logging:
  csv_path: "data/sensor_log.csv"
  commands_path: "data/command_history.json"
  metrics_path: "data/performance_metrics.json"

web:
  host: "0.0.0.0"
  port: 5000
```

| Seção / Chave | Valor Padrão | Descrição |
| :--- | :--- | :--- |
| `slm.base_url` | `http://127.0.0.1:8081/v1` | Endpoint HTTP compatível com a API de chat completions do `llama-server` Q4 (resolvido para `msgpack-rpc-router` dentro do Docker). |
| `slm.model_alias` | `qwen3.5-0.8b` | Alias do modelo carregado no `llama-server`. |
| `slm.temperature` | `0.1` | Baixa aleatoriedade para consistência em *Function Calling* e JSON. |
| `slm.max_tokens` | `160` | Limite de tokens por turno, evitando respostas longas no ARM Cortex-A53. |
| `slm.timeout_sec` | `150` | Timeout HTTP por turno (inclui folga para prefill a frio). |
| `hardware.poll_interval_sec` | `2.0` | Intervalo de gravação periódica da telemetria no CSV (`sensor_log.csv`). |
| `hardware.gas_sensor.warning_threshold` | `300` | Limiar de índice relativo MQ-2 (`0–1023`) para estado `ELEVADO` / `warning`. |
| `hardware.gas_sensor.critical_threshold` | `600` | Limiar de índice relativo MQ-2 (`0–1023`) para estado `CRITICO` / `critical` + buzzer. |
| `hardware.proximity_sensor.danger_distance_cm` | `30.0` | Distância abaixo da qual o HC-SR04 sinaliza `ZONA_DE_PERIGO` (`warning`: LED Azul+Vermelho). |
| `hardware.proximity_sensor.critical_distance_cm` | `15.0` | Distância abaixo da qual o HC-SR04 sinaliza `CRITICA` (`critical`: apenas LED Vermelho + Buzzer). |
| `logging.*` | `data/*` | Caminhos dos arquivos CSV/JSON gerados continuamente pelo `DataLogger`. |
| `web.host` / `web.port` | `0.0.0.0` / `5000` | Interface e porta TCP do servidor FastAPI e dashboard web. |


## 7. Limites operacionais

O intervalo de 250 ms é nominal e está sujeito ao escalonamento Linux, RPC e persistência. Se o RPC ou o MPU falhar, a aplicação pode não conseguir comandar o MCU. O sistema é um protótipo acadêmico, sem certificação industrial ou calibração em ppm. Os resultados das ferramentas são propostas; a confirmação da atuação física depende da observação dos atuadores. Os registros da validação estão em `docs/evidencias/validacao_final/`.
