# -*- coding: utf-8 -*-
"""Gera docs/Technical_Specifications.docx (convertido para PDF pelo office_convert).

Fonte da verdade: config.yaml, app.yaml, sketch/sketch.ino, sketch/sketch.yaml,
services/llama-server.service, python/{web,tools,policy,main,control,decision,
agronomy,inference,storage,prompts,utils}.py.
Todos os numeros que dependem de medicao na placa aparecem como <MEDIR: ...>.
"""

from __future__ import annotations

import os
import re
import sys

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(BASE, "docs")
PNG = os.path.join(DOCS, "schematic_wiring.png")
DOCX = os.path.join(DOCS, "Technical_Specifications.docx")

GREEN = RGBColor(0x1F, 0x4E, 0x3D)
GREY = RGBColor(0x44, 0x4A, 0x4E)
BODY_FONT = "Calibri"
MONO_FONT = "Consolas"

# =============================================================================
#  Diagrama (Pillow)
# =============================================================================


def _font(size: int, bold: bool = False, mono: bool = False):
    names = (
        ["consola.ttf", "cour.ttf"]
        if mono
        else (["arialbd.ttf", "arial.ttf", "seguisb.ttf"] if bold else ["arial.ttf", "segoeui.ttf"])
    )
    for name in names:
        path = os.path.join("C:\\Windows\\Fonts", name)
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def build_schematic(path: str) -> None:
    W, H = 1800, 1250
    img = Image.new("RGB", (W, H), "#FFFFFF")
    d = ImageDraw.Draw(img)

    ink = "#1F2A2E"
    wire = "#37474F"
    pwr = "#B3261E"
    gnd = "#000000"
    board_fill = "#EEF5F1"

    f_title = _font(34, bold=True)
    f_h = _font(24, bold=True)
    f_l = _font(21)
    f_s = _font(18)
    f_pin = _font(20, bold=True, mono=True)

    d.rectangle([40, 40, 950, 1010], fill=board_fill, outline=GREEN and "#1F4E3D", width=5)
    d.text((70, 62), "Arduino UNO Q 4 GB", font=f_title, fill="#1F4E3D")
    d.text((70, 104), "MPU: Linux + app Python (Bridge RPC)", font=f_l, fill=GREY)
    d.text((70, 132), "MCU: STM32U585 / Zephyr (sketch.ino)", font=f_l, fill=GREY)

    d.rectangle([70, 190, 620, 300], fill="#FFFFFF", outline="#8FA79A", width=2)
    d.text((84, 200), "Matriz 8x13 onboard", font=f_h, fill=ink)
    d.text((84, 232), "interna, sem pinos (Arduino_LED_Matrix)", font=f_s, fill=GREY)
    d.text((84, 260), "glyphs 0..7 / animacao thinking 60 ms", font=f_s, fill=GREY)

    d.rectangle([70, 340, 620, 690], fill="#FFFFFF", outline="#8FA79A", width=2)
    d.text((84, 350), "Bridge RPC (Arduino_RouterBridge)", font=f_h, fill=ink)
    f_proto = _font(15, mono=True)
    proto = [
        'MCU->MPU  notify("telemetry", json)',
        "  fw, mode, t_aht, rh_aht, t_bmp,",
        "  p_hpa, t_dht, rh_dht, buttons,",
        "  pump, fan, light, glyph, fault, uptime",
        'MPU->MCU  call("apply_command", ...)',
        "  po, pm, fo, fp, lo, lp, gl, src",
        '          call("thinking", 0 | 1)',
        "amostragem 2 s   TTL de comando 30 s",
        "telemetria >= 1,5 s entre publicacoes",
    ]
    for i, line in enumerate(proto):
        d.text((88, 384 + i * 29), line, font=f_proto, fill="#2E3B3F")

    d.text((70, 940), "A0 / A1: NAO usar para 5 V (nao tolerantes).", font=f_s, fill="#B3261E")
    d.text((70, 966), "GPIO do MCU = 3,3 V. Nunca 5 V em pino do MCU.", font=f_s, fill="#B3261E")

    d.rectangle([70, 720, 620, 900], fill="#FDF6F5", outline="#E0B4AF", width=2)
    d.text((84, 730), "Seguranca eletrica", font=f_h, fill="#B3261E")
    for i, line in enumerate(
        [
            "3,3 V em todo sinal do MCU (D2, D4, D5, D6, D9, A4, A5).",
            "Nunca 5 V em pino do MCU, nem em A0/A1.",
            "Sensores alimentados apenas pelo pino 3V3.",
            "GND comum obrigatorio (placa, modulo, DHT22, LEDs).",
            "Resistor em serie em todo LED (220 Ω).",
        ]
    ):
        d.text((88, 762 + i * 26), "- " + line, font=f_s, fill="#5A2A26")

    pins = [
        ("D5", 180, "PWM - LED verde (bomba)"),
        ("D6", 260, "PWM - LED ambar (ventoinha)"),
        ("D9", 340, "PWM - LED azul (luz)"),
        ("D4", 430, "digital - botao p/ GND"),
        ("D2", 540, "digital - DHT22 (opcional)"),
        ("A4", 800, "I2C SDA"),
        ("A5", 846, "I2C SCL"),
        ("3V3", 892, "alimentacao 3,3 V"),
        ("GND", 938, "referencia comum"),
    ]
    for name, y, _label in pins:
        d.ellipse([934, y - 11, 956, y + 11], fill="#FFFFFF", outline="#1F4E3D", width=3)
        bbox = d.textbbox((0, 0), name, font=f_pin)
        d.text((920 - (bbox[2] - bbox[0]), y - 12), name, font=f_pin, fill="#1F4E3D")

    # --- LEDs (D5/D6/D9) ----------------------------------------------------
    for name, y, color, label in (
        ("D5", 180, "#2E7D32", "LED verde - bomba simulada"),
        ("D6", 260, "#E08A00", "LED ambar - ventoinha"),
        ("D9", 340, "#1565C0", "LED azul - luz de cultivo"),
    ):
        d.line([956, y, 1050, y], fill=wire, width=3)
        d.rectangle([1050, y - 18, 1140, y + 18], fill="#FFFFFF", outline=ink, width=3)
        d.text((1060, y - 12), "220 Ω", font=f_s, fill=ink)
        d.line([1140, y, 1190, y], fill=wire, width=3)
        # LED: triangulo + catodo
        d.polygon([(1190, y - 16), (1190, y + 16), (1222, y)], fill=color, outline=color)
        d.line([1222, y - 16, 1222, y + 16], fill=color, width=4)
        d.line([1222, y, 1660, y], fill=wire, width=3)
        d.text((1250, y - 30), label, font=f_s, fill=ink)

    # --- Botao --------------------------------------------------------------
    by = 430
    d.line([956, by, 1090, by], fill=wire, width=3)
    d.ellipse([1084, by - 6, 1096, by + 6], fill=ink)
    d.ellipse([1124, by - 6, 1136, by + 6], fill=ink)
    d.line([1075, by - 32, 1145, by - 32], fill=ink, width=4)
    d.line([1110, by - 46, 1110, by - 32], fill=ink, width=3)
    d.line([1130, by, 1660, by], fill=wire, width=3)
    d.text((1150, by - 66), "push button -> GND (INPUT_PULLUP)", font=f_s, fill=ink)

    # --- DHT22 --------------------------------------------------------------
    d.rectangle([1040, 470, 1350, 640], fill="#FFFFFF", outline=ink, width=3)
    d.text((1056, 480), "DHT22 / AM2302", font=f_h, fill=ink)
    d.text((1056, 512), "ENABLE_DHT22 = 0", font=f_s, fill="#B3261E")
    d.text((1056, 536), "opcional; bit-bang em D2", font=f_s, fill=GREY)
    d.text((1056, 560), "VCC  DATA  NC  GND", font=_font(16, mono=True), fill=GREY)
    d.line([956, 540, 1040, 540], fill=wire, width=3)
    d.text((960, 508), "DATA", font=f_s, fill=GREY)
    # pull-up 10k do DATA para 3V3
    d.ellipse([996, 534, 1008, 546], fill=wire)
    d.line([1350, 540, 1402, 540], fill=wire, width=3)
    d.rectangle([1402, 522, 1478, 558], fill="#FFFFFF", outline=ink, width=3)
    d.text((1408, 528), "10k", font=f_s, fill=ink)
    d.line([1478, 540, 1520, 540], fill=pwr, width=3)
    d.line([1520, 540, 1520, 892], fill=pwr, width=3)
    d.line([956, 892, 1520, 892], fill=pwr, width=3)
    d.text((1420, 560), "pull-up p/ 3V3", font=f_s, fill=GREY)

    # --- Modulo I2C ---------------------------------------------------------
    d.rectangle([1040, 690, 1470, 930], fill="#FFFFFF", outline=ink, width=3)
    d.text((1056, 700), "Modulo AHT20 + BMP280", font=f_h, fill=ink)
    d.text((1056, 732), "AHT20 0x38 / BMP280 0x76 ou 0x77", font=f_s, fill=GREY)
    d.text((1056, 760), "SDA  SCL  VCC  GND", font=_font(16, mono=True), fill=GREY)
    d.text((1056, 862), "I2C 100 kHz, pull-ups no modulo", font=f_s, fill=GREY)
    d.line([956, 800, 1040, 800], fill=wire, width=3)
    d.line([956, 846, 1040, 846], fill=wire, width=3)

    # --- rails GND ----------------------------------------------------------
    d.line([1660, 180, 1660, 1010], fill=gnd, width=3)
    for y in (180, 260, 340, 430):
        d.line([1660, y, 1660, y], fill=gnd, width=3)
    d.line([1660, 1010, 1660, 1080], fill=gnd, width=3)
    d.rectangle([1640, 1080, 1680, 1088], fill=gnd)
    d.rectangle([1632, 1094, 1688, 1100], fill=gnd)
    d.rectangle([1624, 1106, 1696, 1110], fill=gnd)
    d.text((1710, 1070), "GND", font=f_h, fill=gnd)

    # --- rotulos gerais -----------------------------------------------------
    d.text((40, 1140), "Figura 1 - Ligacao fisica do Verdant: UNO Q, modulo I2C, DHT22 opcional, "
                       "3 LEDs com 220R e botao para GND.", font=f_s, fill=GREY)
    d.text((40, 1170), "Todos os sinais em 3,3 V. Resistores de 220R em serie com cada LED. "
                       "D2 exige pull-up de 10k para 3V3.", font=f_s, fill=GREY)

    img.save(path, "PNG")


# =============================================================================
#  Utilitarios de documento
# =============================================================================


def shade(cell, hexcolor: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hexcolor)
    tcPr.append(shd)


def cell_margins(table, top=30, bottom=30, left=70, right=70) -> None:
    tblPr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for tag, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{tag}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        mar.append(node)
    tblPr.append(mar)


def repeat_header(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    node = OxmlElement("w:tblHeader")
    node.set(qn("w:val"), "true")
    trPr.append(node)


def keep_row_together(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    node = OxmlElement("w:cantSplit")
    node.set(qn("w:val"), "true")
    trPr.append(node)


def add_table(doc, headers, rows, widths, size=8.0, header_bg="1F4E3D", zebra=True):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    cell_margins(table)
    hdr = table.rows[0]
    repeat_header(hdr)
    for i, text in enumerate(headers):
        cell = hdr.cells[i]
        cell.width = Cm(widths[i])
        cell.text = ""
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.space_before = Pt(0)
        run = p.add_run(text)
        run.bold = True
        run.font.size = Pt(size)
        run.font.name = BODY_FONT
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        shade(cell, header_bg)
    for ridx, row in enumerate(rows):
        cells = table.add_row().cells
        keep_row_together(table.rows[-1])
        for i, text in enumerate(row):
            cells[i].width = Cm(widths[i])
            cells[i].text = ""
            paragraph = cells[i].paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.0
            run = paragraph.add_run(str(text))
            run.font.size = Pt(size)
            run.font.name = BODY_FONT
            if zebra and ridx % 2 == 1:
                shade(cells[i], "F2F6F3")
    return table


def add_code(doc, text, size=7.5, fill="F4F5F6"):
    table = doc.add_table(rows=1, cols=1)
    table.autofit = False
    cell = table.rows[0].cells[0]
    cell.width = Cm(17.0)
    shade(cell, fill)
    cell.text = ""
    paragraph = cell.paragraphs[0]
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.line_spacing = 1.0
    lines = text.split("\n")
    for i, line in enumerate(lines):
        run = paragraph.add_run(line)
        run.font.name = MONO_FONT
        run.font.size = Pt(size)
        if i < len(lines) - 1:
            run.add_break(WD_BREAK.LINE)
    return table


def para(doc, text, size=9.5, bold=False, italic=False, space_after=3, color=None, align=None):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.line_spacing = 1.05
    if align == "center":
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    run.font.size = Pt(size)
    run.font.name = BODY_FONT
    run.bold = bold
    run.italic = italic
    if color is not None:
        run.font.color.rgb = color
    return p


def bullet(doc, text, size=9.5):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.line_spacing = 1.03
    p.paragraph_format.left_indent = Cm(0.6)
    run = p.add_run(text)
    run.font.size = Pt(size)
    run.font.name = BODY_FONT
    return p


def numbered(doc, text, size=9.5):
    p = doc.add_paragraph(style="List Number")
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.line_spacing = 1.03
    p.paragraph_format.left_indent = Cm(0.7)
    run = p.add_run(text)
    run.font.size = Pt(size)
    run.font.name = BODY_FONT
    return p


def h1(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    run = p.add_run(text)
    run.font.size = Pt(14)
    run.font.bold = True
    run.font.name = BODY_FONT
    run.font.color.rgb = GREEN
    pPr = p._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "8")
    bottom.set(qn("w:space"), "2")
    bottom.set(qn("w:color"), "1F4E3D")
    borders.append(bottom)
    pPr.append(borders)
    return p


def h2(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    run = p.add_run(text)
    run.font.size = Pt(11)
    run.font.bold = True
    run.font.name = BODY_FONT
    run.font.color.rgb = RGBColor(0x2E, 0x5D, 0x4A)
    return p


def caption(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(6)
    run = p.add_run(text)
    run.font.size = Pt(8)
    run.italic = True
    run.font.name = BODY_FONT
    run.font.color.rgb = GREY
    return p


def add_field(paragraph, instr: str) -> None:
    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = instr
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr_el)
    run._r.append(fld_sep)
    run._r.append(fld_end)
    run.font.size = Pt(8)
    run.font.name = BODY_FONT


# =============================================================================
#  Documento
# =============================================================================


def build() -> None:
    os.makedirs(DOCS, exist_ok=True)
    build_schematic(PNG)

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = BODY_FONT
    style.font.size = Pt(9.5)
    style.paragraph_format.space_after = Pt(3)

    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.7)
    section.bottom_margin = Cm(1.6)
    section.left_margin = Cm(1.9)
    section.right_margin = Cm(1.9)
    section.header_distance = Cm(0.8)
    section.footer_distance = Cm(0.7)

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = footer.add_run("Verdant · IESTI05 Edge AI Engineering · UNIFEI · pág. ")
    run.font.size = Pt(8)
    run.font.color.rgb = GREY
    add_field(footer, "PAGE")
    run = footer.add_run(" de ")
    run.font.size = Pt(8)
    run.font.color.rgb = GREY
    add_field(footer, "NUMPAGES")

    # ---------------------------------------------------------------- capa
    para(doc, "UNIVERSIDADE FEDERAL DE ITAJUBÁ — UNIFEI", size=9, bold=True,
         color=GREY, align="center", space_after=1)
    para(doc, "IESTI05 — Edge AI Engineering", size=9, color=GREY, align="center", space_after=26)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(2)
    run = p.add_run("VERDANT")
    run.font.size = Pt(34)
    run.bold = True
    run.font.name = BODY_FONT
    run.font.color.rgb = GREEN

    para(doc, "Assistente de estufa com SLM local no Arduino UNO Q", size=13,
         align="center", space_after=4)
    para(doc, "Especificações Técnicas — hardware, protocolo, API e limites de segurança",
         size=10.5, italic=True, color=GREY, align="center", space_after=24)

    add_table(
        doc,
        ["Item", "Conteúdo"],
        [
            ["Documento", "Technical_Specifications — versão 1.0"],
            ["Sistema", "Verdant 1.0.0 (app.yaml), firmware MCU 1.0 (sketch.ino)"],
            ["Plataforma", "Arduino UNO Q 4 GB — MPU Linux (Debian, 4× Cortex-A53) + MCU STM32U585 (Zephyr)"],
            ["Modelo", "Qwen3.5-0.8B-Q8_0.gguf servido por llama.cpp (llama-server, 127.0.0.1:8080)"],
            ["Escopo", "BOM, pinagem, instalação, protocolo Bridge RPC, rotas HTTP, ferramentas do SLM, "
                       "configuração, limites de segurança e apêndice de falhas"],
            ["Data", "8 de dezembro de 2026"],
        ],
        widths=[3.2, 13.9],
        size=9,
        zebra=False,
    )

    para(doc, "", size=6, space_after=8)
    h2(doc, "Escopo, fonte da verdade e convenções")
    para(doc,
         "Este documento é derivado do código do repositório e não de suposições. Foram lidos integralmente: "
         "config.yaml, app.yaml, sketch/sketch.ino, sketch/sketch.yaml, services/llama-server.service, "
         "python/web.py, python/tools.py, python/policy.py, python/main.py e, para fechar o contrato, "
         "python/control.py, python/decision.py, python/agronomy.py, python/inference.py, python/storage.py, "
         "python/prompts.py e python/utils.py. Onde o texto do enunciado divergiu do código, o código prevaleceu "
         "e a divergência está registrada no Apêndice B.", size=9)
    para(doc,
         "Valores que só podem ser obtidos por medição na placa aparecem como ⟨MEDIR: …⟩, sempre com o "
         "procedimento de obtenção. Preços são faixas de referência de mercado brasileiro, sem cotação "
         "fechada: preço de referência, verificar no fornecedor.", size=9)

    para(doc, "Arquitetura em uma frase: o MCU amostra os sensores a cada 2 s, publica telemetria JSON pelo "
              "Bridge e executa uma política local de segurança quando o MPU silencia por mais de 30 s; o MPU "
              "deriva VPD/ponto de orvalho, consulta o SLM a cada 60 s (mínimo de 20 s entre chamadas), valida "
              "o JSON de decisão, satura a decisão em sanitize() e devolve um comando de 8 campos ao MCU.",
         size=9)

    doc.add_page_break()

    # ------------------------------------------------------------ 1. BOM
    h1(doc, "1. Lista de peças (BOM)")

    para(doc, "A lista cobre o hardware efetivamente usado pelo firmware. A coluna Situação usa "
              "“tem” (já na posse do aluno, conforme o enunciado) e “a adquirir”. Só há três itens a "
              "adquirir, e dois deles são insumos de bancada, não eletrônica de precisão.", size=9)

    add_table(
        doc,
        ["#", "Peça", "Qtd", "Função no sistema", "Preço ref. (BRL)", "Fonte de compra (BR)", "Situação"],
        [
            ["1", "Arduino UNO Q 4 GB", "1",
             "MPU Linux (app Python, llama-server) + MCU STM32U585 (sketch); matriz 8×13 onboard",
             "700–1.100", "Arduino Store BR, RoboCore, FilipeFlop", "tem"],
            ["2", "Módulo AHT20 + BMP280 (I2C)", "1",
             "Temperatura/umidade (AHT20, 0x38) e temperatura/pressão (BMP280, 0x76/0x77); sensores primários",
             "30–60", "FilipeFlop, Baú da Eletrônica, UsinaInfo", "tem"],
            ["3", "DHT22 / AM2302", "1",
             "Terceira opinião de temperatura/umidade; desabilitado por padrão (ENABLE_DHT22 0)",
             "25–45", "FilipeFlop, AutoCore, Mercado Livre (vendedor BR)", "tem"],
            ["4", "Resistor 220 Ω, 1/4 W", "3",
             "Limita a corrente dos LEDs verde/âmbar/azul em D5, D6 e D9",
             "0,10–0,50 /un", "Baú da Eletrônica, UsinaInfo", "tem"],
            ["5", "Resistor 10 kΩ, 1/4 W", "1",
             "Pull-up da linha de dados do DHT22 para 3V3 (só se ENABLE_DHT22 = 1)",
             "0,10–0,50", "Baú da Eletrônica, UsinaInfo", "tem"],
            ["6", "Push button (tactile 6×6 mm)", "1",
             "D4 para GND com INPUT_PULLUP: toque curto = advice_request, 1,5 s = modo local",
             "1–3", "FilipeFlop, Baú da Eletrônica", "tem"],
            ["7", "Protoboard 830 pontos", "1", "Montagem sem solda", "20–40", "FilipeFlop, Mercado Livre", "tem"],
            ["8", "Jumpers macho-macho / fêmea-macho", "12–20",
             "Ligação UNO Q ↔ módulo I2C, LEDs, botão e DHT22", "12–30 (kit)",
             "FilipeFlop, Baú da Eletrônica", "tem"],
            ["9", "LED 5 mm difuso — verde, âmbar, azul", "1 de cada",
             "Atuadores simulados: bomba (D5), ventoinha (D6), luz de cultivo (D9)",
             "0,50–2,00 /un", "Baú da Eletrônica, FilipeFlop",
             "a adquirir (confirmar kit)"],
            ["10", "Fonte USB-C 5 V / 3 A", "1",
             "Alimentação da placa; o MPU sustenta o modelo de 0,9 GB e o Wi-Fi no mesmo trilho",
             "45–90", "Loja de informática, Mercado Livre",
             "a adquirir se não houver"],
            ["11", "Cabo USB-C (dados + carga)", "1",
             "Gravação do sketch e console serial; cabo só-carga não serve",
             "15–35", "Loja de informática, Mercado Livre",
             "a adquirir se não houver"],
        ],
        widths=[0.7, 3.4, 1.1, 5.6, 2.1, 3.3, 1.9],
        size=7.5,
    )
    caption(doc, "Tabela 1 — BOM do Verdant. Preços em BRL, faixa de referência; conferir no fornecedor antes de comprar.")

    para(doc, "Notas de compra:", size=9, bold=True, space_after=1)
    bullet(doc, "Os três resistores de 220 Ω do kit pressupõem três LEDs; se o kit do aluno não os tiver, "
                "os LEDs são o único item eletrônico realmente faltante (≈ R$ 1,50–6,00 no total).", size=8.5)
    bullet(doc, "A fonte é o item mais frequentemente subestimado: o UNO Q alimenta o modelo de 0,9 GB em RAM "
                "e o rádio Wi-Fi. Fonte de 5 V/2 A funciona em bancada, mas há risco de queda de tensão sob carga "
                "⟨MEDIR: tensão no conector USB-C sob carga com llama-server ativo e LEDs acesos; esperado ≥ 4,9 V⟩.", size=8.5)
    bullet(doc, "Não é necessário comprar sensores adicionais: o sistema foi projetado para operar só com "
                "AHT20 + BMP280 (DHT22 é opcional e desligado por padrão).", size=8.5)
    bullet(doc, "Estimativa do que falta: R$ 60–120 (fonte + cabo + jumpers), sem contar os LEDs.", size=8.5)

    # --------------------------------------------------------- 2. pinagem
    h1(doc, "2. Pinagem e diagrama de ligação")

    para(doc, "Pinagem extraída de sketch.ino (PIN_LED_PUMP 5, PIN_LED_FAN 6, PIN_LED_LIGHT 9, PIN_BUTTON 4, "
              "PIN_DHT 2, I2C_BUS Wire → A4/A5; Qwiic usa Wire1). O GPIO do MCU no UNO Q é de 3,3 V; não há "
              "nível 5 V tolerável nos pinos usados nem em A0/A1. Nenhum 5 V pode entrar em pino do MCU.", size=9)

    add_table(
        doc,
        ["Pino (UNO Q)", "Função no firmware", "Componente", "Tipo", "Tensão / nível", "Observações de segurança"],
        [
            ["D5 (GPIO5)", "PIN_LED_PUMP → ledWrite()", "LED verde 5 mm + R 220 Ω → GND", "PWM (analogWrite)",
             "3,3 V", "Corrente de GPIO ~4–6 mA com 220 Ω ⟨MEDIR: corrente em série no LED; esperado 4–7 mA⟩. "
             "O LED representa a bomba; nunca ligar carga real no pino."],
            ["D6 (GPIO6)", "PIN_LED_FAN → ledWrite()", "LED âmbar 5 mm + R 220 Ω → GND", "PWM",
             "3,3 V", "Duty = fan_pct (0–100). Ventoinha real exigiria driver/MOSFET, não o GPIO."],
            ["D9 (GPIO9)", "PIN_LED_LIGHT → ledWrite()", "LED azul 5 mm + R 220 Ω → GND", "PWM",
             "3,3 V", "Duty = light_pct (0–100). Só acende dentro do fotoperíodo (6 h–22 h) via sanitize()."],
            ["D4 (GPIO4)", "PIN_BUTTON, INPUT_PULLUP, ativo em LOW", "Push button → GND", "Digital in (pull-up interno)",
             "3,3 V", "Botão liga o pino ao GND, nunca ao 3V3. Debounce de 30 ms no firmware. "
             "Pull-up interno ⟨MEDIR: resistência D4–3V3 com botão solto; esperado 20–50 kΩ⟩."],
            ["D2 (GPIO2)", "PIN_DHT (bit-bang com micros())", "DHT22 DATA + pull-up 10 kΩ → 3V3",
             "Digital bidirecional", "3,3 V", "Desligado por padrão (ENABLE_DHT22 0); o core Zephyr não garante "
             "resolução de 1 µs. Alimentar o DHT22 em 3,3 V, nunca em 5 V."],
            ["A4 (SDA)", "I2C_BUS (Wire) — SDA", "AHT20 0x38 e BMP280 0x76/0x77", "I2C", "3,3 V",
             "NÃO tolerante a 5 V. Pull-ups ficam no módulo; não adicionar pull-up externo sem medir o barramento."],
            ["A5 (SCL)", "I2C_BUS (Wire) — SCL", "AHT20 0x38 e BMP280 0x76/0x77", "I2C", "3,3 V",
             "NÃO tolerante a 5 V. Mesmo barramento dos dois chips; 100 kHz padrão do Wire."],
            ["A0 / A1", "não usados no firmware", "—", "ADC", "0–3,3 V (máx.)",
             "NÃO tolerantes a 5 V. Não conectar sensor analógico de 5 V; usar divisor de tensão se inevitável."],
            ["3V3", "alimentação dos sensores", "Módulo I2C + DHT22 (se habilitado)", "Power out", "3,3 V",
             "Corrente limitada pelo regulador da placa ⟨MEDIR: tensão 3V3 com módulo e DHT22 ligados; "
             "esperado 3,30 V ± 0,10 V⟩."],
            ["GND", "referência comum", "Módulo, DHT22, LEDs, botão", "Power", "0 V",
             "GND comum obrigatório; a ausência de GND comum é a causa mais comum de leitura I2C inválida."],
            ["Qwiic (Wire1)", "I2C alternativo", "Módulo I2C via cabo Qwiic", "I2C", "3,3 V",
             "Para usar: trocar “#define I2C_BUS Wire” por Wire1 em sketch.ino e recompilar."],
            ["Matriz 8×13", "Arduino_LED_Matrix (onboard)", "Matriz interna", "Interno", "—",
             "Sem pinos expostos; 1 bit de escala de cinza (setGrayscaleBits(1)); 104 bytes por quadro."],
        ],
        widths=[1.9, 4.0, 3.5, 2.4, 2.0, 3.4],
        size=7.3,
    )
    caption(doc, "Tabela 2 — Pinagem completa do Verdant. Todos os sinais em 3,3 V; GND comum; nenhum 5 V no MCU.")

    h2(doc, "2.1 Esquemático em texto")

    add_code(doc, r"""
                          Arduino UNO Q 4 GB  (MPU Linux + MCU STM32U585)
        +------------------------------------------------------------------------------+
        |  MPU: app Python  <--- Bridge RPC --->  MCU: sketch.ino                       |
        |                                                                              |
  USB-C |  5 V / 3 A (alimentacao + console serial 115200)                             |
        |                                                                              |
        |  D5  o-----[ 220R ]----|>|----+                        (LED verde  = bomba)  |
        |  D6  o-----[ 220R ]----|>|----+                        (LED ambar  = fan)    |
        |  D9  o-----[ 220R ]----|>|----+---- GND               (LED azul   = luz)    |
        |                                                                              |
        |  D4  o----o/ o---- GND          (botao; INPUT_PULLUP; ativo em LOW)          |
        |                                                                              |
        |  D2  o----+---- DATA do DHT22   (opcional; ENABLE_DHT22 0)                   |
        |           +----[ 10k ]---- 3V3                                               |
        |                                                                              |
        |  A4  o---- SDA --------+---- 3V3 ----+---- GND                               |
        |  A5  o---- SCL --------+             |                                       |
        +------------------------|-------------|---------------------------------------+
                                 |             |
                          +------+-------+  +--+-----------------------------+
                          | AHT20 0x38   |  | DHT22 / AM2302 (opcional)       |
                          | BMP280 0x76  |  | VCC=3V3  DATA=D2  GND=GND       |
                          | ou 0x77      |  +---------------------------------+
                          | VCC=3V3      |
                          | GND=GND      |
                          +--------------+

        A0 / A1: NAO usar para 5 V (nao tolerantes).   3,3 V em todos os sinais do MCU.
        Matriz 8x13: interna, sem pinos.
""", size=6.4)
    caption(doc, "Listagem 1 — Esquemático textual da ligação (mesma topologia da Figura 1).")

    doc.add_picture(PNG, width=Cm(16.6))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption(doc, "Figura 1 — Diagrama de ligação gerado com Pillow. D5/D6/D9 → 220 Ω → LED → GND; "
                 "D4 → botão → GND; A4/A5 → módulo I2C; D2/DHT22 opcional com pull-up de 10 kΩ para 3V3.")

    para(doc, "Verificação elétrica antes de energizar (fazer nesta ordem):", size=9, bold=True, space_after=1)
    numbered(doc, "Desligar a placa; conferir continuidade de cada jumper contra a Tabela 2 (pino a pino).", size=8.5)
    numbered(doc, "Medir cada resistor de 220 Ω: ⟨MEDIR: valor dos três resistores do kit; esperado 198–242 Ω (220 Ω ±10 %)⟩.", size=8.5)
    numbered(doc, "Medir o pull-up do DHT22: ⟨MEDIR: resistência D2–3V3 com o sensor ligado; esperado ≈10 kΩ⟩.", size=8.5)
    numbered(doc, "Com a placa energizada e sem o sketch, medir 3V3 e GND: ⟨MEDIR: tensão 3V3–GND; esperado 3,30 V ± 0,10 V⟩.", size=8.5)
    numbered(doc, "Só então conectar A4/A5; um curto em SDA/SCL derruba o barramento inteiro e gera i2c_error.", size=8.5)

    doc.add_page_break()

    # ------------------------------------------------------ 3. instalacao
    h1(doc, "3. Instalação e setup")

    para(doc, "Sequência executável do zero até o dashboard. Cada passo tem verificação explícita; "
              "não avançar sem ela. Os caminhos seguem o padrão do App Lab (App em ~/ArduinoApps/<nome>).", size=9)

    h2(doc, "3.1 Passo a passo")
    numbered(doc, "Copiar o app para a placa. No host, na raiz do repositório: "
                  "scp -r verdant_greenhouse arduino@<ip-da-placa>:~/ArduinoApps/  — ou, com o app já copiado, "
                  "rsync -av --delete ./ arduino@<ip>:~/ArduinoApps/verdant_greenhouse/. A raiz precisa conter "
                  "app.yaml, config.yaml, python/ e sketch/.", size=8.5)
    numbered(doc, "Conferir na placa: ls ~/ArduinoApps/verdant_greenhouse  → app.yaml, config.yaml, data/, docs/, "
                  "python/, services/, sketch/, tests/. Estrutura diferente = App Lab não reconhece o app.", size=8.5)
    numbered(doc, "Abrir no App Lab: File → Open App (ou Open folder) e selecionar ~/ArduinoApps/verdant_greenhouse. "
                  "O App Lab deve exibir o nome “Verdant Greenhouse”, o ícone 🌱 e o brick arduino:web_ui "
                  "(app.yaml).", size=8.5)
    numbered(doc, "Compilar e gravar o sketch: botão Compile/Upload no App Lab; equivalente por linha de comando: "
                  "arduino-app-cli app start ~/ArduinoApps/verdant_greenhouse. O perfil de build está em "
                  "sketch/sketch.yaml (platform arduino:zephyr; libs Arduino_RouterBridge 0.2.2 + "
                  "Arduino_RPClite 0.2.0, ArxContainer 0.7.0, ArxTypeTraits 0.3.2, DebugLog 0.8.4, MsgPack 0.4.2). "
                  "Verificação: console serial a 115200 mostra “[verdant] booting MCU side” e, em seguida, "
                  "“[verdant] AHT20=ok BMP280=ok”.", size=8.5)
    numbered(doc, "Baixar o modelo GGUF para ~/models (≈0,9 GB; o Q8_0 é o quantizado usado nas medições). "
                  "Na placa: mkdir -p ~/models && huggingface-cli download Qwen/Qwen3.5-0.8B-GGUF "
                  "Qwen3.5-0.8B-Q8_0.gguf --local-dir ~/models  (alternativa: curl -L -o "
                  "~/models/Qwen3.5-0.8B-Q8_0.gguf <url-do-arquivo>). Verificação: ls -lh ~/models → arquivo de "
                  "≈0,9 GB, e o nome precisa casar com llm.model e com -m em services/llama-server.service.", size=8.5)
    numbered(doc, "Instalar o llama.cpp: git clone https://github.com/ggml-org/llama.cpp ~/llama.cpp && "
                  "cmake -S ~/llama.cpp -B ~/llama.cpp/build -DGGML_NATIVE=ON -DLLAMA_CURL=OFF && "
                  "cmake --build ~/llama.cpp/build -j3 --target llama-server. O build leva dezenas de minutos no "
                  "Cortex-A53 (3 threads deixam 1 core livre). Verificação: ~/llama.cpp/build/bin/llama-server "
                  "--version imprime a versão.", size=8.5)
    numbered(doc, "Habilitar o serviço systemd: sudo cp services/llama-server.service "
                  "/etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now "
                  "llama-server && systemctl status llama-server --no-pager. O unit roda como usuário arduino, "
                  "com -c 2048 -t 3 -np 1 --reasoning off --reasoning-budget 0 e escuta só em 127.0.0.1:8080. "
                  "Verificação: status “active (running)” e journal sem “failed to load model”.", size=8.5)
    numbered(doc, "Verificar /health e uma inferência real: curl -fsS http://127.0.0.1:8080/health → "
                  "{\"status\":\"ok\"}; em seguida curl -s http://127.0.0.1:8080/v1/chat/completions -H "
                  "'Content-Type: application/json' -d '{\"model\":\"local\",\"messages\":"
                  "[{\"role\":\"user\",\"content\":\"diga ok\"}],\"max_tokens\":8}'. Se /health responder mas "
                  "a geração falhar, o problema é modelo/quantização, não rede.", size=8.5)
    numbered(doc, "Rodar o app: Run no App Lab, ou arduino-app-cli app start ~/ArduinoApps/verdant_greenhouse. "
                  "Verificação no log: “Verdant 1.0.0 starting (runtime=app-lab)” e “llama-server reachable in "
                  "<N> ms”. Se aparecer “llama-server NOT reachable”, o app sobe em modo fallback (correto por "
                  "projeto) e o dashboard fica disponível, mas sem decisões do SLM.", size=8.5)
    numbered(doc, "Acessar o dashboard no endereço exibido pelo App Lab (o brick arduino:web_ui escolhe a porta; "
                  "⟨MEDIR: URL/porta do dashboard, ler a linha “dashboard at …” no log de inicialização ou o cartão "
                  "do App Lab⟩). A página deve mostrar clima, atuadores, orçamento de irrigação e o histórico.", size=8.5)
    numbered(doc, "Rodar os testes (funcionam na placa e no laptop, sem hardware): "
                  "cd ~/ArduinoApps/verdant_greenhouse && python3 -m unittest discover -s tests -v. "
                  "Verificação: todos os testes passam e o resumo termina em “OK”.", size=8.5)

    h2(doc, "3.2 Bring-up em 6 etapas")
    para(doc, "Cada etapa isola uma camada. Não avançar enquanto a verificação não passar — o objetivo é "
              "descobrir em qual camada está o defeito, não consertar tudo de uma vez.", size=9)

    add_table(
        doc,
        ["Etapa", "O que fazer", "Verificação (passa se)", "Se falhar"],
        [
            ["1. Energia e boot do MCU",
             "Energizar por USB-C; abrir o monitor serial a 115200",
             "“booting MCU side”, “AHT20=ok BMP280=ok”; matriz desenha o glyph OK (0)",
             "Sem texto: porta/cabo só-carga ou sketch não gravado. Só “fail”: seguir para a etapa 2"],
            ["2. Barramento I2C",
             "i2cdetect -y 1 (bus 1 = header A4/A5; Qwiic aparece em outro bus)",
             "0x38 presente e 0x76 ou 0x77 presente; nenhum endereço inesperado",
             "0x38 ausente: 3V3/GND/SDA/SCL trocados, fios soltos ou módulo sem alimentação. "
             "Só 0x38: BMP280 em outro endereço/ausente → t_bmp e p_hpa nulos"],
            ["3. Leituras plausíveis",
             "curl -s localhost:<porta>/api/state (ou ler a telemetria no log)",
             "temp_c, rh_pct e pressure_hpa dentro de faixas físicas; |t_aht − t_bmp| ≤ 1,5 °C; "
             "p_hpa entre 900 e 1050 hPa em Itajubá; sensor_age_s < 3",
             "Valores congelados: Bridge parado (etapa 6). Valores absurdos: calibração/endereço. "
             "Divergência > 1,5 °C gera sensor_drift; > 4,5 °C gera sensor_disagreement (bloqueia irrigação)"],
            ["4. Atuadores (LEDs e matriz)",
             "GET /api/irrigate/1 (bomba), provocar calor para a ventoinha; observar D5/D6/D9 e a matriz",
             "LED verde acende pelo tempo do pulso; âmbar responde a fan_pct; matriz muda de glyph "
             "(DRY/HOT/HUMID) e anima em “thinking” durante a chamada ao SLM",
             "LED não acende: polaridade invertida, resistor aberto ou duty 0. Matriz travada: "
             "matrix.begin() executado antes de Bridge.begin()"],
            ["5. Botão e modo local",
             "Toque curto (<1,5 s) e depois pressão longa (≥1,5 s)",
             "Toque curto: evento advice_request no MPU e decisão antecipada (≥5 s desde a última). "
             "Longo: “mode_change” e “[verdant] LOCAL mode”; modo local ignora comandos do MPU",
             "Sem evento: botão em pino errado, sem GND, ou pull-up ausente. Eventos repetidos: debounce "
             "insuficiente (ruído no fio)"],
            ["6. Bridge e ciclo completo",
             "Observar o log do app e curl -s localhost:<porta>/api/state",
             "counters.telemetry cresce ~0,5/s; sensor_age_s < 3; decisions cresce a cada 20–60 s; "
             "last_decision.source alterna entre llm e fallback quando o servidor cai",
             "counters.telemetry = 0: Bridge.provide(\"telemetry\") não registrado ou nome divergente. "
             "Decisões sem efeito nos LEDs: ver Apêndice B, item 1 (formato do apply_command)"],
        ],
        widths=[2.7, 4.1, 6.6, 5.4],
        size=7.3,
    )
    caption(doc, "Tabela 3 — Bring-up em 6 etapas, com critério de aprovação e diagnóstico da falha.")

    h2(doc, "3.3 Comandos de diagnóstico")
    add_code(doc, r"""# Barramento I2C (header A4/A5 = bus 1)
i2cdetect -y 1                      # esperado: 0x38 e 0x76/0x77
i2cget -y 1 0x38 0x00               # status do AHT20 (bit 0x08 = calibrado)

# Servidor de inferencia
curl -fsS http://127.0.0.1:8080/health
curl -s  http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
     -d '{"model":"local","messages":[{"role":"user","content":"ok"}],"max_tokens":8}'
journalctl -u llama-server -f --no-pager      # erros de carregamento do modelo
systemctl status llama-server --no-pager
ss -ltnp | grep 8080                          # deve escutar em 127.0.0.1:8080

# App e Bridge
arduino-app-cli app logs ~/ArduinoApps/verdant_greenhouse --follow
curl -s localhost:<porta>/api/state | python3 -m json.tool | head -40
curl -s localhost:<porta>/api/diagnostics | python3 -m json.tool | head -60

# Recursos da placa (modelo de 0,9 GB + Debian + app)
free -h ; uptime ; ps -o pid,rss,comm -C llama-server

# Testes fora da placa
cd ~/ArduinoApps/verdant_greenhouse && python3 -m unittest discover -s tests -v""", size=7.2)
    caption(doc, "Listagem 2 — Comandos de diagnóstico usados no bring-up e na demonstração.")

    doc.add_page_break()

    # ------------------------------------------------------------ 4. API
    h1(doc, "4. Documentação de API e funções")

    para(doc, "O contrato tem quatro superfícies: Bridge RPC nos dois sentidos, rotas HTTP do dashboard, "
              "ferramentas expostas ao SLM e o contrato de validação do JSON de decisão. Nomes, unidades e "
              "faixas abaixo vêm do código, não de intenção de projeto.", size=9)

    h2(doc, "4.1 MCU → MPU: notify(\"telemetry\", <string JSON>)")
    para(doc, "Uma linha JSON compacta, publicada a cada 2 s (mínimo de 1,5 s entre publicações; buffer de 420 bytes). "
              "Campos ausentes não ocorrem: o que não foi medido é null. O MPU recebe em controller.on_telemetry, "
              "que testa primeiro a chave event — se existir, a mensagem é evento, não telemetria.", size=9)

    add_table(
        doc,
        ["Campo", "Tipo", "Unidade", "Faixa / valores", "Quando é null", "Origem no firmware"],
        [
            ["fw", "string", "—", "\"MAJOR.MINOR\" → hoje \"1.0\"", "nunca",
             "FW_VERSION_MAJOR/MINOR"],
            ["mode", "string", "—", "\"auto\" | \"local\"", "nunca", "localMode (pressão longa ≥1,5 s)"],
            ["t_aht", "float", "°C", "−40 … +85, 2 casas", "leitura/CRC do AHT20 falhou", "ahtRead()"],
            ["rh_aht", "float", "%RH", "0 … 100, 1 casa", "idem", "ahtRead()"],
            ["t_bmp", "float", "°C", "−40 … +85, 2 casas", "BMP280 ausente/erro de barramento", "bmpReadValues()"],
            ["p_hpa", "float", "hPa", "300 … 1100, 1 casa (fora disso → null)", "fora de faixa ou erro", "bmpReadValues()"],
            ["t_dht", "float", "°C", "−40 … +80, 2 casas", "sempre, enquanto ENABLE_DHT22 = 0", "dhtRead()"],
            ["rh_dht", "float", "%RH", "0 … 100, 1 casa", "sempre, enquanto ENABLE_DHT22 = 0", "dhtRead()"],
            ["buttons", "uint8", "contagem", "0 … 255 (retorna a 0)", "nunca",
             "pollButton(), toque curto 40 ms–1,5 s"],
            ["pump", "0 | 1", "—", "1 enquanto a janela do pulso está ativa", "nunca",
             "act.pump && pumpUntilMs > millis()"],
            ["fan", "uint8", "% PWM", "0 … 100 (0 = desligada)", "nunca", "act.fan ? act.fanPct : 0"],
            ["light", "uint8", "% PWM", "0 … 100 (0 = desligada)", "nunca", "act.light ? act.lightPct : 0"],
            ["glyph", "uint8", "—", "0 … 7 (Tabela 6)", "nunca", "act.glyph"],
            ["fault", "string", "—", "\"\" | \"i2c_error\" | \"aht20_offline\"", "nunca (string vazia = ok)",
             "faultCode, buffer de 20 bytes"],
            ["uptime", "uint32", "s", "0 … 2³²−1", "nunca", "millis()/1000"],
        ],
        widths=[2.0, 1.5, 1.5, 4.6, 3.6, 5.6],
        size=7.3,
    )
    caption(doc, "Tabela 4 — Schema da telemetria. Exemplo real de linha publicada pelo firmware:")
    add_code(doc, '{"fw":"1.0","mode":"auto","t_aht":24.31,"rh_aht":61.4,"t_bmp":24.02,"p_hpa":917.6,'
                  '"t_dht":null,"rh_dht":null,"buttons":3,"pump":0,"fan":0,"light":80,"glyph":0,'
                  '"fault":"","uptime":412}', size=7.0)

    para(doc, "Eventos — mesma função notify, mesmo canal, discriminados pela chave event:", size=9, bold=True, space_after=1)
    add_table(
        doc,
        ["Evento", "Payload exato", "Quando o MCU envia", "Efeito no MPU"],
        [
            ["boot", "{\"event\":\"boot\"}", "no fim de setup(), após Bridge.provide()", "limpa observação e último comando (estado inicial)"],
            ["advice_request", "{\"event\":\"advice_request\"}", "toque curto no botão (40 ms–1,5 s)",
             "marca _manual_request → decisão em ≤5 s, trigger = \"button\"/\"manual\""],
            ["mode_change", "{\"event\":\"mode_change\",\"mode\":\"local\"|\"auto\"}", "pressão longa ≥1,5 s",
             "o modo do painel passa a ser o do MCU (autoritativo nos dois lados)"],
        ],
        widths=[2.4, 6.4, 4.6, 5.2],
        size=7.5,
    )
    caption(doc, "Tabela 5 — Eventos MCU→MPU. Note que não há evento de erro: falha de sensor viaja no campo fault.")

    h2(doc, "4.2 MPU → MCU: call(\"apply_command\", <payload>) e call(\"thinking\", 0|1)")
    para(doc, "O comando é montado em ActuatorCommand.to_wire() e enviado por BridgeLink.flush() na thread do loop "
              "do App. A ordem dos campos é fixa e o firmware satura tudo o que recebe.", size=9)

    add_table(
        doc,
        ["Campo", "Tipo", "Faixa aceita pelo MCU", "Semântica"],
        [
            ["po", "0 | 1", "0/1 (valor negativo ou ausente = comando rejeitado)", "pump_on: liga a bomba; po=1 agenda um pulso de pm minutos"],
            ["pm", "int", "1 … 15 (valores >15 são truncados em 15)", "duração do pulso em minutos; ignorado se po=0"],
            ["fo", "0 | 1", "0/1", "fan_on: ventoinha ligada"],
            ["fp", "int", "0 … 100 (satura em 100)", "fan_pct: duty PWM de D6; ignorado se fo=0"],
            ["lo", "0 | 1", "0/1", "light_on: luz de cultivo ligada"],
            ["lp", "int", "0 … 100 (satura em 100)", "light_pct: duty PWM de D9; ignorado se lo=0"],
            ["gl", "int", "0 … 7 (fora disso → 0 = OK)", "glyph a desenhar na matriz (Tabela 6)"],
            ["src", "string", "não lido pelo firmware", "origem da decisão (llm | fallback | manual | safety); hoje trafega mas é ignorado pelo parser"],
        ],
        widths=[1.3, 1.6, 6.4, 9.3],
        size=7.5,
    )
    caption(doc, "Tabela 6 — Campos de apply_command. Payload real produzido por to_wire()/to_json():")
    add_code(doc, '{"po":1,"pm":5,"fo":0,"fp":0,"lo":1,"lp":80,"gl":1,"src":"llm"}', size=7.0)

    para(doc, "thinking(active): o MPU envia 1 antes de chamar o modelo e 0 logo depois (no finally). "
              "Com 1 o MCU entra em animação de varredura na matriz (quadro novo a cada 60 ms, coluna 0→12) e "
              "ignora trocas de glyph; com 0 redesenha o glyph corrente. Não altera atuadores.", size=9)
    para(doc, "Entrega: comandos passam por uma fila de 64 posições; se encher, o comando é descartado "
              "(BridgeLink.dropped) em vez de bloquear o loop de controle. Falha de Bridge não derruba o app.", size=9)

    h2(doc, "4.3 Rotas HTTP do dashboard (python/web.py)")
    para(doc, "Onze rotas, todas GET, registradas em ui.expose_api() do brick arduino:web_ui. Qualquer exceção "
              "é convertida em {\"ok\": false, \"error\": \"...\"} com HTTP 200 — o painel nunca recebe stack trace. "
              "Respostas já são dicionários: o envelope {\"ok\": true, \"result\": ...} só aparece se o handler "
              "devolver algo que não seja dict.", size=9)

    add_table(
        doc,
        ["Rota", "Parâmetro", "Devolve (chaves principais)"],
        [
            ["GET /api/state", "—", "snapshot completo: mode, mpu_mode, mcu_mode, uptime_s, sensor_age_s, sensor_stale, climate, assessment, plant, actuators, last_decision, model, budget, history, ramp, counters, latency, storage, vision"],
            ["GET /api/history", "—", "ok, points[] (240 amostras: t, temp, rh, vpd, p), decisions[] (8 últimas)"],
            ["GET /api/diagnostics", "—", "snapshot, host, inference, rag, vision, config, decisions[], server"],
            ["GET /api/health", "—", "ok, model, sensor_stale, server (resultado de llama-server /health)"],
            ["GET /api/plants", "—", "ok, active, plants[] (key, label, vpd[2], temp[2], rh[2])"],
            ["GET /api/knowledge", "—", "ok, enabled, backend, chunks, sources[]"],
            ["GET /api/advice", "—", "{ok, queued: true, hint} — enfileira decisão imediata"],
            ["GET /api/look", "—", "{available, description, reason, latency_ms, image_bytes, model} — visão opcional (vision.enabled)"],
            ["GET /api/ask/{question}", "texto livre (URL-encoded)", "answer, tool_calls[], sources[], metrics (ou busy:true se o SLM estiver ocupado)"],
            ["GET /api/irrigate/{minutes}", "número 1–15 (float aceito, truncado)", "{ok, accepted, minutes, budget_remaining_before_min, reason}"],
            ["GET /api/mode/{mode}", "\"auto\" | \"local\"", "{ok, mode} ou erro se o modo for inválido"],
            ["GET /api/plant/{name}", "\"tomato\" | \"basil\" | \"lettuce\"", "{ok, plant, profile{...}}"],
        ],
        widths=[4.6, 4.6, 9.4],
        size=7.5,
    )
    caption(doc, "Tabela 7 — As 12 rotas do dashboard. Exemplos de resposta (valores ilustrativos, truncados com …):")

    para(
        doc,
        "Nota sobre /api/look: a inspeção visual é uma extensão opcional e fica desligada por padrão "
        "(vision.enabled: false). Ela exige um segundo GGUF com projetor multimodal (mmproj) e uma segunda "
        "instância do llama-server, porque um servidor atende a um modelo por vez. No UNO Q de 4 GB isso "
        "disputa memória com o modelo de controle, então o laço de controle nunca chama esse caminho: apenas "
        "o botão do dashboard. Sem câmera ou sem o servidor de visão, a rota devolve available=false com o "
        "motivo e o restante do sistema segue operando.",
        size=9,
    )

    add_code(doc, r"""GET /api/state
{"ok":true,"mode":"auto","mpu_mode":"auto","mcu_mode":"auto","uptime_s":1843.0,"sensor_age_s":0.4,
 "sensor_stale":false,
 "climate":{"temp_c":24.17,"rh_pct":61.4,"pressure_hpa":917.6,"vpd_kpa":1.24,"dew_point_c":16.03,
            "abs_humidity_gm3":13.36,"heat_index_c":24.17,"temp_spread_c":0.29,"pressure_trend":"steady",
            "pressure_delta_hpa":0.2,
            "issues":[],"sources":{"temp":"aht20+bmp280 mean","humidity":"aht20"}},
 "assessment":{"plant":"Tomate","targets":{"temp_c":[18.0,27.0],"rh_pct":[60.0,75.0],"vpd_kpa":[0.5,1.2]},
               "status":{"temp":"ok","humidity":"ok","vpd":"borderline_high"},
               "deviation":{"temp":0.0,"rh":0.0,"vpd":0.057},"stress_score":0.034,"severity":"ok"},
 "plant":{"key":"tomato","label":"Tomate","targets":{...}},
 "actuators":{"pump_on":false,"pump_minutes":0,"fan_on":false,"fan_pct":0,"light_on":true,
              "light_pct":80,"glyph":0,"source":"fallback","reason":"all values inside target bands",
              "diagnosis":"optimal","severity":"ok","confidence":0.0},
 "last_decision":{"at":"2026-12-08T14:32:07-03:00","trigger":"periodic","source":"fallback",
                  "diagnosis":"optimal","severity":"ok"},
 "model":{"calls":31,"breaker":{"failures":0,"open":false,"retry_in_s":0.0},"healthy":true},
 "budget":{"remaining_min":20.0,"max_min_per_hour":20.0},
 "history":[{"t":1765215127.4,"temp":24.17,"rh":61.4,"vpd":1.24,"p":917.6}, ...],
 "ramp":{"dT":0.2,"dRH":-1.0,"dVPD":0.03,"label":""},
 "counters":{"telemetry":612,"decisions":31,"llm_decisions":0,"fallback_decisions":31,"invalid_outputs":0,
             "repairs":0,"llm_errors":0,"questions":2,"irrigation_requests":1},
 "latency":{"model":{"n":31,"mean_ms":48.2,"p95_ms":71.0},"chat":{...},"end_to_end":{...}},
 "storage":{"telemetry_rows":612,"telemetry_kb":71.3,"decisions_kb":18.9,"metrics_kb":4.1}}

GET /api/health
{"ok":true,"model":"Qwen3.5-0.8B-Q8_0.gguf","sensor_stale":false,
 "server":{"ok":true,"status":"ok","latency_ms":3.8,"slots":1}}

GET /api/plants
{"ok":true,"active":"tomato","plants":[
  {"key":"tomato","label":"Tomate","vpd":[0.5,1.2],"temp":[18.0,27.0],"rh":[60.0,75.0]},
  {"key":"basil","label":"Manjericao","vpd":[0.4,0.9],"temp":[20.0,28.0],"rh":[55.0,70.0]},
  {"key":"lettuce","label":"Alface","vpd":[0.3,0.8],"temp":[15.0,22.0],"rh":[60.0,80.0]}]}

GET /api/irrigate/3
{"ok":true,"accepted":true,"minutes":3,"budget_remaining_before_min":17.0,
 "reason":"manual irrigation request (3 min)"}

GET /api/mode/local          GET /api/plant/lettuce       GET /api/knowledge
{"ok":true,"mode":"local"}   {"ok":true,"plant":"lettuce", {"ok":true,"enabled":true,
                              "profile":{"key":"lettuce",    "backend":"bm25","chunks":42,
                              "label":"Alface",...}}        "sources":["alface.md (9 chunks)",
                                                             "fisiologia_vpd.md (11 chunks)",...]}

GET /api/advice
{"ok":true,"queued":true,"hint":"the next loop iteration will consult the model"}

GET /api/ask/devo%20irrigar%3F
{"answer":"O VPD está em 1,24 kPa, no limite alto do tomate; irrigue 3 min e reavalie em 20 min.",
 "tool_calls":["get_climate"],"sources":[{"source":"irrigacao_e_doencas.md","text":"...","score":4.1}],
 "metrics":{"latency_ms":14820.0,"prompt_tokens":588,"completion_tokens":96,"predicted_tok_per_s":5.6}}

Erro (qualquer rota):
{"ok":false,"error":"ValueError: minutes must be a number"}""", size=6.5)
    caption(doc, "Listagem 3 — Exemplos de resposta das rotas. /api/history devolve points[] e decisions[]; "
                 "/api/diagnostics empacota snapshot + host + inference + rag + config + decisions + server.")

    h2(doc, "4.4 Ferramentas expostas ao SLM (python/tools.py)")
    para(doc, "Usadas apenas no chat (não no laço de controle, por latência). O modelo recebe as definições no "
              "campo tools e pode chamar até 2 rodadas; cada resultado vai de volta como mensagem role=tool em "
              "JSON compacto. Falha de ferramenta vira resultado {\"error\": ...}, nunca exceção.", size=9)

    add_table(
        doc,
        ["Ferramenta", "Descrição (a que o modelo vê)", "Parâmetros", "Devolve"],
        [
            ["get_climate", "Leituras atuais da estufa: temperatura, umidade relativa, VPD, pressão, ponto de orvalho e saúde dos sensores",
             "nenhum", "temp_c, rh_pct, vpd_kpa, pressure_hpa, pressure_trend, dew_point_c, severity, status, issues[] (só códigos), sensor_age_s"],
            ["get_plant_profile", "Faixas-alvo de VPD, temperatura e umidade para uma cultura",
             "plant: string enum tomato|basil|lettuce (obrigatório)",
             "plant, label, vpd_kpa[2], temp_c[2], rh_pct[2]; {\"error\": \"unknown plant ...\"} se inválida"],
            ["get_care_notes", "Busca nas fichas de cuidado locais (RAG) orientação sobre um tema",
             "query: string (obrigatório)", "query, notes[] (até 2: source, text truncado em 240 caracteres)"],
            ["get_history", "Tendência dos últimos ~10 minutos (rampa de temperatura e umidade)",
             "nenhum", "window_minutes=10, temperature_delta_c, humidity_delta_pct, vpd_delta_kpa"],
            ["request_irrigation", "Pede um pulso curto de irrigação; sujeito ao orçamento horário e às regras de segurança, pode ser recusado",
             "minutes: integer 1–15 (obrigatório)", "mesmo retorno de control.request_irrigation: accepted, minutes, budget_remaining_before_min, reason"],
        ],
        widths=[3.0, 5.4, 3.9, 6.3],
        size=7.4,
    )
    caption(doc, "Tabela 8 — Ferramentas de function calling. Nenhuma ferramenta escreve em arquivo ou altera configuração.")

    h2(doc, "4.5 Contrato do JSON de decisão")
    para(doc, "O SLM responde com um objeto JSON plano (schema em python/prompts.py, response_format json_schema; "
              "se o build do llama.cpp recusar o schema com 4xx, a chamada é repetida em json_object e a garantia "
              "passa a ser só a validação). extract_json() tolera cerca markdown e prosa ao redor. "
              "validate_decision() devolve (comando, erros) e nunca lança.", size=9)

    add_table(
        doc,
        ["Campo", "Tipo aceito", "Faixa / enum", "O que causa reparo"],
        [
            ["diagnosis", "string", "optimal | dry_air | too_hot | too_cold | too_humid | pressure_drop | sensor_fault",
             "valor fora do enum (cai para optimal)"],
            ["severity", "string", "ok | watch | alert", "valor fora do enum (cai para ok)"],
            ["pump_on", "bool (aceita 0/1, \"true\"/\"false\"/\"yes\"/\"no\")", "—", "tipo não coercível"],
            ["pump_minutes", "int (arredonda float)", "0 … max_on_minutes (15)", "fora da faixa (satura)"],
            ["fan_on", "bool", "—", "tipo não coercível"],
            ["fan_pct", "int", "0 … 100", "fora da faixa"],
            ["light_on", "bool", "—", "tipo não coercível"],
            ["light_pct", "int", "0 … 100", "fora da faixa"],
            ["advice", "string não vazia", "até 200 caracteres (truncado)", "vazio, ausente ou não-string"],
            ["confidence", "number", "0.0 … 1.0", "não numérico ou fora da faixa"],
        ],
        widths=[2.6, 4.6, 5.0, 6.2],
        size=7.6,
    )
    caption(doc, "Tabela 9 — Campos, tipos e faixas do JSON de decisão.")

    para(doc, "Regras cruzadas (cada violação também gera reparo):", size=9, bold=True, space_after=1)
    bullet(doc, "pump_on = true exige pump_minutes ≥ 1 (senão assume min_on_minutes = 1).", size=8.5)
    bullet(doc, "pump_on = false exige pump_minutes = 0 (senão zera).", size=8.5)
    bullet(doc, "fan_on = true exige fan_pct ≥ 20 (senão eleva a 20); fan_on = false exige fan_pct = 0.", size=8.5)
    bullet(doc, "light_on = true exige light_pct ≥ 10 (senão eleva a 10); light_on = false exige light_pct = 0.", size=8.5)
    bullet(doc, "diagnosis = sensor_fault proíbe irrigação (pump_on é forçado a false).", size=8.5)

    para(doc, "Fluxo de reparo: primeira resposta inválida → conta invalid_outputs, monta build_repair_messages() com a "
              "lista de erros literal → segunda chamada com max_tokens 260 → se ainda inválida, conta repairs e cai "
              "na política determinística (ThresholdPolicy), com outcome.errors preenchido. Existe exatamente um "
              "reparo; não há terceira tentativa. Depois da validação, sanitize() roda sobre comandos do LLM e do "
              "fallback, e é ele que aplica orçamento de irrigação, fotoperíodo e override térmico.", size=9)

    h2(doc, "4.6 Glifos da matriz (8×13)")
    add_table(
        doc,
        ["gl", "Nome interno", "Significado", "Quem seleciona"],
        [
            ["0", "optimal / GLYPH_OK", "check — clima dentro das faixas", "LLM ou fallback"],
            ["1", "dry_air / GLYPH_DRY", "sol — ar seco (RH baixo ou VPD alto)", "LLM, fallback ou política local do MCU"],
            ["2", "too_hot / GLYPH_HOT", "chama — calor (também no override de 34 °C)", "LLM, fallback, sanitize ou MCU"],
            ["3", "too_cold / GLYPH_COLD", "floco — frio abaixo de 12 °C", "LLM, fallback ou MCU"],
            ["4", "too_humid / GLYPH_HUMID", "gota — umidade acima de 85 %", "LLM, fallback ou MCU"],
            ["5", "pressure_drop / GLYPH_STORM", "nuvem com raio — pressão caindo", "LLM ou fallback"],
            ["6", "sensor_fault / GLYPH_SENSOR_FAULT", "X — falha de sensor (irrigação inibida)", "LLM, fallback ou MCU"],
            ["7", "GLYPH_THINKING", "animação de varredura durante a inferência", "call(\"thinking\", 1); nunca persistido"],
        ],
        widths=[1.0, 4.4, 6.6, 6.4],
        size=7.6,
    )
    caption(doc, "Tabela 10 — Glifos. A ordem é idêntica em sketch.ino (enum Glyph) e python/policy.py (GLYPH_*).")

    doc.add_page_break()

    # ------------------------------------------------------ 5. config
    h1(doc, "5. Parâmetros de configuração (config.yaml)")

    para(doc, "O arquivo é lido por um loader próprio (utils.load_config) que aceita apenas o subconjunto YAML "
              "usado aqui: mapas por indentação de 2 espaços, listas de escalares, comentários, strings com ou sem "
              "aspas, ints, floats, booleanos e null. Não há dependência de PyYAML — por isso o app sobe mesmo sem "
              "rede. Chaves desconhecidas são ignoradas silenciosamente: erro de digitação não gera aviso, apenas "
              "volta ao default do código.", size=9)

    add_table(
        doc,
        ["Chave", "Tipo", "Padrão no arquivo", "Faixa recomendada", "Efeito"],
        [
            ["app.name", "str", "Verdant", "—", "nome exibido no log de inicialização"],
            ["app.version", "str", "1.0.0", "semver", "carimbado no log; não vai para o MCU (fw é do firmware)"],
            ["app.log_level", "str", "INFO", "DEBUG | INFO | WARNING | ERROR", "verbosidade do logging"],
            ["app.timezone", "str", "America/Sao_Paulo", "zona IANA", "referência de fuso para relatórios/fotoperíodo"],
            ["llm.base_url", "str", "http://127.0.0.1:8080", "127.0.0.1:8080", "endereço do llama-server; mudar exige editar o unit também"],
            ["llm.model", "str", "Qwen3.5-0.8B-Q8_0.gguf", "nome do arquivo em ~/models", "campo model das requisições; precisa casar com -m do serviço"],
            ["llm.request_timeout_s", "float", "90", "60 … 120", "timeout por requisição HTTP de inferência"],
            ["llm.max_retries", "int", "1", "0 … 2", "tentativas extras em erro transitório (5xx/429)"],
            ["llm.temperature", "float", "0.15", "0.0 … 0.3", "quanto menor, mais determinístico o JSON"],
            ["llm.top_p", "float", "0.9", "0.8 … 0.95", "nucleus sampling"],
            ["llm.max_tokens_decision", "int", "220", "160 … 260", "teto de geração da decisão"],
            ["llm.max_tokens_chat", "int", "260", "200 … 400", "teto de geração no chat"],
            ["llm.context_window", "int", "2048", "2048 … 4096", "documental; precisa casar com -c do llama-server"],
            ["llm.reasoning", "bool", "false", "false", "documental: desliga o thinking (--reasoning off)"],
            ["llm.circuit_breaker.failures", "int", "3", "2 … 5", "falhas consecutivas para abrir o breaker"],
            ["llm.circuit_breaker.cooldown_s", "float", "60", "30 … 120", "tempo em aberto antes de tentar de novo"],
            ["control.sample_period_s", "float", "2", "1 … 2", "período de amostragem esperado (o firmware fixa 2000 ms)"],
            ["control.decision_period_s", "float", "60", "30 … 120", "cadência proativa de consulta ao SLM"],
            ["control.min_decision_interval_s", "float", "20", "15 … 60", "piso rígido entre duas chamadas ao modelo"],
            ["control.notify_mcu_ttl_s", "float", "30", "30 (fixo)", "documental: o TTL real é COMMAND_TTL_MS = 30000 no firmware"],
            ["control.active_plant", "str", "tomato", "tomato | basil | lettuce", "cultura inicial usada nas faixas-alvo"],
            ["control.guard.temp_disagreement_c", "float", "1.5", "1.0 … 2.0", "tolerância AHT20 × BMP280; 3× = crítico"],
            ["control.guard.rh_disagreement_pct", "float", "8.0", "5 … 10", "tolerância de umidade AHT20 × DHT22; 2× = crítico"],
            ["control.guard.stale_sensor_s", "float", "15", "10 … 30", "idade a partir da qual a telemetria é considerada velha"],
            ["actuators.pump.pin", "str", "D5", "D5", "informativo; o firmware fixa PIN_LED_PUMP 5"],
            ["actuators.pump.colour", "str", "green", "green", "informativo (documentação do LED)"],
            ["actuators.pump.max_minutes_per_hour", "float", "20", "10 … 30", "orçamento rolante de irrigação por hora"],
            ["actuators.pump.min_on_minutes", "int", "1", "1 … 3", "pulso mínimo quando o modelo manda 0 com pump_on"],
            ["actuators.pump.max_on_minutes", "int", "15", "5 … 15", "duração máxima de um pulso (validação e sanitize)"],
            ["actuators.fan.pin / colour", "str", "D6 / amber", "—", "informativo; firmware fixa PIN_LED_FAN 6"],
            ["actuators.fan.max_pct", "int", "100", "50 … 100", "teto de duty da ventoinha (usado no override térmico)"],
            ["actuators.light.pin / colour", "str", "D9 / blue", "—", "informativo; firmware fixa PIN_LED_LIGHT 9"],
            ["actuators.light.photoperiod_start_h", "int", "6", "0 … 23", "início da janela em que a luz pode ficar acesa"],
            ["actuators.light.photoperiod_end_h", "int", "22", "1 … 24", "fim da janela; fora dela sanitize zera light_pct (exceto manual)"],
            ["safety.pump_rh_below", "float", "35.0", "30 … 45", "limiar de RH seco para irrigar (fallback e MCU)"],
            ["safety.pump_vpd_above", "float", "1.6", "1.2 … 2.0", "limiar de VPD seco para irrigar"],
            ["safety.fan_temp_above", "float", "30.0", "28 … 32", "temperatura para ligar a ventoinha"],
            ["safety.heat_alert_c", "float", "34.0", "32 … 36", "override: ventoinha em max_pct e glyph HOT"],
            ["safety.humidity_alert_pct", "float", "85.0", "80 … 90", "umidade acima da qual a ventoinha liga a 70 %"],
            ["safety.cold_alert_c", "float", "12.0", "8 … 15", "temperatura de alerta de frio (glyph COLD)"],
            ["safety.confirm_samples", "int", "3", "3 … 5", "amostras consecutivas para armar uma regra (histerese); LOCAL_CONFIRM=3 no MCU"],
            ["plants.<key>.label", "str", "Tomate/Manjericao/Alface", "—", "nome exibido no painel"],
            ["plants.<key>.vpd_min / vpd_max", "float", "tomate 0.5/1.2; basílico 0.4/0.9; alface 0.3/0.8", "0.2 … 1.6", "faixa-alvo de VPD (peso 0,6 no stress_score)"],
            ["plants.<key>.temp_min / temp_max", "float", "tomate 18/27; basílico 20/28; alface 15/22", "10 … 32", "faixa-alvo de temperatura (peso 0,25)"],
            ["plants.<key>.rh_min / rh_max", "float", "tomate 60/75; basílico 55/70; alface 60/80", "40 … 90", "faixa-alvo de umidade (peso 0,15)"],
            ["rag.knowledge_dir", "str", "data/knowledge", "diretório existente", "fichas .md/.txt indexadas para o chat"],
            ["rag.top_k", "int", "3", "2 … 5", "trechos recuperados por consulta"],
            ["rag.min_score", "float", "1.0", "0.5 … 3.0", "corte de relevância do BM25"],
            ["rag.chunk_chars", "int", "700", "400 … 1000", "tamanho do bloco de markdown"],
            ["rag.enabled", "bool", "true", "true | false", "desliga o RAG (chat só com sensores + ferramentas)"],
            ["storage.data_dir", "str", "data", "caminho gravável", "diretório base de persistência"],
            ["storage.telemetry_csv", "str", "data/telemetry.csv", "—", "CSV append-only de telemetria (19 colunas)"],
            ["storage.decisions_jsonl", "str", "data/decisions.jsonl", "—", "uma decisão por linha, com erros e métricas"],
            ["storage.metrics_jsonl", "str", "data/metrics.jsonl", "—", "métricas de host/inferência a cada 30 s"],
            ["storage.max_telemetry_rows", "int", "20000", "5000 … 100000", "acima disso o CSV é rotacionado para telemetry.csv.1"],
            ["web.refresh_ms", "int", "2000", "1000 … 5000", "período de polling do dashboard"],
            ["web.history_points", "int", "240", "120 … 600", "pontos mantidos no histórico em memória"],
        ],
        widths=[5.4, 1.5, 4.4, 2.9, 5.0],
        size=6.9,
    )
    caption(doc, "Tabela 11 — Todas as chaves de config.yaml. Onde o código lê um caminho não presente no arquivo, "
                 "vale o default do código (registrado no Apêndice B).")

    doc.add_page_break()

    # ------------------------------------------------------ 6. seguranca
    h1(doc, "6. Limites e avisos de segurança")

    para(doc, "A tese de segurança do Verdant é simples: o modelo propõe, o código dispõe. Nenhuma decisão do SLM "
              "chega ao atuador sem passar por sanitize(); nenhuma decisão do MPU sobrevive a 30 s sem renovação; e "
              "o MCU tem sua própria política copiada em C++ para o caso de o MPU morrer.", size=9)

    h2(doc, "6.1 Limites de atuação")
    add_table(
        doc,
        ["Limite", "Valor", "Onde é aplicado", "Comportamento ao violar"],
        [
            ["Orçamento de irrigação", "20 min por hora (janela rolante de 3600 s)", "PumpBudget + sanitize()",
             "pump_on = false, pump_minutes = 0, motivo “hourly irrigation budget exhausted”"],
            ["Duração de um pulso", "1 … 15 min", "validate_decision, sanitize, applyCommand (MCU)",
             "satura em 15 min; 0 com pump_on vira min_on_minutes"],
            ["Irrigação sob falha de sensor", "proibida", "sanitize (issue critical) e MCU (fault ≠ \"\")",
             "pump_on = false com motivo “irrigation inhibited: sensor fault”"],
            ["Ventoinha", "20 … 100 % quando ligada; 100 % em ≥34 °C", "sanitize + safety override",
             "satura a faixa e força 100 %; glyph vira HOT e source vira \"safety\""],
            ["Luz de cultivo", "somente 6 h–22 h, 10 … 100 %", "sanitize (exceto source = manual)",
             "fora do fotoperíodo: light_on = false, motivo “outside photoperiod”"],
            ["Glyph", "0 … 7", "sanitize e applyCommand", "satura; 7 (thinking) nunca é persistido"],
            ["TTL de comando remoto", "30 s (COMMAND_TTL_MS)", "loop() do MCU",
             "sem comando fresco, a política local reassume o controle"],
            ["Cadência de decisão", "mínimo 20 s, normal 60 s", "control._should_decide",
             "chamadas extra só em alerta, botão ou mudança de estado (ΔT ≥ 1,5 °C ou ΔRH ≥ 5 % em 10 min)"],
        ],
        widths=[3.8, 4.6, 4.8, 6.0],
        size=7.4,
    )
    caption(doc, "Tabela 12 — Limites de atuação e o que acontece ao ultrapassá-los.")

    h2(doc, "6.2 TTL de 30 s e modo local")
    bullet(doc, "O MPU só tem autoridade enquanto envia comandos: se ficar 30 s sem enviar, o MCU executa localPolicy() "
                "a cada amostra (2 s). Isso cobre travamento do Python, queda do Wi-Fi interno, OOM e reinício do MPU.", size=8.7)
    bullet(doc, "O modo local é acionado por pressão longa (≥1,5 s) no botão D4. O MCU publica mode_change, ignora "
                "apply_command e para de renovar a autoridade remota. Nova pressão longa devolve o modo auto.", size=8.7)
    bullet(doc, "GET /api/mode/local desliga a autoridade do MPU pelo painel: o MPU para de decidir, o TTL de 30 s "
                "expira e o MCU assume. O painel reflete o estado em mode/mpu_mode/mcu_mode.", size=8.7)
    bullet(doc, "O botão não é um atalho de irrigação: toque curto só pede uma decisão (advice_request). Não existe "
                "caminho humano para furar o orçamento de irrigação — nem pelo botão, nem pelo dashboard, nem pelo chat.", size=8.7)

    h2(doc, "6.3 Inibição sob falha de sensor")
    bullet(doc, "Dois chips medem temperatura no mesmo módulo. Se |t_aht − t_bmp| > 1,5 °C → sensor_drift (warning); "
                "> 4,5 °C (3× a tolerância) → sensor_disagreement (critical) e a irrigação é inibida.", size=8.7)
    bullet(doc, "Sem nenhuma temperatura (ambos null) → no_temperature (critical): atuadores mantidos e alerta no painel.", size=8.7)
    bullet(doc, "Umidade ausente nos dois sensores → missing_humidity (warning); sem RH não há VPD, então o "
                "diagnóstico cai para o que a temperatura permitir (tipicamente dry_air fica indisponível).", size=8.7)
    bullet(doc, "Falha de I2C no MCU: fault = i2c_error (ambos) ou aht20_offline (só o AHT20); o MCU troca o glyph para "
                "SENSOR_FAULT e não irriga. O MPU detecta o efeito pelos campos null.", size=8.7)

    h2(doc, "6.4 Limites elétricos")
    add_table(
        doc,
        ["Item", "Limite / regra", "Por quê"],
        [
            ["Nível lógico do MCU", "3,3 V em todos os pinos usados (D5, D6, D9, D4, D2, A4, A5)",
             "O STM32U585 do UNO Q opera em 3,3 V; 5 V no GPIO danifica o pino e pode derrubar o barramento"],
            ["A0 e A1", "não tolerantes a 5 V; máximo 3,3 V", "Entrada analógica sem proteção contra sobretensão"],
            ["A4 / A5", "não tolerantes a 5 V; pull-ups no módulo I2C", "I2C em 3,3 V; 5 V em SDA/SCL queima o pino e o módulo"],
            ["Corrente por GPIO", "usar sempre resistor em série; 220 Ω dimensionado para 4–7 mA "
                                  "⟨MEDIR: corrente real por LED⟩",
             "Limite absoluto do pino é de dezenas de mA; acima disso o nível cai e o LED pode danificar o driver"],
            ["Alimentação dos sensores", "somente pelo pino 3V3 da placa", "O módulo e o DHT22 não são tolerantes a 5 V na linha de dados"],
            ["GND", "GND comum entre placa, módulo, DHT22, LEDs e botão", "Sem referência comum o I2C devolve quadros corrompidos (CRC do AHT20 falha)"],
            ["Carga real", "nunca ligar bomba, ventoinha ou lâmpada diretamente no GPIO",
             "O projeto simula atuadores com LEDs; carga indutiva exige driver, diodo de roda livre e fonte separada"],
            ["Fonte", "USB-C 5 V / 3 A; verificar queda sob carga "
                      "⟨MEDIR: tensão no USB-C com llama-server ativo + 3 LEDs⟩",
             "O modelo de 0,9 GB e o Wi-Fi disputam corrente; fonte fraca reinicia a placa em plena demonstração"],
            ["Dissipação", "⟨MEDIR: temperatura da superfície do módulo I2C após 1 h; comparar com a ambiente⟩",
             "Sensor próximo de fonte de calor lê acima da temperatura real da estufa"],
        ],
        widths=[3.4, 7.2, 7.4],
        size=7.4,
    )
    caption(doc, "Tabela 13 — Limites elétricos e de instalação.")

    # -------------------------------------------------------- apendice
    h1(doc, "Apêndice A — Códigos de falha e o que fazer")

    add_table(
        doc,
        ["Código", "Origem", "Severidade", "Significado", "Ação recomendada"],
        [
            ["i2c_error", "firmware (fault) e agronomy (issue)", "critical",
             "Nenhum dos dois chips I2C respondeu (ou o barramento está travado). O MCU desenha SENSOR_FAULT e não irriga.",
             "Rodar i2cdetect -y 1; conferir 3V3, GND, SDA/SCL e se o módulo é 3,3 V. Reiniciar o app. Se persistir, "
             "isolar o módulo e testar só com o AHT20."],
            ["aht20_offline", "firmware (fault)", "crítico na prática",
             "O BMP280 responde mas o AHT20 (0x38) não. Sem AHT20 não há umidade; t_aht e rh_aht vão a null e o MPU "
             "cai em missing_humidity (sem VPD).",
             "Verificar solda/jumper do SDA/SCL no módulo; i2cget -y 1 0x38 0x00 deve responder. Enquanto isso o "
             "sistema roda com a temperatura do BMP280 e sem irrigação automática."],
            ["sensor_disagreement", "agronomy (guard)", "critical",
             "|t_aht − t_bmp| > 3 × temp_disagreement_c (4,5 °C com o padrão 1,5 °C). Um dos chips está errado ou o "
             "invólucro não está homogêneo.",
             "Comparar com um termômetro de referência ⟨MEDIR: temperatura de referência ao lado do módulo, após 10 min "
             "de estabilização⟩. Ventilar o invólucro. Se persistir, substituir o módulo."],
            ["sensor_drift", "agronomy (guard)", "warning",
             "|t_aht − t_bmp| > 1,5 °C (mas ≤ 4,5 °C): desvio acima da tolerância, ainda não crítico.",
             "Aceitar a média (blend_temperatures) e observar a tendência; investigar fluxo de ar e proximidade de "
             "fontes de calor."],
            ["humidity_disagreement", "agronomy (guard)", "critical",
             "|rh_aht − rh_dht| > 2 × rh_disagreement_pct (16 % com o padrão 8 %). Só pode ocorrer com ENABLE_DHT22 = 1, "
             "porque exige os dois sensores; com o DHT22 desligado a condição nunca é satisfeita.",
             "Irrigação inibida. Recalibrar/limpar o DHT22 (sensor lento e sensível a condensação) ou manter o DHT22 "
             "desligado, que é o padrão de projeto."],
            ["humidity_drift", "agronomy (guard)", "warning",
             "Desvio de umidade entre 8 % e 16 %: alerta, sem bloqueio.", "Observar; a fusão usa 0,7·AHT20 + 0,3·DHT22."],
            ["no_temperature", "agronomy (guard)", "critical",
             "Nem AHT20 nem BMP280 devolveram temperatura; o MPU não consegue derivar VPD nem avaliar faixas.",
             "Tratar como i2c_error. O MCU já está em política local; o MPU mantém o último comando apenas como leitura "
             "de painel e não decide."],
            ["missing_humidity", "agronomy (guard)", "warning",
             "Nenhuma leitura de umidade no ciclo (rh_aht e rh_dht nulos): VPD indisponível.",
             "Sem RH, metas de VPD ficam fora de alcance; o sistema não irriga por regra de seco. Verificar o AHT20."],
            ["dht22_outlier", "agronomy (guard)", "warning",
             "DHT22 difere do AHT20 em mais de 3 °C; o DHT22 é excluído da fusão.",
             "Normal em DHT22 barato; manter ENABLE_DHT22 = 0 se o desvio for recorrente."],
            ["pressure_out_of_range", "agronomy (guard)", "warning",
             "p_hpa fora de 300–1100 hPa (o firmware já devolve null fora dessa faixa).",
             "Ignorar a pressão e a tendência barométrica; verificar alimentação do BMP280."],
        ],
        widths=[3.0, 3.0, 1.6, 5.6, 5.8],
        size=7.2,
    )
    caption(doc, "Tabela 14 — Códigos de falha, severidade e procedimento.")

    para(doc, "Escalonamento: qualquer issue critical zera a irrigação e vira severity = \"alert\" na avaliação, o que "
              "antecipa a próxima decisão para o piso de 20 s. Um fallback silencioso é sempre preferível a uma "
              "irrigação baseada em sensor duvidoso.", size=9)

    h1(doc, "Apêndice B — Divergências entre código, pinagem e enunciado")

    para(doc, "Todas foram encontradas durante a leitura do repositório. O corpo do documento segue o código; os itens "
              "abaixo registram onde o código não é autoconsistente ou onde o enunciado diverge do que foi implementado.", size=9)

    add_table(
        doc,
        ["#", "Divergência", "Evidência", "Impacto", "Contorno"],
        [
            ["1", "Formato do apply_command: o MPU envia JSON compacto, o MCU espera CSV numérico",
             "policy.to_wire() devolve dict; main.BridgeLink aplica to_json(); sketch.applyCommand() usa nextInt(), que só "
             "salta espaço e vírgula — o primeiro caractere “{” faz a leitura falhar e o payload é descartado como "
             "“malformed command ignored”",
             "Grave: com o código como está, nenhum comando remoto é aceito; o MCU permanece na política local e o SLM "
             "não atua",
             "Enviar “1,5,0,0,1,80,1,llm” (ou fazer nextInt ignorar caracteres não numéricos). Este documento descreve o "
             "contrato de campos; a serialização precisa ser alinhada entre as duas pontas"],
            ["2", "Campo de falha tem nomes diferentes nas duas pontas",
             "firmware publica \"fault\"; agronomy.validate_sensors() testa observation.get(\"firmware_state\")",
             "A issue i2c_error nunca é criada pelo MPU; a falha é percebida apenas pelos campos null (no_temperature)",
             "Alinhar a chave (usar \"fault\" no MPU). Enquanto isso, a inibição de irrigação continua garantida pelo MCU"],
            ["3", "aht20_offline não é tratado no MPU",
             "O código existe só em sketch.ino (faultCode); agronomy não mapeia esse valor",
             "MPU não distingue “só AHT20 caiu” de “umidade ausente”; cai em missing_humidity",
             "Aceitável: o efeito operacional é o mesmo (sem VPD, sem irrigação). Documentado na Tabela 14"],
            ["4", "DHT22 descrito como parte da pinagem, mas desligado por padrão",
             "sketch.ino: #define ENABLE_DHT22 0; t_dht/rh_dht saem sempre null",
             "humidity_disagreement, humidity_drift e dht22_outlier são inalcançáveis na configuração padrão",
             "Ligar ENABLE_DHT22 = 1 só depois de validar o bit-bang com micros() na placa"],
            ["5", "control.notify_mcu_ttl_s não é lido pelo código",
             "config.yaml define 30; control.py não referencia a chave; o TTL real é COMMAND_TTL_MS = 30000 no firmware",
             "Alterar o YAML não muda o comportamento — pode induzir a erro em experimento",
             "Chave documental; o valor efetivo de 30 s está no firmware (Tabela 12)"],
            ["6", "control.pressure_reference_s e control.pressure_min_age_s são lidos mas não estão no YAML",
             "control.py usa defaults 1800 e 600 via config_get",
             "Tendência barométrica comparada a ~30 min atrás, com no mínimo 10 min de histórico — comportamento não "
             "visível na configuração",
             "Valores documentados aqui; adicionar as chaves ao YAML se for necessário variar"],
            ["7", "src trafega no payload e não é lido",
             "to_wire() inclui \"src\"; applyCommand() lê 7 inteiros e ignora o resto",
             "A origem (llm/fallback/manual) fica só no MPU; o MCU não consegue registrá-la nem usá-la para nada",
             "Sem impacto funcional hoje; relevante se o firmware passar a registrar auditoria"],
            ["8", "Pinos nos LEDs e no config.yaml",
             "config.yaml tem actuators.*.pin (D5/D6/D9), mas o firmware fixa PIN_LED_* em #define",
             "Mudar o YAML não move o LED",
             "As chaves são documentais; a pinagem real é a do sketch (Tabela 2)"],
            ["9", "A0/A1 não são usados, mas o enunciado pede aviso",
             "Nenhuma referência a A0/A1 em sketch.ino",
             "Risco de o avaliador supor uso analógico; o projeto é 100 % digital/I2C",
             "Aviso mantido na Tabela 2 e na Tabela 13: 3,3 V máx., sem tolerância a 5 V"],
        ],
        widths=[0.7, 4.4, 5.6, 4.3, 4.0],
        size=6.9,
    )
    caption(doc, "Tabela 15 — Divergências identificadas, com impacto e contorno.")

    para(doc, "Fora do escopo deste documento — e proibido pela tarefa — nenhuma alteração foi feita em python/, sketch/, "
              "tests/, config.yaml ou app.yaml.", size=8.5, italic=True)

    doc.save(DOCX)

    # contagem de placeholders
    text = "\n".join(node.text or "" for node in doc.element.body.iter() if node.tag.endswith("}t"))
    count = len(re.findall(r"⟨MEDIR", text))
    print(f"[build] DOCX: {DOCX}")
    print(f"[build] PNG : {PNG}")
    print(f"[build] placeholders <MEDIR>: {count}")
    print(f"[build] paragrafos: {len(doc.paragraphs)}  tabelas: {len(doc.tables)}")


if __name__ == "__main__":
    try:
        build()
    except Exception as exc:  # noqa: BLE001
        print(f"[build] FALHOU: {type(exc).__name__}: {exc}")
        raise
