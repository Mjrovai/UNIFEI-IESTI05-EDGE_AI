> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 2**
>
> - **Equipe:** Diogo Abreu da Silva, Guilherme Gama, Igor da Silva Dias e Jonny Marcus Santos Militão
> - **Professor:** Marcelo José Rovai
> - **Vídeo (demonstração):** https://youtu.be/su9YVwT2Hjs
> - **Relatório e especificações técnicas:** [Report/Edge_Safety_CoPilot_Report.pdf](Report/Edge_Safety_CoPilot_Report.pdf)
> - **Repositório original do grupo:** https://github.com/guilherm-gama/IESTI05-PJFINAL
> - **Código:** pasta [Code/](Code/). Os comandos e caminhos abaixo são relativos a ela.

---

# Edge Safety Co-Pilot

Projeto final de IESTI05 — MACHINE LEARNING SYSTEMS ENGENEERING, UNIFEI.

**Grupo:** Grupo Guilherme

**Equipe:** DIOGO ABREU DA SILVA (2025009690) - GUILHERME GAMA (2026008473) - IGOR DA SILVA DIAS (2024003736) - JONNY MARCUS SANTOS MILITAO (2024011970)

Monitoramento e sinalização embarcados na Arduino UNO Q, com MCU STM32U585/Zephyr, aplicação Python no MPU Linux e inferência local Qwen3.5-0.8B Q4_K_M. O protótipo usa MQ-2, HC-SR04, LEDs e buzzer. A política determinística controla os atuadores; o SLM gera pareceres consultivos.

[Repositório GitHub](https://github.com/guilherm-gama/IESTI05-PJFINAL) · [Especificações técnicas](Code/docs/TECHNICAL_SPECIFICATIONS.md) · [Relatório](Code/docs/RELATORIO_FINAL_GRUPO_GUILHERME.md) · [Esquema elétrico](Code/docs/esquema_eletrico.svg) · [Evidências dos ensaios](Code/docs/evidencias/validacao_final/)

## Hardware

Arduino UNO Q (4 GB), sensores MQ-2 e HC-SR04, LEDs azul e vermelho, buzzer passivo, seis resistores de 4,7 kΩ, um resistor de 1 kΩ, protoboard e jumpers. Os sensores foram adquiridos externamente. Consulte as especificações para alimentação, divisores resistivos e pinagem.

## Instalação

1. Crie o aplicativo `edge-safety-copilot` no Arduino App Lab e compile `sketch/sketch.ino` para `arduino:zephyr:unoq`, conforme `sketch/sketch.yaml`.
2. Compile o [llama.cpp](https://github.com/ggml-org/llama.cpp) no Linux da placa, no commit `e5cd6e34ba1070a3e39c49d2388d7f188ef4fe35`. Obtenha o GGUF Q4_K_M conforme as especificações. O arquivo usado nos ensaios tem SHA-256 `fb044e93939a70469c905781334f5de1e6c8b608ced6cbc8c9249bd4127d9526`.
3. Inicie o servidor com `scripts/start_llama_q4.sh` (porta 8081). Verifique `curl -sf http://127.0.0.1:8081/health`.
4. Copie `config.yaml` para a raiz do app e para `python/`, e `hardware.py`, `inference.py`, `main.py` e `utils.py` para `python/`. Instale as dependências indicadas em `requirements.txt` no ambiente apropriado antes de operar offline. No container App Lab já configurado, não copie requirements.txt se o inicializador tentar instalar pacotes pela rede.
5. Reinicie o container `edge-safety-copilot-main-1` e abra `http://IP_DA_PLACA:5000`. A instalação inicial pode requerer internet; o funcionamento e a inferência são locais.

## Utilização e testes

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q tests/test_inference_unit.py tests/test_jonny_integration_unit.py tests/test_safety.py
python main.py --cli --server-url http://IP_DA_PLACA:5000
```

O dashboard apresenta telemetria, diagnóstico, estado dos atuadores e métricas; o operador pode enviar perguntas e visualizar a resposta em um campo próprio, preservado durante as avaliações automáticas. A interface indica espera, falhas e fallback. A API disponibiliza `GET /api/status`, `GET /api/telemetry`, `GET /api/diag`, `POST /api/ask` e `POST /api/evaluate`. As avaliações com telemetria injetada são simuladas e não atuam no hardware. Os comandos manuais e a pausa do modo reativo retornam HTTP 409.

Na UNO Q, o script `scripts/benchmark_api.py --out DIRETORIO_NOVO` executa os cenários controlados, monitora a telemetria e registra os resultados. `scripts/validate_fallback.py` testa um cliente isolado no container App Lab sem interromper o servidor real. O resultado dos ensaios está em `docs/evidencias/validacao_final/resultados.json`.

## Estrutura

- `main.py`, `hardware.py`, `inference.py`, `utils.py`, `config.yaml`: aplicação.
- `sketch/`: firmware e configuração do MCU.
- `scripts/`: inicialização do modelo, benchmark, compilação documental e empacotamento.
- `tests/`: testes automatizados e ensaios ao vivo.
- `docs/`: especificações, relatório em Markdown, diagramas, fotos e dados experimentais.
- `data/`: pasta de logs gerados durante a execução.
- `Report/`: PDFs da documentação.

## Limitações

O MQ-2 fornece índice relativo, não ppm. A validação física não inclui exposição a gases inflamáveis. A latência do SLM é da ordem de dezenas de segundos e o HC-SR04 pode apresentar perda de eco. O intervalo de 250 ms do loop é nominal. A comunicação RPC é necessária para atuar; o protótipo não é certificado. Restrinja as portas 5000 e 8081 à rede de bancada confiável.

## Documentação e entrega

Para recompilar os PDFs, instale Markdown e WeasyPrint em um ambiente de documentação e execute:

```bash
python scripts/compile_pdf.py docs/RELATORIO_FINAL_GRUPO_GUILHERME.md Report/Grupo_Guilherme_Final_Report.pdf
python scripts/compile_pdf.py docs/TECHNICAL_SPECIFICATIONS.md Report/Technical_Specifications.pdf
```

Com o vídeo demonstrativo real em `Video/`, execute `python scripts/build_submission_package.py --team-id Grupo_Guilherme`, utilizando a identificação Grupo Guilherme. A opção `--sem-video` gera somente o pacote de conferência.

## Créditos

Materiais da disciplina do Prof. Marcelo Rovai (UNIFEI), documentação Arduino, Qwen, llama.cpp e Pydantic. Implementação e testes desenvolvidos pela equipe com apoio de ferramentas de assistência à programação e documentação, incluindo ChatGPT (OpenAI), conforme a orientação de atribuição acadêmica do enunciado.
