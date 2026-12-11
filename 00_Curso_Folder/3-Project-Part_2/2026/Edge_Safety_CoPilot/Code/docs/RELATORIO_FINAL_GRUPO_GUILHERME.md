# Relatório Final do Projeto — Edge Safety Co-Pilot

**Disciplina:** IESTI05 — MACHINE LEARNING SYSTEMS ENGENEERING

**Instituição:** Universidade Federal de Itajubá (UNIFEI)

**Plataforma:** Arduino UNO Q (4 GB)

**Grupo:** Grupo Guilherme

**Equipe:** DIOGO ABREU DA SILVA (2025009690) - GUILHERME GAMA (2026008473) - IGOR DA SILVA DIAS (2024003736) - JONNY MARCUS SANTOS MILITAO (2024011970)

**Repositório:** [IESTI05-PJFINAL](https://github.com/guilherm-gama/IESTI05-PJFINAL)

## a) Introdução e motivação

Em uma bancada de laboratório, a aproximação de pessoas e a presença de gases podem exigir atenção imediata. Um sistema baseado somente em limiares consegue sinalizar anomalias, mas oferece pouca informação ao operador sobre a combinação dos eventos. O envio de telemetria a um serviço externo, por sua vez, introduz dependência de conectividade e de um servidor remoto.

O Edge Safety Co-Pilot é um protótipo acadêmico que combina monitoramento local e geração de pareceres em linguagem natural. Utiliza os sensores MQ-2 e HC-SR04, dois LEDs e um buzzer, com processamento na Arduino UNO Q. O modelo de linguagem não é responsável pela proteção imediata: os atuadores são controlados por regras determinísticas.

O objetivo é executar um modelo de pequeno porte quantizado em 4 bits na placa, integrar sensores e atuadores, verificar o comportamento da política de risco nos cenários de ensaio e registrar resultados que permitam avaliar desempenho e limitações. A meta de resposta do controle é inferior a um segundo; não se pressupõe um prazo rígido de tempo real no Linux.

## b) Revisão da literatura e fundamentos

Em Edge AI, a inferência ocorre próxima da fonte de dados. Para aplicações embarcadas, a memória disponível, a capacidade de processamento e a latência condicionam a escolha do modelo. A Arduino UNO Q oferece dois domínios de execução: um microcontrolador STM32U585 com Zephyr RTOS e um processador de aplicação Qualcomm QRB2210 com Linux. O primeiro mantém a aquisição e os sinais elétricos; o segundo executa a aplicação Python e a inferência.

Foi escolhido o Qwen3.5-0.8B, servido localmente pelo llama.cpp no formato GGUF Q4_K_M. A quantização reduz a representação dos pesos para permitir a execução em hardware limitado. O modelo oferece compreensão de consultas e geração de texto, mas não constitui uma fonte confiável de decisões físicas sem validação. A aplicação utiliza quatro mecanismos principais:

- Pré-processamento simbólico da telemetria para converter valores numéricos em classes de risco.
- Function Calling em dois turnos, com ferramentas consultivas e resposta final estruturada.
- Validação do esquema de resposta por Pydantic.
- Guardrail determinístico e fallback para respostas incompatíveis, indisponibilidade de sensores ou falha na inferência.

A separação do controle reativo e da geração de texto evita que a latência do modelo suspenda as leituras periódicas e a sinalização da bancada.

## c) Design do sistema

### Arquitetura e fluxo de dados

![Arquitetura do Edge Safety Co-Pilot](arquitetura_edge_safety_copilot.svg)

*Figura 1 — Distribuição das tarefas entre o MCU, o MPU Linux e o servidor de inferência.*

No MCU, o firmware lê os sensores, filtra as medidas e expõe a telemetria por meio do Arduino_RouterBridge. O loop reativo Python consulta o MCU, aplica a política de risco e envia os estados dos atuadores. Em paralelo, um worker avalia mudanças de condição, intervalos periódicos de 90 s e consultas do operador.

A interface FastAPI (porta 5000) apresenta a telemetria, o estado informado pelos atuadores, o diagnóstico elétrico e o parecer consultivo do SLM. O llama-server opera na porta 8081. No container, o endpoint local é resolvido pelo roteador RPC. A inferência não depende da nuvem.

### Componentes e conexões

| Componente | Conexão | Função |
|---|---|---|
| MQ-2 | A0, divisor 4,7 kΩ / 4,7 kΩ | Índice relativo de gás e fumaça |
| HC-SR04 | TRIG D6; ECHO D7, divisor 4,7 kΩ / 4,7 kΩ | Distância do objeto ou operador |
| LED azul e LED vermelho | D4 e D5; resistores de 4,7 kΩ | Sinalização visual |
| Buzzer passivo | D9 / GND; resistor de 1 kΩ | Alarme sonoro bitonal |

O sistema usa alimentação de 5 V para os sensores, terra comum e redução de nível nas saídas de 5 V ligadas ao MCU de 3,3 V. A lista de materiais, a pinagem detalhada e o procedimento de montagem encontram-se nas especificações técnicas.

### Modelo e parâmetros

O servidor confirmou 772.845.888 parâmetros, quantização Q4_K - Medium e contexto de 2048 tokens. O arquivo GGUF instalado ocupa 579.615.840 bytes (552,8 MiB). A configuração usa quatro threads, uma instância paralela, temperatura 0,1 e limite de 160 tokens por turno. A identificação do arquivo e a versão de llama.cpp estão registradas em `docs/evidencias/validacao_final/ambiente_arduino.json`.

## d) Implementação

### Firmware e circuito

![Esquema elétrico da bancada](esquema_eletrico.svg)

*Figura 2 — Esquema das conexões elétricas, incluindo divisores de tensão e resistores em série.*

![Sensores instalados na bancada](evidencias/fotos_bancada/sensores_mq2_hcsr04.jpg)

*Figura 3 — Sensores MQ-2 e HC-SR04 na montagem física.*

O firmware `sketch/sketch.ino` faz a aquisição periódica, com média de 16 amostras para o MQ-2 e mediana de três ecos válidos para o HC-SR04. O índice de gás é calculado por `min(1023, (gas_raw * 132) / 100)`, sem conversão para ppm. Após três timeouts consecutivos de eco, publica distância inválida. O buzzer usa temporização não bloqueante, alternando 2500 Hz e 1667 Hz a cada 250 ms. Buffers estáticos permitem responder às chamadas RPC sem executar a aquisição dentro dos callbacks.

### Organização do software

| Módulo | Responsabilidade |
|---|---|
| `hardware.py` | Comunicação RPC, validação de telemetria e confirmação de recebimento dos comandos |
| `inference.py` | Política, cliente de inferência, ferramentas, esquema Pydantic e fallback |
| `main.py` | Loops concorrentes, dashboard, API REST e CLI |
| `utils.py` | Configuração, coleta de recursos, registro de telemetria e métricas |
| `config.yaml` | Modelo, limiares, parâmetros de execução e caminhos |

A política combina o índice de gás e a distância, e considera a indisponibilidade de qualquer sensor uma condição crítica. Os limiares usados nos testes são:

| Condição | Severidade | LEDs | Buzzer |
|---|---|---|---|
| Gás < 300 e distância ≥ 30 cm | low | Azul | Desligado |
| Gás entre 300 e 599 com distância segura, ou proximidade de 15 a < 30 cm com gás normal | medium | Azul e vermelho | Desligado |
| Gás ≥ 600, distância < 15 cm, risco combinado ou sensor inválido | high | Vermelho | Ligado |

O loop físico é o único responsável por enviar comandos de atuação. A API recusa comandos manuais e a pausa do modo reativo. A injeção de telemetria permite testar o modelo sem comandar os atuadores nem substituir o parecer exibido para a bancada.

### Inferência e engenharia de prompts

No primeiro turno, o SLM recebe a telemetria e as tags `gas_status`, `proximity_status` e `combined_risk`, com as ferramentas `set_led_state` e `set_buzzer`. Os resultados das ferramentas representam propostas. No segundo turno, as respostas das ferramentas são incluídas no contexto e o modelo deve retornar um objeto JSON, sem nova rodada de ferramentas.

O esquema `SafetyAssessment` define severidade, estado proposto dos LEDs, estado proposto do buzzer e parecer textual. O prompt inclui regras de risco e exemplos de respostas. O guardrail confronta as propostas e os campos estruturados com a política; quando detecta divergência, substitui os campos e o parecer por uma avaliação determinística. Em caso de indisponibilidade de dados, o fallback evita a chamada ao modelo. A explicação é apresentada como análise de um snapshot, não como autorização para operar a bancada.

## e) Testes e avaliação

Os ensaios foram realizados em 10/12/2026, na UNO Q com o aplicativo instalado no container App Lab. As evidências estão reunidas em `docs/evidencias/validacao_final/`. Os hashes dos cinco arquivos implantados coincidiram com os do repositório. As 13 verificações offline iniciais com pytest foram aprovadas. Após a revisão da interface de consulta, 15 verificações offline foram aprovadas, incluindo duas regressões adicionais; são testes com mocks e não substituem a observação dos atuadores.

### Benchmark integrado do SLM

O roteiro utiliza três repetições de quatro entradas controladas e uma consulta de operador. Os dados artificiais são fornecidos a `POST /api/evaluate` e não são apresentados como medidas dos sensores. A avaliação verifica a decisão esperada, o resultado das ferramentas, o guardrail, a presença de fallback e a separação entre análise e atuação.

| Indicador | Resultado |
|---|---:|
| Avaliações concluídas | 13/13 |
| Conformidade da decisão final | 13/13 (100,0%) |
| Isolamento das avaliações simuladas | 13/13 (100,0%) |
| Avaliações sem fallback | 13/13 (100,0%) |
| Conformidade bruta da decisão do SLM | 9/13 (69,2%) |
| Conformidade bruta das ferramentas | 9/13 (69,2%) |
| Intervenções do guardrail | 4 |
| Latência média das inferências sem fallback | 44,915 s |
| Latência mínima–máxima | 43,477–49,737 s |
| Prefill médio / geração média | 11,45 / 4,47 tok/s |

Em uma verificação complementar da interface, uma consulta com telemetria controlada válida retornou resposta específica sobre a função do assistente, sem fallback nem correção do guardrail (138,482 s de inferência). Esse ensaio isolado não integra o benchmark de 13 cenários. A resposta do operador passou a ser exibida separadamente do parecer automático.


| Cenário | Gás | Distância (cm) | Decisões conformes | Latência média (s) |
|---|---:|---:|---:|---:|
| Normal | 105 | 150,0 | 3/3 | 43,565 |
| Gás isolado | 420 | 120,0 | 3/3 | 43,966 |
| Proximidade isolada | 110 | 20,0 | 3/3 | 44,141 |
| Risco combinado | 450 | 20,0 | 3/3 | 46,380 |
| Consulta controlada | 450 | 15,0 | 1/1 | 49,737 |

A acurácia indicada corresponde à igualdade entre os campos esperados e observados, não a uma avaliação geral de qualidade do texto. A latência exclui fallbacks. O arquivo `benchmark.jsonl` contém os resultados individuais.

### Validação física e concorrência

A equipe confirmou a conclusão da validação presencial em 10/12/2026. O monitor consultou a API de status a cada dois segundos durante os ensaios do modelo, registrando 558 amostras em 18,7 minutos. A tabela reúne exemplos de distância e estado informado pelo MCU, com gás abaixo do limiar de alerta.

| Faixa | Exemplo observado | Estado informado | Amostras conformes |
|---|---:|---|---:|
| ≥ 30 cm | 59,8 cm | Azul, buzzer desligado | 451/464 |
| 15 a < 30 cm | 27,2 cm | Azul e vermelho, buzzer desligado | 15/18 |
| < 15 cm | 10,6 cm | Vermelho, buzzer ligado | 7/10 |

Foram registradas 492/558 (88,2%) amostras com eco válido, 558/558 (100,0%) com RPC disponível e 558/558 (100,0%) com o modo reativo ativo. Em 558 amostras havia inferência em andamento. A comparação instantânea entre telemetria e estado informado apresentou 534/558 (95,7%) de conformidade; amostras divergentes podem incluir transições e não foram descartadas. O monitor não mede diretamente a latência física nem a intensidade luminosa ou sonora.

O MQ-2 foi acompanhado em condição ambiente. Os cenários de gás elevado e risco combinado foram testados por entradas artificiais, sem liberação de gás inflamável. Não foi realizada calibração em ppm.

### Falhas e proteção do controle

Os três pedidos de desativação do LED, do buzzer e do modo reativo foram rejeitados com HTTP 409 (3/3). O teste de falha HTTP, realizado com um cliente isolado no container e endpoint propositalmente indisponível, retornou fallback crítico; o servidor real permaneceu ativo, e o contador de leituras do loop avançou. Resultado: aprovado.

Os cenários adicionais de eco indisponível, 14 cm e 8 cm foram avaliados por simulação (3/3 conformes e isolados). O endpoint de consulta sobre a bancada foi exercitado em 1 avaliação(ões) com telemetria real. Antes do ensaio, o diagnóstico do ultrassônico registrou `stuck_high`; após o reinício do aplicativo, as leituras voltaram a ser válidas. A intermitência permanece uma limitação a investigar.

### Recursos e estabilidade

| Indicador durante o monitoramento | Valor observado |
|---|---:|
| RAM usada no sistema (MB) | 1855,8–1967,7 |
| RSS do processo llama-server (MiB) | 538,2–1042,6 |
| Temperatura do SoC (°C) | 70,9–78,1 |
| Load average de 1 minuto | 3,62–4,42 |
| Duração de observação (min) | 18,75 |

Os registros de recursos são amostras periódicas, não uma certificação de estabilidade prolongada. Os arquivos de telemetria, histórico de comandos e métricas estão preservados com o ensaio.

## f) Resultados e discussão

Os resultados demonstram que um modelo com menos de um bilhão de parâmetros, quantizado em 4 bits, pode produzir avaliações estruturadas em um dispositivo embarcado com 4 GB de RAM. A latência da inferência é significativamente maior que o intervalo de aquisição; por isso, o modelo atua de forma consultiva e não substitui o controle.

A comparação entre a saída bruta do modelo e a decisão final permite avaliar o papel do guardrail. Os testes de API confirmam que a injeção de dados não deve interferir nos comandos da bancada. A confirmação RPC, por sua vez, indica o recebimento do comando pelo firmware, não constitui uma medição elétrica independente.

As principais limitações são a ausência de calibração do MQ-2, os episódios de eco inválido do HC-SR04 e a dependência da comunicação entre o MPU e o MCU para atuar. A aplicação não oferece garantias de prazo rígido, certificação industrial ou proteção em caso de falha completa da alimentação ou do microcontrolador.

## g) Trabalhos futuros e conclusões

A arquitetura pode ser ampliada com uma base de conhecimento local para procedimentos, calibração do sensor de gás em ambiente apropriado, monitoramento de falhas do enlace RPC e um mecanismo autônomo de segurança no microcontrolador. Ensaios prolongados e medição instrumental do tempo de reação permitiriam avaliar a confiabilidade do controle em maior profundidade.

O projeto atende ao objetivo de integrar um SLM local a sensores, atuadores, interface de usuário e registro de resultados. O controle reativo e a análise consultiva são funções distintas. A conformidade observada é restrita às entradas e condições dos ensaios; o protótipo não deve substituir sistemas de segurança certificados.

## Referências

1. Rovai, M. *IESTI05 — Part 2 Final Project: GenAI at the Edge*. UNIFEI. Material da disciplina. [EdgeML Made Ease](https://mjrovai.github.io/EdgeML_Made_Ease_ebook/).
2. Arduino. [UNO Q User Manual](https://docs.arduino.cc/tutorials/uno-q/user-manual).
3. Qwen Team. [Qwen3.5-0.8B: model card](https://huggingface.co/Qwen/Qwen3.5-0.8B).
4. ggml-org. [llama.cpp — documentação de compilação](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md) e [llama-server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md).
5. Pydantic. [Documentação](https://docs.pydantic.dev/).
6. Bartowski. [Repositório GGUF de referência](https://huggingface.co/bartowski/Qwen_Qwen3.5-0.8B-GGUF).
