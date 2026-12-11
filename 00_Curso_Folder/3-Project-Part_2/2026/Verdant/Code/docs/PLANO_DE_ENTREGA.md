# Plano de entrega — IESTI05 Part 2 (prazo: 09/12/2026 23:59)

**Situação em 08/12/2026 11:40: faltam ~36 h.**

Pronto: código completo (13 módulos + 190 testes passando), dashboard, `README.md`,
`Technical_Specifications.pdf` (15 pág.), `Video_Script.pdf` (12 pág.), scripts de
instalação/benchmark/simulação/empacotamento.
Falta: **ligar o hardware, rodar o modelo na placa, medir, preencher o relatório, gravar o vídeo.**

O cronograma abaixo cabe em ~16 h de trabalho, deixando ~8 h de folga antes do prazo.

---

## 0. O que já está pronto (não mexer sem motivo)

- [x] App Lab completo: `app.yaml`, `config.yaml`, `sketch/`, `python/`, `services/`, `assets/`
- [x] Firmware do MCU: drivers I2C próprios (AHT20 + BMP280), LEDs PWM, matriz 8×13, botão,
      política local de segurança (assume após 30 s sem comando do MPU)
- [x] MPU: VPD, validação cruzada de sensores, fallback determinístico, structured output com
      validação e reparo, RAG BM25, function calling, dashboard sem framework, CSV/JSONL, métricas
- [x] Extensão multimodal opcional (`python/vision.py`, desligada por padrão)
- [x] 190 testes automatizados (`python -m unittest discover -s tests`)
- [x] `README.md`, `Technical_Specifications.pdf`, `Video_Script.pdf` (+ `.md`), este plano
- [x] `scripts/install_llama.sh`, `benchmark.py`, `simulate.py`, `package.ps1`

**Regra:** daqui pra frente, mexer em código só com os testes passando.

---

## Cronograma (hoje)

### 11:40 → 13:00 · Bancada e I2C (etapa crítica)

- [ ] 1.1 Montar: módulo AHT20+BMP280 em A4/A5/3V3/GND; LEDs com 220 Ω em D5/D6/D9; botão D4–GND
- [ ] 1.2 Conferir polaridade dos LEDs e continuidade dos jumpers
- [ ] 1.3 `ssh arduino@<board>.local` e `i2cdetect -y 1` → precisa aparecer `38` e `76`/`77`
- [ ] 1.4 Se não aparecer: inverter SDA/SCL, conferir 3V3, testar o módulo sozinho
- [ ] 1.5 Foto da bancada (relatório + vídeo)

> Se o I2C não responder em 1 h, pare tudo e resolva: sem sensor não há projeto.

### 13:00 → 14:30 · Firmware sozinho

- [ ] 2.1 `arduino-app-cli app start ~/ArduinoApps/verdant_greenhouse` (ou Run no App Lab)
- [ ] 2.2 Log do app: `[verdant] AHT20=ok BMP280=ok`
- [ ] 2.3 Matriz mostra um glifo; toque curto no botão pisca a animação "pensando"
- [ ] 2.4 Dedos no sensor → umidade sobe → ventoinha (âmbar) liga após ~3 amostras
- [ ] 2.5 Toque longo (>1,5 s) → entra em modo local

### 14:30 → 16:00 · llama.cpp + modelo (deixar compilando em background)

- [ ] 3.1 `bash scripts/install_llama.sh` (~20-40 min; siga a etapa 2 enquanto roda)
- [ ] 3.2 `curl -s http://127.0.0.1:8080/health` → `{"status":"ok"}`
- [ ] 3.3 `sudo reboot` e confirmar que o serviço volta sozinho (o enunciado exige isso)

### 16:00 → 18:30 · App completo + primeira decisão do SLM

- [ ] 4.1 Reiniciar o app; log mostra `llama-server reachable`, rotas e `RAG ready: chunks=N`
- [ ] 4.2 Dashboard abre: leituras, histórico, atuadores
- [ ] 4.3 Em ≤60 s chega a primeira decisão com `"source": "llm"` em `data/decisions.jsonl`
- [ ] 4.4 Chat: "devo irrigar o tomate hoje?" → resposta em PT
- [ ] 4.5 Irrigação manual pelo dashboard e por `curl`; conferir o orçamento caindo
- [ ] 4.6 Ajustar `prompts.SYSTEM_DECISION` se as respostas vierem fora da faixa (1 iteração só)

### 18:30 → 20:00 · Testes de falha (viram a seção 5 do relatório)

- [ ] 4.7 `sudo systemctl stop llama-server` → decisões passam a `"source": "fallback"`
- [ ] 4.8 Desconectar SDA → `sensor_fault`, irrigação inibida, glifo de falha
- [ ] 4.9 Matar o app / reiniciar o MPU → MCU continua controlando sozinho
- [ ] 4.10 Anotar: cenário, o que se esperava, o que aconteceu, horário

### 20:00 → 21:30 · Medições

- [ ] 5.1 `python3 scripts/benchmark.py --runs 3` (na placa, ~10 min)
- [ ] 5.2 Copiar `docs/benchmark_results.csv` para o PC
- [ ] 5.3 Preencher os `⟨MEDIR⟩` do relatório (latência p50/p95, tok/s, taxa de JSON válido,
      RAM, temperatura do SoC)
- [ ] 5.4 Taxa de fallback: `grep -c '"source": "fallback"' data/decisions.jsonl`
- [ ] 5.5 Exportar `data/telemetry.csv` e gerar 1 figura de histórico

> Se faltar tempo: escreva "não medido" e explique. **Nunca invente número.**

### 21:30 → 23:00 · Fechar o relatório

- [ ] 6.1 Regenerar: `python docs/build_report.py`
- [ ] 6.2 Buscar por `⟨` no PDF: não deve sobrar placeholder
- [ ] 6.3 Inserir fotos (bancada, close dos sensores, dashboard)
- [ ] 6.4 Nome/matrícula na capa e nos créditos; conferir as 7 seções

### Amanhã 08:00 → 10:30 · Gravar o vídeo

- [ ] 7.1 Ler `docs/Video_Script.md` inteiro (no celular, durante a gravação)
- [ ] 7.2 Pré-produção: bancada limpa, servidor no ar, dashboard aberto, terminais posicionados,
      microfone testado, celular em tripé
- [ ] 7.3 Gravar em blocos (a / b+c+d / e) — refazer só o bloco ruim
- [ ] 7.4 Cenas obrigatórias: hardware em close, leitura em tempo real, decisão do SLM aparecendo,
      atuador acionando, métricas na tela, `stop llama-server` → fallback
- [ ] 7.5 Conferir áudio antes de seguir (sem ventoinha do notebook, sem eco)

### Amanhã 10:30 → 13:00 · Editar

- [ ] 7.6 Cortar esperas; acelerar 2×/4× as latências; legendas nos números
- [ ] 7.7 Exportar `docs/Team_1_Demo_Video.mp4` (1080p, ≤15 min)

### Amanhã 13:00 → 14:00 · Empacotar

- [ ] 8.1 `pwsh scripts/package.ps1 -Team team1`
- [ ] 8.2 Extrair o ZIP em outra pasta e testar: README, PDFs, testes
- [ ] 8.3 Conferir `Report/` (2 PDFs), `Code/` (repo), `Video/` (MP4), `README.md`
- [ ] 8.4 **Submeter até 22:00** (quase 2 h de margem)

### Amanhã 14:00 → 22:00 · Folga

Use para: refazer o vídeo se o áudio ficou ruim, corrigir o relatório, polir o dashboard.
**Não** comece feature nova. A webcam/multimodal já está implementada e desligada — só ligue se
tudo acima estiver concluído e testado.

---

## Definição de pronto (checklist da rubrica)

| Requisito do enunciado | Onde está | Status |
|---|---|---|
| UNO Q 4 GB, ≥2 sensores, ≥2 atuadores | AHT20 + BMP280 + botão; 3 LEDs + matriz | montar |
| SLM ≤2B GGUF 4/8 bits rodando **no UNO Q** | Qwen3.5-0.8B Q8_0 via llama.cpp | instalar |
| Arquitetura dual-brain com Bridge RPC | `sketch.ino` ↔ `python/main.py` | pronto |
| ≥1 técnica de otimização | structured output + RAG + function calling (+ visão opcional) | pronto |
| Latência medida e projetada | `scripts/benchmark.py`, seção 5 do relatório | medir |
| App Lab (`app.yaml`, `python/`, `sketch/`) | raiz do repo | pronto |
| Código modular, comentado, erros tratados | 13 módulos + 190 testes | pronto |
| Relatório com as 7 seções | `docs/Team_1_Final_Report.pdf` | preencher medições |
| Documento de especificações | `docs/Technical_Specifications.pdf` | pronto |
| Repositório de código | `Code/` no ZIP | pronto |
| Vídeo 10–15 min | `docs/Video_Script.pdf` | gravar |
| ZIP no formato exigido | `scripts/package.ps1` | pronto |

---

## Riscos e planos B

| Risco | Prob. | Plano B |
|---|---|---|
| I2C não responde | média | conferir SDA/SCL/3V3; testar cada sensor isolado; módulo reserva |
| llama.cpp não compila | baixa | binário pré-compilado do curso; ou modelo no PC via LAN (documentar como degradação) |
| JSON inválido quase sempre | média | o cliente já cai para `json_object`; reduzir `max_tokens_decision` para 160; fallback cobre a demo |
| Decisão > 60 s | média | tirar o RAG do prompt de decisão; `-t 3` no servidor |
| Placa reinicia sob carga | baixa | fonte 3 A; desligar o dashboard durante o benchmark |
| Vídeo ruim/sem tempo | média | gravar em blocos; 1 take de 12 min bem narrado basta; roteiro tem plano B por cena |

---

## Ordem de prioridade se o tempo apertar

1. Sistema rodando com o SLM respondendo (etapas 1–4).
2. Vídeo (etapa 7) — entregável obrigatório, não dá para improvisar depois.
3. Medições no relatório (etapa 5) — enriquece a nota; pode virar "não medido" justificado.
4. Polimento visual e figuras extras — primeiro a cortar.
