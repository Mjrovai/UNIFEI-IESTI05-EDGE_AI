# Briefing da equipe de apoio — Verdant (IESTI05)

**Para quem vai ajudar sem conhecer eletrônica nem IA.** Cada pessoa recebe só o seu cartão.
Nada aqui exige conhecimento técnico: são olhos, mãos, relógio e organização.

Prazo final: **09/12/2026, 23:59**. Toda a ajuda abaixo é paralela ao trabalho do autor
(que fica na bancada, com a placa).

---

## Regras para todo mundo (leia antes de qualquer coisa)

1. **Não encoste na protoboard nem nos fios.** Um fio solto custa 1 h de diagnóstico.
2. **Não reinicie, não desligue e não "limpe" nada** na placa ou no computador do autor.
3. **Não apague arquivos** em `verdant_greenhouse/` nem em `~/ArduinoApps/`.
4. **Não instale atualizações** de sistema durante a gravação.
5. Se algo parecer errado, **não conserte: avise e fotografe.**
6. Tudo o que for gravado deve ser **horizontal (paisagem)**, 1080p.

---

## Cartão 1 — Câmera e cena (a maior economia de tempo: ~3 h)

**Você é o operador de câmera e continuísta.** O autor fala e opera o sistema; você filma,
mantém o tempo e cuida do cenário.

### Antes de gravar (20 min)

- [ ] Celular em tripé ou apoiado em livros — **nunca na mão**.
- [ ] Modo avião ligado (sem notificação aparecendo no vídeo).
- [ ] 1080p, 30 fps, horizontal. Limpar a lente.
- [ ] Luz na frente do autor, nunca atrás (janela às costas = silhueta).
- [ ] Mesa livre: só placa, protoboard, planta, copo e monitor.
- [ ] Testar 10 s de gravação e **ouvir** o áudio. Se tiver ventoinha/ar-condicionado, desligue.
- [ ] Cronômetro na tela ou relógio visível para você.

### Durante (o roteiro manda)

Segue `docs/Video_Script.md`. O autor fala; você:

- [ ] Marca o tempo de cada bloco (a tabela do roteiro tem início e duração).
- [ ] Faz **close** quando a cena pede: sensor, LEDs acesos, matriz, tela com números.
- [ ] Segura a planta, o borrifador e o secador nas cenas de umidade/temperatura.
- [ ] **Não fala** durante as cenas. Se o autor errar, faça um sinal combinado e **continue gravando** — o corte é feito depois.
- [ ] Se um bloco passar 20 s do previsto, mostre o relógio: é sinal para encurtar.

### Entregável

Arquivos de vídeo brutos, organizados por bloco (`b1.mp4`, `c2.mp4`, ...), no computador do autor.
**Prazo: até 12:00 de 09/12.**

---

## Cartão 2 — Edição e publicação (~2 h)

**Você não precisa entender o projeto**, só deixar o vídeo assistível e no formato certo.

### O que fazer

- [ ] Instalar um editor gratuito: **CapCut**, **DaVinci Resolve** ou **Clipchamp**.
- [ ] Juntar os blocos na ordem do roteiro, cortando pausas e erros.
- [ ] Nas esperas longas do sistema (a tela parada esperando o modelo responder), aplicar **4× de velocidade** e escrever na tela: *"aguardando o modelo — tempo real: 18 s"*.
- [ ] Legendas automáticas e depois **corrigir os nomes técnicos** (VPD, AHT20, BMP280, llama.cpp, Bridge, MPU, MCU).
- [ ] Inserir 3 cartelas de texto: **1)** título + nome; **2)** "o que roda onde" (MPU/MCU); **3)** "métricas desta gravação".
- [ ] Exportar: **MP4, H.264, 1080p, áudio AAC**. Conferir a duração: entre **10 e 15 min**.

### Entregável

`Team_1_Demo_Video.mp4` na pasta `verdant_greenhouse/docs/`.
**Prazo: até 16:00 de 09/12.**

---

## Cartão 3 — Pesquisa, revisão e logística (~3 h, pode começar já hoje)

### 3a. Referências (1 h)

O relatório já cita 20 obras. Sua tarefa é **conferir e completar** no padrão ABNT:

- [ ] FAO-56 (Allen et al., 1998) — evapotranspiração
- [ ] Alduchov & Eskridge (1996) — ponto de orvalho
- [ ] Rothfusz (1990) — índice de calor
- [ ] Robertson & Zaragoza (2009) — BM25
- [ ] Documentação Arduino UNO Q e Bridge RPC
- [ ] llama.cpp (ggml-org) e o modelo Qwen3.5
- [ ] Livro do curso: *Generative AI at the Edge* (Rovai)
- [ ] Artigos sobre SLM em edge / quantização / JSON schema

Para cada uma: autor, título, ano, veículo, URL e data de acesso. Lista em
`docs/Team_1_Final_Report.pdf`, seção **Referências**.

### 3b. Revisão de português (1 h)

- [ ] Ler o relatório inteiro procurando erro de acento, concordância e pontuação.
- [ ] Conferir consistência: "VPD" sempre maiúsculo, "estufa" (não "greenhouse"), "manjericão" com acento.
- [ ] Verificar se toda figura e tabela tem legenda numerada e é citada no texto.
- [ ] **Não reescrever conteúdo técnico** — só forma.

### 3c. Logística / compras (1 h)

- [ ] 3 LEDs 5 mm difusos (verde, âmbar, vermelho) em loja de eletrônica.
- [ ] Fonte USB-C ≥ 2,5 A e cabo USB-C **de dados**.
- [ ] Uma muda de tomate ou manjericão (viveiro/feira).
- [ ] Uma muda/planta (a do autor tem 50 cm de altura, no vaso).
- [ ] Copo opaco ou pote pequeno (para o truque de umidade), borrifador, fita isolante.
- [ ] Secador de cabelo emprestado, com ar frio **e** quente.
- [ ] Balança de cozinha (emprestada serve).
- [ ] Imprimir `docs/Video_Script.md` (ou deixar aberto no celular).

**Prazo: compras até 21:00 de hoje; revisão até 12:00 de amanhã.**

---

## Cartão 4 — Controle de qualidade da entrega (~40 min, amanhã)

**Você é o último filtro antes do envio.** Trabalho de conferência, zero técnica.

- [ ] Extrair o ZIP `team1_verdant_greenhouse_part2.zip` em uma pasta nova.
- [ ] Conferir a estrutura:
  ```
  team1_verdant_greenhouse_part2/
    Report/Team_1_Final_Report.pdf
    Report/Technical_Specifications.pdf
    Code/            (o projeto inteiro)
    Video/Team_1_Demo_Video.mp4
    README.md
  ```
- [ ] Abrir os dois PDFs: passam de 10 páginas? Têm acentuação correta? Têm sumário?
- [ ] Abrir o MP4: tem som? está na horizontal? tem entre 10 e 15 min?
- [ ] Procurar no relatório a marca **⟨MEDIR⟩** — se sobrar alguma, avisar o autor.
- [ ] Conferir a capa: **nome e matrícula** preenchidos.
- [ ] Confirmar que não há arquivo `LEIA-ME.txt` sobrando em `Video/`.
- [ ] Depois do upload no Moodle: **fotografar a tela de confirmação**.

---

## Divisão sugerida (3 amigos)

| Pessoa | Cartões | Horas hoje | Horas amanhã |
|---|---|---|---|
| Amigo A | 1 (câmera) + ajuda no 4 | 0,5 | 3,5 |
| Amigo B | 2 (edição) | 0,5 (instalar) | 3,0 |
| Amigo C | 3 (pesquisa/revisão/logística) | 2,0 | 1,0 |
| Você | bancada, modelo, medições, relatório | resto | resto |

## Frases prontas para convidar (copie e cole)

> "Preciso de 2 h suas amanhã de manhã para filmar um vídeo de 12 min: você segura a câmera,
> conta o tempo e me avisa quando uma cena estourar. Não precisa entender nada do projeto,
> e tem roteiro pronto com falas e ordem das cenas."

> "Consegue revisar 24 páginas de um relatório em português hoje à noite, só procurando erro
> de acento e concordância? Não mexa no conteúdo técnico — só marque o que está errado."

## O que **ninguém** deve fazer, mesmo querendo ajudar

| Tentação | Por quê não |
|---|---|
| "Consertei o fio que estava solto" | Pode trocar SDA/SCL e derrubar o I2C |
| "Reiniciei a placa para ver se melhorava" | Custa 3 min de subida do modelo e pode perder a captura |
| "Atualizei o sistema" | Pode quebrar o `llama-server` na véspera |
| "Organizei a pasta do projeto" | Pode mover `config.yaml` e o app não sobe |
| "Mudei um parâmetro que parecia errado" | Quebra o equilíbrio entre política local e fallback |
| "Gravei com o celular na mão" | Vídeo tremido é o defeito mais penalizado |
