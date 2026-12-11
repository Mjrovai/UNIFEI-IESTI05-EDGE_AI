> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 2**
>
> - **Equipe:** Tobias do Couto Peçanha e Guilherme Henrique Almeida Santos
> - **Professor:** Marcelo José Rovai
> - **Vídeo (explicação + demonstração):** https://youtu.be/lXUxS0D_R88
> - **Relatório e especificações técnicas:** [Report/Smart_Grow_AI_Report.pdf](Report/Smart_Grow_AI_Report.pdf)
> - **Repositório original dos alunos:** https://github.com/tcp1705/Smart-Grow-AI
> - **Código:** pasta [Code/](Code/). Os comandos abaixo devem ser executados a partir dela.

---

# Smart Grow AI

Protótipo acadêmico de monitoramento de cultivo com Arduino UNO Q (4 GB), inferência local e recuperação de conhecimento (RAG). O sistema compara temperatura, umidade relativa do ar e luminosidade relativa com limites experimentais de alface, tomate e girassol. LEDs simulam iluminação e ventilação; não há controle de cargas reais.

## Arquitetura

DHT22 + LDR → MCU (sketch) → Bridge RPC → Python/Flask → RAG (BGE + SQLite) → Qwen3.5 → validação determinística → Bridge RPC → LEDs/matriz. O dashboard consulta a API periodicamente. O systemd supervisiona os modelos e o watchdog recupera a aplicação quando detecta indisponibilidade persistente.

## Hardware

| Componente | Conexão |
|---|---|
| DHT22 | 3,3 V, GND, DATA em D2, pull-up 10 kΩ entre DATA e 3,3 V |
| LDR | 3,3 V → LDR → A0 → resistor 10 kΩ → GND |
| LED verde | D4, resistor série 4,7 kΩ, GND |
| LED amarelo | D5, resistor série 4,7 kΩ, GND |
| LED vermelho | D6, resistor série 4,7 kΩ, GND |
| Matriz | Integrada ao Arduino UNO Q |

A luminosidade é relativa (0–100%), calibrada com ADC de 12 bits: escuro 60, iluminação ambiente 3170 e iluminação intensa 3830. Não corresponde a lux. O DHT22 mede o ar, não o solo. Os limites das espécies são experimentais, não prescrições agronômicas.

## Requisitos e instalação

- Arduino UNO Q com ambiente Arduino App Lab e arduino-app-cli configurados.
- Python 3 com requests e Flask; dependências em python/requirements.txt. O App Lab fornece a integração arduino.app_utils.
- llama.cpp compilado em /home/arduino/llama.cpp/build/bin/llama-server, compatível com os argumentos dos serviços fornecidos.
- Bibliotecas MCU especificadas em sketch/sketch.yaml.
- Modelos GGUF obtidos separadamente: Qwen3.5-0.8B Q8_0 em /home/arduino/models/Qwen_Qwen3.5-0.8B-Q8_0.gguf e BGE-small-en-v1.5 Q8_0 em /home/arduino/models/embed/bge-small-en-v1.5-q8_0.gguf. Os modelos e binários não estão incluídos.

Copie o repositório para /home/arduino/ArduinoApps/smart-grow-ai. Os serviços fornecidos pressupõem o usuário arduino e esse caminho. Ajuste o endereço IP em python/config.json e python/rag.py se a placa não usar 192.168.0.192. Preserve a conectividade dos containers com as portas 8081 e 8082. Use somente em rede local confiável: os serviços não implementam autenticação.

Na placa, a partir da pasta do projeto, com os modelos instalados:

```bash
sudo cp services/llama-server.service services/llama-embedding.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now llama-server.service llama-embedding.service
curl -fsS http://127.0.0.1:8081/health
curl -fsS http://127.0.0.1:8082/health
```

Aguarde ambos retornarem status ok. O banco plants.db já está incluído. Para recriá-lo, execute com requests disponível no Python do host (o servidor de embeddings precisa estar ativo):

```bash
python3 python/rag.py --build
arduino-app-cli app start .
```

Acesse http://192.168.0.192:7000/ (substitua pelo IP da placa). Após confirmar o funcionamento, habilite a supervisão:

```bash
sudo cp services/smart-grow-watchdog.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now smart-grow-watchdog.service
```

Para manutenção, pare primeiro o watchdog para evitar que ele reinicie a aplicação intencionalmente parada:

```bash
sudo systemctl stop smart-grow-watchdog.service
arduino-app-cli app stop .
```

## Reprodução do benchmark

Com os dois modelos ativos e o watchdog e a aplicação parados, execute:

```bash
python3 -u python/benchmark.py | tee benchmark_terminal.txt
```

O benchmark salva um CSV com 18 casos controlados. Não aciona LEDs e não avalia a precisão física dos sensores nem a qualidade textual das justificativas.

```bash
arduino-app-cli app start .
sudo systemctl start smart-grow-watchdog.service
```

## Resultados (08/12/2026)

- Inferências concluídas: 18/18; decisões originais corretas: 5/18 (27,78%).
- Decisões validadas: 18/18 (100% de conformidade com as regras nos casos testados); 13 correções. Não significa 100% de precisão do modelo.
- Latência média: 18,803 s (12,230–25,870 s); recuperação RAG: 0,080 s.
- Prompt: 10,735 tokens/s; geração: 5,672 tokens/s.
- RAM média: 2590,389 MiB; CPU média durante inferência: 97,889%; temperatura amostrada média: 62,556 °C e máxima: 63,7 °C.
- Potência elétrica não medida. Recursos térmicos e memória são amostras ao fim das inferências, não máximos contínuos.

Os arquivos originais do ensaio estão em results/.

## Organização do código

- app.yaml: configuração App Lab.
- sketch/: firmware, pinos e funções RPC.
- python/main.py: leitura de sensores, seleção de espécie, validação e API Flask.
- python/inference.py: prompt, saída JSON e integração com o modelo.
- python/rag.py, plants.json, plants.db: base de conhecimento e busca vetorial.
- python/utils.py: métricas do Linux.
- python/templates/index.html: dashboard.
- python/benchmark.py: ensaio controlado.
- watchdog.py e services/: supervisão e inicialização.

## Interfaces

- GET /: interface web; GET /api/state: leituras, limites, status, resultado, histórico e recursos.
- POST /api/plant: JSON com plant igual a Lettuce, Tomato ou Sunflower.
- Bridge RPC: get_temperature(), get_humidity(), get_light(), set_leds(green, yellow, red), set_matrix(state), sendo 0 normal, 1 processando e 2 atenção.

## Limitações

A validação usa limites definidos no código; não substitui avaliação agronômica. O modelo pode produzir explicações contraditórias mesmo quando os comandos booleanos são corrigidos. O histórico gravado em disco não é restaurado no dashboard após reinício. IP, caminhos dos modelos e perfil do sistema precisam ser adaptados a outras placas. Em caso de perda total do Bridge, o software pode não conseguir atualizar os atuadores até a recuperação. Não conectar cargas reais diretamente aos pinos.

## Referências e ferramentas

- Arduino UNO Q e App Lab: https://www.arduino.cc/
- llama.cpp: https://github.com/ggml-org/llama.cpp
- University of Maryland Extension: https://www.extension.umd.edu/resource/growing-lettuce-home-garden
- University of Minnesota Extension: https://extension.umn.edu/garden-and-home/yard-and-garden/gardening-in-minnesota/growing-tomatoes
- NC State Extension: https://plants.ces.ncsu.edu/plants/helianthus-annuus/
- ChatGPT (OpenIA): utilizado para revisão de algumas etapas do desenvolvimento e auxílio na resolução de problemas.