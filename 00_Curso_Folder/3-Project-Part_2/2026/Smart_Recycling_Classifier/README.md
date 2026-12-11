> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 2**
>
> - **Autor:** Lucas Fioravante Ferreira (projeto individual)
> - **Professor:** Marcelo José Rovai
> - **Vídeo:** _não entregue_
> - **Relatório:** [Report/Smart_Recycling_Classifier_Report.pdf](Report/Smart_Recycling_Classifier_Report.pdf)
> - **Repositório original do aluno:** https://github.com/lfioravante/IESTI05_Project_Part2
> - **Código:** pasta [Code/](Code/). Os comandos e caminhos abaixo são relativos a ela. O serviço systemd do llama-server está descrito na seção 7.3 abaixo.

---

# Smart Recycling Classifier — Edge Multimodal VLM (Arduino UNO Q)

Sistema embarcado de classificação multimodal de resíduos desenvolvido para o **2º Trabalho da disciplina IESTI05 (2026) — Edge ML Computer Vision Project Assignment** (Universidade Federal de Itajubá — UNIFEI).

- **Autor:** Lucas Fioravante Ferreira (2021005441)
- **Docente:** Prof. Marcelo José Rovai
- **Plataforma:** Arduino UNO Q (4 GB RAM) — Arquitetura *Dual-Brain* (MPU Qualcomm QRB2210 + MCU STM32U585)
- **Inferência:** 100% local (*offline*), sem dependência de APIs em nuvem

---

## 1. Visão Geral e Arquitetura *Dual-Brain*

O projeto substitui o classificador convolucional de função fixa da Parte 1 (`MobileNetV2 INT8` no Raspberry Pi Zero 2W) por um modelo generativo multimodal compacto (**Qwen3.5-0.8B**, formato GGUF) executado localmente via `llama.cpp`, combinando compreensão visual, saída estruturada em JSON, validação determinística de contaminação e atuação física em tempo real.

```text
+-------------------------------------------------------+       Bridge RPC        +-----------------------------------+
| MPU · Qualcomm QRB2210 (Cortex-A53 @ 2.0 GHz · Linux) | <=====================> | MCU · STM32U585 (M33 · Zephyr)    |
|                                                       |  sync_state (a cada 1s) |                                   |
|  [Brick: mouse_reader] ---> (TCP 9100: dx, dy)        |                         |  [Potenciômetro 5kΩ em A0]        |
|           |                                           |  ---> sensibilidade (%) |   └─ EMA + banda morta + debounce |
|           v                                           |                         |                                   |
|  [Câmera USB UVC /dev/video2] (640x480 -> 224x168)    |  <--- código de estado  |  [Matriz de LEDs 8x13]            |
|           |                                           |       (0.0 a 9.0 / -1)  |   └─ Ícones de classe / barra     |
|           v                                           |                         |                                   |
|  [llama-server :8081] Qwen3.5-0.8B Q8_0 + mmproj Q8_0 |                         |  [Segundo Atuador (D3)]           |
|           |                                           |                         |   └─ Buzzer / LED de status       |
|           v                                           |                         +-----------------------------------+
|  [classifier.py] Parse JSON + Regra de Contaminação   |
|           |                                           |
|           +---> [AppState + data/recycling_log.csv]   |
|           +---> [Painel Web Flask :7000]              |
+-------------------------------------------------------+
```

### Divisão de Responsabilidades

| Núcleo | Plataforma | Responsabilidades |
| :--- | :--- | :--- |
| **MPU** | Qualcomm QRB2210 (Debian Linux) | Captura da câmera USB UVC (`640×480`, redimensionada para `224×168`), requisições HTTP ao `llama-server` (porta `8081`), leitura de eventos do sensor óptico via Custom Brick (TCP `9100`), validação do JSON, regra determinística de contaminação, persistência em CSV e painel web Flask (porta `7000`). |
| **MCU** | STM32U585 (Zephyr RTOS) | Amostragem analógica do potenciômetro em `A0` com filtro exponencial (EMA), banda morta e *debounce*; exibição de ícones e barra de sensibilidade na matriz de LEDs `8×13`; acionamento do atuador auxiliar; sincronização via `Bridge.call("sync_state", ...)` a cada `1 s`. |

---

## 2. Especificações de Hardware e Pinagem

| Componente | Função | Conexão / Interface | Controlado por |
| :--- | :--- | :--- | :--- |
| **Arduino UNO Q (4 GB)** | Processamento heterogêneo MPU + MCU | Alimentação USB-C 5 V | MPU / MCU |
| **Hub USB-C** | Expansão de periféricos USB | Porta USB-C da placa | MPU |
| **Câmera USB UVC** | Captura de quadros do resíduo | Hub USB-C (`/dev/video2`, `640×480`) | MPU |
| **Mouse óptico USB** | Sensor de movimento (disparo automático) | Hub USB-C (`/dev/input/by-id/*-event-mouse`) | MPU (via Custom Brick) |
| **Potenciômetro `5 kΩ` + Resistor `10 kΩ`** | Ajuste analógico de sensibilidade (divisor de tensão) | `3,3 V` → Potenciômetro → `A0` → `10 kΩ` → `GND` | MCU |
| **Matriz de LEDs `8×13`** | Atuador visual principal (ícones e estado) | Integrada à placa | MCU |
| **Buzzer / LED de status** | Segundo atuador (sinalização de veredito) | Pino digital `D3` e `GND` | MCU |

### Detalhes do Divisor de Tensão (`A0`)

A configuração em divisor de tensão mantém a excursão de sinal dentro do limite lógico de `3,3 V` da MCU STM32U585:

$$V_{A0} = 3{,}3 \times \frac{10}{10 + R_{\text{pot}}} \in [2{,}20\text{ V},\ 3{,}30\text{ V}]$$

No conversor A/D de 14 bits da MCU, essa faixa corresponde aos valores brutos **`10922` a `16383`**, convertidos para o percentual de sensibilidade (`0%` a `100%`) e mapeados para o atraso de estabilização entre `0,10 s` e `1,00 s`.

---

## 3. Estrutura do Projeto

```text
smart_recycling_classifier/
├── app.yaml                        # Manifesto do Arduino App Lab (porta 7000 e brick mouse_sensor)
├── bricks/
│   └── mouse_sensor/               # Custom Brick (contêiner auxiliar com cgroup c 13:* r para /dev/input)
├── sketch/
│   ├── sketch.ino                  # Firmware Zephyr RTOS (ADC A0, filtro EMA, matriz 8x13 e Bridge RPC)
│   └── sketch.yaml                 # Dependências MCU: Arduino_LED_Matrix (0.1.3) e Arduino_RouterBridge (0.4.4)
├── python/
│   ├── main.py                     # Ponto de entrada, registro RPC e inicialização dos serviços
│   ├── config.py                   # Parâmetros de rede, resolução VLM (224x168), timeouts e SYSTEM_PROMPT
│   ├── classifier.py               # Cliente HTTP llama-server, parser JSON, consistência léxica e regra de rejeito
│   ├── camera.py                   # Captura contínua OpenCV (/dev/video2) e codificação JPEG Base64
│   ├── mouse_sensor.py             # Cliente TCP (porta 9100) do Custom Brick e detecção de janela de movimento
│   ├── state.py                    # Gerenciador thread-safe (AppState) e persistência em CSV
│   ├── metrics.py                  # Extração de timings do llama.cpp, temperatura da CPU e uso de RAM
│   └── web.py                      # API REST (/health, /api/status, /api/classify) e painel web Flask (:7000)
├── tests/
│   ├── benchmark.py                # Suíte automatizada de benchmark (latência, tok/s, RAM, temperatura e acurácia)
│   └── images/                     # Conjunto de validação (14 imagens em 7 classes: glass, idle, metal, organic, paper, plastic, reject)
└── data/
    ├── recycling_log.csv           # Histórico operacional de classificações
    └── benchmark_results.csv       # Métricas detalhadas da última execução de benchmark
```

---

## 4. Protocolo Bridge RPC e Códigos de Estado

A MCU invoca periodicamente `Bridge.call("sync_state", float state_code, int sensitivity_pct)` a cada `1 s`, enviando a leitura filtrada do potenciômetro e recebendo o código numérico de estado da MPU:

| Código | Estado / Classe | Padrão na Matriz `8×13` | Reciclável | Descrição |
| :---: | :--- | :---: | :---: | :--- |
| `0.0` | `idle` (Aguardando) | Moldura / barra | Não | Nenhuma ação pendente ou fundo/mão ignorados |
| `1.0` | `plastic` (Plástico) | `PL` | Sim | Embalagens PET, copos e plásticos limpos |
| `2.0` | `paper` (Papel) | `PA` | Sim | Papel, papelão e caixas limpas |
| `3.0` | `glass` (Vidro) | `VD` | Sim | Garrafas, potes e frascos de vidro |
| `4.0` | `metal` (Metal) | `MT` | Sim | Latas de alumínio, aço e folhas metálicas |
| `5.0` | `organic` (Orgânico) | `OR` | Não | Restos de alimentos, cascas e folhas |
| `6.0` | `reject` (Rejeito) | `X` | Não | Material contaminado, sujo, engordurado ou não reciclável |
| `9.0` | `thinking` (Processando) | `...` | — | Inferência em andamento no `llama-server` |
| `-1.0` | `error` / `invalid` | `?` | Não | Falha de câmera, servidor indisponível ou saída inválida |

---

## 5. Engenharia de Prompt, Saída Estruturada e Regra Determinística

Para atender aos requisitos de **entrada multimodal** e **saída estruturada**, a requisição enviada ao `llama-server` (`/v1/chat/completions`) utiliza `response_format: {"type": "json_object"}`, `temperature: 0.0`, `cache_prompt: True` e `max_tokens: 64`.

### Prompt de Sistema (`python/config.py`)

```text
You are a recycling inspector. Ignore human hands, fingers, or background. Identify only the main waste object and classify it into one category: plastic, paper, glass, metal, organic, reject, or none (if no waste is visible). Dirty or greasy paper/packaging is always reject. Reply ONLY with valid JSON. Example: {"item":"soda can","category":"metal","recyclable":true,"reason":"clean aluminum can"}.
```

### Camadas de Validação (`python/classifier.py`)

1. **Extração e Contingência JSON:** leitura direta via `json.loads()` com recuperação por expressão regular (`\{.*?\}`) e inferência léxica caso o modelo emita texto adicional; em falha irrecuperável, retorna estado de contingência (`-1.0` / `invalid`) sem interromper o serviço.
2. **Filtro de Partes Humanas e Fundo Vazio (`HUMAN_ONLY_TERMS` e `IDLE_BACKGROUND_TERMS`):** respostas que descrevem apenas mãos, dedos, mesa ou fundo sem objeto de resíduo são convertidas para `idle` (`0.0`).
3. **Consistência Objeto $\rightarrow$ Categoria:** termos inequívocos identificados no campo `item` (ex.: `soda can`, `aluminum`, `glass bottle`, `cardboard`) corrigem eventuais divergências no rótulo `category`.
4. **Regra Determinística de Contaminação (`CONTAMINATION_TERMS`):** qualquer menção a gordura, óleo, sujeira, restos de comida, guardanapo ou fralda (`greasy`, `oily`, `dirty`, `soiled`, `napkin`, etc.) força a classificação final para `reject` (`6.0`) com `recyclable = False`.

---

## 6. Otimizações Aplicadas no Hardware Alvo

- **Quantização de Pesos:** modelo `qwen3.5-0.8b-q8_0.gguf` (`833,6 MB`) e projetor multimodal `mmproj-0.8b-q8_0.gguf` (`109,0 MB`), totalizando `942,6 MB` (abaixo do limite de `1,5 GB`).
- **Compressão de Entrada Visual:** quadros redimensionados para `224×168` pixels (múltiplos exatos de `28`, gerando `8×6 = 48` *tokens* visuais em JPEG `70%`).
- **Compilação Nativa ARM64:** `llama.cpp` compilado com Ninja, `GGML_NATIVE=ON`, `GGML_CPU_KLEIDIAI=ON`, `GGML_OPENMP=ON` e `GGML_LTO=ON`.
- **Escalonamento e Contexto do Servidor:** janela reduzida para `-c 2048`, `-t 3` *threads* de geração (reservando 1 núcleo Cortex-A53 para captura de vídeo, Flask e contêineres Docker), `-tb 4` para *batch*, `--poll 100`, `--reasoning off --reasoning-budget 0`, prioridade `Nice=-5` e governador de CPU fixado em `performance`.

---

## 7. Instalação, Configuração e Execução

### 7.1. Preparação da CPU e Compilação do `llama.cpp`

```bash
for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
  echo performance | sudo tee "$cpu" >/dev/null
done

cd ~/llama.cpp
cmake -S . -B build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DGGML_NATIVE=ON \
  -DGGML_CPU_KLEIDIAI=ON \
  -DGGML_OPENMP=ON \
  -DGGML_LTO=ON \
  -DGGML_OPENCL=OFF \
  -DGGML_VULKAN=OFF

cmake --build build --parallel 2
```

### 7.2. Quantização do Projetor Visual (`mmproj`)

```bash
~/llama.cpp/build/bin/llama-quantize \
  /home/arduino/workspace/models/mmproj-0.8b-f16.gguf \
  /home/arduino/workspace/models/mmproj-0.8b-q8_0.gguf \
  Q8_0
```

### 7.3. Serviço `systemd` (`/etc/systemd/system/llama-server.service`)

```ini
[Unit]
Description=llama.cpp Optimized Multimodal HTTP server
After=network.target

[Service]
Type=simple
User=arduino
ExecStart=/home/arduino/llama.cpp/build/bin/llama-server \
  -m /home/arduino/workspace/models/qwen3.5-0.8b-q8_0.gguf \
  --mmproj /home/arduino/workspace/models/mmproj-0.8b-q8_0.gguf \
  --host 0.0.0.0 --port 8081 \
  -c 2048 -t 3 -tb 4 -np 1 \
  -b 512 -ub 256 \
  --poll 100 \
  --reasoning off --reasoning-budget 0 \
  --alias qwen3.5-0.8b
Restart=on-failure
RestartSec=10
Nice=-5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now llama-server
```

### 7.4. Inicialização da Aplicação e Execução do Benchmark

```bash
cd ~/ArduinoApps/smart_recycling_classifier
arduino-app-cli app start . --verbose

# Aguardar inicialização do servidor Flask na porta 7000 e executar o benchmark
docker exec smart_recycling_classifier-main-1 \
  /app/.cache/.venv/bin/python /app/tests/benchmark.py --warmup 1
```

---

## 8. Resultados Experimentais e Benchmarks

### 8.1. Evolução das Otimizações no Arduino UNO Q (14 imagens)

| Configuração | Tamanho (MB) | *Prefill* ($\text{tok/s}$) | Geração ($\text{tok/s}$) | Latência SLM (s) | Latência P95 (s) | RAM (%) | Temp. Máx. ($^{\circ}\text{C}$) | Acurácia |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Inicial (`Q4_K_M` + `mmproj F16`, sem ajuste) | `542,0 + 205,0` | `4,33` | `1,11` | `42,89` | `48,07` | `32,2` | `55,0` | `71,43%` (`10/14`) |
| `Q4_K_M` + `mmproj F16` (`-t 3 -tb 4`, `--poll 100`) | `542,0 + 205,0` | `4,31` | `3,55` | `27,28` | `33,80` | `31,4` | `48,7` | `71,43%` (`10/14`) |
| `Q8_0` + `mmproj F16` (`-t 3 -tb 4`, prompt sem *placeholders*) | `833,6 + 205,0` | `4,36` | `4,34` | `23,75` | `26,79` | `30,2` | `51,2` | `71,43%` (`10/14`) |
| **Compilação Ninja/KleidiAI/LTO + `Q8_0` + `mmproj Q8_0`** | **`833,6 + 109,0`** | **`5,41`** | **`3,58`** | **`21,22`** | **`24,06`** | **`28,6`** | **`48,7`** | **`78,57%` (`11/14`)** |

- **Acurácia por domínio:** `100%` (`10/10`) nas cinco classes de resíduos recicláveis e orgânicos (`glass`, `metal`, `organic`, `paper` e `plastic`) e `91,67%` (`11/12`) considerando todos os cenários com resíduos presentes.
- **Perfil computacional:** aproximadamente `73%` da latência concentra-se na codificação visual (`mmproj`) e *prefill* do *prompt* na CPU Cortex-A53 (sem NPU dedicada), enquanto `27%` corresponde à geração autoregressiva dos *tokens* JSON.

### 8.2. Comparação entre Parte 1 e Parte 2

| Métrica | Parte 1 (`MobileNetV2 INT8`, Pi Zero 2W) | Parte 2 (`Qwen3.5-0.8B Q8_0`, Arduino UNO Q) |
| :--- | :--- | :--- |
| **Tamanho do modelo** | `2,61 MB` | `833,6 MB` (`Q8_0`) + `109,0 MB` (`mmproj Q8_0`) |
| **Acurácia no teste** | `91,70%` (TrashNet, 6 classes fixas) | `78,57%` geral (`100%` nas classes recicláveis/orgânicas) |
| **Latência por inferência** | `~170 ms` | `21,71 s` ponta a ponta (`21,22 s` SLM; mediana `21,80 s`) |
| **Regime de operação** | Contínuo (`4–5 FPS`) | Orientado a eventos (sensor óptico ou painel web) |
| **Consumo de recursos** | `24%–30%` CPU / `50–55 °C` | `28,6%` RAM (`~1,14 GB` de `4 GB`) / `47,6 °C` média |
| **Detecção de contaminação** | Não | Sim (regra determinística para rejeito) |
| **Atuação física integrada** | Não | Sim (MCU STM32U585 via Bridge RPC) |
| **Extensão de categorias** | Exige novo treinamento | Alteração de *prompt* e regras léxicas |

---

## 9. Tolerância a Falhas e Contingência

- **`llama-server` indisponível ou *timeout* (`180 s`):** captura exceção HTTP, libera o *mutex* de inferência (`_inference_lock`), sinaliza código `-1.0` (`?` na matriz de LEDs) e permite reinício automático pelo `systemd` (`RestartSec=10`).
- **Câmera ou mouse desconectados:** registra `camera_error` (`-1.0`) sem travar o loop principal; na desconexão do sensor óptico (`TCP 9100`), o sistema suspende disparos automáticos mantendo o acionamento manual via interface web (`http://<IP-DA-PLACA>:7000`).
- **Reinício da placa:** tanto o serviço `llama-server.service` quanto a aplicação do Arduino App Lab iniciam automaticamente no carregamento do sistema operacional.

