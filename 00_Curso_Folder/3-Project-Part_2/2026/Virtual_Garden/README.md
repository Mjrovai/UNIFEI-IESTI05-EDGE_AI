> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 2**
>
> - **Autora:** Mirela Vitória Domiciano (projeto individual)
> - **Professor:** Marcelo José Rovai
> - **Vídeo de demonstração (YouTube, publicado pela aluna):** https://www.youtube.com/watch?v=2F0RxusNXNg
> - **Vídeo curto de apresentação (~1 min):** https://youtu.be/KKUA9YYVhCI
> - **Relatório e especificações técnicas:** [Report/Virtual_Garden_Report.pdf](Report/Virtual_Garden_Report.pdf)
> - **Repositório original da aluna:** https://github.com/MirelaDomiciano/virtual_garden
> - **Código:** pasta [Code/](Code/). Os comandos abaixo devem ser executados a partir dela.

---

# Virtual Garden

Monitor de plantas de casa na **Arduino UNO Q (4 GB)**, com um modelo de linguagem pequeno rodando localmente.
Projeto final de IESTI05 (Edge AI Engineering), UNIFEI, 2026.

A MCU lê os sensores e aciona os LEDs. A MPU roda o `llama-server` com o **Qwen3.5-0.8B (Q8_0)**, um RAG sobre fichas de cuidado e um agente com *function calling*. Toda a inferência é local, sem nuvem.

## Equipe

| Nome | Função |
|---|---|
| Mirela Domiciano | Hardware, software e relatório |

## Como funciona

```
 Sensores ──► MCU (sketch.ino) ──Bridge RPC: report()──► MPU (main.py)
 DHT22 ×2, LDR                                              │ regras determinísticas (alerts.py)
 botões D3, D5                ◄── nível 0/1/2 ─────────────┘     → LEDs verde / amarelo / vermelho
 LEDs, matrix                                                │
                                                             ├─ painel web (Flask, :7000)
                                                             └─ agente (agent.py) ─► llama-server :8081
                                                                  ├─ tools (tools.py)
                                                                  └─ RAG (rag.py) ─► embeddings :8082
```

**O LED vem sempre das regras determinísticas. O modelo só explica e nunca trava a MCU**: se o modelo falhar ou demorar, os LEDs continuam corretos.

### Regras de alerta (`config.yaml`, `alerts.py`)

| Cor | Condição |
|---|---|
| Verde | tudo dentro dos limites da planta |
| Amarelo | uma "atenção": `too_cold`, `too_hot`, `too_dark` ou `light_unknown` |
| Vermelho | `soil_dry`, `temp_damage_cold`, `too_bright` (sol direto simulado), ou duas ou mais atenções ao mesmo tempo |

A umidade do ar é lida, registrada e entregue ao modelo, mas não gera alerta.

Plantas: Snake plant, Pothos e Jade plant (botão D3 troca a planta). Luz classificada direto no ADC de 12 bits, sem converter para lux: `low` < 700, `average` 700–1999, `bright` 2000–2999, `direct` ≥ 3000.

## Hardware

| Item | Ligação |
|---|---|
| Arduino UNO Q 4 GB | — |
| DHT22 nº 1 (temperatura e umidade do ar) | D2 |
| DHT22 nº 2 (a umidade do ar **simula** a umidade do solo) | D4 |
| LDR (divisor: LDR ao 3,3 V, 4k7 ao GND) | A0 |
| LED vermelho / amarelo / verde (220 Ω em série) | D9 / D10 / D11 |
| Botão 1: troca a planta | D3 (`INPUT_PULLUP`) |
| Botão 2: marca a rega | D5 (`INPUT_PULLUP`) |
| LED matrix da placa | mostra a planta selecionada e a gota da rega |

![Esquemático da montagem](Code/docs/esquematico_montagem.png)

Os GPIOs da MCU são de **3,3 V**: alimente os sensores com 3,3 V. Resistores: 220 Ω em série com cada LED e 4,7 kΩ no pull-up de cada DHT22 e no divisor do LDR.

## Software e dependências

- Arduino App Lab (ou `arduino-app-cli`), `llama.cpp` compilado na placa (`~/llama.cpp/build/bin/llama-server`).
- Modelos (GGUF), em `~/models/`:
  - `Qwen_Qwen3.5-0.8B-Q8_0.gguf` (chat e ferramentas)
  - `embed/bge-small-en-v1.5-q8_0.gguf` (embeddings do RAG)
- Python (`python/requirements.txt`): `flask==3.0.3`, `requests==2.32.3`, `pyyaml`. O SQLite é o do próprio Python.
- Sketch (`sketch/sketch.yaml`): `DHT sensor library 1.4.6`, `Adafruit Unified Sensor 1.1.14`; a `Arduino_RouterBridge` vem com a plataforma `arduino:zephyr`.

## Instalação (na placa)

1. **Serviços do modelo** (sobem sozinhos no boot e reiniciam se caírem):
   ```bash
   cd services
   bash install.sh          # instala e inicia llama-server (:8081) e llama-embed (:8082)
   ```
   O `llama-server` roda com `--jinja --reasoning off --reasoning-budget 0 --ctx-size 8192 --parallel 1`.
   Confira: `systemctl status llama-server llama-embed` e `curl localhost:8081/health`.
2. **App**: copie a pasta `` para a placa e inicie pelo App Lab. A porta 7000 está declarada no `app.yaml`.
3. **Índice do RAG** (uma vez, com o `llama-embed` no ar; o arquivo `care_guide.db` não vai no zip):
   ```bash
   cd python
   python3 rag.py build
   ```
   Se a pasta do app for substituída por uma versão nova, refaça este passo.

## Uso

- **Painel**: `http://IP_DA_PLACA:7000/` (IP com `hostname -I`). Mostra o LED de status, sensores, gráficos, desempenho (tempo da resposta, tokens/s, memória, temperatura), chat com o agente e histórico de perguntas. Sem acesso direto pela rede, use um túnel: `ssh -L 8000:localhost:7000 usuario@IP` e abra `http://localhost:8000/`.
- **Botões**: D3 troca a planta e pede uma leitura imediata; D5 registra uma rega (o Python decide se aceita, e a gota aparece na matrix só se aceitar).
- **Pelo terminal**:
  ```bash
  curl -s -X POST localhost:7000/api/ask -H 'Content-Type: application/json' \
       -d '{"question":"How is my plant?"}'
  ```
- O painel mostra "warming up the model…" por ~2 min depois de o app iniciar: o app envia uma vez o prompt fixo ao modelo para aquecer o cache.

### API HTTP (Flask)

| Método e rota | Função |
|---|---|
| `GET /` | painel web |
| `GET /healthz` | estado do Flask, do `llama-server` e do aquecimento |
| `GET /api/state` | última leitura, nível de alerta, limites da planta |
| `GET /api/history?n=` | últimas leituras (6 h na memória) |
| `GET /api/metrics` | memória, temperatura, carga e tempos da última resposta |
| `GET /api/asks` | histórico de perguntas |
| `GET /api/serial` | linhas no formato da serial, remontadas pela MPU a partir de cada `report()` |
| `GET /api/log.csv` | baixa o log dos sensores |
| `POST /api/ask` | `{"question": "..."}` → resposta, ferramentas usadas, passos, latência, `timings` |
| `POST /api/tool/<nome>` | executa uma ferramenta à mão, sem o modelo |

### Funções da Bridge RPC

| Função | Quem registra | Descrição |
|---|---|---|
| `report(temp_c, hum_air_pct, hum_soil_raw, ldr_adc, plant_idx, watered)` | MPU (`main.py`) | a MCU chama a cada 30 s (e logo após o botão de rega); devolve `0` ok, `1` atenção, `2` alerta, `-1` entrada inválida |
| `water_drop()` | MCU (`sketch.ino`) | a MPU chama para mostrar a gota da rega na matrix |

### Ferramentas do modelo (`tools.py`, esquemas em `tool_schemas.json`)

| Ferramenta | Descrição |
|---|---|
| `get_plant_status` | leituras ao vivo, limites da planta, alertas das regras, solo e última rega |
| `list_plants` | lista as plantas e qual está selecionada |
| `search_care_guide` | busca híbrida (FTS5 + embeddings) nas fichas de cuidado; uma pergunta sobre uma planta também consulta a ficha geral |
| `activate_watering` | rega a planta monitorada; recusa se foi há menos de 90 s ou se o solo não está seco |

## Configuração (`config.yaml`)

Calibração do solo simulado, regras de rega, categorias de luz, limites de temperatura e de umidade do solo por planta, endpoint e limites do modelo (`llm:`: portas, alias, timeout do agente, `max_tokens`, `max_steps`) e dados de log (`logging:`). Os prompts ficam em `prompts/` (`system.md`).

## Dados e logs

Criados em `data/` na primeira escrita (ver `datalog.py`):

- `sensors.csv`: uma linha por leitura (`timestamp, plant, temp_c, air_humidity_pct, soil_pct, ldr_adc, light, level, alerts, watered`).
- `commands.jsonl`: perguntas ao agente (com latência e `timings`) e tentativas de rega. As perguntas voltam ao painel depois de reiniciar o app.

Cada arquivo gira uma vez (`.1`) acima de 5 MB. Uma falha de escrita só gera um aviso: não derruba o app.

## Testar sem a placa

```bash
pip install flask requests pyyaml
python tests/preview.py          # painel em http://localhost:7391, leituras simuladas
LLM_HOST=IP_DA_PLACA python tests/preview.py   # usa o modelo real da placa
```

Os dados simulados vão para uma pasta temporária, não para `data/`.

Testes automáticos (sem placa e sem modelo; usam um `llama-server` falso para simular timeout, servidor fora do ar e respostas inválidas):

```bash
python -m unittest discover -s tests -v
```

Cobrem as regras de alerta, as ferramentas, o laço do agente e suas falhas, o log de dados e as travas da rega.

## Estrutura

```
virtual_garden/
├── README.md
├── app.yaml  config.yaml
├── sketch/    sketch.ino, sketch.yaml           (MCU)
├── python/    main.py, agent.py, tools.py, tool_schemas.json,
│              rag.py, alerts.py, sensors.py, datalog.py, requirements.txt
├── prompts/   system.md
├── knowledge/ fichas das três plantas + ficha geral de cuidado (+ care_guide.db, criado na placa)
├── web/       index.html                        (painel)
├── services/  llama-server.service, llama-embed.service, install.sh
├── data/      logs (criada na execução)
├── docs/      diagrama de arquitetura e esquemático da montagem
└── tests/     testes automáticos e preview.py
```

## Desempenho medido na placa

Qwen3.5-0.8B Q8_0, sem dissipador:

- leitura do prompt ~10,3 tokens/s; geração ~5,8 tokens/s;
- o prompt do agente (system prompt + ferramentas) tinha 1218 tokens: ~2 min com o cache frio. Por isso o app aquece o cache na partida e o prompt foi encurtado;
- resposta sem ferramenta: ~6 s; com uma chamada de ferramenta: ~30 s; com consulta ao guia de cuidados: ~35–50 s (a primeira pergunta após ligar leva ~2 min sem o aquecimento).

Resultados dos cenários de teste e das métricas: ver o relatório final (`Report/`, seções 6 e 7).

## Problemas conhecidos

- A **umidade do solo é simulada** pelo segundo DHT22 (calibração 30 % seco / 90 % molhado ainda é provisória); o alerta de rega é demonstrativo.
- A **luz** é uma categoria aproximada de um LDR; "direct" apenas simula sol direto.
- O modelo de 0,8B é inconsistente: nos primeiros testes pulou ferramentas e inventou fatos. Por isso os dados e os alertas chegam prontos (`get_plant_status`) e ele só explica. Mesmo assim ele pode errar argumentos ou repetir chamadas: a ferramenta recusa o argumento inválido e o agente bloqueia chamadas repetidas.
- Há um único *slot* no `llama-server`: qualquer outra chamada ao modelo apaga o cache aquecido.
- A base de cuidados está em inglês (modelo de embeddings em inglês); o agente responde no idioma da pergunta.
- A rega pelo botão D5 mostrou `watered=True` repetido em alguns ciclos: a investigar. A faixa de temperatura da Snake plant também precisa de conferência.

## Créditos e agradecimentos

- **Ferramentas de IA:** o código (Python, sketch, serviços, painel), os prompts e partes da documentação e do relatório foram escritos com ajuda do **Claude** (Anthropic), por meio do Claude Code. A equipe testou o código na placa e no PC; o que ainda não foi validado está em "Problemas conhecidos".
- **Material do curso:** prof. Marcelo Rovai, *Generative AI at the Edge* (https://mjrovai.github.io/genai-uno-q/) e laboratórios do repositório UNIFEI-IESTI05-EDGE_AI. O laço do agente (`agent.py`) parte do `call_llm()` do laboratório, o `rag.py` do `build_index.py` e do `ask_dengue.py` (Lab W13), e o esqueleto do `main.py` do app de classificação de risco.
- **Software:** `llama.cpp`, Qwen3.5-0.8B (Qwen), bge-small-en-v1.5 (BAAI), Flask, Arduino App Lab e `Arduino_RouterBridge`.
- **Fontes das fichas de cuidado** (parafraseadas e citadas, sem cópia de texto): Clemson Cooperative Extension (HGIC 1507 e 1568), Penn State Extension, UGA Cooperative Extension (Forsyth County) e UConn Home & Garden Education. Detalhes em cada `knowledge/*.md`.
- **Ficha geral de cuidado** (`knowledge/general_indoor_care.md`): resumo adaptado do capítulo 12, *Indoor Plants*, do *Gardener Handbook* da Virginia Cooperative Extension (2023, https://doi.org/10.21061/vcegardener), licença **CC BY-NC-SA 4.0**. Por herdar a licença, a ficha é compartilhada sob a mesma licença e só para uso não comercial; as figuras do capítulo não são usadas.
