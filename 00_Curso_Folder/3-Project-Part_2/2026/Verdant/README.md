> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 2**
>
> - **Autora:** Melissa Silvano Pereira
> - **Professor:** Marcelo José Rovai
> - **Vídeo (demonstração, sem áudio):** https://youtu.be/id1gvnt9P9Y
> - **Relatório e especificações técnicas:** [Report/Verdant_Report.pdf](Report/Verdant_Report.pdf)
> - **Código:** pasta [Code/](Code/). Os comandos e caminhos abaixo são relativos a ela.

---

# Verdant — Assistente de Estufa Inteligente com SLM no Arduino UNO Q

Projeto final da disciplina **IESTI05 — Edge AI Engineering** (Parte 2: *GenAI at the Edge*), UNIFEI.

Um sistema de malha fechada que mede o clima de uma estufa no microcontrolador, decide
irrigação/ventilação/iluminação com um Small Language Model rodando **localmente** no
Arduino UNO Q, e mantém o controle funcionando mesmo quando o modelo falha.

> **Tudo roda no dispositivo.** Nenhuma API de nuvem é usada: a inferência acontece no MPU
> do UNO Q, com o `llama-server` servindo um Qwen3.5-0.8B quantizado.

---

## Sumário

1. [A ideia em uma página](#1-a-ideia-em-uma-página)
2. [Hardware necessário](#2-hardware-necessário)
3. [Arquitetura](#3-arquitetura)
4. [Instalação](#4-instalação)
5. [Uso](#5-uso)
6. [Estrutura do repositório](#6-estrutura-do-repositório)
7. [Configuração](#7-configuração)
8. [Protocolo entre MPU e MCU](#8-protocolo-entre-mpu-e-mcu)
9. [Testes](#9-testes)
10. [Solução de problemas](#10-solução-de-problemas)
11. [Limitações conhecidas](#11-limitações-conhecidas)
12. [Créditos e uso de IA](#12-créditos-e-uso-de-ia)

---

## 1. A ideia em uma página

Estufas pequenas sofrem com um problema de projeto: os controladores comerciais usam
limiares fixos e não explicam nada. Uma pessoa que cultiva tomate, manjericão e alface na
mesma estufa precisa de decisões diferentes para cada cultura, e precisa entender *por que*
a bomba ligou às 14h.

O **Verdant** resolve isso com três camadas:

| Camada | Onde roda | O que faz |
|---|---|---|
| **Sensoriamento e atuação** | MCU (STM32U585) | Lê AHT20 + BMP280 a cada 2 s, aciona LEDs (bomba/ventoinha/luz simuladas) e a matriz 8×13, aplica a política de segurança local |
| **Decisão com SLM** | MPU (QRB2210, Debian) | A cada 60 s (ou sob demanda) monta um prompt curto, consulta o Qwen3.5-0.8B, valida o JSON, aplica limites e envia o comando ao MCU |
| **Explicação e conversa** | MPU | Dashboard web com leituras, decisões, métricas; chat com RAG sobre fichas de manejo e function calling |
| **Visão (opcional)** | MPU | Sob demanda, uma webcam + um segundo modelo multimodal descrevem a planta em linguagem natural |

**O diferencial é o que acontece quando o modelo erra.** Toda decisão passa por
`policy.sanitize()` (limites físicos, orçamento de água, inibição sob falha de sensor),
e se o modelo estiver lento, fora do ar ou devolvendo JSON inválido, uma política
determinística com histerese assume em menos de um ciclo. O MCU, por sua vez, nunca
depende do MPU: se ficar 30 s sem comando, ele mesmo aplica os limiares locais.

### Escopo: núcleo e extensões

O projeto tem um núcleo pequeno — sensores → VPD → decisão validada → fallback — e extensões
construídas depois que o núcleo estava testado (RAG, function calling, dashboard, visão opcional).
A separação, com as linhas de cada módulo e o que foi deliberadamente deixado de fora, está em
[docs/ESCOPO.md](Code/docs/ESCOPO.md). Para o perfil mínimo basta `rag.enabled: false` no `config.yaml`:
o laço de controle não depende disso.

### Perfis de execução

Só existem dois, e a diferença é a linha de comando:

| Perfil | Entrypoint | Manifesto | O que roda |
|---|---|---|---|
| **padrão (entregue)** | `python/main_simples.py` | `app.yaml` | sensores → VPD → decisão validada → limites → atuador → CSV |
| estendido | `python/main.py` | `app_full.yaml` | tudo acima + dashboard HTTP, RAG no chat, function calling, visão opcional |

```bash
# perfil padrão (o que roda no vídeo)
cp python/main_simples.py python/main.py
cp app.yaml app.yaml            # nada a fazer: é o padrão

# perfil estendido
cp python/main.py python/main_full.py.bak && cp app_full.yaml app.yaml
```

O endpoint do `llama-server` é **descoberto em tempo de execução**
(`LlamaClient.ensure_reachable`): o App Lab roda o Python dentro de um container,
então `127.0.0.1` ali é o container, não o host. O cliente tenta o endereço do
`config.yaml`, depois `172.17.0.1`, `172.19.0.1` e `host.docker.internal`, e fixa
o primeiro que responder — sem edição manual.

### Métricas de clima usadas

O sistema não decide por temperatura e umidade isoladas, mas por **VPD** (déficit de
pressão de vapor), que combina as duas e descreve a demanda hídrica real da planta:

```
es  = 0.6108 * exp(17.27 * T / (T + 237.3))   [kPa]   (Magnus-Tetens, FAO-56)
ea  = es * UR / 100
VPD = es - ea
```

Bandas alvo por cultura (em `config.yaml`):

| Cultura | VPD (kPa) | Temperatura (°C) | Umidade (%) |
|---|---|---|---|
| Tomate | 0,5 – 1,2 | 18 – 27 | 60 – 75 |
| Manjericão | 0,4 – 0,9 | 20 – 28 | 55 – 70 |
| Alface | 0,3 – 0,8 | 15 – 22 | 60 – 80 |

---

## 2. Hardware necessário

### Obrigatório

| Item | Qtd | Função | Conexão |
|---|---|---|---|
| Arduino UNO Q **4 GB** | 1 | MPU + MCU | — |
| Módulo AHT20 + BMP280 (I2C) | 1 | Temperatura, umidade (AHT20) e pressão (BMP280) | A4 (SDA), A5 (SCL), 3V3, GND |
| LED verde | 1 | Bomba de irrigação (simulada) | D5 + resistor 220 Ω |
| LED âmbar | 1 | Ventoinha (simulada) | D6 + resistor 220 Ω |
| LED azul | 1 | Luz de cultivo (simulada) | D9 + resistor 220 Ω |
| Push button | 1 | Pedido de conselho / modo local | D4 para GND (pull-up interno) |
| Protoboard e jumpers | — | — | — |
| Fonte USB-C 5 V 3 A | 1 | Alimentação | — |

### Opcional

| Item | Qtd | Função | Conexão |
|---|---|---|---|
| DHT22 | 1 | Terceira fonte de temperatura/umidade (experimental) | D2 + pull-up 10 kΩ para 3V3 |
| Webcam USB | 1 | Inspeção visual da planta (extensão multimodal, desligada por padrão) | porta USB do MPU |

> **Por que os atuadores são LEDs?** Porque o enunciado permite explicitamente
> ("LEDs may simulate actuators") e porque o foco do trabalho é o sistema de decisão, não a
> hidráulica. A matriz 8×13 onboard mostra o estado (símbolo de "seco", "quente", "falha",
> além da animação de "pensando" enquanto o modelo gera a resposta).

### Ligação em texto

```
                   UNO Q (GPIO 3,3 V!)
   A4  ──────────── SDA ──┐
   A5  ──────────── SCL ──┤  módulo AHT20 + BMP280 (0x38 / 0x76)
   3V3 ──────────── VCC ──┤
   GND ──────────── GND ──┘

   D5  ──── 220 Ω ────|>|──── GND      LED verde  (bomba)
   D6  ──── 220 Ω ────|>|──── GND      LED âmbar  (ventoinha)
   D9  ──── 220 Ω ────|>|──── GND      LED azul   (luz)

   D4  ──── botão ──── GND             (INPUT_PULLUP, sem resistor)

   D2  ──── DHT22 DATA ──┬── 10 kΩ ── 3V3   (opcional)
                         └── DHT22 VCC
```

> **Segurança elétrica:** o MCU do UNO Q opera em 3,3 V e **A0/A1 não são tolerantes a 5 V**.
> Não ligue sensores de 5 V nos pinos do MCU sem level shifter. O Qwiic é 3,3 V.

---

## 3. Arquitetura

```
┌──────────────────────────── Arduino UNO Q ─────────────────────────────┐
│                                                                        │
│  ┌──────────── MCU: STM32U585 (sketch.ino) ─────────────┐              │
│  │  I2C: AHT20 (0x38) + BMP280 (0x76/0x77)              │              │
│  │  DHT22 (opcional, bit-bang)                          │              │
│  │  botão (D4)  •  LEDs D5/D6/D9 (PWM)  •  matriz 8×13  │              │
│  │  política local de segurança (histerese, 3 amostras) │              │
│  └───────────────┬──────────────────────────▲──────────┘              │
│                  │ notify("telemetry", JSON)│ call("apply_command")   │
│                  │ (2 s)                    │ (a cada decisão)        │
│  ┌───────────────▼──────────────────────────┴──────────┐              │
│  │            Bridge RPC (Arduino_RouterBridge)        │              │
│  └───────────────┬──────────────────────────▲──────────┘              │
│  ┌───────────────▼──────────────────────────┴──────────┐              │
│  │  MPU: QRB2210 · Debian · Python (stdlib only)       │              │
│  │                                                     │              │
│  │  main.py ──► control.py ──► inference.py ──┐        │              │
│  │     │            │                         │        │              │
│  │     │            ├──► agronomy.py  (VPD)   │        │              │
│  │     │            ├──► policy.py  (fallback)│        │              │
│  │     │            ├──► decision.py (valida) │        │              │
│  │     │            ├──► rag.py      (BM25)   │        │              │
│  │     │            └──► storage.py  (CSV)    │        │              │
│  │     └──► web.py (dashboard + chat)         │        │              │
│  └────────────────────────────────────────────┼────────┘              │
│                                               │ HTTP 127.0.0.1:8080   │
│  ┌────────────────────────────────────────────▼────────┐              │
│  │  llama-server (llama.cpp) + Qwen3.5-0.8B Q8_0       │              │
│  │  systemd: services/llama-server.service             │              │
│  └─────────────────────────────────────────────────────┘              │
└────────────────────────────────────────────────────────────────────────┘
```

### Fluxo de uma decisão

1. MCU lê os sensores e publica `telemetry` (JSON) a cada 2 s.
2. MPU deriva o clima (`agronomy.derive_climate`): média ponderada dos sensores, VPD,
   ponto de orvalho, umidade absoluta, tendência barométrica e validação cruzada.
3. Quando o estado muda o suficiente (ou a cada 60 s, ou no toque do botão), `control.py`
   monta um prompt de ~150 tokens com os números e as metas da cultura.
4. `llama-server` responde com um JSON restrito por schema (`prompts.DECISION_SCHEMA`).
5. `decision.validate_decision` confere tipos, faixas e coerência; se falhar, uma única
   tentativa de reparo é pedida ao modelo; se falhar de novo, cai na política determinística.
6. `policy.sanitize` aplica os limites (orçamento de água, histerese, inibição por falha).
7. MPU envia `apply_command` ao MCU (CSV compacto), registra em CSV/JSONL e atualiza o
   dashboard.

---

## 4. Instalação

### 4.0 Pré-requisitos

- Arduino UNO Q **4 GB** (a variante de 2 GB não comporta os modelos do curso).
- Acesso SSH à placa (`ssh arduino@<board>.local`) ou o Arduino App Lab.
- Python 3.10+ na placa (já vem na imagem do App Lab).

### 4.1 Copiar o App para a placa

```bash
# do seu computador
scp -r verdant_greenhouse arduino@<board>.local:~/ArduinoApps/
```

Ou, no App Lab: **My Apps → Import / Create → selecionar a pasta**.

### 4.2 Compilar o sketch

No App Lab, abra o App e clique em **Run** (o App Lab compila `sketch/` e sobe
`python/main.py`). Pela linha de comando:

```bash
arduino-app-cli app start ~/ArduinoApps/verdant_greenhouse
```

### 4.3 Instalar o llama.cpp e o modelo

```bash
# na placa (script incluído)
bash ~/ArduinoApps/verdant_greenhouse/scripts/install_llama.sh
```

O script compila o llama.cpp, baixa `Qwen3.5-0.8B-Q8_0.gguf` para `~/models`, instala
`services/llama-server.service` e habilita o serviço no boot.

Verifique:

```bash
curl -s http://127.0.0.1:8080/health
# {"status":"ok"}
```

### 4.4 Subir o App

```bash
arduino-app-cli app start ~/ArduinoApps/verdant_greenhouse
arduino-app-cli app logs  ~/ArduinoApps/verdant_greenhouse   # acompanhar
```

O dashboard fica no endereço mostrado pelo App Lab (porta do brick `web_ui`).

### 4.5 Dependências Python

**Nenhuma dependência de terceiros em produção.** O código usa apenas a biblioteca padrão
(`urllib`, `json`, `csv`, `threading`, `dataclasses`). `python/requirements.txt` explica o
motivo: o App Lab instala esse arquivo pela rede, e uma estufa não deve depender disso.

---

## 5. Uso

### Dashboard

Abra o endereço do App. Você vê:

- quatro cartões de leitura (temperatura, umidade, **VPD**, pressão) com o status de cada
  grandeza em relação à cultura selecionada;
- os três atuadores com o orçamento de água restante na hora;
- a última decisão (diagnóstico, severidade, latência, tokens/s, confiança) e o texto em
  português gerado pelo modelo;
- histórico das últimas amostras;
- chat com o assistente (RAG + function calling);
- diagnóstico do sistema (sensores ativos, RAM, temperatura do SoC, contagem de fallbacks).

### Botão físico

| Ação | Efeito |
|---|---|
| Toque curto | Pede uma decisão imediata ao modelo (aparece a animação "pensando" na matriz) |
| Toque longo (> 1,5 s) | Alterna entre **auto** (MPU decide) e **local** (só a política do MCU) |

### Linha de comando / API

```bash
# estado atual
curl -s http://<board>:<porta>/api/state | python3 -m json.tool

# perguntar ao assistente
curl -s "http://<board>:<porta>/api/ask/Devo%20irrigar%20o%20tomate%20hoje%3F"

# irrigação manual (respeita o orçamento de 20 min/h)
curl -s http://<board>:<porta>/api/irrigate/5

# trocar de cultura / modo
curl -s http://<board>:<porta>/api/plant/basil
curl -s http://<board>:<porta>/api/mode/local

# inspeção visual opcional (precisa de webcam + vision.enabled: true)
curl -s http://<board>:<porta>/api/look
```

### Ferramentas de apoio (rodam no PC ou na placa)

```bash
python scripts/benchmark.py    # mede latência, tokens/s e taxa de JSON válido
python scripts/simulate.py     # exercita o laço de controle sem hardware
python scripts/preflight.py    # confere encodings, chaves de config, rotas e glifos
python -m unittest discover -s tests   # 190 testes
```

### Empacotar a entrega

```powershell
# Windows PowerShell (a flag Bypass é necessária: o Windows bloqueia .ps1)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\package.ps1
```

Gera `dist/team1_verdant_greenhouse_part2.zip` com `Report/` (os dois PDFs), `Code/`
(repositório sem lixo de execução), `Video/` (o MP4) e `README.md`, e lista o conteúdo do ZIP
para você conferir. Se preferir sem script: botão direito na pasta
`dist\team1_verdant_greenhouse_part2` → *Compactar em arquivo ZIP*.

---

## 6. Estrutura do repositório

```
verdant_greenhouse/
├── README.md                  # este arquivo
├── app.yaml                   # manifesto do App Lab (web_ui brick)
├── config.yaml                # TODOS os parâmetros (bandas, limites, modelo, RAG)
├── sketch/
│   ├── sketch.ino             # MCU: drivers I2C, atuadores, matriz, política local
│   └── sketch.yaml            # perfil de build (só Arduino_RouterBridge)
├── python/
│   ├── main.py                # composição do App + Bridge + App.run
│   ├── control.py             # orquestrador (laço, cadência, concorrência)
│   ├── agronomy.py            # VPD, orvalho, validação cruzada, avaliação
│   ├── policy.py              # política determinística + sanitize (limites)
│   ├── decision.py            # parse/validação/reparo do JSON do modelo
│   ├── inference.py           # cliente llama-server (urllib, retry, breaker)
│   ├── prompts.py             # schema JSON + construção de prompts
│   ├── rag.py                 # BM25 (+ embeddings opcional) sobre fichas
│   ├── tools.py               # function calling no chat
│   ├── vision.py              # extensão opcional: webcam + modelo multimodal
│   ├── storage.py             # CSV/JSONL, histórico
│   ├── metrics.py             # RSS, temperatura do SoC, percentis
│   ├── web.py                 # rotas do dashboard
│   ├── utils.py               # config YAML (parser próprio), logging, helpers
│   └── requirements.txt       # (vazio de propósito: só stdlib)
├── assets/                    # dashboard (HTML/CSS/JS sem framework)
├── data/
│   ├── knowledge/             # fichas de manejo (corpus do RAG)
│   └── (CSV/JSONL gerados em runtime)
├── services/
│   └── llama-server.service   # unidade systemd do modelo
├── scripts/
│   ├── install_llama.sh       # compila llama.cpp + baixa modelo + instala serviço
│   ├── benchmark.py           # experimentos de latência/tokens
│   ├── simulate.py            # simulação offline do laço
│   └── package.ps1            # monta o ZIP de entrega
├── tests/                     # 190 testes (unittest, sem hardware)
└── docs/
    ├── Team_1_Final_Report.pdf
    ├── Technical_Specifications.pdf
    ├── Video_Script.pdf
    └── PLANO_DE_ENTREGA.md
```

---

## 7. Configuração

Tudo em `config.yaml`, agrupado por assunto:

| Bloco | Para que serve |
|---|---|
| `app` | nome, versão, nível de log, fuso |
| `llm` | endpoint, modelo, timeout, `max_tokens`, circuit breaker |
| `control` | cadência de amostragem/decisão, tolerâncias da validação cruzada, cultura ativa |
| `actuators` | pinos, cores, limites de pulso e fotoperíodo |
| `safety` | limiares de seca/calor/umidade fria usados pelo fallback e pelo MCU |
| `plants` | bandas alvo por cultura (VPD, temperatura, UR) |
| `rag` | diretório de conhecimento, `top_k`, backend (`bm25`/`embeddings`) |
| `vision` | extensão multimodal: `enabled`, `base_url` do servidor de visão, modelo, comando de captura |
| `storage` | caminhos dos logs e rotação |
| `web` | intervalo de atualização e pontos do histórico |

O arquivo é lido por um parser YAML próprio (`utils.py`, ~80 linhas) para evitar a
dependência de PyYAML. Suporta o subconjunto usado aqui: mapas aninhados por indentação,
listas de escalares, comentários, strings com/sem quotes, ints, floats e booleanos.

---

## 8. Protocolo entre MPU e MCU

### MCU → MPU — `notify("telemetry", <json>)`

```json
{"fw":"1.0","mode":"auto",
 "t_aht":24.12,"rh_aht":61.3,"t_bmp":24.38,"p_hpa":1013.2,
 "t_dht":null,"rh_dht":null,
 "buttons":3,"pump":0,"fan":0,"light":80,"glyph":0,
 "fault":"","uptime":412}
```

| Campo | Unidade | Observação |
|---|---|---|
| `t_aht`, `rh_aht` | °C, % | `null` quando o sensor falha |
| `t_bmp`, `p_hpa` | °C, hPa | pressão absoluta |
| `t_dht`, `rh_dht` | °C, % | `null` se o DHT22 estiver desabilitado |
| `buttons` | contagem | incrementa a cada toque curto |
| `pump`, `fan`, `light` | 0/1, %, % | estado aplicado no momento |
| `glyph` | 0–7 | símbolo atual na matriz |
| `fault` | texto | `""`, `i2c_error`, `aht20_offline` |
| `mode` | `auto`/`local` | modo do firmware |

Eventos pontuais usam o mesmo canal com `{"event": "boot" | "advice_request" | "mode_change"}`.

### MPU → MCU — `call("apply_command", "po,pm,fo,fp,lo,lp,gl,src")`

```
"1,5,0,0,1,80,1,llm"
 │ │ │ │ │ │  │ └── origem (informativo)
 │ │ │ │ │ │  └──── glyph 0..7
 │ │ │ │ │ └─────── luz PWM 0..100
 │ │ │ │ └───────── luz ligada 0/1
 │ │ │ └─────────── ventoinha PWM 0..100
 │ │ └───────────── ventoinha ligada 0/1
 │ └─────────────── minutos de bomba 0..15
 └───────────────── bomba ligada 0/1
```

`call("thinking", 1|0)` liga/desliga a animação de "pensando" na matriz.

**Por que CSV e não JSON neste sentido?** O MCU não tem biblioteca JSON por padrão; um
parser de 8 inteiros custa ~20 linhas, é menor no fio e não é ambíguo. O sentido
MCU→MPU é JSON porque o Python já traz `json` na biblioteca padrão.

---

## 9. Testes

```bash
cd verdant_greenhouse
python -m unittest discover -s tests -v
```

| Arquivo | O que cobre |
|---|---|
| `test_utils.py` | parser de config, tipos, helpers |
| `test_agronomy.py` | VPD, orvalho, umidade absoluta, tendência, validação cruzada, avaliação |
| `test_policy.py` | histerese, orçamento de água, injeção de limites, override térmico, fotoperíodo |
| `test_decision.py` | extração de JSON, validação estrita, coerência entre campos |
| `test_rag.py` | chunking, BM25, acervo real |
| `test_inference.py` | servidor HTTP falso: retry, 4xx sem retry, circuit breaker, tool calls |
| `test_control.py` | laço completo com modelo falso: decisão, reparo, fallback, irrigação, chat |
| `test_vision.py` | extensão multimodal: desligada, câmera ausente, payload base64, falha do modelo |
| `test_web.py` | rotas do dashboard com o brick `web_ui` substituído por um stub |

Todos rodam **sem a placa** e sem o modelo. É o que permite afirmar que o sistema se
comporta como prometido mesmo antes de ligar o hardware.

---

## 10. Solução de problemas

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| `AHT20=fail BMP280=fail` no log serial | I2C não conectado / endereço errado / 5 V no barramento | `i2cdetect -y 1` na placa; conferir SDA/SCL em A4/A5; 3V3 |
| Leituras congeladas | BMP280 em modo sleep ou `t_sb` longo | revisar `bmpWrite(0xF4, 0x27)`; reiniciar o App |
| `modelo: pausado` no dashboard | circuit breaker aberto (3 falhas) | `systemctl status llama-server`; `curl /health`; aguardar 60 s |
| Toda decisão vem do fallback | `/health` falha ou JSON inválido sempre | rodar `scripts/benchmark.py --skip prefill` e ver a taxa de JSON válido |
| Dashboard não abre | brick `web_ui` indisponível | a API continua funcionando; testar com `curl /api/state` |
| Bomba "liga" mas nada acontece | é um LED simulado | esperado: o atuador é simulado por LED |
| Latência acima de 60 s | prompt grande demais | ver `prompt_tokens_est` no `data/decisions.jsonl`; cortar o RAG do prompt de decisão |
| Placa reinicia durante inferência | falta de memória / fonte fraca | usar fonte de 3 A; verificar `rss_mb` em `data/metrics.jsonl` |

Logs úteis:

```bash
arduino-app-cli app logs ~/ArduinoApps/verdant_greenhouse
journalctl -u llama-server -n 100 --no-pager
tail -f ~/ArduinoApps/verdant_greenhouse/data/decisions.jsonl
```

---

## 11. Limitações conhecidas

1. **DHT22 desabilitado por padrão.** O core Arduino para Zephyr do UNO Q não implementa
   `pulseIn()`, e o protocolo do DHT22 exige resolução de ~1 µs. O driver em
   `sketch.ino` (`ENABLE_DHT22`) existe como experimento, com detecção de falha em runtime;
   a versão de entrega usa AHT20 + BMP280, que já são dois tipos de sensor.
2. **O VPD é calculado, não medido.** Precisão limitada pela precisão dos sensores
   (±0,3 °C / ±2 % UR no AHT20), o que dá ±0,05 kPa típicos.
3. **Atuadores simulados.** LEDs representam bomba, ventoinha e luz. A lógica é a mesma que
   comandaria relés; só a potência não está lá.
4. **Latência de 6 a 30 s por decisão.** Por isso o laço é assíncrono: o MCU continua
   controlando enquanto o modelo pensa, e a matriz mostra "pensando".
5. **Modelo de 0,8B erra eventualmente.** Ele às vezes ignora a faixa de VPD ou devolve
   JSON incoerente; a validação + reparo + fallback existem justamente por isso, e a taxa
   de fallback fica registrada em `data/metrics.jsonl`.
6. **Uma instância do llama-server serve um pedido por vez** (`-np 1`). O código serializa
   as chamadas; durante um chat, uma decisão pode atrasar até o chat terminar.
7. **RAG lexical (BM25).** Bom para vocabulário de domínio ("irrigação", "VPD", "míldio"),
   fraco para paráfrases. O backend por embeddings existe em `rag.py`, mas exige um segundo
   servidor com modelo de embedding.
8. **Visão desligada por padrão.** `vision.enabled: false`. A extensão está implementada e
   testada, mas exige um GGUF com projetor multimodal (`mmproj`) e uma segunda instância do
   `llama-server`, porque um servidor atende um modelo por vez. Em 4 GB de RAM isso disputa
   memória com o modelo de controle — e o controle tem prioridade. Para ligar, veja a seção
   *Habilitando a visão* abaixo.

### Habilitando a visão (opcional)

```bash
# 1. baixe um modelo com projetor (mesmo formato do curso)
ls ~/models | grep -i vl       # ex.: Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf + mmproj-*.gguf

# 2. suba um segundo servidor na porta 8081
llama-server -m ~/models/Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf \
             --mmproj ~/models/mmproj-Qwen2.5-VL-3B-f16.gguf \
             --host 127.0.0.1 --port 8081 -c 2048 -t 2 --no-webui

# 3. em config.yaml: vision.enabled: true  e confira capture_command
sudo apt-get install -y fswebcam
fswebcam -q -r 640x480 --jpeg 85 /tmp/teste.jpg   # teste a câmera antes
```

Se o servidor de visão estiver fora do ar, `/api/look` responde `available: false` com o
motivo — e o controle da estufa não é afetado.

---

## 12. Créditos e uso de IA

- **Curso:** IESTI05 — Edge AI Engineering, Prof. Marcel Rovai (AIEng4D, UNIFEI, 2026).
  Textos de referência: *Generative AI at the Edge* e *EdgeML Made Easy*.
- **Bibliotecas/firmware:** Arduino App Lab, `Arduino_RouterBridge`, `Arduino_LED_Matrix`,
  [llama.cpp](https://github.com/ggml-org/llama.cpp), modelo Qwen3.5-0.8B.
- **Fundamentos:** FAO-56 (Allen et al., 1998) para pressão de vapor; Alduchov & Eskridge
  (1996) para ponto de orvalho; Rothfusz (1990) para índice de calor; Robertson & Zaragoza
  (2009) para BM25.
- **Ferramentas de IA:** o código, os testes e a documentação foram escritos com o auxílio
  do agente **DeepSeek Harness**, sob especificação e revisão do autor. Toda a lógica de
  domínio é coberta por testes automatizados e as decisões de projeto estão justificadas no
  relatório, conforme a exigência de integridade acadêmica do enunciado.

---

## Licença

Trabalho acadêmico. Código disponibilizado sob MIT para fins didáticos.
