> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 2**
>
> - **Autor:** Júlio López de Azevedo (projeto individual)
> - **Professor:** Marcelo José Rovai
> - **Vídeo (demonstração):** https://youtu.be/FPcrj785vQo
> - **Relatório com especificações técnicas:** [Report/Beer_Crate_Counter_Report.pdf](Report/Beer_Crate_Counter_Report.pdf)
> - **Projeto público no Edge Impulse:** https://studio.edgeimpulse.com/public/1179857/live
> - **Modelo treinado (.eim para Linux aarch64):** pasta [Model/](Model/)
> - **Código:** pasta [Code/](Code/). Os comandos abaixo devem ser executados a partir dela.

---

# Beer Crate Counter (UNO Q + Edge Impulse + SLM Local)

Sistema embarcado para contagem e monitoramento de garrafas em caixas 4x3 (12 posições) rodando na Arduino UNO Q. O projeto combina visão computacional local (YOLO-Pro Nano INT8), sensoriamento ambiental (DHT22), feedback físico (matriz de LED 8x13 e LEDs de status), dashboard web em Flask e análise sob demanda com SLM local (Qwen3.5-0.8B via llama-server).

## Arquitetura do Sistema

- Visão Computacional (Brick `arduino:video_object_detection`): executa o modelo customizado `beer_crate_counter.eim` (Edge Impulse, YOLO-Pro Nano, INT8, entrada 320x320) com as classes exatas `Crate` e `Beer`.
- Backend Python (`python/main.py`, `utils.py`, `inference.py`):
  - Filtra detecções com limiares calibrados para INT8 (`crate_confidence: 0.45`, `bottle_confidence: 0.40`).
  - Mapeia as garrafas dentro da caixa para uma grade 3x4 e converte em máscara de 12 bits (`bit r*4 + c`).
  - Estabiliza a leitura por 3 frames consecutivos antes de atualizar o microcontrolador.
  - Expõe dashboard e API JSON via Flask na porta `5000`.
- Microcontrolador STM32U585 (`sketch/sketch.ino`):
  - Desenha a grade 4x3 e as garrafas (blocos 2x2) na matriz de LED 8x13 integrada.
  - Exibe animação na coluna 12 enquanto o SLM está processando (`thinking`).
  - Controla os LEDs de status e faz leitura não-bloqueante do DHT22 e do botão físico.
- SLM Local (`services/llama-server.service`): roda Qwen3.5-0.8B no host Linux da UNO Q (`0.0.0.0:8081`), acessível de dentro do container Docker pelo gateway `172.17.0.1:8081`.

## Pinagem (Arduino UNO Q)

- `D2`: Sensor DHT22 (temperatura e umidade, leitura a cada 2,5 s).
- `D3`: Botão físico para disparar análise do SLM (`INPUT_PULLUP`, aciona em `LOW`).
- `D9`: LED Vermelho — caixa cheia (12/12) ou sem caixa detectada (`led_mode = 2`).
- `D10`: LED Amarelo — meia caixa (6/12) (`led_mode = 1`).
- `D11`: LED Verde — espaço disponível (0..5 ou 7..11) (`led_mode = 0`).
- Matriz de LED 8x13 (integrada): colunas 0..10 exibem a grade 4x3; coluna 12 exibe o indicador `thinking`.

## Estrutura do Projeto

```text
~/ArduinoApps/beer-crate-slm/
├── app.yaml                     # Manifesto do App Lab (porta 5000 + brick com modelo customizado)
├── config.yaml                  # Rótulos Crate/Beer, limiares INT8, regras e config do SLM
├── python/
│   ├── main.py                  # Orquestração: visão, Bridge RPC, thread de polling e Flask
│   ├── utils.py                 # Parser de detecções, grade 3x4, máscara 12 bits e estabilizador
│   ├── inference.py             # Cliente HTTP + Pydantic para o llama-server (Qwen3.5-0.8B)
│   └── requirements.txt         # flask, requests, pyyaml, pydantic
├── services/
│   └── llama-server.service     # Serviço systemd do Qwen3.5-0.8B (--host 0.0.0.0 --port 8081)
└── sketch/
    ├── sketch.ino               # Firmware STM32U585 (DHT22, botão, LEDs, matriz 8x13 e Bridge)
    └── sketch.yaml              # Configuração de placa e bibliotecas do sketch
```

## Instalação do Modelo Customizado (.eim)

1. Copiar o binário `.eim` para a pasta de modelos dos Bricks e aplicar permissão de execução:

```bash
mkdir -p ~/.arduino-bricks/ei-models
chmod +x ~/.arduino-bricks/ei-models/beer_crate_counter.eim
~/.arduino-bricks/ei-models/beer_crate_counter.eim --print-info
```

Confirme na saída JSON a entrada `320x320` e os rótulos `["Beer", "Crate"]`.

2. Registrar o manifesto `model.yaml`:

```bash
mkdir -p ~/.arduino-bricks/models/custom-ei/ei-beer-crate-counter
cat << 'EOF' > ~/.arduino-bricks/models/custom-ei/ei-beer-crate-counter/model.yaml
id: "ei-beer-crate-counter"
name: "Beer Crate - Counter"
runner: "brick"
description: "YOLO-Pro Nano INT8 para contagem em caixa 4x3"
bricks:
  - id: "arduino:video_object_detection"
    model_configuration:
      EI_V_OBJ_DETECTION_MODEL: "/home/arduino/.arduino-bricks/ei-models/beer_crate_counter.eim"
EOF
```

## Execução e Validação

1. Confirmar que o `llama-server` está ativo na porta `8081`:

```bash
systemctl is-active llama-server.service
```

2. Iniciar o aplicativo na Arduino UNO Q:

```bash
cd ~/ArduinoApps/beer-crate-slm
arduino-app-cli app start .
```

3. Verificar se o container de visão carregou o modelo customizado:

```bash
OBJ_CONTAINER=$(docker ps --format "{{.Names}}" | grep -i object | head -n 1)
docker inspect "$OBJ_CONTAINER" | grep -i EI_V_OBJ_DETECTION_MODEL
```

A saída deve apontar para `/home/arduino/.arduino-bricks/ei-models/beer_crate_counter.eim`.

4. Acompanhar os logs do Python em tempo real:

```bash
APP_CONTAINER=$(docker ps --format "{{.Names}}" | grep -i beer-crate | head -n 1)
docker logs -f "$APP_CONTAINER"
```

## Interface Web e API (Porta 5000)

Acesse pelo navegador em `http://<IP_DA_UNO_Q>:5000`.

- `GET /`: dashboard ao vivo com contagem, mapa 4x3, temperatura/umidade do DHT22 e botão para consultar o SLM.
- `GET /api/state`: retorna o estado atual em JSON (`crate_detected`, `bottle_count`, `status`, `led_mode`, `crate_mask`, `grid`, `temperature_c`, `humidity_pct`, `llm_summary`).
- `POST /api/analyze`: dispara análise no Qwen3.5-0.8B (aceita `{"question": "..."}` opcional no corpo JSON).

## Métodos Bridge RPC (sketch.ino <-> main.py)

- `read_dht22()` (MPU -> MCU): retorna `"temp,umidade"` ou `"ERR"`.
- `set_crate_state(mask, led_mode)` (MPU -> MCU): atualiza a máscara de 12 bits (`0..4095`) na matriz e o LED (`0` = Verde, `1` = Amarelo, `2` = Vermelho).
- `set_thinking(active)` (MPU -> MCU): liga/desliga a animação na coluna 12 da matriz durante a inferência do SLM.
- `consume_button()` (MPU -> MCU): retorna `true` uma única vez quando o botão do pino `D3` é pressionado.