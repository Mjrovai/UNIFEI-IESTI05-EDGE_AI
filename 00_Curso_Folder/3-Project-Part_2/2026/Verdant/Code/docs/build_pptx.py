"""Monta o .pptx do vídeo de demonstração.

Mudança de estratégia: em vez de escolher três gravações (e errar), o deck inclui
TODAS as gravações de tela da sessão, em ordem cronológica, com títulos neutros.
Assim o conteúdo correto está necessariamente presente e nada é atribuído ao
arquivo errado. A narração descreve a sessão, não um arquivo específico.

Saída: docs/Demo_Video.pptx
Depois: Apresentação de Slides > Gravar > Exportar como vídeo (Full HD).
"""

from __future__ import annotations

import os
import sys

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLIDES = os.path.join(ROOT, "docs", "slides")
OUT = os.path.join(ROOT, "docs", "Demo_Video.pptx")

VIDEO_DIR = r"D:\ARQUIVOS SSD\VIDEOS\Captures"
# Ordem cronológica: o último é o posterior à correção do diagnóstico.
CLIPS = [
    (
        "arduino@uno-q_ ~_ArduinoApps_verdant_greenhouse 2026-12-09 23-55-31.mp4",
        "A decisão do modelo",
        "Aqui esta uma decisao real, gravada na placa. A linha mostra a origem, o "
        "diagnostico, a severidade, os minutos de bomba, a potencia da ventoinha e da "
        "luz, e uma recomendacao em portugues. Foram cerca de quarenta segundos para "
        "preencher dez campos. O caminho e sempre o mesmo: o modelo propoe, a validacao "
        "confere campo por campo, o sanitizador aplica os limites e so entao o comando "
        "desce para o microcontrolador.",
    ),
    (
        "arduino@uno-q_ ~_ArduinoApps_verdant_greenhouse 2026-12-09 23-57-05.mp4",
        "O núcleo: VPD e sanitizador",
        "Dois trechos resumem o nucleo. O primeiro e o calculo do VPD, uma funcao pura, "
        "sem acesso a hardware, e por isso testavel automaticamente. O segundo e o "
        "sanitizador, o ponto unico por onde todo comando passa: limite de agua, "
        "bloqueio de irrigacao com falha de sensor e prioridade da ventoinha em alerta "
        "de calor. Entre os dois fica a validacao do JSON.",
    ),
    (
        "arduino@uno-q_ ~_ArduinoApps_verdant_greenhouse 2026-12-09 23-58-04.mp4",
        "Quando o modelo cai: fallback determinístico",
        "Nesta gravacao eu desligo o servidor do modelo no meio da operacao. A proxima "
        "decisao nao e um erro: vem da politica deterministica, com histerese de tres "
        "amostras. O tempo cai de quarenta segundos para cerca de dois. A estufa "
        "continua operando. Se o processador principal parar, o microcontrolador assume "
        "sozinho depois de trinta segundos.",
    ),
]

PHOTO_MODULE = r"C:\Users\User\.dsh\attachments\v1\objects\52\5262ebd1f2ba86fe5c5b7d779de5452a854757fcb1f7ecf1322605b68961621d"
PHOTO_BOARD = r"C:\Users\User\.dsh\attachments\v1\objects\91\91ab635183348f45e7e08f1160fb6b1064d7762dc0d04e65b86d3e8cfe0a7f97"
PHOTO_BENCH = r"C:\Users\User\.dsh\attachments\v1\objects\18\18d763a60f0e00145bd3b16f4347f6b8c0254f93829812e721413d124e35d62c"

BG = RGBColor(0x0F, 0x14, 0x12)
INK = RGBColor(0xE8, 0xEF, 0xE9)
MUTED = RGBColor(0x8F, 0xA7, 0x9A)
GREEN = RGBColor(0x46, 0xD1, 0x7D)

W = Inches(13.333)
H = Inches(7.5)


def add_slide(prs: Presentation):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    background = slide.shapes.add_shape(1, 0, 0, W, H)
    background.fill.solid()
    background.fill.fore_color.rgb = BG
    background.line.fill.background()
    background.shadow.inherit = False
    return slide


def heading(slide, text: str, top=Inches(0.3), size=30, colour=GREEN) -> None:
    box = slide.shapes.add_textbox(Inches(0.6), top, Inches(12.1), Inches(0.8))
    paragraph = box.text_frame.paragraphs[0]
    paragraph.text = text
    paragraph.font.size = Pt(size)
    paragraph.font.bold = True
    paragraph.font.color.rgb = colour


def caption(slide, text: str, top=Inches(6.6), size=16, colour=MUTED) -> None:
    box = slide.shapes.add_textbox(Inches(0.6), top, Inches(12.1), Inches(0.6))
    paragraph = box.text_frame.paragraphs[0]
    paragraph.text = text
    paragraph.font.size = Pt(size)
    paragraph.font.color.rgb = colour


def full_image(slide, path: str) -> None:
    slide.shapes.add_picture(path, 0, 0, width=W)


def main() -> int:
    prs = Presentation()
    prs.slide_width = W
    prs.slide_height = H

    # 1 — capa
    s = add_slide(prs)
    full_image(s, os.path.join(SLIDES, "01_capa.png"))
    s.notes_slide.notes_text_frame.text = (
        "Meu nome e Melissa Silvano Pereira, matricula 2024005294. O projeto se chama "
        "Verdant e e uma estufa inteligente que roda inteira no Arduino UNO Q, com o "
        "modelo de linguagem local, sem depender de servico em nuvem."
    )

    # 2 — problema
    s = add_slide(prs)
    full_image(s, os.path.join(SLIDES, "02_vpd.png"))
    s.notes_slide.notes_text_frame.text = (
        "Controlador de estufa comum trabalha com limiar fixo e nao explica a decisao. "
        "O problema e que a umidade relativa, sozinha, nao diz o que a planta esta "
        "sentindo. A trinta graus, setenta por cento de umidade e ar seco; a vinte "
        "graus, os mesmos setenta por cento ja sao confortaveis. Por isso o sistema "
        "trabalha com VPD: um numero que combina temperatura e umidade e mostra a "
        "demanda hidrica real."
    )

    # 3 — arquitetura
    s = add_slide(prs)
    full_image(s, os.path.join(SLIDES, "03_arquitetura.png"))
    s.notes_slide.notes_text_frame.text = (
        "A placa tem dois processadores. O microcontrolador le os sensores a cada dois "
        "segundos, controla os tres LEDs e a matriz, e mantem politica de seguranca "
        "propria. O processador principal, que roda Debian, calcula o VPD, monta um "
        "prompt curto, consulta o modelo local e valida a resposta. Os dois conversam "
        "pelo Bridge RPC, com contrato so numerico. O modelo e o Qwen 3.5 de zero "
        "virgula oito bilhao, quantizado, servido pelo llama.cpp na propria placa."
    )

    # 4 — bancada
    s = add_slide(prs)
    heading(s, "A montagem na bancada", size=34, colour=INK)
    left = Inches(0.6)
    for path in (PHOTO_BENCH, PHOTO_MODULE, PHOTO_BOARD):
        if os.path.exists(path):
            s.shapes.add_picture(path, left, Inches(1.35), height=Inches(4.4))
            left += Inches(4.25)
    caption(s, "AHT20 + BMP280 nos pinos SDA/SCL · LEDs D5/D6/D9 · matriz 8×13 · botão D4")
    s.notes_slide.notes_text_frame.text = (
        "Esta e a montagem. O sensor fica no espeto, a trinta e cinco centimetros do "
        "chao, na altura da copa. O AHT20 mede temperatura e umidade em zero-x-38; o "
        "BMP280 mede temperatura e pressao em zero-x-76. Os tres LEDs sao os atuadores "
        "simulados: verde e a bomba, ambar a ventoinha, vermelho a luz de cultivo. O "
        "botao tem duas funcoes: toque curto pede decisao imediata; toque longo coloca "
        "em modo local, em que so o microcontrolador decide."
    )

    # 5..7 — as três gravações, cada uma com a sua narração
    for index, (name, title, note) in enumerate(CLIPS, start=1):
        s = add_slide(prs)
        heading(s, title, size=26)
        path = os.path.join(VIDEO_DIR, name)
        if os.path.exists(path):
            s.shapes.add_movie(path, Inches(0.6), Inches(1.1), Inches(12.1), Inches(5.3),
                               poster_frame_image=None, mime_type="video/mp4")
        else:
            caption(s, f"arquivo ausente: {name}", top=Inches(3.2), size=16, colour=INK)
        s.notes_slide.notes_text_frame.text = note

    # 10 — resultados
    s = add_slide(prs)
    full_image(s, os.path.join(SLIDES, "04_resultados.png"))
    s.notes_slide.notes_text_frame.text = (
        "O que esta funcionando: os dois sensores respondendo, com pressao coerente com "
        "a altitude de Itajuba; o firmware com drivers de I2C escritos diretamente; a "
        "decisao validada antes de qualquer atuacao; e o fallback em tres camadas. Dois "
        "problemas apareceram na bancada: nesta placa o I2C nao esta em A4 e A5 como no "
        "UNO classico, e sim nos pinos dedicados, entao o firmware passou a detectar o "
        "barramento no boot; e o conteiner do App Lab nao alcanca o servidor do modelo "
        "pelo endereco local, entao o cliente procura o endpoint em quatro enderecos."
    )

    # 11 — fecho
    s = add_slide(prs)
    box = s.shapes.add_textbox(Inches(1.2), Inches(2.8), Inches(11), Inches(2.0))
    frame = box.text_frame
    frame.word_wrap = True
    first = frame.paragraphs[0]
    first.text = "Obrigado"
    first.font.size = Pt(48)
    first.font.bold = True
    first.font.color.rgb = GREEN
    second = frame.add_paragraph()
    second.text = "Melissa Silvano Pereira — 2024005294"
    second.font.size = Pt(26)
    second.font.color.rgb = MUTED
    s.notes_slide.notes_text_frame.text = (
        "O sistema roda local, decide com o modelo, valida a resposta e mantem tres "
        "camadas de defesa para quando ele falha. Obrigado."
    )

    prs.save(OUT)
    print(f"OK: {OUT} ({round(os.path.getsize(OUT)/1e6,1)} MB, {len(prs.slides._sldIdLst)} slides)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
