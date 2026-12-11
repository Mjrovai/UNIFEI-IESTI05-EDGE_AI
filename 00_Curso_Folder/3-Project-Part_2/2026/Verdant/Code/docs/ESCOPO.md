# Escopo: núcleo e extensões

Este documento existe para responder a uma pergunta legítima: **por que o projeto tem 14 módulos
se a disciplina pede um protótipo funcional?** A resposta é que existe um núcleo pequeno, que é o
que precisa funcionar, e extensões que foram construídas porque eram baratas *depois* que o núcleo
estava testado.

## O núcleo (o que a disciplina exige, ~1.100 linhas com testes)

| Módulo | Linhas | Por que é essencial |
|---|---|---|
| `sketch/sketch.ino` | 700 | Lê sensores, aciona atuadores, política local — o MCU |
| `python/agronomy.py` | 406 | VPD, ponto de orvalho, fusão e validação cruzada dos sensores |
| `python/policy.py` | 308 | Limites físicos, orçamento de água, fallback determinístico |
| `python/prompts.py` | 188 | Schema JSON e prompt de decisão |
| `python/decision.py` | 164 | Validação estrita do que o modelo responde |
| `python/inference.py` | 288 | Cliente do llama-server (retry, circuit breaker) |
| `python/control.py` | 787 | Laço de controle: cadência, aplicação, registro |
| `python/utils.py` | 209 | Config, logging, helpers |
| `python/main.py` | 134 | Composição e Bridge |

Esses nove cobrem todos os requisitos técnicos do enunciado: SLM ≤2B no UNO Q, arquitetura
dual-brain com Bridge RPC, ≥1 técnica de otimização (structured output), ≥2 sensores e ≥2
atuadores, latência projetada e fallback.

## As extensões (o que foi construído além)

| Módulo | Linhas | Estado | Custo de manter |
|---|---|---|---|
| `python/rag.py` | 274 | ativo no chat | médio: corpus de 5 fichas |
| `python/tools.py` | 192 | ativo no chat | baixo |
| `python/storage.py` | 191 | ativo | baixo |
| `python/metrics.py` | 121 | ativo | baixo |
| `python/web.py` + `assets/` | 112 + ~500 | ativo | **alto**: é a peça que mais pode falhar no bring-up |
| `python/vision.py` | 179 | **desligado** | alto: exige 2º modelo + câmera |

## Como rodar o perfil mínimo

Duas linhas em `config.yaml`, sem tocar em código:

```yaml
rag:
  enabled: false      # o chat responde sem consultar as fichas de manejo
vision:
  enabled: false      # já é o padrão
```

O laço de controle continua idêntico: ele só usa o RAG para enriquecer o prompt de decisão
(opcional). O sistema funciona com sensores, VPD, decisão validada e fallback — o núcleo.

## O que foi deliberadamente deixado de fora (e por quê)

| Não tem | Motivo |
|---|---|
| Relé, bomba e ventoinha reais | o enunciado permite atuador simulado por LED; hidráulica não ensina nada sobre GenAI |
| Sensor de umidade do solo | não havia no kit; a demanda hídrica é estimada por VPD, e o relatório declara isso como limitação |
| Sensor de luz | o fotoperíodo é agendado, não realimentado — declarado no relatório |
| Segundo modelo residente (visão) | disputaria os 4 GB com o modelo de controle; é extensão opcional |
| Dashboard com framework | um HTML+JS de ~500 linhas evita um bundler e 300 kB no navegador da placa |

## Regra de leitura dos documentos

O relatório e as especificações descrevem o sistema **como construído**, extensões incluídas,
porque é isso que o código faz. Este documento descreve **o que é essencial**. Se o objetivo for
avaliar o cumprimento do enunciado, o núcleo basta; se for avaliar profundidade, o conjunto é o
material.
