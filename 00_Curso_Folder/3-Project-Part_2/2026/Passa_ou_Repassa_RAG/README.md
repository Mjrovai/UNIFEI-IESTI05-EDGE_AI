> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 2**
>
> - **Autora:** Débora Maria Rosa Siqueira (projeto individual)
> - **Professor:** Marcelo José Rovai
> - **Vídeo (apresentação + demonstração):** https://youtu.be/Br2ai84Tw20
> - **Relatório:** [Report/Passa_ou_Repassa_RAG_Report.pdf](Report/Passa_ou_Repassa_RAG_Report.pdf)
> - **Repositório original da aluna:** https://github.com/debora-siqueira/passa-ou-repassa-rag
> - **Código:** pasta [Code/](Code/). Os comandos e caminhos abaixo são relativos a ela.

---

# Passa ou Repassa RAG

Quiz show para **Arduino UNO Q** com perguntas geradas a partir de arquivos
`.txt` locais. O projeto combina a interface web e o backend Python na MPU Linux
com o controle físico executado na MCU pelo `Arduino_RouterBridge`.

## Recursos

- Perguntas com quatro alternativas, geradas por um LLM compatível com a API
  OpenAI e fundamentadas em trechos dos temas locais.
- Embeddings para recuperação de contexto, com fallback local TF-IDF/cosseno
  quando o endpoint de embeddings não estiver disponível.
- Dashboard responsivo para acompanhar a partida, placares e temas.
- Controle físico por botões, potenciômetro, LEDs e matriz integrada.
- Temas `.txt` selecionáveis, recarregáveis ou adicionados pela interface.

## Estrutura

```text
.
├── app.yaml
├── README.md
├── python
│   ├── main.py
│   ├── requirements.txt
│   └── temas
│       └── exemplo_geral.txt
└── sketch
    ├── sketch.ino
    └── sketch.yaml
```

## Requisitos

- Placa Arduino UNO Q e Arduino App Lab.
- Um servidor LLM acessível pela placa, com API compatível com OpenAI:
  - `POST /v1/chat/completions` com suporte a saída JSON Schema.
  - `POST /v1/embeddings` para embeddings (opcional; há fallback local).
- Python 3 e as dependências listadas em
  [`python/requirements.txt`](Code/python/requirements.txt).

O App Lab expõe a interface na porta **8080**, declarada em
[`app.yaml`](Code/app.yaml).

## Instalação e execução

1. Configure um servidor LLM e certifique-se de que ele esteja acessível pela
   rede usada pela UNO Q.
2. Abra este projeto no Arduino App Lab e execute o app na placa. O App Lab
   executa `python/main.py` na MPU e carrega
   [`sketch/sketch.ino`](Code/sketch/sketch.ino) na MCU.
3. Abra `http://<IP-da-UNO-Q>:8080` em um dispositivo conectado à mesma rede.

O backend usa estas variáveis de ambiente:

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `PORT` | `8080` | Porta HTTP do dashboard |
| `LLM_BASE_URL` | `http://172.17.0.1:8081/v1` | URL base da API OpenAI-compatible |
| `LLM_MODEL` | `qwen3.5-0.8b` | Modelo usado para gerar perguntas |
| `LLM_EMBEDDING_MODEL` | `LLM_MODEL` | Modelo de embeddings |
| `LLM_API_KEY` | vazio | Chave opcional, se exigida pelo servidor |
| `QUIZ_ROUNDS` | `5` | Rodadas por partida |
| `LOG_LEVEL` | `INFO` | Nível dos logs Python |

O endereço `172.17.0.1` é o padrão para um servidor no host acessível pelo
container do App Lab; ajuste `LLM_BASE_URL` se sua rede usar outro endereço.
Não use `localhost` para acessar um servidor que esteja fora do container: nesse
caso, `localhost` aponta para o próprio container.

### Execução local para desenvolvimento

Na raiz do projeto:

```powershell
python -m pip install -r .\python\requirements.txt
python .\python\main.py
```

Depois, abra `http://127.0.0.1:8080`. Fora do Arduino App Lab, a interface web
pode ser testada sem a placa, mas a `Bridge` e os componentes físicos não ficam
disponíveis.

## Pinagem

| Componente | Conexão na UNO Q |
| --- | --- |
| LED verde (acerto) | D2, com resistor limitador |
| LED amarelo (aguardando) | D3, com resistor limitador |
| LED vermelho (erro) | D4, com resistor limitador |
| Botão do Jogador 1 | D5 e GND (`INPUT_PULLUP`) |
| Botão do Jogador 2 | D6 e GND (`INPUT_PULLUP`) |
| Potenciômetro | Pino central em A0; terminais externos em 3,3 V e GND |
| Matriz de LEDs | Integrada à placa; não requer ligação externa |

O potenciômetro usa leitura ADC de 10 bits (`0–1023`). **Não aplique 5 V em A0**;
use 3,3 V e mantenha o GND do potenciômetro conectado ao GND da placa.

## Como jogar

1. Selecione um tema e inicie uma partida. Enquanto a pergunta é gerada, a
   matriz mostra `?` e o LED amarelo fica aceso.
2. Quando a pergunta aparecer, a matriz mostra a alternativa apontada pelo
   potenciômetro: `A`, `B`, `C` ou `D`.
3. O primeiro jogador a apertar seu botão trava a rodada. A matriz pisca o
   número do jogador e depois volta a mostrar a alternativa.
4. O mesmo jogador aperta novamente para confirmar. Na interface web, também é
   possível travar a rodada, clicar em uma alternativa e confirmar.
5. Acertos somam 10 pontos; erros descontam 5 pontos, até o mínimo de zero. O
   LED e a matriz indicam o resultado. O número de rodadas padrão é cinco.

## RAG e temas

Os arquivos de tema ficam em [`python/temas/`](Code/python/temas/). Adicione
arquivos de texto UTF-8 com extensão `.txt`; a interface permite recarregar e
enviar temas. O backend divide o texto em chunks de aproximadamente 400
caracteres, com sobreposição de 80 caracteres, e usa trechos recuperados como
contexto para gerar perguntas inéditas.

Se o endpoint de embeddings estiver indisponível, a recuperação usa TF-IDF e
similaridade do cosseno local. A geração das perguntas ainda exige que o
servidor de chat esteja acessível.

## Diagnóstico rápido

- **Dashboard não abre:** confirme que o app está rodando e acesse o IP da UNO Q
  na porta `8080`.
- **Erro de conexão/geração:** verifique `LLM_BASE_URL`, o modelo configurado e
  se o servidor LLM aceita JSON Schema.
- **Leitura A0 não varia:** confira o terminal central do potenciômetro em A0,
  os terminais externos em 3,3 V/GND e o GND comum. A interface mostra a leitura
  ADC para ajudar no diagnóstico.
- **Sem controle físico no modo local:** execute pelo Arduino App Lab na placa
  para disponibilizar a `Arduino_RouterBridge`.

## Arquivos principais

- [`app.yaml`](Code/app.yaml): manifesto do app e porta web.
- [`python/main.py`](Code/python/main.py): backend Flask, RAG, API e interface.
- [`sketch/sketch.ino`](Code/sketch/sketch.ino): leitura de entradas e controle de
  LEDs/matriz na MCU.
- [`sketch/sketch.yaml`](Code/sketch/sketch.yaml): perfil Arduino Zephyr.
