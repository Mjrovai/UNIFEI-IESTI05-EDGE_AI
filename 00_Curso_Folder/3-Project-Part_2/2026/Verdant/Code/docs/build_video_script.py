#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gera o roteiro do vídeo de demonstração do Verdant.

Saídas (na mesma pasta deste arquivo):
    Video_Script.docx   -> convertido para Video_Script.pdf com office_convert
    Video_Script.md     -> versão linear, para ler no celular durante a gravação

Uso:
    python build_video_script.py

O conteúdo técnico foi lido do próprio repositório (config.yaml, app.yaml,
sketch/sketch.ino, python/*.py, services/llama-server.service, tests/). Os
números de referência vêm dos comentários de projeto desses arquivos; tudo entre
[colchetes] deve ser confirmado na tela no momento da gravação.
"""

from __future__ import annotations

import os
import re

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

GREEN_DARK = RGBColor(0x1B, 0x43, 0x32)
GREEN = RGBColor(0x2E, 0x6B, 0x4F)
GREY = RGBColor(0x5A, 0x5A, 0x5A)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

TOTAL = "14:25"
USABLE = 17.6  # cm úteis (A4 com as margens abaixo)

# =============================================================================
# 1. Conteúdo
# =============================================================================

FICHA = [
    ("Disciplina", "IESTI05 — Edge AI Engineering (UNIFEI) · projeto final"),
    ("Sistema", "Verdant — assistente de estufa com SLM no Arduino UNO Q"),
    ("Equipe", "1 pessoa (todos os papéis)"),
    ("Duração alvo", TOTAL + "  ·  janela exigida: 10–15 min"),
    ("Versão curta", "12:05 — ordem de cortes na seção 9"),
    ("Formato", "MP4 H.264, 1080p30, áudio AAC · sistema real, sem simulação"),
]

NOTA = (
    "Como usar: leia apenas a coluna FALA. As colunas NA TELA e AÇÃO TÉCNICA são para o "
    "operador (você, com as duas mãos ocupadas). Tudo entre [colchetes] é para preencher na "
    "hora, olhando a tela. Os comandos rodam no shell Linux da placa (SSH ou terminal do App "
    "Lab), não no Windows."
)

SETUP = [
    "# no terminal do PC, com SSH na placa (ou no terminal do App Lab)",
    "cd ~/ArduinoApps/verdant_greenhouse",
    'export WEB="http://127.0.0.1:7000"   # endereço exibido na aba Web UI do App Lab',
    'export API="$WEB/api"',
]

RESUMO = [
    ("0:00", "0:25", "Abertura (cartão de título, voz por cima)"),
    ("0:25", "1:00", "a) Apresentação da equipe e do problema"),
    ("1:25", "1:10", "b1) Hardware: UNO Q, sensores, LEDs, matriz, botão"),
    ("2:35", "1:20", "b2) Arquitetura: o que roda no MPU e o que roda no MCU"),
    ("3:55", "0:50", "c1) Bancada ao vivo + dashboard no estado atual"),
    ("4:45", "1:10", "c2) Ar seco → o SLM manda irrigar (LED verde)"),
    ("5:55", "0:45", "c3) Calor → ventoinha 100% (LED âmbar)"),
    ("6:40", "0:30", "c4) Úmido → ventoinha 70% (LED âmbar)"),
    ("7:10", "1:10", "c5) Chat: RAG + function calling"),
    ("8:20", "0:40", "c6) llama-server morto → fallback determinístico"),
    ("9:00", "0:40", "c7) Sensor fora do barramento → sensor_fault, irrigação inibida"),
    ("9:40", "0:40", "c8) MPU morto → política local do MCU (TTL de 30 s)"),
    ("10:20", "0:40", "d1) Estrutura do código e o sanitizador"),
    ("11:00", "0:45", "d2) Structured output: schema, validação e reparo"),
    ("11:45", "1:05", "d3) Prompt, function calling, confiabilidade e métricas"),
    ("12:50", "1:25", "e) Resultados: conquistas, desafios, melhorias futuras"),
    ("14:15", "0:10", "Encerramento"),
]

PRE = [
    (
        "Bancada (30 min antes)",
        [
            "UNO Q + protoboard + AHT20 (0x38) e BMP280 (0x76) no I2C A4/A5, com fios curtos.",
            "3 LEDs com resistor de 220 Ω: verde D5 (bomba), âmbar D6 (ventoinha), azul D9 (luz).",
            "Botão D4 para GND (pull-up interno) — testar o toque curto e o toque longo de 1,5 s.",
            "Planta de 50 cm (vaso + terra) ao lado da bancada, com boa luz; o sensor vai num espeto a 35 cm do chão, a 10–15 cm da folhagem.",
            "Copo opaco (ou pote) para criar micro-ambiente; secador com ar FRIO e QUENTE; borrifador; opcional: capa plástica transparente alta só para os planos de beleza.",
            "Placa e protoboard FORA de qualquer caixa: o UNO Q dissipa 3–5 W e aqueceria o ar que está sendo medido (erro de ~4 °C em volume pequeno).",
            "Cabo USB-C de dados (cabo de carga não serve: o App Lab precisa do link).",
            "Fonte/carregador suficiente para a placa + modelo rodando (não alimente por hub).",
            "Etiquetar o cabo do I2C com fita: na cena C7 você puxa esse cabo ao vivo.",
            "Monitor com o dashboard aberto ao lado, dentro do mesmo enquadramento.",
        ],
    ),
    (
        "Software e placa (40 min antes)",
        [
            "systemctl is-active llama-server → active; curl -s http://127.0.0.1:8080/health → ok.",
            "Aquecer o modelo com uma chamada antes de gravar (a primeira chamada sempre parece lenta).",
            "Deixar o app rodando 10–15 min antes: sem histórico, o p95 não aparece na tela.",
            "Conferir o perfil ativo (tomate) em /api/plants e o modo em /api/state (auto).",
            "Anotar o endereço e a porta do dashboard e colar no roteiro impresso (mudam por DHCP).",
            "Abrir 4 terminais com fonte 16–18, fundo escuro, prompt curto e sem histórico com senha.",
            "Rodar sudo -v antes de gravar (renova o cache e evita a cena C6 pedir senha).",
            "git status limpo; data/decisions.jsonl e data/telemetry.csv já populados.",
        ],
    ),
    (
        "Câmera, áudio e luz (20 min antes)",
        [
            "Câmera em tripé, 1080p30, foco manual no sensor, balanço de branco fixo.",
            "Luz difusa na frente da bancada; nunca janela atrás do objeto (contraluz estoura o sensor).",
            "Microfone de lapela ou fone com mic a 15–20 cm da boca; gravar 30 s e OUVIR antes.",
            "Celular no silencioso e notificações do PC desligadas (modo foco).",
            "Marcar no chão a posição do tripé do plano fechado dos LEDs e da matriz.",
            "Cronômetro visível para você, fora do enquadramento.",
        ],
    ),
    (
        "Roteiro e ensaio (10 min antes)",
        [
            "Roteiro impresso + caneta; marcar as 3 falas que você erra mais.",
            "Cronômetro do take: alvo " + TOTAL + "; se passar de 15:00, corte a cena C4.",
            "Take de segurança das cenas de risco (C2, C3, C6) gravado ANTES da sessão principal.",
            "Decorar a frase de contingência de cada cena (seção 4): falha narrada vale nota.",
            "Testar 1 decisão completa de ponta a ponta: botão → matriz pensando → LED. Se não fechar, NÃO grave.",
        ],
    ),
]

CMD = "cmd"
DO = "do"

SCENES = [
    {
        "code": "0",
        "time": "0:00–0:25",
        "dur": "0:25",
        "title": "Abertura — cartão de título",
        "screen": [
            "Cartão gerado na edição: nome do projeto, disciplina, seu nome.",
            "Fundo escuro, tipografia grande, 3 s.",
            "Depois disso: plano aberto da bancada com tudo ligado (LEDs já visíveis).",
        ],
        "speech": [
            ("0:00", "Oi. Esse é o Verdant: um assistente de estufa que roda inteiro num Arduino UNO Q. Sem nuvem, sem internet, sem GPU. Um modelo de linguagem de oito décimos de bilhão de parâmetros decide irrigação, ventilação e luz — e quem executa é o microcontrolador da própria placa. Nos próximos quatorze minutos eu mostro ele rodando na bancada, abro o código e mostro os números."),
        ],
        "action": [
            (DO, "Grave esta fala separada, em sala silenciosa, e cole por cima do cartão."),
            (DO, "Plano de corte para o plano aberto no fim da frase."),
        ],
        "risks": [
            ("Áudio da abertura com eco de sala", "primeira frase abafada", "Gravar a abertura em outro ambiente e sincronizar na edição (2 min de trabalho).", "Gravada à parte; sigo o roteiro."),
        ],
    },
    {
        "code": "A",
        "time": "0:25–1:25",
        "dur": "1:00",
        "title": "a) Apresentação da equipe",
        "screen": [
            "Plano médio seu, bancada ao fundo já ligada.",
            "Sobreposição discreta: nome, disciplina, “equipe de 1 pessoa”.",
            "Opcional: slide de 5 s com a lista de papéis.",
        ],
        "speech": [
            ("0:25", "Meu nome é [SEU NOME], e a equipe é de uma pessoa: eu. Então todos os chapéus são meus — firmware do microcontrolador, camada de controle em Python, inferência, testes, documentação e este vídeo. Falei isso primeiro porque o escopo foi dimensionado para uma pessoa: um sistema que faz uma coisa só, com poucas decisões por minuto, e que se sustenta em cada linha."),
            ("0:45", "O problema que ele resolve é chato e real. Estufa pequena tem dois problemas: ninguém olha o sensor às três da manhã, e a regra de manejo está numa ficha técnica que ninguém lê na hora certa. O Verdant junta as duas pontas: mede o clima, deixa um modelo de linguagem decidir dentro de faixas agronômicas, e mantém três camadas de trava para o caso de o modelo errar. Se ele errar, a estufa não alaga e não cozinha a planta."),
        ],
        "action": [
            (DO, "Nada técnico. Não mostrar terminal ainda: guarde o terminal para a demo."),
            (DO, "Diga seu nome devagar — é o único momento em que a banca te identifica."),
        ],
        "risks": [
            ("Falar rápido demais e passar de 1:20", "cronômetro estoura", "Regravar só este bloco: é o mais fácil de refazer, sem hardware.", "Fecho o bloco em um minuto."),
        ],
    },
    {
        "code": "B1",
        "time": "1:25–2:35",
        "dur": "1:10",
        "title": "b1) Hardware — walkthrough da bancada",
        "screen": [
            "Close no UNO Q: destacar com o dedo as duas metades (Linux / MCU).",
            "Close no AHT20 e no BMP280, fios no A4/A5.",
            "Close nos 3 LEDs e na matriz 8×13.",
            "Close no botão D4.",
        ],
        "speech": [
            ("1:25", "Isso aqui é o UNO Q, e ele tem duas cabeças. Do lado Linux, um quad-core Cortex-A53 com quatro gigabytes de RAM — é onde rodam o Debian, o llama.cpp e o meu Python. Do lado microcontrolador, um STM32U585 com Zephyr, que fala com os sensores e com os atuadores. Dois mundos separados, e essa separação é o projeto."),
            ("1:55", "O sensor é este, no espeto a trinta e cinco centímetros do chão: AHT20, temperatura e umidade, no endereço 0x38; BMP280, temperatura e pressão, no 0x76. Os dois no mesmo I2C, A4 e A5. A altura não é decorativa — é a zona da copa, onde a planta realmente transpira; sensor no fundo do vaso mede outra coisa. E repare que eu tenho duas medidas independentes de temperatura: isso não é redundância à toa, é o que me deixa pegar sensor mentindo, e eu mostro isso na demo."),
            ("2:20", "Atuadores: três LEDs, que o enunciado permite. Verde no D5 é a bomba, âmbar no D6 é a ventoinha, azul no D9 é a luz. E essa matriz oito por treze é o rosto do sistema: o diagnóstico vira pictograma, então você olha a estufa de longe e sabe o que está acontecendo. E esse botão: toque curto pede decisão na hora; toque longo passa o controle para o microcontrolador."),
        ],
        "action": [
            (DO, "Câmera na mão, movimentos curtos; parar 2 s em cada close (a edição precisa de respiro)."),
            (DO, "Não force LED aceso aqui: a matriz já está viva e os LEDs aparecem nas cenas C2–C4."),
        ],
        "risks": [
            ("Close tremido ou fora de foco", "texto do sensor ilegível", "Refilmar o close com a câmera apoiada na mesa; o áudio deste bloco permanece o mesmo.", "Deixo o foco no sensor e volto."),
        ],
    },
    {
        "code": "B2",
        "time": "2:35–3:55",
        "dur": "1:20",
        "title": "b2) Arquitetura — o que roda no MPU e no MCU",
        "screen": [
            "Diagrama de 3 blocos: MCU (amostra 2 s, política local) ↔ Bridge ↔ MPU (agronomia, SLM, validação, sanitize).",
            "Seta destacada no TTL de 30 s.",
            "Alternativa sem diagrama: dois terminais lado a lado (serial do MCU e journal do app).",
        ],
        "speech": [
            ("2:35", "A arquitetura segue uma regra: cada lado faz só o que consegue fazer sozinho. O microcontrolador amostra a cada dois segundos, aplica a política de segurança local e publica uma linha de JSON para o Linux. Ele aceita de volta um comando em CSV: bomba, minutos, ventoinha, porcento, luz, porcento, pictograma. CSV porque o microcontrolador não tem biblioteca de JSON e oito campos fixos se leem em vinte linhas."),
            ("3:05", "Do lado Linux: chega telemetria, a agronomia deriva VPD, ponto de orvalho, umidade absoluta e tendência de pressão; o perfil da cultura dá as faixas alvo; o controlador decide se é hora de consultar o modelo — no máximo uma vez por minuto, no mínimo a cada vinte segundos, ou antes se o clima mudou de verdade: um grau e meio, ou cinco por cento de umidade, em dez minutos. O modelo recebe um retrato congelado e devolve um JSON. Esse JSON é validado, higienizado, e só então vira comando."),
            ("3:38", "E o detalhe que mais importa: o microcontrolador tem um TTL de trinta segundos. Se o Linux para de falar, ele para de obedecer e assume a política local. Não existe ponto único de falha entre as duas metades."),
        ],
        "action": [
            (DO, "Prepare o diagrama antes; se for improvisar no papel, filme o papel de cima, apoiado."),
            (DO, "Se usar terminal, deixe o journal do app e o serial do MCU abertos em abas vizinhas."),
        ],
        "risks": [
            ("Diagrama ilegível no vídeo", "texto menor que 18 pt na tela", "Refazer o diagrama em 3 blocos com fonte grande; ou narrar sobre o close do hardware.", "Volto ao hardware, que já está na tela."),
        ],
    },
    {
        "code": "C1",
        "time": "3:55–4:45",
        "dur": "0:50",
        "title": "c1) Bancada ao vivo + dashboard no estado atual",
        "screen": [
            "Dashboard (aba Web UI) em tela cheia, zoom 110–125%.",
            "Cards: clima (T, RH, VPD), perfil tomate, atuadores, contadores, latência.",
            "Corte para a bancada: matriz mostrando o pictograma “ok”.",
        ],
        "speech": [
            ("3:55", "Está tudo ligado e rodando de verdade, sem simulação. Esse é o dashboard, servido pela própria placa: uma página HTML e JavaScript puro, sem framework. De propósito — não faz sentido mandar trezentos kilobytes de bundle para o navegador numa placa que já está segurando um modelo de linguagem."),
            ("4:15", "Aqui o clima agora: temperatura, umidade e o VPD, que é o número que manda. VPD é a diferença entre o quanto de água o ar pode segurar e o quanto ele está segurando: é ele que diz se a planta está transpirando bem. Alvo do tomate: meio a um vírgula dois kilopascal. Estamos dentro — olha o verde."),
            ("4:35", "E aqui os contadores: decisões, chamadas ao modelo, fallbacks. A latência p50 e p95 a gente volta no fim."),
        ],
        "action": [
            (DO, "Deixe este painel rodando no terceiro terminal durante toda a gravação:"),
            (CMD, 'while true; do curl -s "$API/diagnostics" | python3 -c "import json,sys;d=json.load(sys.stdin);s=d[\'snapshot\'];print(\'decisoes\',s[\'counters\'][\'decisions\'],\'| fallback\',s[\'counters\'][\'fallback_decisions\'],\'| p50\',s[\'latency\'][\'end_to_end\'].get(\'p50_ms\'),\'ms | p95\',s[\'latency\'][\'end_to_end\'].get(\'p95_ms\'),\'ms | RAM\',d[\'host\'][\'rss_mb\'],\'MB | SoC\',d[\'host\'][\'cpu_temp_c\'],\'C\')"; sleep 2; done'),
        ],
        "risks": [
            ("Dashboard não abre (IP mudou / Wi-Fi)", "aba em branco ou timeout", 'Não insista: vá para o terminal e mostre o mesmo estado com curl -s "$API/state" | python3 -m json.tool. A API é o que o dashboard consome.', "O dashboard é só uma conveniência: a API entrega o mesmo estado, olha aqui."),
            ("Dashboard mostra dado velho", "sensor_age alto ou card cinza", "Conferir o cabo I2C e o app; se persistir, reiniciar o app e esperar 10 s antes de gravar.", "O sensor parou de publicar; acima de 15 s o MPU para de decidir, e isso é proposital."),
        ],
    },
    {
        "code": "C2",
        "time": "4:45–5:55",
        "dur": "1:10",
        "title": "c2) Ar seco → o SLM manda irrigar",
        "screen": [
            "Close no sensor (no espeto, a 35 cm) + secador em ar FRIO a ~20 cm.",
            "Dashboard: RH caindo e VPD subindo (valores mudando a cada 2 s).",
            "Close na matriz: animação “pensando” (linha varrendo).",
            "Close no LED verde D5 aceso + diagnóstico “ar seco” no dashboard.",
        ],
        "speech": [
            ("4:45", "Primeiro cenário: ar seco. Eu aproximo o secador em ar frio do sensor — frio e seco, não quente. O que tem que acontecer: a umidade cai, o VPD sobe. Olha o número: um vírgula três... um vírgula cinco. Acima de um vírgula dois o tomate já está fora da faixa."),
            ("5:05", "E eu aperto o botão. Toque curto é pedido de decisão imediato. Olha a matriz: essa linha varrendo é o pictograma de pensando. Isso é literalmente o modelo gerando token agora — e o LED ainda não mudou, porque nada foi decidido ainda."),
            ("5:25", "Enquanto ele pensa: o prompt tem umas cento e cinquenta palavras; o modelo devolve dez campos; a validação confere campo por campo. Levou [X] segundos."),
            ("5:40", "E aqui está. Diagnóstico “ar seco”, severidade [watch/alerta], bomba ligada por [N] minutos, LED verde aceso, e a recomendação em português. Repara: o modelo não acende LED. Ele propõe; a validação confere; o sanitizador corta no orçamento de vinte minutos de bomba por hora; e só então o comando desce para o microcontrolador."),
        ],
        "action": [
            (DO, "Secador em ar FRIO a 15–20 cm por 20–30 s, até o RH cair ~15 pontos e o VPD passar de 1,2 kPa. Mirar o sensor, não a folhagem."),
            (DO, "Toque curto no botão D4."),
            (CMD, 'curl -s "$API/advice"'),
            (CMD, 'curl -s "$API/state" | python3 -c "import json,sys;d=json.load(sys.stdin);print(d[\'last_decision\']);print(d[\'actuators\']);print(d[\'climate\'][\'vpd_kpa\'])"'),
            (CMD, "tail -n 1 data/decisions.jsonl | python3 -m json.tool"),
            (DO, "Orçamento de tempo: 25 s de estímulo + 25 s de inferência + 20 s de leitura. Não estique."),
        ],
        "risks": [
            ("O secador não derruba o VPD o suficiente", "VPD estabiliza em 1,1 e a decisão sai “ótimo”", "Mais 15 s de ar frio a 12 cm, ou ventoinha de mão apontada para o sensor. Se não passar, narre o “watch”: mostre o stress_score subindo em /api/state e siga para C3.", "O VPD subiu mas está na borda; o sistema classifica como atenção, não alerta — e é o comportamento correto."),
            ("A inferência demora mais de 35 s", "matriz pensando por muito tempo", "Continue narrando o que está acontecendo (prompt, tokens, validação) e mostre o painel de métricas. Na edição, acelere 2× com etiqueta “2×”.", "Ele está no prefill; é exatamente o gargalo que eu medi."),
            ("A decisão cai em fallback (JSON inválido)", "log “invalid decision” + “repair failed”", "Trate como demonstração: mostre o log, explique a tentativa de reparo e o determinístico assumindo. É a arquitetura funcionando.", "O modelo errou o JSON, o reparo falhou e o determinístico assumiu: o segundo nível de defesa."),
            ("O LED verde acende e o dashboard não muda", "defasagem de 2 s", "Espere um ciclo antes de cortar; não narre em cima da atualização.", "O painel atualiza a cada dois segundos; o LED é em tempo real."),
        ],
    },
    {
        "code": "C3",
        "time": "5:55–6:40",
        "dur": "0:45",
        "title": "c3) Calor → ventoinha 100%",
        "screen": [
            "Close no sensor com secador em ar QUENTE.",
            "Dashboard: temperatura subindo 27 → 30 → 32 → [34].",
            "Matriz: pictograma de chama; LED âmbar no máximo.",
        ],
        "speech": [
            ("5:55", "Segundo cenário: calor. Agora ar quente no sensor, de perto. Trinta graus, trinta e dois... o perfil do tomate já está em alerta acima de vinte e sete."),
            ("6:10", "Botão. Diagnóstico “muito quente”, pictograma de chama, e olha o LED âmbar: cem por cento de ventoinha."),
            ("6:22", "Tem uma trava aqui que eu mostro no código daqui a pouco: se a temperatura passa de trinta e quatro, o sanitizador força a ventoinha em cem por cento mesmo que o modelo tenha dito para desligar. É a diferença entre confiar no modelo e usar o modelo."),
        ],
        "action": [
            (DO, "Secador em ar QUENTE a 20–25 cm por 25–40 s, até T ≥ 30 °C (ideal: passar de 34 °C para mostrar o override). A planta dissipa calor: mantenha o jato no sensor, nunca nas folhas."),
            (DO, "Toque curto no botão."),
            (CMD, 'curl -s "$API/state" | python3 -c "import json,sys;d=json.load(sys.stdin);print(d[\'climate\'][\'temp_c\'],d[\'actuators\'][\'fan_pct\'],d[\'actuators\'][\'source\'],d[\'actuators\'][\'reason\'])"'),
            (DO, "Se passar de 34 °C, mostre “safety override: heat alert” em actuators.reason."),
        ],
        "risks": [
            ("A temperatura não chega a 30 °C", "T fica em 28–29", "Aproxime o secador para 15 cm e insista por mais 20 s, mirando o sensor. A planta de 50 cm dissipa o calor que uma caixa fechada seguraria; o limiar da ventoinha é 30 °C, não 27.", "Ainda está em atenção; a ventoinha arma acima de trinta graus, com três amostras de histerese."),
            ("Secador quente demais / cheiro de plástico", "risco real de derreter o sensor", "Interromper, afastar 20 cm, esperar esfriar. Nunca aponte ar quente a menos de 10 cm.", "Vou dar um desconto aqui e mostrar o limiar de trinta e quatro graus no código."),
        ],
    },
    {
        "code": "C4",
        "time": "6:40–7:10",
        "dur": "0:30",
        "title": "c4) Úmido → ventoinha 70%",
        "screen": [
            "Close: borrifada + copo cobrindo o sensor.",
            "Dashboard: RH subindo 70 → 85+.",
            "Matriz: pictograma de gota; LED âmbar em ~70%.",
        ],
        "speech": [
            ("6:40", "Terceiro, rápido: umidade alta. Borrifo água, cubro o sensor com o copo. Oitenta e cinco por cento ou mais."),
            ("6:52", "Botão. Diagnóstico “muito úmido”, pictograma de gota, ventoinha a setenta por cento — setenta, não cem: aqui o problema é renovar o ar, não resfriar. E a luz azul continua apagada, porque fora do fotoperíodo o sanitizador não deixa acender."),
        ],
        "action": [
            (DO, "Borrifar a 20 cm do sensor (não molhar a placa, que fica fora) e encaixar o copo sobre o sensor no espeto por 20–30 s, até RH ≥ 85%."),
            (DO, "Toque curto no botão; conferir fan_pct (70 esperado) e light_on false."),
            (DO, "Cena mais curta do roteiro: se o tempo estourar, é a primeira a cair."),
        ],
        "risks": [
            ("RH não passa de 85%", "RH estabiliza em 80", "Pano úmido dentro do copo por 30 s. Se ainda não subir, pule a cena: é a única cortável sem prejuízo do enunciado.", "A umidade subiu mas não cruzou o limiar de oitenta e cinco; o sistema continua em observação."),
            ("Água na placa", "curto no I2C / leitura maluca", "Secar imediatamente com papel; borrife sempre a 20 cm de distância.", "Deixa eu secar isso antes de continuar."),
        ],
    },
    {
        "code": "C5",
        "time": "7:10–8:20",
        "dur": "1:10",
        "title": "c5) Chat: RAG + function calling",
        "screen": [
            "Dashboard, campo de pergunta: “posso irrigar agora?”.",
            "Resposta em português + rodapé de fontes com score.",
            "Opcional: JSON da resposta com tool_calls get_climate, get_care_notes.",
            "Terminal com a última linha de decisions.jsonl (trigger “chat”).",
        ],
        "speech": [
            ("7:10", "Agora o outro modo de uso: conversa. Eu pergunto em português, aqui no dashboard: “posso irrigar agora?”."),
            ("7:22", "Essa pergunta vai para o mesmo modelo, com outro prompt. Primeiro o RAG: busca BM25 nas fichas locais — tomate, alface, manjericão, fisiologia do VPD, irrigação. Por que BM25 e não embeddings? Porque embeddings custam um segundo servidor, um modelo a mais na RAM e um a dois segundos por consulta. Num dispositivo apertado, busca lexical determinística resolve."),
            ("7:50", "Segundo: function calling. O modelo pode chamar cinco ferramentas: clima atual, perfil da planta, fichas de manejo, histórico de dez minutos e pedido de irrigação. Olha o JSON: ele chamou get_climate e get_care_notes, recebeu os resultados, e só então escreveu a resposta."),
            ("8:10", "E no rodapé, as fontes com o score. A resposta é rastreável: eu sei de onde saiu cada afirmação."),
        ],
        "action": [
            (DO, "Dispare a pergunta e NÃO espere em silêncio: a fala já cobre os 40 s de espera."),
            (CMD, 'curl -s "$API/ask/Posso%20irrigar%20agora%3F" | python3 -m json.tool'),
            (DO, "Ler answer, tool_calls[] e sources[] (source + score)."),
            (DO, "Se o dashboard tiver campo de chat, use o dashboard (mais visual); o endpoint é o mesmo."),
        ],
        "risks": [
            ("O chat passa de 90 s ou dá timeout", "sem resposta (request_timeout_s = 90)", "Mostrar a mensagem graciosa que o código devolve (“Não consegui consultar o modelo local agora…”) e explicar que é comportamento projetado. Alternativa: refazer com pergunta curta (“VPD ideal do tomate?”).", "O chat é a rota mais cara: prompt maior e possível segunda rodada de ferramentas. O sistema avisa em vez de travar."),
            ("Resposta “O controlador está ocupado”", "campo busy = true", "Repetir em 5 s: o laço de controle tem prioridade no lock de inferência. Isso é feature, não bug — diga isso na câmera.", "O controlador está no meio de uma decisão; o chat espera, porque clima vem antes de conversa."),
            ("O modelo não chama ferramenta nenhuma", "tool_calls vazio", "Siga o roteiro: a resposta ainda usa os sensores e o RAG que já estão no prompt. Mostre as sources.", "Ele respondeu sem chamar ferramenta: o contexto de sensores já estava no prompt."),
        ],
    },
    {
        "code": "C6",
        "time": "8:20–9:00",
        "dur": "0:40",
        "title": "c6) llama-server morto → fallback determinístico",
        "screen": [
            "Terminal: systemctl stop + health falhando.",
            "Log do app: “model unavailable (…); using deterministic policy”.",
            "Dashboard: last_decision.source = “fallback”; atuação igual.",
            "Terminal: tail da decisions.jsonl com source fallback.",
        ],
        "speech": [
            ("8:20", "Agora eu mato o modelo. systemctl stop no llama-server. O servidor está fora — o health não responde."),
            ("8:32", "Aperto o botão de novo, e olha o log: “model unavailable, using deterministic policy”. A decisão sai do mesmo jeito, com a mesma atuação, só que com origem “fallback”."),
            ("8:47", "É o segundo nível de defesa: uma política de limiares, com histerese de três amostras, escrita duas vezes — em Python no Linux e em C++ no microcontrolador. O modelo é o cérebro quando está bem; quando não está, o sistema não fica burro, fica conservador. Subindo o servidor de volta..."),
        ],
        "action": [
            (DO, "Antes de gravar: sudo -v (renova o cache e evita pedir senha na câmera)."),
            (CMD, "sudo systemctl stop llama-server"),
            (CMD, "curl -s http://127.0.0.1:8080/health   # deve falhar"),
            (CMD, 'curl -s "$API/advice"   # força uma decisão'),
            (CMD, 'curl -s "$API/state" | python3 -c "import json,sys;d=json.load(sys.stdin);print(d[\'last_decision\'])"'),
            (CMD, "tail -n 1 data/decisions.jsonl | python3 -m json.tool   # source: fallback"),
            (CMD, "sudo systemctl start llama-server ; systemctl is-active llama-server"),
            (DO, "NÃO use pkill: o Restart=always religa o serviço em 5 s e estraga a cena."),
        ],
        "risks": [
            ("systemctl pede senha na câmera", "terminal parado no prompt de senha", "Ter feito sudo -v antes; se pedir, corte e regrave só esta cena (o estado do sistema não muda). Plano B: explicar o circuit breaker no código em vez de executar.", "Vou fazer isso fora da câmera e volto com o servidor parado."),
            ("O fallback não aparece em 30 s", "last_decision ainda “llm”", "Conferir model.breaker em /api/state; chamar /api/advice de novo e esperar 20 s (piso entre decisões).", "O piso entre decisões é vinte segundos: espera mais um ciclo."),
            ("O serviço não volta", "is-active → failed", "sudo systemctl restart llama-server e esperar 10 s; se falhar, seguir para C7/C8 e reiniciar no fim do take.", "O serviço está subindo; o sistema segue em fallback enquanto isso, que é o ponto da cena."),
        ],
    },
    {
        "code": "C7",
        "time": "9:00–9:40",
        "dur": "0:40",
        "title": "c7) Sensor fora do barramento → sensor_fault",
        "screen": [
            "Close: puxar o cabo I2C (A4/A5 ou Qwiic).",
            "Matriz: pictograma X em ~2 s.",
            "Dashboard: T e RH nulos, issue “no_temperature” crítica, pump_on false.",
            "Serial do MCU: “AHT20=fail BMP280=fail”.",
        ],
        "speech": [
            ("9:00", "Falha de sensor. Eu puxo o cabo I2C: os dois sensores foram embora de uma vez."),
            ("9:10", "Olha a matriz: X. Em dois segundos o microcontrolador percebeu e trocou o pictograma. No dashboard, temperatura e umidade viraram nulo e apareceu a issue “sem temperatura”, crítica."),
            ("9:24", "Botão. Diagnóstico “falha de sensor”, severidade alerta, irrigação inibida. Nem o modelo, nem o fallback, nem eu pelo dashboard conseguimos ligar a bomba com sensor cego. Isso é invariante do sanitizador, não sugestão de prompt. Reconectando..."),
        ],
        "action": [
            (DO, "Puxar o cabo (deixe folga e etiqueta antes: não puxe o fio errado ao vivo)."),
            (DO, "Esperar 4–6 s (duas amostras) e mostrar a matriz com X."),
            (CMD, 'curl -s "$API/state" | python3 -c "import json,sys;d=json.load(sys.stdin);print(d[\'climate\'][\'issues\']);print(d[\'assessment\'][\'severity\']);print(d[\'actuators\'])"'),
            (DO, "Toque curto no botão para forçar a decisão com o sensor cego."),
            (DO, "Reconectar e esperar o pictograma voltar para OK."),
        ],
        "risks": [
            ("Reconectar não recupera a leitura", "T/RH continuam nulos", "O firmware tenta reinicializar o BMP280 a cada ciclo; se em 20 s não voltar, reiniciar o app. Se persistir, seguir para C8 e resolver no fim do take.", "O barramento travou; o firmware tenta reanimar sozinho. Vou reiniciar o app e seguir."),
            ("O modelo não responde sensor_fault", "diagnóstico “ótimo” com dados nulos", "Melhor ainda para a narrativa: mostre que o sanitizador inibiu a irrigação de qualquer forma (pump_on false, reason “irrigation inhibited: sensor fault”).", "Mesmo com o modelo errando, a trava segurou: olha o pump_on em falso."),
            ("Puxar o cabo derruba o app", "erro de Bridge no log", "É esperado algum erro de Bridge; se a placa reiniciar, espere subir e retome da cena C8.", "O barramento caiu junto; o sistema volta sozinho."),
        ],
    },
    {
        "code": "C8",
        "time": "9:40–10:20",
        "dur": "0:40",
        "title": "c8) MPU morto → política local do MCU",
        "screen": [
            "Terminal: app stop (ou botão Stop no App Lab).",
            "Bancada: LEDs e matriz continuam vivos com o MPU fora.",
            "Close: ar quente no sensor → LED âmbar acende sem dashboard.",
            "Opcional: serial do MCU com “[verdant] LOCAL mode” no toque longo.",
        ],
        "speech": [
            ("9:40", "Último e mais importante: matar o Linux. Eu paro o app. Daqui pra frente ninguém manda comando para o microcontrolador."),
            ("9:52", "Trinta segundos. O TTL expirou. Agora quem manda é a política local, em C++, com os mesmos limiares. Eu aproximo ar quente... e o LED âmbar acende. Ele está decidindo sozinho."),
            ("10:05", "E se eu segurar o botão por um segundo e meio, ele entra em modo local explícito e ignora qualquer comando que venha de cima. É o operador assumindo a estufa com o dedo."),
        ],
        "action": [
            (CMD, "arduino-app-cli app stop ~/ArduinoApps/verdant_greenhouse   # ou Stop no App Lab"),
            (DO, "Esperar 30 s (COMMAND_TTL_MS) — narre esses 30 s, não corte."),
            (DO, "Estimular o sensor (ar quente) e mostrar o LED/matriz reagindo após 3 amostras (~6 s)."),
            (DO, "Segurar o botão ≥ 1,5 s: o serial mostra “[verdant] LOCAL mode”."),
            (CMD, "arduino-app-cli app start ~/ArduinoApps/verdant_greenhouse"),
            (DO, "Alternativa mais dramática (e mais lenta): sudo reboot — 40 a 60 s para voltar, exige autostart."),
        ],
        "risks": [
            ("O app não para (CLI indisponível)", "comando não encontrado", "Use o botão Stop do App Lab ou Ctrl+C no terminal do app. Plano B universal: toque longo de 1,5 s = modo local, com o mesmo efeito visual e a mensagem “command ignored: local mode active”.", "Vou mostrar pelo botão, que é o caminho do operador."),
            ("A placa já estava em modo local", "LEDs não obedecem ao MPU", "Toque longo para voltar a “auto” antes de começar; conferir mode em /api/state.", "Estava em modo local; voltei para auto e agora o MPU manda."),
            ("Reiniciar o app demora", "dashboard fora do ar no fim da cena", "Cortar a espera na edição; o que importa é o LED reagindo sem o MPU.", "Enquanto o app sobe, o MCU continua no comando."),
        ],
    },
    {
        "code": "D1",
        "time": "10:20–11:00",
        "dur": "0:40",
        "title": "d1) Deep dive — estrutura do código e o sanitizador",
        "screen": [
            "Árvore do repositório (python/, sketch/, tests/, config.yaml).",
            "python/policy.py aberto em sanitize() (linha 272).",
            "Resultado dos testes já na tela: “Ran 178 tests … OK”.",
        ],
        "speech": [
            ("10:20", "O código. A estrutura é essa: agronomia é matemática pura, sem entrada e saída — por isso é testável fora da placa. Política é a regra determinística mais o sanitizador. Decisão valida o que o modelo disse. Inferência fala HTTP com o llama-server. Prompts monta os textos e o schema. RAG busca. Ferramentas define o function calling. E o controlador só sequencia e cuida de relógio e concorrência. Cento e setenta e oito testes rodam na minha máquina, sem placa e sem modelo."),
            ("10:45", "E esse aqui é o ponto único por onde todo comando passa: o sanitizador. Quatro invariantes: sem irrigação com sensor duvidoso, irrigação limitada pelo orçamento de vinte minutos por hora, ventoinha presa entre vinte e cem por cento, e luz só dentro do fotoperíodo. Nenhum comando — do modelo, do fallback ou meu — chega no atuador sem passar por aqui."),
        ],
        "action": [
            (DO, "Deixar as abas abertas antes: python/policy.py:272 (sanitize) e :210 (evaluate)."),
            (DO, "Rodar os testes ANTES e mostrar o resultado pronto; não grave 6 s de barra de progresso."),
        ],
        "risks": [
            ("Abrir o arquivo errado ao vivo", "rolagem confusa", "Usar o mapa de linhas da seção 6 e deixar as abas na ordem.", "Vou direto na linha: duzentos e setenta e dois."),
        ],
    },
    {
        "code": "D2",
        "time": "11:00–11:45",
        "dur": "0:45",
        "title": "d2) Structured output, validação e reparo",
        "screen": [
            "python/prompts.py: DECISION_SCHEMA (10 campos planos).",
            "python/decision.py: validate_decision (erros e clamps).",
            "Terminal: campo “raw” de uma decisão em decisions.jsonl.",
        ],
        "speech": [
            ("11:00", "Structured output: esse é o schema. Dez campos, planos, sem objeto aninhado, enums fechados, additionalProperties falso. Plano de propósito — JSON aninhado custa token e dá mais lugares para um modelo de oitocentos milhões errar. Com o schema estrito, o llama.cpp compila uma gramática e o modelo é obrigado a produzir aquela forma."),
            ("11:20", "Mas eu não confio nele: toda resposta passa por essa validação, que devolve a lista de erros. Se tem erro, eu faço exatamente um reparo — devolvo o JSON errado mais os erros concretos: “pump_minutes tem que estar entre zero e quinze”. Modelo pequeno conserta reclamação concreta muito melhor do que “JSON inválido”. Se o reparo falha, cai no determinístico."),
        ],
        "action": [
            (DO, "Abrir python/prompts.py:34 (DECISION_SCHEMA) e :81 (SYSTEM_DECISION)."),
            (DO, "Abrir python/decision.py:85 (validate_decision) e :142 (consistência cruzada)."),
            (CMD, 'grep -c \'"repairs": 1\' data/decisions.jsonl'),
        ],
        "risks": [
            ("Não existe nenhum reparo no histórico", "grep retorna 0", "Diga a verdade: “neste histórico não houve reparo; a taxa é baixa porque o schema estrito já impede a maioria dos erros”. Não invente número.", "Zero reparos neste histórico: é o schema estrito fazendo o trabalho."),
        ],
    },
    {
        "code": "D3",
        "time": "11:45–12:50",
        "dur": "1:05",
        "title": "d3) Prompt, function calling, confiabilidade e métricas",
        "screen": [
            "python/prompts.py: SYSTEM_DECISION (regras numeradas) e build_decision_messages.",
            "python/tools.py: as 5 ferramentas.",
            "python/inference.py: circuit breaker e downgrade json_schema → json_object.",
            "Terminal: tail de decisions.jsonl com prompt_tok_per_s e predicted_tok_per_s.",
        ],
        "speech": [
            ("11:45", "Prompt engineering aqui é engenharia de orçamento. Nessa placa o prefill custa mais ou menos um décimo de segundo por token, então comprimento de prompt domina a latência. O prompt de decisão tem umas cento e cinquenta palavras: regras numeradas, mutuamente exclusivas, uma linha de números, e nada mais. Sem persona, sem exemplos, sem conversa. E o raciocínio está desligado nas duas pontas: na flag do servidor e no template do modelo. Modelo pequeno pensando é latência jogada no lixo."),
            ("12:05", "Function calling só no chat, nunca no laço de controle: cada rodada de ferramenta é uma chamada a mais, e cada chamada custa uns cinco segundos. Um usuário de chat aceita quinze segundos; um laço de controle, não. E a confiabilidade está aqui: um retry, um circuit breaker de três falhas em sessenta segundos, e o downgrade automático de json_schema para json_object se o build do llama.cpp recusar o schema estrito."),
            ("12:25", "Por último, o que eu coleto: latência, tokens por segundo, RAM, temperatura do SoC, contador de decisão e de fallback, tudo em JSONL. Métrica que não é medida não é métrica — e é isso que fecha o relatório."),
            ("12:40", "Com isso, o ciclo fecha: sensor, modelo, validação, atuador, métrica."),
        ],
        "action": [
            (DO, "Abrir python/prompts.py:81 e :101; python/tools.py:25; python/inference.py:75 e :195."),
            (CMD, "tail -n 1 data/decisions.jsonl | python3 -m json.tool"),
            (DO, "Ter o número real de tok/s na mão antes de dizer “um décimo de segundo por token”."),
        ],
        "risks": [
            ("Os tok/s reais são muito diferentes da referência", "ex.: 25 tok/s em vez de 10", "Diga o número real da tela e ajuste a frase: “na minha medição deu X”. Nunca narre um número que a tela contradiz.", "Deu [X]; falo o número real e o que ele implica."),
        ],
    },
    {
        "code": "E",
        "time": "12:50–14:15",
        "dur": "1:25",
        "title": "e) Resultados, desafios e melhorias",
        "screen": [
            "Volta ao plano médio (você + bancada), sem terminal.",
            "Sobreposições curtas: os 3 níveis de defesa (modelo / fallback / MCU) e os contadores finais.",
            "Opcional: tabela de métricas resumida por 5 s.",
        ],
        "speech": [
            ("12:50", "Resultado. O que funciona: laço fechado, offline, decidindo em torno de vinte segundos por ciclo, com três níveis de degradação — modelo, política determinística no Linux, política local no microcontrolador. Zero dependência de terceiros no Python; cento e setenta e oito testes passando; e eu já deixei rodando por horas sem intervenção."),
            ("13:15", "Os desafios viraram decisão de projeto. Um: latência — prefill domina, então prompt curto é requisito, não estilo. Dois: um modelo de oitocentos milhões erra JSON com frequência; a resposta não foi trocar de modelo, foi validar, reparar uma vez e ter para onde cair. Três: o core Zephyr do UNO Q não tem pulseIn e as bibliotecas de sensor de terceiros não compilam nele — eu escrevi os drivers de AHT20 e BMP280 na mão. O DHT22 está desligado no código porque o timing não é confiável nesse core, e eu preferi assumir isso a fingir que funciona."),
            ("13:55", "Próximos passos: atuadores reais com relé, um modelo de um vírgula sete bilhão em quatro bits se a placa aguentar, cache de KV para reaproveitar o prompt do sistema, e RAG com embeddings quando sobrar RAM."),
        ],
        "action": [
            (DO, "Nada de comando: é o bloco que fecha a nota. Não abrir terminal."),
            (DO, "Se o tempo estourou, corte a frase dos próximos passos e vá direto ao encerramento."),
        ],
        "risks": [
            ("Estourou o tempo (passou de 14:30)", "cronômetro", "Cortar “próximos passos” e usar o encerramento como última frase. Nunca corte o bloco de desafios: é o que a rubrica de conclusão pontua.", "Fecho com o encerramento."),
        ],
    },
    {
        "code": "F",
        "time": "14:15–14:25",
        "dur": "0:10",
        "title": "Encerramento",
        "screen": [
            "Cartão final: nome, disciplina, repositório, e-mail. 4 s.",
            "Corte para o plano aberto da bancada com os LEDs acesos.",
        ],
        "speech": [
            ("14:15", "E isso. O Verdant é pequeno, chato de propósito e seguro por construção — e essa é a parte difícil. Obrigado."),
        ],
        "action": [
            (DO, "Congele 3 s antes de parar a gravação: a edição precisa de cauda para o fade."),
        ],
        "risks": [
            ("Fim abrupto", "sem cauda", "Manter 3 s de bancada em silêncio no fim do take.", "Sem fala: só o plano final."),
        ],
    },
]

METRICS = [
    (
        "Latência p50 / p95 (ponta a ponta)",
        "/api/state → latency.end_to_end.p50_ms / p95_ms",
        "p50 ≈ 18–22 s; p95 ≈ 25–30 s",
        "p50 é o caso típico; p95 é o que o usuário sente quando o modelo tropeça. A diferença é a cauda do prefill.",
    ),
    (
        "Latência só do modelo",
        "/api/state → latency.model",
        "pouco menor que a ponta a ponta",
        "A diferença é fila, RAG, validação e Bridge: milissegundos. O que pesa é o modelo.",
    ),
    (
        "Tokens/s de prefill",
        "tail -1 data/decisions.jsonl → metrics.prompt_tok_per_s",
        "≈ 10 tok/s (0,1 s por token)",
        "Prefill é o gargalo. É por isso que o prompt de decisão tem 150 palavras e não 600.",
    ),
    (
        "Tokens/s de geração",
        "tail -1 data/decisions.jsonl → metrics.predicted_tok_per_s",
        "≈ 5,6 tok/s (0,8B Q8_0); um 2B cai para ≈ 2,5",
        "Cada token custa ~0,18 s; 25 tokens = ~4,5 s. É o piso de tempo de qualquer decisão.",
    ),
    (
        "Tempo até a decisão (uma amostra)",
        "data/decisions.jsonl → end_to_end_ms",
        "20 s típico; 35 s com reparo",
        "Mostra o ciclo real: gatilho, prompt, geração, validação, aplicação. Não é lote, é ciclo.",
    ),
    (
        "RAM do app",
        "/api/diagnostics → host.rss_mb",
        "60–90 MB",
        "O app é barato; quem pesa é o modelo (~0,9 GB). O free -m da placa mostra o total.",
    ),
    (
        "Temperatura do SoC",
        "/api/diagnostics → host.cpu_temp_c",
        "55–70 °C sob inferência",
        "Se passar de 80 °C há throttling e a latência sobe: é o limite físico do projeto.",
    ),
    (
        "Nº de decisões e de fallbacks",
        "/api/state → counters.decisions / counters.fallback_decisions",
        "fallback << decisões",
        "É a métrica de confiabilidade: quantas vezes o modelo falhou e o sistema continuou andando.",
    ),
    (
        "Reparos e saídas inválidas",
        "/api/state → counters.repairs / invalid_outputs",
        "idealmente baixo, e não zero",
        "Não esconda: saída inválida com reparo bem-sucedido é o mecanismo funcionando, não um defeito.",
    ),
    (
        "Circuit breaker",
        "/api/state → model.breaker.open / retry_in_s",
        "open = true só na cena C6",
        "Quando abre, o sistema para de bater no servidor morto em vez de enfileirar timeouts.",
    ),
    (
        "Idade do dado / stale",
        "/api/state → sensor_age_s / sensor_stale",
        "0–2 s normal; stale acima de 15 s",
        "O dado tem validade. Acima de 15 s o MPU para de decidir e o MCU assume.",
    ),
    (
        "Orçamento de irrigação",
        "/api/state → budget.remaining_min",
        "começa em 20 min/h",
        "Mesmo que o modelo peça 15 minutos, o orçamento manda. É a trava que protege o reservatório.",
    ),
]

CODE_MAP = [
    ("python/policy.py", "272", "sanitize()", "Ponto único por onde todo comando passa: as quatro invariantes."),
    ("python/policy.py", "210", "ThresholdPolicy.evaluate()", "A regra determinística que sempre tem resposta."),
    ("python/prompts.py", "34", "DECISION_SCHEMA", "Dez campos planos, enums fechados, strict."),
    ("python/prompts.py", "81", "SYSTEM_DECISION", "Cinco regras numeradas em ~150 tokens."),
    ("python/decision.py", "85", "validate_decision()", "O modelo não é confiável: aqui ele é conferido."),
    ("python/decision.py", "142", "consistência cruzada", "Os erros que um 0,8B realmente comete."),
    ("python/control.py", "386", "run_decision()", "O ciclo: thinking, modelo, fallback, aplica."),
    ("python/control.py", "347", "_should_decide()", "Cadência: 60 s, piso de 20 s, dead band."),
    ("python/inference.py", "195", "LlamaClient.complete()", "response_format, retry e breaker."),
    ("python/rag.py", "125", "BM25Index", "Busca lexical: sem segundo servidor."),
    ("python/tools.py", "25", "TOOL_DEFINITIONS", "Cinco ferramentas, só no chat."),
    ("sketch/sketch.ino", "425", "localPolicy()", "O MCU decide sozinho quando o MPU cala."),
    ("sketch/sketch.ino", "47", "COMMAND_TTL_MS", "30 s: a autoridade remota expira."),
    ("python/metrics.py", "90", "LatencyTracker", "p50/p95 sem numpy."),
]

POST = [
    "Cortes: remover pausas maiores que 3 s (a inferência tem uma; as outras são hesitação). Manter a espera da cena C2 na primeira ocorrência e acelerar 2× a partir da segunda, com etiqueta “2×” no canto.",
    "Legendas queimadas nos pontos-chave: comandos usados, “source=llm” vs “source=fallback”, nome dos arquivos abertos, e o par T/RH/VPD no instante da decisão.",
    "Zooms (10–15%) nas métricas quando faladas: p50/p95, prompt_tok_per_s, predicted_tok_per_s, rss_mb e cpu_temp_c — sempre com o valor legível em 1080p.",
    "Realce gráfico (círculo/seta) nos LEDs e na matriz 8×13 quando mudam de estado: é a prova de que o hardware obedeceu.",
    "Cartões de capítulo no início de cada bloco (a, b, c, d, e), 2 s cada, no mesmo estilo do cartão de título.",
    "Áudio: normalizar a −16 LUFS, de-noise leve, cortar respiração entre frases; música só nos cartões, a −28 dB.",
    "Cor: balanço de branco fixo entre takes e o mesmo LUT em todos os planos.",
    "Exportar MP4 H.264, 1080p30, ~8 Mbps, áudio AAC 192 kbps / 48 kHz. Conferir a duração e assistir no celular antes de entregar.",
    "Nomear o arquivo com a duração (ex.: Verdant_IESTI05_demo_14m25.mp4) e gerar a versão com legendas embutidas.",
]

ERRORS = [
    "Não mostrar terminal com senha, token, IP público ou chave SSH. Faça sudo -v antes e limpe o histórico visível (clear no início de cada take).",
    "Não gravar tela de compilação/upload do sketch: são 40–90 s sem valor para a banca. Para provar autoria do firmware, mostre o arquivo aberto, não o build.",
    "Não narrar o que já está visível (“aqui eu estou abrindo o dashboard”). Narre o porquê, o trade-off, o número.",
    "Não usar “nós” se a equipe é de 1 pessoa: a banca percebe. “Eu” é honesto e o enunciado permite.",
    "Não dizer “deve funcionar” nem “teoricamente”. Se não rodou, não entra; se rodou e falhou, entra como cena de falha.",
    "Não deixar celular ou notificação aparecer nem soar. Modo foco, sempre.",
    "Não filmar plano fechado de métrica com a câmera na mão: tremer texto é pior que não mostrar.",
    "Não mostrar valor de métrica de um take anterior nem inventar número: se a tela diz 24 s, diga 24 s.",
    "Não acelerar a inferência sem etiqueta “2×” na tela: é edição, e precisa ser dita.",
    "Não passar de 15 min. Cronômetro visível; a cena C4 é a primeira a cair.",
    "Não terminar sem dizer o que funciona, o que não funciona e o que faria diferente: é o que a rubrica de conclusão pede.",
    "Não gravar sem ensaio: cada cena de risco tem take de segurança, e o ensaio é a garantia de que a fala cabe no tempo.",
]

SHORT = [
    "Corte 1 (obrigatório se passar de 15:00): cena C4 inteira (−0:30).",
    "Corte 2: reduzir o b1 para 0:40 (UNO Q + sensores, sem falar dos LEDs um por um) (−0:30).",
    "Corte 3: no d1, pular a árvore de diretórios e ir direto ao sanitizador (−0:20).",
    "Corte 4: cena C6 pela metade — só o systemctl stop e a decisão em fallback, sem o restart (−0:15).",
    "Com os quatro cortes: 12:05 (ou 11:05 se também cortar o c4). Ainda dentro da janela e sem perder nenhuma das cinco letras.",
]


# =============================================================================
# 2. Helpers de formato
# =============================================================================


def shade(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    element = OxmlElement("w:shd")
    element.set(qn("w:val"), "clear")
    element.set(qn("w:color"), "auto")
    element.set(qn("w:fill"), fill)
    tc_pr.append(element)


def para_shade(paragraph, fill: str) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    element = OxmlElement("w:shd")
    element.set(qn("w:val"), "clear")
    element.set(qn("w:color"), "auto")
    element.set(qn("w:fill"), fill)
    p_pr.append(element)


def repeat_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


TS = re.compile(r"^\[(\d{1,2}:\d{2})\]\s*")


def write_cell(cell, value, pt=8.0, bold=False, mono=False, mark_ts=False) -> None:
    cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
    items = value if isinstance(value, (list, tuple)) else [value]
    first = True
    for item in items:
        text = str(item)
        paragraph = cell.paragraphs[0] if first else cell.add_paragraph()
        first = False
        fmt = paragraph.paragraph_format
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(1.5)
        fmt.line_spacing = 1.0
        stamp = TS.match(text) if mark_ts else None
        if stamp:
            run = paragraph.add_run(stamp.group(1) + "  ")
            run.font.size = Pt(pt - 0.6)
            run.font.color.rgb = GREY
            run.bold = True
            text = text[stamp.end():]
        run = paragraph.add_run(text)
        run.font.size = Pt(pt)
        run.bold = bold
        if mono:
            run.font.name = "Consolas"
            run.font.color.rgb = RGBColor(0x1F, 0x3A, 0x2E)


def make_table(doc, headers, rows, widths, body_pt=8.0, head_pt=8.0, mark_ts_cols=(), zebra=True):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    table._tbl.tblPr.append(layout)

    head = table.rows[0]
    for index, title in enumerate(headers):
        cell = head.cells[index]
        cell.width = Cm(widths[index])
        shade(cell, "1B4332")
        paragraph = cell.paragraphs[0]
        paragraph.paragraph_format.space_before = Pt(1)
        paragraph.paragraph_format.space_after = Pt(1)
        run = paragraph.add_run(title)
        run.bold = True
        run.font.size = Pt(head_pt)
        run.font.color.rgb = WHITE
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    repeat_header(head)

    for row_index, values in enumerate(rows):
        cells = table.add_row().cells
        for index, value in enumerate(values):
            cells[index].width = Cm(widths[index])
            write_cell(cells[index], value, pt=body_pt, mark_ts=index in mark_ts_cols)
            if zebra and row_index % 2 == 1:
                shade(cells[index], "F1F6F2")
    return table


def kv_table(doc, rows, widths=(3.0, 14.6), pt=8.6) -> None:
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    table.autofit = False
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    table._tbl.tblPr.append(layout)
    for label, value in rows:
        cells = table.add_row().cells
        cells[0].width = Cm(widths[0])
        cells[1].width = Cm(widths[1])
        shade(cells[0], "EAF3EC")
        write_cell(cells[0], label, pt=pt, bold=True)
        write_cell(cells[1], value, pt=pt)


def heading(doc, text, level=1) -> None:
    paragraph = doc.add_paragraph()
    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(12 if level == 1 else 7)
    fmt.space_after = Pt(3)
    fmt.keep_with_next = True
    run = paragraph.add_run(text)
    run.bold = True
    run.font.size = Pt(13 if level == 1 else 10)
    run.font.color.rgb = GREEN_DARK if level == 1 else GREEN
    if level == 1:
        borders = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "6")
        bottom.set(qn("w:space"), "2")
        bottom.set(qn("w:color"), "2E6B4F")
        borders.append(bottom)
        paragraph._p.get_or_add_pPr().append(borders)


def body(doc, text, pt=9.0, space_after=3, italic=False, colour=None) -> None:
    paragraph = doc.add_paragraph()
    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(space_after)
    fmt.line_spacing = 1.05
    run = paragraph.add_run(text)
    run.font.size = Pt(pt)
    run.italic = italic
    if colour is not None:
        run.font.color.rgb = colour


def bullet(doc, text, pt=8.6) -> None:
    paragraph = doc.add_paragraph()
    fmt = paragraph.paragraph_format
    fmt.left_indent = Cm(0.45)
    fmt.first_line_indent = Cm(-0.3)
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(1.5)
    fmt.line_spacing = 1.02
    mark = paragraph.add_run("▸ ")
    mark.font.size = Pt(pt)
    mark.font.color.rgb = GREEN
    run = paragraph.add_run(text)
    run.font.size = Pt(pt)


def code_block(doc, lines, pt=7.4) -> None:
    for index, line in enumerate(lines):
        paragraph = doc.add_paragraph()
        fmt = paragraph.paragraph_format
        fmt.left_indent = Cm(0.2)
        fmt.space_before = Pt(2 if index == 0 else 0)
        fmt.space_after = Pt(3 if index == len(lines) - 1 else 0)
        fmt.line_spacing = 1.0
        para_shade(paragraph, "EFEFEF")
        run = paragraph.add_run(line)
        run.font.size = Pt(pt)
        run.font.name = "Consolas"


def callout(doc, text, fill="EAF3EC", pt=8.4) -> None:
    table = doc.add_table(rows=1, cols=1)
    table.style = "Table Grid"
    table.autofit = False
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    table._tbl.tblPr.append(layout)
    cell = table.rows[0].cells[0]
    cell.width = Cm(USABLE)
    shade(cell, fill)
    paragraph = cell.paragraphs[0]
    paragraph.paragraph_format.space_before = Pt(2)
    paragraph.paragraph_format.space_after = Pt(2)
    paragraph.paragraph_format.line_spacing = 1.05
    run = paragraph.add_run(text)
    run.font.size = Pt(pt)


def add_footer(section, text) -> None:
    paragraph = section.footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

    def styled_run(value=""):
        run = paragraph.add_run(value)
        run.font.size = Pt(7.2)
        run.font.color.rgb = GREY
        return run

    styled_run(text + "   ·   página ")
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    styled_run()._r.append(begin)
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    styled_run()._r.append(instr)
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    styled_run()._r.append(separate)
    styled_run("1")
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    styled_run()._r.append(end)


# =============================================================================
# 3. DOCX
# =============================================================================


def build_docx(path: str) -> None:
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(9.0)
    normal.paragraph_format.space_after = Pt(3)

    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.5)
    section.bottom_margin = Cm(1.4)
    section.left_margin = Cm(1.7)
    section.right_margin = Cm(1.7)
    add_footer(section, "Verdant · roteiro do vídeo de demonstração · IESTI05 / UNIFEI")

    # -- cabeçalho -------------------------------------------------------
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(0)
    run = paragraph.add_run("VERDANT")
    run.bold = True
    run.font.size = Pt(22)
    run.font.color.rgb = GREEN_DARK
    tail = paragraph.add_run("   roteiro do vídeo de demonstração")
    tail.font.size = Pt(12)
    tail.font.color.rgb = GREEN

    body(
        doc,
        "Assistente de estufa com SLM embarcado no Arduino UNO Q. Roteiro único, cronometrado, "
        "com falas prontas, comandos exatos e plano B por cena.",
        pt=9.0,
        italic=True,
        colour=GREY,
        space_after=6,
    )

    kv_table(doc, FICHA)
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(0)
    callout(doc, NOTA, fill="EAF3EC", pt=8.2)

    # -- 1 ---------------------------------------------------------------
    heading(doc, "1. Cronômetro: blocos e durações")
    body(
        doc,
        "Alvo " + TOTAL + ". Se o take passar de 15:00, aplique a ordem de cortes da seção 9. "
        "Marcar o início de cada bloco no cronômetro é a única defesa contra um vídeo de 20 minutos.",
        colour=GREY,
        space_after=4,
    )
    make_table(
        doc,
        ["Início", "Duração", "Bloco (letra do enunciado)"],
        [[row[0], row[1], row[2]] for row in RESUMO],
        [1.6, 1.6, 14.4],
        body_pt=8.2,
        head_pt=8.2,
    )

    # -- 2 ---------------------------------------------------------------
    heading(doc, "2. Checklist de pré-produção")
    body(
        doc,
        "Nada aqui é opcional. A cena que você não ensaiou é a cena que você vai regravar — e "
        "regravar com o hardware quente custa o dobro.",
        colour=GREY,
        space_after=3,
    )
    for title, items in PRE:
        heading(doc, title, level=2)
        for item in items:
            bullet(doc, item)
    body(doc, "Setup dos terminais (rodar uma vez, antes do primeiro take):", pt=8.4, colour=GREY, space_after=2)
    code_block(doc, SETUP)

    # -- 3 ---------------------------------------------------------------
    heading(doc, "3. Linha do tempo minuto a minuto")
    body(
        doc,
        "Uma linha por cena/take. A coluna FALA é texto corrido, para ler; os marcadores [m:ss] indicam "
        "onde começar cada parágrafo. NA TELA e AÇÃO TÉCNICA são instruções de operação.",
        colour=GREY,
        space_after=4,
    )
    rows = []
    for scene in SCENES:
        rows.append(
            [
                scene["time"] + "\n(" + scene["dur"] + ")",
                scene["code"] + " — " + scene["title"],
                scene["screen"],
                ["[" + stamp + "] " + text for stamp, text in scene["speech"]],
                [line for kind, line in scene["action"]],
            ]
        )
    make_table(
        doc,
        ["Tempo / dur.", "Cena", "O que aparece na tela", "Fala (ler)", "Ação técnica a executar"],
        rows,
        [1.7, 2.5, 3.3, 6.5, 3.6],
        body_pt=7.5,
        head_pt=7.5,
        mark_ts_cols=(3,),
    )

    # -- 4 ---------------------------------------------------------------
    heading(doc, "4. Planos B e falas de contingência")
    body(
        doc,
        "Se algo falhar, a resposta não é pedir desculpa: é dizer o que aconteceu e o que o sistema "
        "faz a respeito. A frase de contingência já está pronta — leia e siga.",
        colour=GREY,
        space_after=4,
    )
    risk_rows = []
    for scene in SCENES:
        for risk, signal, plan, say in scene["risks"]:
            risk_rows.append([scene["code"], risk, signal, plan, "“" + say + "”"])
    make_table(
        doc,
        ["Cena", "Risco", "Como você percebe", "Plano B (ação)", "Fala de contingência"],
        risk_rows,
        [1.0, 3.5, 3.0, 5.5, 4.6],
        body_pt=7.3,
        head_pt=7.3,
    )

    # -- 5 ---------------------------------------------------------------
    heading(doc, "5. Métricas na tela: o que mostrar e o que dizer")
    body(
        doc,
        "Os valores de referência vêm das medições de projeto registradas no repositório (comentários em "
        "services/llama-server.service, python/prompts.py e python/tools.py). Confirme na tela antes de gravar: "
        "se o número real for outro, diga o número real.",
        colour=GREY,
        space_after=4,
    )
    make_table(
        doc,
        ["Métrica", "Onde ver (caminho exato)", "Referência", "O que dizer"],
        [list(row) for row in METRICS],
        [3.2, 4.9, 3.3, 6.2],
        body_pt=7.3,
        head_pt=7.3,
    )
    body(doc, "Painel de métricas no terminal (deixar rodando durante a gravação):", pt=8.4, colour=GREY, space_after=2)
    code_block(
        doc,
        [
            'while true; do curl -s "$API/diagnostics" | python3 -c "import json,sys;d=json.load(sys.stdin);',
            "s=d['snapshot'];print('decisoes',s['counters']['decisions'],'| fallback',s['counters']['fallback_decisions'],",
            "'| p50',s['latency']['end_to_end'].get('p50_ms'),'ms | p95',s['latency']['end_to_end'].get('p95_ms'),",
            "'ms | RAM',d['host']['rss_mb'],'MB | SoC',d['host']['cpu_temp_c'],'C')\"; sleep 2; done",
        ],
        pt=7.0,
    )

    # -- 6 ---------------------------------------------------------------
    heading(doc, "6. Deep dive: mapa do código (abrir antes de gravar)")
    body(doc, "Deixe estas abas abertas na ordem. Abrir arquivo ao vivo é onde o take morre.", colour=GREY, space_after=4)
    make_table(
        doc,
        ["Arquivo", "Linha", "Símbolo", "Uma frase para dizer"],
        [list(row) for row in CODE_MAP],
        [3.5, 1.1, 4.4, 8.6],
        body_pt=7.5,
        head_pt=7.5,
    )

    # -- 7 ---------------------------------------------------------------
    heading(doc, "7. Pós-produção")
    for item in POST:
        bullet(doc, item)

    # -- 8 ---------------------------------------------------------------
    heading(doc, "8. Erros a evitar")
    for item in ERRORS:
        bullet(doc, item)

    # -- 9 ---------------------------------------------------------------
    heading(doc, "9. Versão curta (se o take passar de 15 min)")
    for item in SHORT:
        bullet(doc, item)
    body(
        doc,
        "Regra de ouro: nenhuma cena que prove uma das cinco letras do enunciado pode cair. "
        "Corta-se tempo de fala, nunca uma letra.",
        italic=True,
        colour=GREY,
    )

    doc.save(path)


# =============================================================================
# 4. Markdown (celular)
# =============================================================================

CMD_PREFIXES = (
    "curl",
    "sudo",
    "tail",
    "while",
    "arduino-app-cli",
    "systemctl",
    "python",
    "grep",
    "s=",
    "cd ",
    "export",
    "for ",
)


def build_md(path: str) -> None:
    out = []
    add = out.append

    add("# Verdant — roteiro do vídeo (versão celular)")
    add("")
    add(
        "**IESTI05 — Edge AI Engineering (UNIFEI)** · projeto final · equipe de 1 pessoa · "
        "duração alvo **" + TOTAL + "** · sistema real, sem simulação."
    )
    add("")
    add(
        "> Leia só a **Fala**. O que está entre [colchetes] você preenche na hora, olhando a tela. "
        "Os comandos rodam no shell Linux da placa (SSH ou terminal do App Lab)."
    )
    add("")

    add("## Cronômetro")
    add("")
    add("| Início | Dur | Bloco |")
    add("|---|---|---|")
    for row in RESUMO:
        add("| " + row[0] + " | " + row[1] + " | " + row[2] + " |")
    add("")

    add("## Antes de gravar")
    add("")
    for title, items in PRE:
        add("### " + title)
        add("")
        for item in items:
            add("- [ ] " + item)
        add("")
    add("```bash")
    out.extend(SETUP)
    add("```")
    add("")

    add("## Cena a cena")
    add("")
    for scene in SCENES:
        add("### " + scene["time"] + " (" + scene["dur"] + ") · Cena " + scene["code"] + " — " + scene["title"])
        add("")
        add("**Na tela**")
        add("")
        for line in scene["screen"]:
            add("- " + line)
        add("")
        add("**Fala**")
        add("")
        for stamp, text in scene["speech"]:
            add("`" + stamp + "` " + text)
            add("")
        add("**Ação técnica**")
        add("")
        index = 0
        while index < len(scene["action"]):
            kind, line = scene["action"][index]
            if kind == CMD:
                block = [line]
                while index + 1 < len(scene["action"]) and scene["action"][index + 1][0] == CMD:
                    index += 1
                    block.append(scene["action"][index][1])
                add("```bash")
                for entry in block:
                    add(entry)
                add("```")
                add("")
            else:
                add("- " + line)
            index += 1
        add("")
        add("**Se falhar**")
        add("")
        for risk, signal, plan, say in scene["risks"]:
            add("- *" + risk + "* — " + signal + ". " + plan)
            add("  - Diga: “" + say + "”")
        add("")
        add("---")
        add("")

    add("## Métricas na tela")
    add("")
    add("| Métrica | Onde ver | Referência | O que dizer |")
    add("|---|---|---|---|")
    for row in METRICS:
        add("| " + " | ".join(row) + " |")
    add("")
    add("```bash")
    add('while true; do curl -s "$API/diagnostics" | python3 -c "import json,sys;d=json.load(sys.stdin);')
    add("s=d['snapshot'];print('decisoes',s['counters']['decisions'],'| fallback',s['counters']['fallback_decisions'],")
    add("'| p50',s['latency']['end_to_end'].get('p50_ms'),'ms | p95',s['latency']['end_to_end'].get('p95_ms'),")
    add("'ms | RAM',d['host']['rss_mb'],'MB | SoC',d['host']['cpu_temp_c'],'C')\"; sleep 2; done")
    add("```")
    add("")

    add("## Mapa do código")
    add("")
    add("| Arquivo | Linha | Símbolo | Uma frase |")
    add("|---|---|---|---|")
    for row in CODE_MAP:
        add("| " + " | ".join(row) + " |")
    add("")

    add("## Pós-produção")
    add("")
    for item in POST:
        add("- [ ] " + item)
    add("")

    add("## Erros a evitar")
    add("")
    for item in ERRORS:
        add("- " + item)
    add("")

    add("## Versão curta")
    add("")
    for item in SHORT:
        add("- " + item)
    add("")
    add(
        "Regra de ouro: nenhuma cena que prove uma das cinco letras do enunciado pode cair. "
        "Corta-se tempo de fala, nunca uma letra."
    )
    add("")

    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(out))


# =============================================================================
# 5. main
# =============================================================================


def main() -> int:
    docx_path = os.path.join(BASE_DIR, "Video_Script.docx")
    md_path = os.path.join(BASE_DIR, "Video_Script.md")

    build_docx(docx_path)
    build_md(md_path)

    words = sum(len(text.split()) for scene in SCENES for _, text in scene["speech"])
    print("docx:", docx_path)
    print("md:  ", md_path)
    print("cenas:", len(SCENES))
    print("palavras faladas:", words, "| estimativa a 145 wpm: %.1f min" % (words / 145.0))
    print("duração declarada:", TOTAL)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
