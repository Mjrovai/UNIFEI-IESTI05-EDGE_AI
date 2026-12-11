# -*- coding: utf-8 -*-
"""Gerador do relatório final do projeto Verdant (IESTI05 — UNIFEI).

Uso:
    python docs/build_report.py                # grava docs/Team_1_Final_Report.docx
    python docs/build_report.py --upto 4       # variante parcial (usada para numerar o sumário)

O documento é montado com python-docx: página A4, margens de 2,5 cm, corpo em
11 pt, títulos numerados, tabelas com cabeçalho repetido, figuras com legenda,
numeração de páginas no rodapé (campo PAGE) e sumário manual.

Convenção editorial: nenhum número medido é inventado. Todo valor que depende da
campanha na placa aparece como ⟨MEDIR: descrição⟩, com a instrução de como obtê-lo
no próprio texto, na Seção 5 ou no Apêndice A.
"""

from __future__ import annotations

import json
import os
import re
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from PIL import Image, ImageDraw, ImageFont

DOCS_DIR = os.path.dirname(os.path.abspath(__file__))
FIG_DIR = os.path.join(DOCS_DIR, "figures")
DOCX_PATH = os.path.join(DOCS_DIR, "Team_1_Final_Report.docx")
TOC_PAGES = os.path.join(DOCS_DIR, "_toc_pages.json")

GREEN = RGBColor(0x1F, 0x4E, 0x3D)
GREEN_HEX = "#1F4E3D"
GREY = RGBColor(0x59, 0x59, 0x59)
ZEBRA_HEX = "F7FAF8"

BODY_FONT = "Calibri"
HEAD_FONT = "Arial"


# ---------------------------------------------------------------------------
# Figuras (Pillow)
# ---------------------------------------------------------------------------


def _font(size: int, bold: bool = False):
    candidates = [
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _wrap(draw, text, font, max_width):
    words = text.split()
    lines, current = [], ""
    for word in words:
        trial = (current + " " + word).strip()
        if draw.textlength(trial, font=font) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _box(draw, xy, title, lines=(), fill="#FFFFFF", outline=GREEN_HEX, width=2,
         title_size=22, body_size=18, radius=12, title_color="#12352A", dashed=False):
    x0, y0, x1, y1 = xy
    if dashed:
        # Moldura tracejada: usada para o caminho opcional (visão).
        step, dash = 12, 8
        for x in range(int(x0), int(x1), step):
            draw.line((x, y0, min(x + dash, x1), y0), fill=outline, width=width)
            draw.line((x, y1, min(x + dash, x1), y1), fill=outline, width=width)
        for y in range(int(y0), int(y1), step):
            draw.line((x0, y, x0, min(y + dash, y1)), fill=outline, width=width)
            draw.line((x1, y, x1, min(y + dash, y1)), fill=outline, width=width)
    else:
        draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)
    title_font = _font(title_size, bold=True)
    body_font = _font(body_size)
    pad = 10
    y = y0 + pad
    for line in _wrap(draw, title, title_font, (x1 - x0) - 2 * pad):
        w = draw.textlength(line, font=title_font)
        draw.text((x0 + ((x1 - x0) - w) / 2, y), line, font=title_font, fill=title_color)
        y += title_size + 4
    for line in lines:
        for piece in _wrap(draw, line, body_font, (x1 - x0) - 2 * pad):
            w = draw.textlength(piece, font=body_font)
            draw.text((x0 + ((x1 - x0) - w) / 2, y), piece, font=body_font, fill="#333333")
            y += body_size + 3


def _arrow(draw, x1, y1, x2, y2, label="", color=GREEN_HEX, width=3, font=None,
           above=True, label_color=None):
    draw.line((x1, y1, x2, y2), fill=color, width=width)
    import math

    angle = math.atan2(y2 - y1, x2 - x1)
    length, spread = 13, math.radians(24)
    for sign in (1, -1):
        draw.line(
            (x2, y2, x2 - length * math.cos(angle + sign * spread),
             y2 - length * math.sin(angle + sign * spread)),
            fill=color, width=width,
        )
    if label:
        font = font or _font(17, bold=True)
        tw = draw.textlength(label, font=font)
        if abs(x2 - x1) < 4:
            draw.text((x1 + 9, (y1 + y2) / 2 - 10), label, font=font,
                      fill=label_color or color)
        else:
            draw.text(((x1 + x2 - tw) / 2, y1 - 26 if above else y1 + 8), label,
                      font=font, fill=label_color or color)


def make_architecture_figure(path: str) -> None:
    """Figura 1: diagrama de blocos MCU, Bridge RPC e MPU (legível em 15,8 cm)."""
    W, H = 1680, 900
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    d.rectangle((8, 8, W - 8, H - 8), outline="#C9D8CF", width=4)

    # Painéis de zona
    d.rounded_rectangle((40, 44, 640, 800), radius=18, fill="#F7FBF8", outline="#D8E6DE", width=3)
    d.rounded_rectangle((700, 44, 980, 800), radius=18, fill="#E8F1EC", outline=GREEN_HEX, width=3)
    d.rounded_rectangle((1040, 44, 1640, 800), radius=18, fill="#F7FBF8", outline="#D8E6DE", width=3)

    d.text((64, 58), "MCU — STM32U585 (Zephyr)", font=_font(38, True), fill=GREEN_HEX)
    d.text((726, 58), "Bridge RPC", font=_font(38, True), fill=GREEN_HEX)
    d.text((1064, 58), "MPU — QRB2210 (Debian, 4 GB)", font=_font(38, True), fill=GREEN_HEX)

    _box(d, (70, 130, 610, 290), "Sensores I²C (2 s)",
         ["AHT20 0x38 — T e UR", "BMP280 0x76/0x77 — T e P", "CRC8 · recuperação de barramento"],
         fill="#FFFFFF", title_size=40, body_size=30)
    _box(d, (70, 320, 610, 490), "Política local",
         ["histerese de 3 amostras", "TTL de 30 s sem comando", "modo local por toque longo"],
         fill="#FFFFFF", title_size=40, body_size=30)
    _box(d, (70, 520, 610, 770), "Atuadores e interface",
         ["D5 bomba · D6 ventoinha · D9 luz", "matriz 8×13: 8 glifos", "animação de pensamento"],
         fill="#FFFFFF", title_size=40, body_size=30)

    _box(d, (726, 150, 954, 420), "RouterBridge", ["RPC / msgpack", "fila de 64", "eventos"],
         fill="#FFFFFF", title_size=37, body_size=28)
    _arrow(d, 646, 210, 698, 210, "", color="#2E7D5B", width=5)
    _arrow(d, 982, 210, 1036, 210, "", color="#2E7D5B", width=5)
    _arrow(d, 1036, 665, 982, 665, "", color="#B5651D", width=5)
    _arrow(d, 698, 665, 646, 665, "", color="#B5651D", width=5)
    d.text((742, 470), "↑ telemetria (JSON, 2 s)", font=_font(27), fill="#2E7D5B")
    d.text((742, 512), "↓ comando (CSV, 8 campos)", font=_font(27), fill="#B5651D")
    d.text((742, 580), "eventos: boot,", font=_font(25), fill="#555555")
    d.text((742, 615), "advice_request,", font=_font(25), fill="#555555")
    d.text((742, 650), "mode_change", font=_font(25), fill="#555555")

    _box(d, (1070, 130, 1610, 290), "Controlador e agronomia",
         ["cadência 60 s · mínimo 20 s", "VPD, orvalho, escore de estresse"], fill="#FFFFFF",
         title_size=38, body_size=29)
    _box(d, (1070, 320, 1610, 480), "Prompt + llama-server :8080",
         ["~150–250 tokens · max_tokens 220", "Qwen3.5-0.8B Q8_0 · contexto 2048"],
         fill="#FFF7E8", outline="#B5651D", title_size=36, body_size=28)
    _box(d, (1070, 510, 1610, 670), "Validação + sanitize",
         ["JSON Schema · 1 reparo · fallback", "orçamento de 20 min/h · ponto único"],
         fill="#FFFFFF", title_size=38, body_size=29)
    _box(d, (1070, 700, 1610, 790), "RAG BM25 · 5 ferramentas · 12 rotas · CSV/JSONL",
         ["22 trechos de 5 fichas locais"], fill="#FFFFFF", title_size=31, body_size=26)
    _box(d, (40, 826, 1640, 892), "Visão :8081 (opcional, fora do laço de controle)",
         ["fswebcam → JPEG → data URL · GET /api/look"], fill="#FBFBFB", outline="#8A8A8A",
         dashed=True, title_size=32, body_size=26)

    _arrow(d, 1340, 484, 1340, 506, "", width=4)

    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path, "PNG")


def make_schematic_copy(source: str, path: str) -> None:
    """Figura 2: reaproveita o esquemático já publicado, sem a legenda embutida."""
    img = Image.open(source).convert("RGB")
    width, height = img.size
    # A faixa inferior do PNG original traz a legenda "Figura 1 - Ligacao fisica...",
    # que conflitaria com a numeração deste relatório. Recorta-se a arte.
    cropped = img.crop((0, 0, width, int(height * 0.905)))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cropped.save(path, "PNG")


# ---------------------------------------------------------------------------
# Helpers de formatação
# ---------------------------------------------------------------------------


def _shade(cell, hex_fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill.lstrip("#"))
    tc_pr.append(shd)


def _cell_margins(table, top=50, bottom=50, left=85, right=85) -> None:
    tbl_pr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for side, value in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")
        mar.append(node)
    tbl_pr.append(mar)


def _repeat_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


def _no_split(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    cant = OxmlElement("w:cantSplit")
    cant.set(qn("w:val"), "true")
    tr_pr.append(cant)


def _add_field(paragraph, instruction: str) -> None:
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instruction
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(sep)
    run._r.append(text)
    run._r.append(end)


def _rich(paragraph, text: str, size: float | None = None, color=None) -> None:
    """Interpreta **negrito** e ``código`` no meio do texto."""
    for piece in re.split(r"(\*\*.+?\*\*)", text):
        if not piece:
            continue
        bold = piece.startswith("**") and piece.endswith("**")
        content = piece[2:-2] if bold else piece
        for chunk in re.split(r"(``.+?``)", content):
            if not chunk:
                continue
            mono = chunk.startswith("``") and chunk.endswith("``")
            run = paragraph.add_run(chunk[2:-2] if mono else chunk)
            run.bold = bold
            if mono:
                run.font.name = "Consolas"
                run.font.size = Pt((size or 11) - 1.0)
            elif size:
                run.font.size = Pt(size)
            if color:
                run.font.color.rgb = color


def _body(doc, text: str) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.first_line_indent = Cm(0.75)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    _rich(paragraph, text)


def _bullet(doc, text: str) -> None:
    paragraph = doc.add_paragraph(style="List Bullet")
    paragraph.paragraph_format.left_indent = Cm(0.9)
    paragraph.paragraph_format.first_line_indent = Cm(-0.35)
    paragraph.paragraph_format.space_after = Pt(3)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    _rich(paragraph, text)


def _numbered(doc, text: str) -> None:
    """Item numerado com recuo pendente (numeração escrita à mão, sem lista automática)."""
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.left_indent = Cm(1.0)
    paragraph.paragraph_format.first_line_indent = Cm(-0.45)
    paragraph.paragraph_format.space_after = Pt(3)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _rich(paragraph, text)


def _small(doc, text: str, italic=True) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(2)
    paragraph.paragraph_format.space_after = Pt(8)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = paragraph.add_run(text)
    run.font.size = Pt(8.5)
    run.italic = italic
    run.font.color.rgb = GREY


def _heading(doc, text: str, level: int) -> None:
    paragraph = doc.add_paragraph(style=f"Heading {level}")
    paragraph.paragraph_format.keep_with_next = True
    if level == 1:
        paragraph.paragraph_format.page_break_before = True
    run = paragraph.add_run(text)
    run.font.name = HEAD_FONT
    if level == 1:
        run.font.size = Pt(15)
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(10)
    elif level == 2:
        run.font.size = Pt(12.5)
        paragraph.paragraph_format.space_before = Pt(14)
        paragraph.paragraph_format.space_after = Pt(5)
    else:
        run.font.size = Pt(11.5)
        paragraph.paragraph_format.space_before = Pt(10)
        paragraph.paragraph_format.space_after = Pt(4)
    run.bold = True
    run.font.color.rgb = GREEN


def _table(doc, spec: dict) -> None:
    caption = doc.add_paragraph()
    caption.paragraph_format.keep_with_next = True
    caption.paragraph_format.space_before = Pt(8)
    caption.paragraph_format.space_after = Pt(3)
    run = caption.add_run(spec["caption"])
    run.bold = True
    run.font.size = Pt(9.5)
    run.font.name = BODY_FONT
    run.font.color.rgb = RGBColor(0x22, 0x22, 0x22)

    headers = spec["headers"]
    rows = spec["rows"]
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    _cell_margins(table)
    widths = spec.get("widths") or [16.0 / len(headers)] * len(headers)
    for index, width in enumerate(widths):
        table.columns[index].width = Cm(width)

    header_row = table.rows[0]
    _repeat_header(header_row)
    _no_split(header_row)
    for index, text in enumerate(headers):
        cell = header_row.cells[index]
        cell.width = Cm(widths[index])
        _shade(cell, GREEN_HEX)
        paragraph = cell.paragraphs[0]
        paragraph.paragraph_format.space_after = Pt(0)
        run = paragraph.add_run(text)
        run.bold = True
        run.font.size = Pt(8.8)
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    for row_index, values in enumerate(rows):
        row = table.add_row()
        _no_split(row)
        for index, text in enumerate(values):
            cell = row.cells[index]
            cell.width = Cm(widths[index])
            if row_index % 2 == 1:
                _shade(cell, ZEBRA_HEX)
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.0
            paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
            pieces = str(text).split("\n")
            for position, piece in enumerate(pieces):
                run = paragraph.add_run(piece)
                run.font.size = Pt(8.8)
                run.font.name = BODY_FONT
                if position < len(pieces) - 1:
                    run.add_break()

    if spec.get("source"):
        _small(doc, spec["source"])


def _figure(doc, spec: dict) -> None:
    path = os.path.join(FIG_DIR, spec["path"])
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(10)
    paragraph.paragraph_format.space_after = Pt(3)
    paragraph.add_run().add_picture(path, width=Cm(spec.get("width_cm", 15.5)))

    caption = doc.add_paragraph()
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption.paragraph_format.space_after = Pt(2)
    caption.paragraph_format.keep_with_next = True
    run = caption.add_run(spec["caption"])
    run.bold = True
    run.font.size = Pt(9.5)
    run.font.name = BODY_FONT
    if spec.get("source"):
        _small(doc, spec["source"])


def _cover(doc) -> None:
    for _ in range(2):
        doc.add_paragraph()
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("UNIVERSIDADE FEDERAL DE ITAJUBÁ — UNIFEI")
    run.bold = True
    run.font.size = Pt(12)
    run.font.name = HEAD_FONT

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("IESTI05 — Edge AI Engineering")
    run.font.size = Pt(12)
    run.font.name = HEAD_FONT

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("Prof. Marcel Rovai")
    run.font.size = Pt(11)
    run.font.name = HEAD_FONT

    for _ in range(4):
        doc.add_paragraph()

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("VERDANT")
    run.bold = True
    run.font.size = Pt(40)
    run.font.name = HEAD_FONT
    run.font.color.rgb = GREEN

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(
        "Estufa inteligente em malha fechada com modelo de linguagem\n"
        "de 0,8 bilhão de parâmetros em Arduino UNO Q"
    )
    run.font.size = Pt(15)
    run.font.name = HEAD_FONT
    run.font.color.rgb = RGBColor(0x33, 0x33, 0x33)

    for _ in range(3):
        doc.add_paragraph()

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("Relatório final — Equipe 1")
    run.bold = True
    run.font.size = Pt(13)
    run.font.name = HEAD_FONT

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("Integrantes: (preencher nome e matrícula dos integrantes)")
    run.font.size = Pt(10.5)
    run.font.name = BODY_FONT

    for _ in range(4):
        doc.add_paragraph()

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("Itajubá — MG\nDezembro de 2026")
    run.font.size = Pt(11)
    run.font.name = HEAD_FONT

    doc.add_paragraph()
    note = doc.add_paragraph()
    note.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = note.add_run(
        "Os valores marcados como ⟨MEDIR⟩ são deliberadamente deixados em aberto: devem ser "
        "substituídos pelos números da campanha de medição na placa, conforme a Seção 5 e o "
        "Apêndice A."
    )
    run.italic = True
    run.font.size = Pt(8.5)
    run.font.color.rgb = GREY


def _setup(doc) -> None:
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    for attr in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(section, attr, Cm(2.5))
    section.header_distance = Cm(1.25)
    section.footer_distance = Cm(1.25)
    section.different_first_page_header_footer = True

    normal = doc.styles["Normal"]
    normal.font.name = BODY_FONT
    normal.font.size = Pt(11)
    normal.paragraph_format.line_spacing = 1.15
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attribute in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attribute), BODY_FONT)

    header = section.header
    paragraph = header.paragraphs[0]
    paragraph.text = ""
    run = paragraph.add_run("Verdant — Relatório final | IESTI05 — Edge AI Engineering | UNIFEI")
    run.font.size = Pt(8.5)
    run.font.name = BODY_FONT
    run.font.color.rgb = GREY
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    footer = section.footer
    paragraph = footer.paragraphs[0]
    paragraph.text = ""
    paragraph.paragraph_format.tab_stops.clear_all()
    paragraph.paragraph_format.tab_stops.add_tab_stop(Cm(16.0), WD_TAB_ALIGNMENT.RIGHT)
    run = paragraph.add_run("Equipe 1 — 2026\t")
    run.font.size = Pt(8.5)
    run.font.name = BODY_FONT
    run.font.color.rgb = GREY
    run = paragraph.add_run("p. ")
    run.font.size = Pt(8.5)
    run.font.name = BODY_FONT
    run.font.color.rgb = GREY
    _add_field(paragraph, " PAGE ")


def _toc(doc, entries: list[tuple[str, str]]) -> None:
    """Sumário manual (títulos numerados e página de início)."""
    heading = doc.add_paragraph(style="Heading 1")
    heading.paragraph_format.page_break_before = True
    heading.paragraph_format.space_after = Pt(10)
    run = heading.add_run("Sumário")
    run.font.name = HEAD_FONT
    run.font.size = Pt(15)
    run.bold = True
    run.font.color.rgb = GREEN

    pages = {}
    if os.path.exists(TOC_PAGES):
        try:
            with open(TOC_PAGES, "r", encoding="utf-8") as handle:
                pages = json.load(handle)
        except (OSError, json.JSONDecodeError):
            pages = {}

    for title, key in entries:
        paragraph = doc.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(2)
        paragraph.paragraph_format.tab_stops.add_tab_stop(Cm(15.9), WD_TAB_ALIGNMENT.RIGHT, 1)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        run = paragraph.add_run(title)
        run.font.size = Pt(10.5)
        run.font.name = BODY_FONT
        run = paragraph.add_run("\t" + str(pages.get(key, "—")))
        run.font.size = Pt(10.5)
        run.font.name = BODY_FONT

    note = doc.add_paragraph()
    note.paragraph_format.space_before = Pt(10)
    run = note.add_run(
        "Seções numeradas conforme a rubrica da disciplina. As páginas indicam o início de cada "
        "seção; a numeração corrente está no rodapé."
    )
    run.italic = True
    run.font.size = Pt(8.5)
    run.font.color.rgb = GREY


def build_report(sections, docx_path: str = DOCX_PATH) -> tuple[str, int, int, int]:
    os.makedirs(FIG_DIR, exist_ok=True)
    make_architecture_figure(os.path.join(FIG_DIR, "fig_arquitetura.png"))
    make_schematic_copy(os.path.join(DOCS_DIR, "schematic_wiring.png"),
                        os.path.join(FIG_DIR, "fig_esquematico.png"))

    doc = Document()
    _setup(doc)
    doc.core_properties.title = "Verdant — Relatório final (IESTI05)"
    doc.core_properties.author = "Equipe 1 — IESTI05"
    doc.core_properties.subject = "Edge AI Engineering — Arduino UNO Q"
    doc.core_properties.language = "pt-BR"
    doc.core_properties.comments = (
        "Valores ⟨MEDIR⟩ pendentes de medição na placa. Texto elaborado com auxílio do "
        "DeepSeek Harness, sob especificação e revisão dos autores."
    )

    _cover(doc)

    toc_entries = [(value, value) for kind, value in sections if kind == "h1"]
    _toc(doc, toc_entries)

    words = 0
    for kind, value in sections:
        if kind == "h1":
            _heading(doc, value, 1)
        elif kind == "h2":
            _heading(doc, value, 2)
        elif kind == "h3":
            _heading(doc, value, 3)
        elif kind == "p":
            _body(doc, value)
            words += len(value.split())
        elif kind == "bullets":
            for item in value:
                _bullet(doc, item)
                words += len(item.split())
        elif kind == "numbered":
            for index, item in enumerate(value, 1):
                _numbered(doc, f"{index}. {item}")
                words += len(item.split())
        elif kind == "table":
            _table(doc, value)
            words += len(value["caption"].split())
            for row in value["rows"]:
                for cell in row:
                    words += len(str(cell).split())
        elif kind == "figure":
            _figure(doc, value)
            words += len(value["caption"].split())
        elif kind == "small":
            _small(doc, value)
            words += len(value.split())
        elif kind == "pagebreak":
            doc.add_page_break()
        elif kind == "refs":
            for entry in value:
                paragraph = doc.add_paragraph()
                paragraph.paragraph_format.space_after = Pt(6)
                paragraph.paragraph_format.line_spacing = 1.0
                paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                _rich(paragraph, entry, size=10)
                words += len(entry.split())
        else:
            raise ValueError(f"bloco desconhecido: {kind}")

    doc.save(docx_path)

    text = "\n".join(str(v) for _, v in sections if isinstance(v, str))
    placeholders = len(re.findall(r"⟨MEDIR:[^⟩]*⟩", text))
    for kind, value in sections:
        if kind == "table":
            for row in value["rows"]:
                placeholders += len(re.findall(r"⟨MEDIR:[^⟩]*⟩", " ".join(map(str, row))))
    return docx_path, words, placeholders, len(re.findall(r"⟨MEDIR:[^⟩]*⟩", text))


SECTIONS: list[tuple[str, object]] = [

    # ------------------------------------------------------------------
    # RESUMO
    # ------------------------------------------------------------------
    ("h1", "Resumo"),
    ("p",
     "Este relatório descreve o Verdant, um assistente de estufa em malha fechada executado "
     "integralmente em um Arduino UNO Q, sem dependência de nuvem. O problema é o custo e a "
     "fragilidade do controle climático manual em estufas de pequeno porte: irrigação, "
     "ventilação e iluminação precisam responder a temperatura, umidade e déficit de pressão de "
     "vapor (VPD), mas o produtor não dispõe de instrumentação nem de tempo para acompanhar "
     "essas variáveis continuamente. A solução distribui a responsabilidade entre os dois "
     "processadores da placa. O microcontrolador STM32U585 lê AHT20 e BMP280 a cada 2 s, aciona "
     "três LEDs que simulam bomba, ventoinha e luz de cultivo, anima uma matriz 8×13 e mantém "
     "uma política de segurança local que assume quando o MPU silencia por 30 s. O processador "
     "de aplicação QRB2210 executa um Qwen3.5-0.8B quantizado em Q8_0 pelo llama.cpp, com saída "
     "estruturada validada, uma única tentativa de reparo, política determinística de reserva, "
     "recuperação lexical BM25 sobre fichas de manejo locais, function calling no chat e um "
     "caminho multimodal opcional. Quatro técnicas de otimização são usadas em papéis "
     "complementares, e três camadas de segurança impedem que uma proposta do modelo chegue ao "
     "atuador sem passar por validação semântica e saturação física. O sistema é coberto por 190 "
     "testes automatizados que rodam sem hardware e sem modelo. Os resultados quantitativos — "
     "latência de decisão ⟨MEDIR: latência p50 fim-a-fim da decisão (ms)⟩, vazão de geração "
     "⟨MEDIR: tokens/s de geração (tok/s)⟩ e taxa de fallback ⟨MEDIR: percentual de decisões "
     "resolvidas pela política determinística (%)⟩ — ainda serão coletados na placa, com "
     "scripts/benchmark.py e os registros de data/decisions.jsonl e data/metrics.jsonl. A "
     "conclusão antecipada é que a combinação de política local, validação estrita e fallback "
     "determinístico torna viável usar um SLM de 0,8 B em um controlador de estufa, desde que o "
     "modelo seja tratado como componente não confiável e nunca como autoridade final."),
    ("p",
     "**Palavras-chave:** Edge AI; modelo de linguagem pequeno; Arduino UNO Q; structured output; "
     "RAG; function calling; estufa inteligente."),

    # ------------------------------------------------------------------
    # 1 INTRODUÇÃO
    # ------------------------------------------------------------------
    ("h1", "1 Introdução e Motivação"),
    ("h2", "1.1 Problema e contexto"),
    ("p",
     "O clima interno de uma estufa separa uma produção previsível de uma sequência de perdas. "
     "Temperatura, umidade relativa e VPD determinam a taxa de transpiração, a abertura "
     "estomática e o risco de doenças fúngicas; o VPD, em particular, condensa em um único número "
     "o efeito da temperatura e da umidade sobre a demanda atmosférica e é mais informativo do "
     "que a umidade relativa isolada (SHAMSHIRI et al., 2018). Em uma estufa pequena, porém, esse "
     "acompanhamento raramente existe: o produtor irriga por hábito, ventila quando sente calor e "
     "descobre a condição de risco quando os sintomas já apareceram. Sensores de temperatura e "
     "umidade de baixo custo resolveriam a medição, mas não o problema de decisão — transformar "
     "leituras em comandos de bomba, ventoinha e luz, com limites de segurança e registro do que "
     "foi feito."),
    ("p",
     "A alternativa convencional é enviar as leituras para uma nuvem e consultar um modelo de "
     "linguagem de grande porte. Essa arquitetura tem três custos pouco atraentes no contexto: "
     "depende de conectividade contínua, acrescenta latência de rede a um laço que deveria reagir "
     "em segundos e expõe dados operacionais do produtor. Além disso, um controlador precisa "
     "continuar funcionando quando a internet cai, quando o servidor reinicia ou quando o próprio "
     "modelo falha. O edge computing responde a essas restrições processando perto do dado e "
     "reduzindo a dependência de rede (SHI et al., 2016; SATYANARAYANAN, 2017; ZHOU et al., 2019)."),
    ("p",
     "O Arduino UNO Q torna essa ideia concreta ao reunir, na mesma placa, um processador de "
     "aplicação capaz de rodar Linux e um microcontrolador com temporização determinística. O "
     "custo da escolha é a escassez: 4 GB de memória compartilhada, quatro núcleos Cortex-A53 sem "
     "acelerador dedicado utilizável pelo llama.cpp e um orçamento térmico modesto. Todo o "
     "projeto é, em boa medida, uma negociação com esse orçamento — de memória, de tokens e de "
     "tempo. O Verdant não tenta ser um agrônomo autônomo: é um controlador que usa linguagem "
     "natural como interface e um SLM como componente de julgamento, cercado por regras "
     "determinísticas que garantem o comportamento mínimo. Essa divisão é a tese central do "
     "trabalho: em edge AI aplicada, o valor não está em dar mais autonomia ao modelo, e sim em "
     "projetar o sistema para que o modelo possa errar sem consequência física."),
    ("h2", "1.2 Objetivos"),
    ("p",
     "O objetivo geral é projetar, implementar e avaliar um assistente de estufa em malha fechada "
     "que utiliza um SLM de até 2 bilhões de parâmetros, executado localmente em um Arduino UNO Q, "
     "como componente de decisão para irrigação, ventilação e iluminação, sem abrir mão de "
     "segurança determinística, operação offline e rastreabilidade. Os objetivos específicos são:"),
    ("bullets", [
        "integrar, no MCU, dois sensores I²C (AHT20 e BMP280) com drivers escritos à mão e publicar "
        "telemetria JSON a cada 2 s por Bridge RPC;",
        "implementar, no MPU, um laço de decisão que consulta o SLM em cadência configurável, "
        "valida a resposta contra um JSON Schema e aplica uma política determinística de reserva "
        "quando o modelo falha, demora ou devolve algo inválido;",
        "aplicar quatro técnicas de otimização em papéis distintos: structured output no laço de "
        "controle, RAG sobre fichas de manejo, function calling no chat e entrada multimodal "
        "opcional;",
        "garantir segurança em profundidade: saturação em um único ponto, orçamento de irrigação de "
        "20 min por hora, histerese de 3 amostras, inibição de irrigação sob falha de sensor e "
        "política local no MCU com TTL de 30 s;",
        "avaliar o sistema com testes automatizados fora da placa e com uma campanha de medição na "
        "placa, cobrindo latência, vazão de tokens, memória, temperatura do SoC, disponibilidade e "
        "aderência às bandas agronômicas.",
    ]),
    ("h2", "1.3 Critérios de sucesso"),
    ("p",
     "Os critérios abaixo foram definidos antes da implementação e orientam a avaliação da Seção "
     "5. Eles separam requisitos funcionais, verificáveis por teste automatizado, de metas de "
     "desempenho, que dependem da campanha na placa."),
    ("bullets", [
        "**C1 — Malha fechada:** toda decisão termina em um comando aplicado ao MCU, mesmo com o "
        "modelo indisponível (teste de integração com cliente falso).",
        "**C2 — Segurança:** nenhuma irrigação com sensor em falha, acima do orçamento horário ou "
        "fora dos limites de 1 a 15 min por evento (testes de política e de sanitização).",
        "**C3 — Robustez:** o sistema sobrevive a resposta inválida, timeout, servidor fora do ar e "
        "telemetria obsoleta, sem intervenção (injeção de falhas nos testes).",
        "**C4 — Desempenho:** decisão fim-a-fim com p95 abaixo de 30 s e geração próxima dos 5,6 "
        "tok/s publicados para o modelo 0.8B Q8_0 (ROVAI, 2026); medido com scripts/benchmark.py.",
        "**C5 — Qualidade:** pelo menos 90 % das decisões válidas sem reparo e diagnóstico "
        "concordante com rótulo manual em pelo menos 80 % dos cenários anotados.",
        "**C6 — Operação:** 24 h contínuas sem reinício manual, com perda de telemetria inferior a "
        "1 %, comparando as linhas de data/telemetry.csv com o campo uptime.",
    ]),
    ("h2", "1.4 Escopo e organização"),
    ("p",
     "O trabalho cobre a integração hardware–software, o laço de decisão, as técnicas de "
     "otimização, a política de segurança e a avaliação. Não fazem parte do escopo: validação "
     "agronômica em ciclo completo de cultivo, atuadores hidráulicos reais (bomba, ventoinha e luz "
     "são simuladas por LEDs, conforme permitido pelo enunciado), medição de consumo energético e "
     "certificação funcional de segurança. A Seção 2 revisa a literatura; a Seção 3 apresenta o "
     "projeto; a Seção 4 detalha a implementação; a Seção 5 descreve testes e métricas; a Seção 6 "
     "discute resultados e limitações; a Seção 7 propõe trabalhos futuros e conclui. O Apêndice A "
     "explica como reproduzir os experimentos e preencher os valores pendentes."),

    # ------------------------------------------------------------------
    # 2 REVISÃO
    # ------------------------------------------------------------------
    ("h1", "2 Revisão de Literatura"),
    ("h2", "2.1 Edge AI e IoT na agricultura"),
    ("p",
     "A computação de borda desloca processamento para perto da fonte de dados para reduzir "
     "latência, consumo de banda e dependência de infraestrutura centralizada (SHI et al., 2016). "
     "Satyanarayanan (2017) descreve essa migração como consequência da explosão de dispositivos "
     "conectados e da impossibilidade de enviar tudo para a nuvem; Zhou et al. (2019) organizam o "
     "campo em inteligência de borda e treinamento em borda e mostram que a maior parte das "
     "aplicações reais opera no primeiro eixo: inferência local de modelos já treinados. O Verdant "
     "pertence a esse eixo."),
    ("p",
     "Na agricultura, a literatura de IoT concentra-se em redes de sensores, irrigação acionada "
     "por limiares e plataformas de monitoramento. O gargalo apontado raramente é a medição: é a "
     "interpretação. Sensores produzem séries que precisam virar decisões, e a regra fixa é "
     "frágil porque o mesmo valor de umidade relativa significa coisas diferentes em temperaturas "
     "diferentes. A agronomia resolve parte do problema com o VPD (ALLEN et al., 1998; SHAMSHIRI "
     "et al., 2018). O TinyML mostrou que modelos pequenos cabem em microcontroladores (WARDEN; "
     "SITUNAYAKE, 2019), mas o UNO Q abre uma faixa intermediária — um Linux completo com um "
     "modelo de linguagem de quase 1 GB — que o TinyML clássico não cobre."),
    ("h2", "2.2 Modelos de linguagem pequenos (≤ 2 B)"),
    ("p",
     "A literatura recente sobre SLMs mostra que modelos entre 0,1 e 2 bilhões de parâmetros são "
     "competitivos em tarefas estreitas — classificação, extração, reescrita, diálogo curto — "
     "quando comparados a modelos maiores sob orçamento restrito (LU et al., 2024). A família "
     "Qwen3, usada aqui na variante 0.8B, foi projetada com ênfase em eficiência e em modos "
     "explícitos de raciocínio que podem ser desligados (QWEN TEAM, 2025). Desligar o raciocínio é "
     "uma decisão de engenharia: em um laço de controle, tokens de “pensamento” consomem o recurso "
     "mais escasso do sistema, que é o tempo de geração. O llama.cpp tornou prático executar "
     "modelos quantizados em CPU, com formatos como Q8_0 que preservam boa parte da qualidade a um "
     "custo de memória gerenciável (DETTMERS; ZETTLEMOYER, 2023; GGML-ORG, 2026)."),
    ("p",
     "As limitações também são conhecidas. Modelos dessa escala erram aritmética de vários passos, "
     "perdem coerência em contextos longos, alucinam valores e são sensíveis à forma do prompt. A "
     "consequência prática adotada aqui é restringir o papel do modelo: ele não calcula VPD, não "
     "decide se um sensor está quebrado e não escolhe limites físicos. Recebe um estado já "
     "calculado por funções determinísticas e devolve uma proposta em formato fixo. Quanto menor a "
     "superfície de decisão, menor a chance de erro."),
    ("h2", "2.3 Saída estruturada e decodificação restrita por gramática"),
    ("p",
     "Structured output é a técnica de forçar a geração a respeitar um esquema formal. Willard e "
     "Louf (2023) demonstram que a decodificação guiada por autômato torna a geração de JSON "
     "praticamente livre de erros sintáticos, com ganho de velocidade em relação a abordagens "
     "baseadas em retrabalho; Geng et al. (2023) estendem a ideia para tarefas estruturadas de PNL "
     "e mostram que restrições de gramática podem substituir ajuste fino em vários casos. O "
     "llama.cpp implementa o mecanismo tanto por GBNF quanto pelo parâmetro ``response_format`` com "
     "JSON Schema (GGML-ORG, 2026), que é o caminho usado no Verdant."),
    ("p",
     "A garantia, porém, é sintática. Um JSON válido pode conter ``pump_minutes = 99`` ou "
     "``pump_on = true`` com ``pump_minutes = 0``. Por isso o projeto combina a restrição de "
     "gramática com validação semântica e uma tentativa de reparo — o que a literatura de "
     "confiabilidade chama de defesa em profundidade: a restrição reduz a taxa de erro, a "
     "validação detecta o que passou e a política de reserva cobre o que a validação não corrigiu."),
    ("h2", "2.4 Recuperação aumentada por geração (RAG)"),
    ("p",
     "RAG foi proposto por Lewis et al. (2020) para condicionar a geração a documentos "
     "recuperados, reduzindo alucinação em tarefas intensivas em conhecimento. A qualidade do "
     "sistema depende do recuperador: BM25, o ranking lexical clássico, continua sendo uma linha "
     "de base forte e barata (ROBERTSON; ZARAGOZA, 2009), enquanto embeddings oferecem melhor "
     "recall em paráfrases ao custo de um segundo modelo, mais memória e mais latência. Em um "
     "corpus pequeno, estruturado por cultura e por tópico, a recuperação lexical tende a "
     "funcionar bem porque os termos do domínio — “VPD”, “irrigação”, “míldio”, “umidade” — são "
     "exatamente os que o usuário digita. O Verdant adota BM25 como padrão e mantém o backend por "
     "embeddings como alternativa configurável, sem alterar o restante do pipeline."),
    ("h2", "2.5 Function calling e agentes"),
    ("p",
     "Function calling transforma o modelo em um planejador que pode consultar ferramentas "
     "externas. Toolformer mostrou que modelos podem aprender a chamar APIs e incorporar o "
     "resultado (SCHICK et al., 2023); ReAct mostrou que alternar raciocínio e ação melhora "
     "tarefas que exigem informação externa (YAO et al., 2023). O custo é direto: cada rodada de "
     "ferramenta é uma nova chamada ao modelo, e cada chamada custa prefill e geração. Em uma "
     "placa que gera poucos tokens por segundo, um agente de três rodadas pode levar dezenas de "
     "segundos. O Verdant usa function calling apenas no chat, onde o usuário tolera esperar, e "
     "mantém o laço de controle com uma única chamada e uma única resposta."),
    ("h2", "2.6 Base agronômica e de controle"),
    ("p",
     "O cálculo psicrométrico segue a forma de Magnus-Tetens adotada pela FAO-56: "
     "``es = 0,6108 · exp(17,27 · T / (T + 237,3))`` em kPa, com ``ea = es · UR / 100`` e "
     "``VPD = es − ea`` (ALLEN et al., 1998). O ponto de orvalho usa os coeficientes de Alduchov e "
     "Eskridge (1996) e o índice de calor usa a regressão de Rothfusz (1990). Escolher o VPD como "
     "variável central não é apenas agronômico: é uma forma de reduzir a dimensão do estado que o "
     "modelo precisa interpretar. Em vez de receber temperatura e umidade separadas e ter de "
     "combiná-las, o modelo recebe o VPD já calculado e uma classificação em relação à banda alvo."),
    ("p",
     "Do lado de controle, o projeto usa histerese e saturação, dois elementos clássicos de "
     "sistemas de realimentação (ÅSTRÖM; MURRAY, 2008). A histerese de três amostras evita que "
     "ruído de medição acione a bomba; a saturação garante que nenhum comando ultrapasse limites "
     "físicos. A novidade não está nesses mecanismos, e sim em aplicá-los a um controlador cuja "
     "proposta vem de um modelo probabilístico. O enunciado da disciplina fornece os números de "
     "referência usados como linha de base: cerca de 11 tok/s de pré-preenchimento e 5,6 tok/s de "
     "geração para um modelo 0.8B Q8_0 no UNO Q de 4 GB sem dissipador (ROVAI, 2026)."),
    ("h2", "2.7 Síntese e lacuna"),
    ("p",
     "A literatura cobre bem cada peça isoladamente: edge computing, SLMs, structured output, RAG "
     "e function calling. O que é menos comum é a integração das peças em um controlador físico de "
     "ciclo fechado, com orçamento de memória e de tempo explícito e com uma política "
     "determinística que sobrevive ao modelo. A Tabela 1 resume como as técnicas foram usadas e o "
     "que cada uma garante. A hipótese do trabalho é que essa divisão de trabalho — modelo para "
     "julgamento, código para segurança — é o que torna um SLM utilizável em edge AI aplicada."),
    ("table", {
        "caption": "Tabela 1 — Técnicas de otimização empregadas e o que cada uma garante",
        "headers": ["Técnica", "Mecanismo", "O que garante", "Custo no UNO Q", "Onde é usada"],
        "widths": [3.0, 4.4, 4.2, 3.2, 3.2],
        "rows": [
            ["Structured output",
             "JSON Schema estrito via response_format; decodificação restrita",
             "Sintaxe válida e campos obrigatórios; não garante semântica",
             "Gramática compilada uma vez; sem custo por token relevante",
             "Laço de controle (uma chamada por decisão)"],
            ["Validação + 1 reparo",
             "Checagem de tipos, intervalos e coerência entre campos",
             "Rejeita valores impossíveis e pede correção com os erros verbatim",
             "Uma chamada extra apenas quando falha",
             "Laço de controle"],
            ["RAG BM25",
             "Ranking lexical sobre 22 trechos de 5 fichas locais",
             "Contexto agronômico sem segundo modelo na memória",
             "Milissegundos; sem GPU",
             "Chat e nota de cultura no prompt de decisão"],
            ["Function calling",
             "5 ferramentas com esquema JSON; até 2 rodadas",
             "Dados atuais e acionamento seguro sob demanda",
             "Multiplica chamadas e latência",
             "Somente no chat"],
            ["Entrada multimodal (opcional)",
             "JPEG de webcam em base64 para um segundo llama-server com projetor",
             "Descrição visual da planta sob demanda; fora do laço de controle",
             "Um segundo modelo e um segundo processo na RAM",
             "GET /api/look (desligado por padrão)"],
        ],
        "source": "Fonte: elaborado pelos autores (2026) a partir do código do projeto.",
    }),

    # ------------------------------------------------------------------
    # 3 PROJETO
    # ------------------------------------------------------------------
    ("h1", "3 Projeto do Sistema"),
    ("h2", "3.1 Visão geral e requisitos de projeto"),
    ("p",
     "O Verdant é organizado em três domínios com responsabilidades disjuntas: o MCU, que conversa "
     "com o mundo físico; o MPU, que interpreta o estado e decide; e o Bridge, que transporta "
     "mensagens entre os dois. A separação não é estética. Ela permite que o laço de segurança "
     "continue rodando quando o Linux reinicia, que o modelo seja substituído sem tocar no "
     "firmware e que os testes de lógica rodem em uma estação de trabalho sem hardware. Os "
     "requisitos que guiaram o projeto foram quatro:"),
    ("bullets", [
        "**R1 — Operação offline:** nenhuma função essencial pode depender de rede externa; o "
        "modelo é servido em 127.0.0.1 e o conhecimento é local.",
        "**R2 — Segurança independente do modelo:** limites físicos e comportamento mínimo "
        "implementados fora do SLM, em código determinístico, e duplicados no MCU.",
        "**R3 — Reatividade:** amostragem de 2 s e decisão proativa de 60 s, com reavaliação "
        "antecipada em alerta, pedido manual ou mudança brusca de estado.",
        "**R4 — Observabilidade:** toda decisão, comando, erro e métrica de inferência registrada "
        "em arquivo para auditoria e avaliação posterior.",
    ]),
    ("p",
     "A arquitetura resultante é mostrada na Figura 1. O MCU executa um laço de amostragem fixo de "
     "2 s, mantém a política local e publica telemetria. O MPU recebe a telemetria por callback do "
     "Bridge, deriva o estado climático, grava a linha no CSV e, em cadência própria, consulta o "
     "llama-server. A resposta passa por validação e saturação antes de virar um comando "
     "enfileirado para o MCU. O dashboard lê o estado por HTTP, mas não participa do laço de "
     "controle; o caminho de visão, opcional, também fica fora dele."),
    ("figure", {
        "path": "fig_arquitetura.png",
        "caption": "Figura 1 — Arquitetura do Verdant: MCU, Bridge RPC e MPU",
        "width_cm": 15.8,
        "source": "Fonte: elaborado pelos autores (2026).",
    }),
    ("h2", "3.2 Componentes e conexões"),
    ("p",
     "A Tabela 2 lista os componentes e a pinagem física. Os dois sensores I²C compartilham o "
     "barramento A4/A5 do cabeçalho; o BMP280 é detectado automaticamente em 0x76 ou 0x77, o que "
     "evita depender da configuração do módulo comprado. O DHT22 está previsto no firmware, mas "
     "desabilitado por padrão. Os atuadores são LEDs, escolha explicitamente permitida pelo "
     "enunciado para simular bomba, ventoinha e luz de cultivo sem risco hidráulico."),
    ("table", {
        "caption": "Tabela 2 — Componentes, interfaces e conexões",
        "headers": ["Componente", "Modelo / interface", "Conexão", "Função no sistema"],
        "widths": [3.4, 4.4, 3.8, 5.8],
        "rows": [
            ["Placa", "Arduino UNO Q (QRB2210 + STM32U585)", "USB-C, 5 V",
             "MPU Debian (4 GB) e MCU Zephyr; Bridge RPC entre os dois"],
            ["Temperatura e umidade", "AHT20, I²C", "0x38, barramento A4/A5",
             "Fonte primária de T e UR; CRC8 e 80 ms de conversão"],
            ["Pressão e temperatura", "BMP280, I²C", "0x76 ou 0x77, mesmo barramento",
             "Pressão absoluta, tendência barométrica e segunda temperatura"],
            ["Terceira opinião (opcional)", "DHT22, protocolo bit-bang", "D2",
             "Validação cruzada; desabilitado por padrão (ENABLE_DHT22 = 0)"],
            ["Bomba simulada", "LED verde, PWM", "D5",
             "Irrigação em pulsos de 1 a 15 min, limitada a 20 min por hora"],
            ["Ventoinha simulada", "LED âmbar, PWM", "D6",
             "Ventilação de 20 a 100 %, forçada a 100 % em alerta de calor"],
            ["Luz de cultivo simulada", "LED azul, PWM", "D9",
             "Fotoperíodo entre 6 h e 22 h, 10 a 100 %"],
            ["Interface local", "Matriz 8×13 e botão", "Onboard; D4 com pull-up",
             "Glifos de estado, animação de pensamento, modo local por toque longo"],
        ],
        "source": "Fonte: elaborado pelos autores (2026) a partir de sketch.ino e config.yaml.",
    }),
    ("h2", "3.3 Arquitetura de software"),
    ("p",
     "O software do MPU foi dividido em módulos com dependências em uma única direção: funções "
     "puras de domínio não importam adaptadores, adaptadores importam domínio, e apenas ``main.py`` "
     "conhece o runtime do App Lab. Essa direção é o que torna possível testar agronomia, política, "
     "validação e controlador sem placa, sem llama.cpp e sem Bridge. A Tabela 3 resume os módulos."),
    ("table", {
        "caption": "Tabela 3 — Módulos do MPU e responsabilidades",
        "headers": ["Módulo", "Responsabilidade", "Depende de"],
        "widths": [2.6, 10.2, 4.6],
        "rows": [
            ["utils", "Leitor do subconjunto de YAML usado no config, logging, clamp, JSON seguro",
             "biblioteca padrão"],
            ["agronomy", "VPD, orvalho, umidade absoluta, índice de calor, tendência barométrica, "
             "fusão e validação dos sensores, avaliação contra bandas", "utils"],
            ["policy", "Modelo de comando, orçamento de irrigação, política de limiares com "
             "histerese e sanitização", "utils"],
            ["decision", "Extração de JSON, validação estrita e reparo", "policy, prompts"],
            ["prompts", "Schema da decisão, prompts de decisão, reparo e chat, estimativa de tokens",
             "—"],
            ["inference", "Cliente HTTP do llama-server, retries, circuit breaker e métricas",
             "utils"],
            ["rag", "Chunking de Markdown, índice BM25 e índice de embeddings opcional", "utils"],
            ["tools", "Cinco ferramentas de chat e despacho tolerante a erro", "utils"],
            ["vision", "Captura por webcam, codificação base64 e chamada ao servidor multimodal",
             "inference, utils"],
            ["control", "Orquestração: telemetria, cadência, modelo, fallback, atuação, logs",
             "todos os anteriores"],
            ["storage", "CSV de telemetria, JSONL de decisões e métricas, histórico em memória",
             "utils"],
            ["metrics", "RSS, temperatura do SoC, load, percentis de latência", "utils"],
            ["web", "Doze rotas GET do dashboard, todas com tratamento de erro", "—"],
            ["main", "Composição, Bridge, App loop e flush da fila de comandos", "todos"],
        ],
        "source": "Fonte: elaborado pelos autores (2026) a partir dos módulos em python/.",
    }),
    ("p",
     "O controlador é o único objeto que conhece todos os outros e concentra a concorrência. O "
     "callback do Bridge, o laço do App e as threads do servidor web podem tocar o estado ao mesmo "
     "tempo; a mutação é protegida por um ``RLock`` e as chamadas ao modelo acontecem fora desse "
     "lock, com um segundo lock dedicado à inferência. A razão é prática: uma chamada pode levar "
     "dezenas de segundos, e bloquear o dashboard durante ela produziria a impressão de sistema "
     "travado. O preço é que duas requisições concorrentes ao modelo seriam enfileiradas pelo "
     "llama-server, por isso o cliente tenta adquirir o lock de inferência com timeout curto e "
     "devolve uma mensagem de “ocupado” em vez de esperar."),
    ("h2", "3.4 Fluxo de dados e cadência"),
    ("p",
     "O ciclo completo, do sensor ao log, tem seis passos:"),
    ("numbered", [
        "O MCU amostra AHT20 e BMP280 a cada 2 s, valida o CRC do AHT20 e a faixa física do BMP280, "
        "e aplica a política local se nenhum comando remoto recente existir.",
        "O MCU publica um JSON compacto por ``Bridge.notify(\"telemetry\", ...)``, com no máximo um "
        "envio a cada 1,5 s; eventos (boot, pedido de conselho, troca de modo) usam o mesmo canal.",
        "O callback do MPU distingue evento de observação, atualiza o estado e dispara "
        "``derive_climate``, que funde as temperaturas, calcula VPD, orvalho, umidade absoluta, "
        "índice de calor e tendência, e produz a lista de problemas de sensor.",
        "``assess_climate`` compara o estado com as bandas da cultura ativa e calcula um escore de "
        "estresse ponderado (60 % VPD, 25 % temperatura, 15 % umidade) e uma severidade (ok, watch, "
        "alert).",
        "O ``tick`` do App loop verifica a cadência: primeira decisão, pedido manual, botão, "
        "alerta, 60 s desde a última decisão ou mudança de estado superior a 1,5 °C ou 5 % UR em "
        "10 min. Em caso de decisão, monta o prompt, consulta o modelo, valida, repara no máximo "
        "uma vez e sanitiza; se algo falhar, aplica a política determinística.",
        "O comando é enfileirado no ``BridgeLink``, enviado pelo App loop e aplicado no MCU; o "
        "registro vai para ``decisions.jsonl`` e a telemetria para ``telemetry.csv``.",
    ]),
    ("p",
     "A cadência tem três proteções contra excesso de chamadas: o intervalo mínimo de 20 s entre "
     "decisões, o período de 60 s quando nada mudou e o descarte de telemetria obsoleta após 15 s. "
     "O TTL de 30 s no MCU fecha o ciclo pelo outro lado: um comando antigo deixa de ter "
     "autoridade e a política local volta a valer. O resultado é um sistema em que o MPU pode "
     "ficar lento sem que o MCU fique inseguro."),
    ("h2", "3.5 Escolha e justificativa do modelo"),
    ("p",
     "A escolha do Qwen3.5-0.8B em Q8_0 foi ditada por três números. O primeiro é a memória: o "
     "arquivo do modelo ocupa cerca de 0,9 GB, e a placa tem 4 GB compartilhados entre Linux, KV "
     "cache, processo Python e o próprio llama-server. O segundo é o tempo de geração: o enunciado "
     "reporta cerca de 11 tok/s de pré-preenchimento e 5,6 tok/s de geração para esse modelo na "
     "placa sem dissipador (ROVAI, 2026); um modelo de 2 B no mesmo formato cairia para cerca de "
     "2,5 tok/s, o que tornaria uma decisão de 60 s desconfortável e um chat de três frases "
     "praticamente inutilizável. O terceiro é a qualidade mínima para a tarefa: escolher entre sete "
     "diagnósticos e preencher dez campos é classificação e extração, não raciocínio profundo, e "
     "está dentro do que um modelo de 0,8 B faz de forma confiável quando o formato é restrito."),
    ("p",
     "A quantização Q8_0 foi preferida a Q4 porque o ganho de memória não compensa a perda de "
     "qualidade em um modelo já pequeno, e porque 0,9 GB cabe no orçamento. O contexto foi fixado "
     "em 2048 tokens: o prompt de decisão consome cerca de 150 a 250 tokens estimados pela "
     "heurística de quatro caracteres por token do próprio código (o prompt de sistema tem 691 "
     "caracteres), e o prompt de chat fica abaixo de 600, de modo que 2048 é folgado e mantém o KV "
     "cache pequeno. A geração usa temperatura 0,15 e top_p 0,9; o modo de raciocínio é desligado "
     "tanto no serviço (``--reasoning off``) quanto no cliente (``enable_thinking: false``). O "
     "servidor roda com três dos quatro núcleos e um único slot, deixando um núcleo para o Debian, "
     "o roteador do Bridge e o processo Python."),
    ("p",
     "Os valores medidos na placa substituirão as referências publicadas no fechamento do "
     "relatório: o pré-preenchimento efetivo será registrado como ⟨MEDIR: tempo de prefill por "
     "decisão (ms)⟩ e a geração como ⟨MEDIR: tokens/s de geração medidos na placa (tok/s)⟩. Ambos "
     "são extraídos por scripts/benchmark.py e pelos campos ``prompt_ms`` e ``predicted_tok_per_s`` "
     "gravados em data/decisions.jsonl, e devem ser comparados com os 11 tok/s e 5,6 tok/s de "
     "Rovai (2026)."),
    ("h2", "3.6 Bandas agronômicas por cultura"),
    ("p",
     "As bandas alvo ficam em ``config.yaml`` e são usadas por três consumidores: o prompt de "
     "decisão, a avaliação de estresse e a política de reserva. A Tabela 4 reproduz os valores. A "
     "cultura ativa é o tomate por padrão e pode ser trocada pelo dashboard sem reiniciar o "
     "sistema."),
    ("table", {
        "caption": "Tabela 4 — Bandas alvo por cultura",
        "headers": ["Cultura", "VPD (kPa)", "Temperatura (°C)", "UR (%)", "Risco principal"],
        "widths": [2.6, 2.8, 3.2, 2.4, 6.4],
        "rows": [
            ["Tomate", "0,5 – 1,2", "18 – 27", "60 – 75",
             "Podridão apical com VPD persistentemente baixo; fechamento estomático acima de "
             "1,2 kPa"],
            ["Manjericão", "0,4 – 0,9", "20 – 28", "55 – 70",
             "Murcha rápida em VPD alto; qualidade aromática cai com estresse hídrico"],
            ["Alface", "0,3 – 0,8", "15 – 22", "60 – 80",
             "Pendoamento e sabor amargo com calor; míldio com folha molhada"],
        ],
        "source": "Fonte: config.yaml (plantas) e fichas em data/knowledge/.",
    }),
    ("p",
     "Além das bandas, o projeto define limites de segurança que valem para qualquer cultura: "
     "irrigação inibida com UR abaixo de 35 % ou VPD acima de 1,6 kPa; ventoinha a 100 % acima de "
     "30 °C; alerta de calor em 34 °C; alerta de umidade em 85 %; alerta de frio em 12 °C. Esses "
     "valores são intencionalmente mais conservadores do que as bandas agronômicas, porque a "
     "política determinística precisa errar para o lado seguro."),
    ("h2", "3.7 Decisões de projeto e trade-offs"),
    ("bullets", [
        "**BM25 em vez de embeddings.** O corpus tem cinco fichas e 22 trechos; um índice lexical é "
        "determinístico, não consome memória adicional e não exige um segundo modelo no servidor. O "
        "custo é recall pior em paráfrases, aceito porque o vocabulário do domínio é estável.",
        "**Política local no MCU.** Duplicar limiares em C++ parece redundância, mas é a única forma "
        "de manter o comportamento seguro quando o Linux reinicia ou o MPU fica sobrecarregado. O "
        "custo é manter dois conjuntos de constantes sincronizados.",
        "**Schema plano.** Um objeto JSON aninhado custaria mais tokens e daria ao modelo mais "
        "pontos de erro; o schema tem dez campos escalares e nenhum objeto interno.",
        "**Somente biblioteca padrão no MPU.** O App Lab instala dependências pela rede, e um "
        "controlador não deve falhar no boot porque o PyPI está fora do ar. O custo é reescrever um "
        "cliente HTTP e um leitor de YAML, ambos pequenos e testados.",
        "**Atuadores simulados por LEDs.** Permite testar o laço completo sem risco hidráulico; a "
        "limitação é que a dinâmica física real não é exercitada.",
        "**Visão fora do laço de controle.** Um segundo modelo multimodal na mesma placa competiria "
        "por RAM com o modelo de decisão e não cabe no orçamento de 60 s; por isso o caminho existe, "
        "é testado, mas fica desligado por padrão.",
    ]),
]

SECTIONS += [

    # ------------------------------------------------------------------
    # 4 IMPLEMENTAÇÃO
    # ------------------------------------------------------------------
    ("h1", "4 Implementação"),
    ("h2", "4.1 Hardware, montagem e pinagem"),
    ("p",
     "A montagem ocupa um protoboard pequeno e usa apenas o cabeçalho de 3,3 V da placa. O módulo "
     "AHT20 + BMP280 recebe 3V3 e GND e compartilha SDA/SCL em A4/A5, com pull-ups no próprio "
     "módulo; cada LED tem resistor de 220 Ω em série e o botão liga D4 ao GND, usando o pull-up "
     "interno. A Tabela 5 resume a pinagem efetiva do firmware, e a Figura 2 mostra a ligação "
     "completa. Não há 5 V em nenhum pino do MCU: os pinos usados são de 3,3 V e A0/A1 não são "
     "tolerantes a 5 V."),
    ("table", {
        "caption": "Tabela 5 — Pinagem resumida do Verdant",
        "headers": ["Pino", "Periférico", "Modo", "Observação"],
        "widths": [2.2, 4.0, 3.6, 6.2],
        "rows": [
            ["D5", "LED verde (bomba)", "PWM 0/100 %", "220 Ω para GND; pulso de 1 a 15 min"],
            ["D6", "LED âmbar (ventoinha)", "PWM 20–100 %", "220 Ω; forçado a 100 % no alerta de calor"],
            ["D9", "LED azul (luz)", "PWM 10–100 %", "220 Ω; fotoperíodo entre 6 h e 22 h"],
            ["D4", "Botão", "INPUT_PULLUP", "Toque curto pede decisão; longo (≥ 1,5 s) alterna o modo"],
            ["A4/A5", "SDA/SCL", "I²C 100 kHz", "AHT20 em 0x38; BMP280 em 0x76 ou 0x77"],
            ["D2", "DHT22 (opcional)", "bit-bang", "Desabilitado; exige pull-up de 10 kΩ se ativado"],
            ["3V3/GND", "Alimentação", "—", "3,3 V; nenhum 5 V entra em pino do MCU"],
        ],
        "source": "Fonte: sketch.ino e docs/Technical_Specifications.pdf.",
    }),
    ("figure", {
        "path": "fig_esquematico.png",
        "caption": "Figura 2 — Esquemático de ligação: módulo I²C, três LEDs e botão",
        "width_cm": 15.6,
        "source": "Fonte: elaborado pelos autores (2026) com Pillow.",
    }),
    ("h2", "4.2 Firmware do MCU e drivers I²C"),
    ("p",
     "Os dois drivers foram escritos à mão porque o core Arduino para Zephyr da placa não garante "
     "que bibliotecas de terceiros compilem, e porque os dois chips exigem poucos registradores. O "
     "AHT20 é lido em sete bytes após o comando 0xAC, com espera de 80 ms, verificação do CRC8 de "
     "polinômio 0x31 e do bit de ocupado, e conversão das grandezas de 20 bits. O BMP280 é sondado "
     "em 0x76 e 0x77 pelo identificador em 0xD0, tem os 24 bytes de calibração lidos em 0x88 e é "
     "configurado para 125 ms de espera, filtro desligado e modo normal (0xF5 = 0x40, 0xF4 = 0x27); "
     "a compensação inteira da Bosch usa intermediários de 64 bits e a pressão é descartada fora "
     "da faixa de 300 a 1100 hPa."),
    ("p",
     "A recuperação faz parte do driver: se a leitura do BMP280 falha, o firmware reinicializa o "
     "sensor para recuperar um soluço de barramento, e ``fault`` passa a ``i2c_error`` ou "
     "``aht20_offline``. A política local roda quando não há comando remoto fresco — ``remoteSeen`` "
     "e menos de 30 s desde o último comando — com contadores de confirmação independentes para "
     "seco, quente, úmido e frio, todos exigindo três amostras. O pulso de bomba é uma janela de "
     "tempo (``pumpUntilMs``), de modo que o LED apaga sozinho mesmo que o MPU desapareça. A matriz "
     "8×13 é montada no boot a partir de arte ASCII, com verificação de largura de cada linha."),
    ("h2", "4.3 Software do MPU"),
    ("p",
     "O pacote tem treze módulos, além de ``utils.py``, e nenhuma dependência de terceiros: o "
     "cliente HTTP, o leitor do subconjunto de YAML, o índice BM25, o cálculo psicrométrico e o "
     "servidor de rotas cabem na biblioteca padrão. A composição acontece em ``main.py``, que "
     "instancia o controlador, registra as rotas do brick ``web_ui``, abre o Bridge e entrega ao "
     "runtime um ``user_loop`` chamado cerca de uma vez por segundo. Os comandos atravessam uma "
     "fila de 64 posições drenada nesse loop; se a fila enche, o comando é descartado e contado, "
     "em vez de bloquear o laço. O histórico em memória mantém 240 pontos para o gráfico do "
     "dashboard e a telemetria é rotacionada em 20 mil linhas."),
    ("h2", "4.4 Protocolo Bridge"),
    ("p",
     "O Bridge transporta dois formatos diferentes, e a assimetria é deliberada (Tabela 6). No "
     "sentido MCU→MPU o payload é JSON porque o Python já traz ``json`` na biblioteca padrão e "
     "porque ``null`` representa naturalmente uma leitura ausente. No sentido MPU→MCU o payload é "
     "uma linha CSV de oito inteiros: o MCU não tem biblioteca JSON por padrão, o parser custa "
     "cerca de vinte linhas, o payload é menor no fio e não é ambíguo. O firmware satura tudo o que "
     "recebe, de modo que um comando malformado é ignorado com mensagem no console serial."),
    ("table", {
        "caption": "Tabela 6 — Protocolo Bridge nos dois sentidos",
        "headers": ["Sentido", "Transporte e formato", "Conteúdo", "Motivo da escolha"],
        "widths": [2.6, 4.4, 5.4, 3.6],
        "rows": [
            ["MCU → MPU", "``notify(\"telemetry\", JSON)``",
             "fw, mode, t_aht, rh_aht, t_bmp, p_hpa, t_dht, rh_dht, buttons, pump, fan, light, "
             "glyph, fault, uptime",
             "``json`` está na stdlib; ``null`` marca leitura ausente"],
            ["MCU → MPU", "``notify`` com chave ``event``",
             "boot, advice_request, mode_change", "Mesmo canal, discriminado pela chave"],
            ["MPU → MCU", "``call(\"apply_command\", CSV)``", "po, pm, fo, fp, lo, lp, gl, src",
             "Sem biblioteca JSON no MCU; 8 inteiros, parser mínimo"],
            ["MPU → MCU", "``call(\"thinking\", 0|1)``", "Animação de varredura na matriz",
             "Sinaliza espera sem tocar atuadores"],
        ],
        "source": "Fonte: sketch.ino, python/control.py e docs/Technical_Specifications.pdf.",
    }),
    ("h2", "4.5 Integração do SLM e engenharia de prompt"),
    ("p",
     "O prompt de decisão tem duas mensagens. A de sistema, com 691 caracteres, enuncia seis regras "
     "numeradas e mutuamente exclusivas — prioridade do VPD, irrigar só com ar seco, ventilar com "
     "calor ou excesso de umidade, luz apenas se pedida, falha de sensor impede atuação, conselho "
     "em português com até 100 caracteres. A de usuário tem quatro linhas: cultura e metas, leitura "
     "atual com tendência barométrica, estado de cada grandeza com escore de estresse e, quando "
     "disponível, uma nota de cultura de até 120 caracteres recuperada por BM25. O total fica entre "
     "150 e 250 tokens estimados pela heurística de quatro caracteres por token, e o código avisa "
     "quando a estimativa passa de 900."),
    ("p",
     "A chamada usa ``response_format`` com JSON Schema estrito, dez campos escalares e "
     "``additionalProperties: false``; se o build recusar o schema com erro 4xx, a chamada é "
     "repetida em modo ``json_object`` e a garantia passa a ser apenas a validação. A validação "
     "confere tipos, intervalos e cinco regras cruzadas — bomba ligada exige minutos maiores que "
     "zero, bomba desligada exige zero, ventoinha ligada exige ao menos 20 %, luz ligada exige ao "
     "menos 10 %, e diagnóstico de falha proíbe irrigação. Havendo erros, o prompt de reparo "
     "reenvia a resposta ruim com a lista literal dos erros e pede apenas o JSON corrigido; existe "
     "uma tentativa, com ``max_tokens`` 260, e depois disso a decisão cai na política "
     "determinística."),
    ("h2", "4.6 Tratamento de erros e degradação"),
    ("p",
     "O cliente de inferência trata falhas em três níveis. Erros de transporte e 5xx são "
     "repetidos uma vez com espera crescente; erros 4xx não são repetidos; e três falhas "
     "consecutivas abrem um circuit breaker com 60 s de espera, durante os quais as chamadas são "
     "recusadas sem tocar a rede. O tempo limite é de 90 s por requisição. A extração de JSON "
     "tolera cerca Markdown e prosa ao redor, porque essas foram as falhas observadas na prática. "
     "Na camada de controle, qualquer exceção vira uma decisão de fallback: o laço nunca morre, e "
     "o comando aplicado é sempre saturado. No dashboard, cada rota devolve ``ok: false`` com a "
     "mensagem do erro em vez de um código 500, porque uma pilha de exceção na tela é pior para a "
     "demonstração do que um cartão desatualizado."),
    ("h2", "4.7 Entrada multimodal (opcional)"),
    ("p",
     "A quarta técnica de otimização é a entrada multimodal, implementada em ``vision.py`` e "
     "exposta em ``GET /api/look``. O comando de captura configurado "
     "(``fswebcam -q -r 640x480 --jpeg 85 -``) devolve um JPEG em stdout; o módulo valida cabeçalho "
     "e tamanho, codifica em base64 e envia uma mensagem com ``image_url`` em data URL para um "
     "segundo llama-server em 127.0.0.1:8081, carregado com um GGUF que inclui projetor "
     "multimodal. A resposta é limitada a 120 tokens e a duas frases em português, e o módulo nunca "
     "levanta exceção: sem câmera, binário ou servidor, devolve ``available: false`` com o motivo."),
    ("p",
     "O caminho fica desligado por padrão (``vision.enabled: false``) e fora do laço de controle "
     "por três razões: um servidor atende um modelo por vez e um segundo modelo exige um segundo "
     "processo; a placa tem 4 GB compartilhados e o modelo de decisão tem prioridade absoluta sobre "
     "a RAM; e uma inferência visual compete pelo mesmo barramento de memória do laço que precisa "
     "responder em até 60 s. O código é coberto por testes com captura e cliente falsos; o que "
     "falta é medir a qualidade das descrições na placa, tarefa listada na Seção 7."),

    # ------------------------------------------------------------------
    # 5 TESTES
    # ------------------------------------------------------------------
    ("h1", "5 Testes e Avaliação"),
    ("h2", "5.1 Metodologia"),
    ("p",
     "A avaliação tem duas frentes. A primeira é a suíte automatizada: 190 testes ``unittest`` "
     "executados com ``python -m unittest discover -s tests``, sem placa e sem modelo, cobrindo "
     "parser de configuração, psicrometria, validação cruzada de sensores, histerese e orçamento de "
     "irrigação, extração e validação de JSON, chunking e BM25, cliente HTTP com servidor falso, "
     "circuit breaker, laço completo com modelo falso, rotas do dashboard com o brick substituído "
     "por um stub e o caminho de visão com captura simulada. A segunda é a campanha na placa, "
     "descrita na Tabela 7, que exercita o sistema montado com o modelo real."),
    ("p",
     "Os testes de integração usam um servidor HTTP local que devolve respostas programadas — JSON "
     "válido, JSON inválido, 500, atraso — e um modelo falso com comandos fixos. Isso permite "
     "afirmar que o sistema se comporta como prometido antes de ligar o hardware, e é o que torna o "
     "fallback verificável: ele é testado sem que exista um modelo para falhar."),
    ("h2", "5.2 Métricas"),
    ("p",
     "As métricas de desempenho vêm de três fontes. ``scripts/benchmark.py`` mede, na placa, o "
     "custo de prefill em função do tamanho do prompt, a taxa de JSON válido em texto puro, "
     "``json_object`` e ``json_schema``, e a latência da decisão real em três cenários. O arquivo "
     "``data/decisions.jsonl`` registra, por decisão, a origem (``llm``, ``fallback``, ``manual``, "
     "``safety``), o número de reparos, a estimativa de tokens do prompt, a latência do modelo e a "
     "latência fim-a-fim. O arquivo ``data/metrics.jsonl`` registra a cada 30 s o RSS do processo, "
     "a temperatura do SoC, o load average, os percentis de latência e os contadores acumulados. "
     "As métricas de qualidade agronômica são o escore de estresse, o tempo percentual dentro da "
     "banda e a contagem de violações do orçamento de irrigação, que deve ser zero."),
    ("h2", "5.3 Cenários de teste"),
    ("table", {
        "caption": "Tabela 7 — Cenários de teste na placa e resultados esperados",
        "headers": ["#", "Cenário", "Estímulo", "Resposta esperada", "Resultado observado"],
        "widths": [0.8, 2.8, 3.4, 4.8, 4.2],
        "rows": [
            ["1", "Boot sem modelo", "llama-server parado",
             "Primeira decisão pelo fallback em até um ciclo; dashboard ativo",
             "⟨MEDIR: origem da primeira decisão e latência (ms)⟩"],
            ["2", "Modelo lento", "Atraso artificial acima do timeout",
             "Timeout, uma repetição, breaker aberto; comando do fallback",
             "⟨MEDIR: latência até o comando (s)⟩"],
            ["3", "JSON inválido", "Resposta truncada",
             "Um reparo; se falhar de novo, fallback",
             "⟨MEDIR: taxa de reparo bem-sucedido (%)⟩"],
            ["4", "Sensor desconectado", "SDA do AHT20 aberto",
             "fault = aht20_offline, glifo de falha, irrigação inibida",
             "⟨MEDIR: tempo até o glifo de falha (s)⟩"],
            ["5", "Telemetria obsoleta", "App do MCU parado",
             "MPU para de decidir; MCU assume pela política local em 30 s",
             "⟨MEDIR: tempo até a política local assumir (s)⟩"],
            ["6", "Modo local", "Toque longo em D4",
             "mode = local na telemetria; MPU deixa de comandar",
             "⟨MEDIR: confirmação de mode_change no log⟩"],
            ["7", "Orçamento esgotado", "Pedidos manuais repetidos",
             "Recusa com orçamento restante zero",
             "⟨MEDIR: minutos até esgotar o orçamento (min)⟩"],
            ["8", "Calor extremo", "T acima de 34 °C",
             "Ventoinha a 100 %, severity alert, glifo de calor",
             "⟨MEDIR: latência da sobrescrita térmica (ms)⟩"],
            ["9", "Chat com ferramenta", "“Devo irrigar o tomate hoje?”",
             "Resposta em português e chamada de ferramenta registrada",
             "⟨MEDIR: rodadas de ferramenta e latência (s)⟩"],
        ],
        "source": "Fonte: elaborado pelos autores (2026). Os resultados são preenchidos na campanha "
                  "de medição descrita no Apêndice A.",
    }),
    ("h2", "5.4 Falhas, confiabilidade e limites da avaliação"),
    ("p",
     "A avaliação de confiabilidade é qualitativa em parte: não há tempo hábil para estimar taxa de "
     "falha em campo, e o relatório não apresenta MTBF. O que se pode afirmar é que cada modo de "
     "falha conhecido tem um teste correspondente e uma resposta definida — modelo ausente, lento "
     "ou incoerente, sensor ausente, telemetria velha, Bridge indisponível, câmera ausente. O teste "
     "de 24 h contínuas (C6) ainda precisa ser executado; sem ele, a afirmação sobre perda de "
     "telemetria fica como pendência. A Tabela 7 é, portanto, um protocolo: as colunas de resultado "
     "são preenchidas na campanha, não estimadas por analogia."),

    # ------------------------------------------------------------------
    # 6 RESULTADOS
    # ------------------------------------------------------------------
    ("h1", "6 Resultados e Discussão"),
    ("h2", "6.1 Resultados dos testes automatizados"),
    ("p",
     "A suíte termina com 190 testes aprovados e sem dependência de hardware, o que sustenta três "
     "afirmações do projeto: o laço fecha mesmo sem modelo, porque o controlador é testado com "
     "cliente falso; a saturação é um ponto único verificável, porque todos os comandos passam por "
     "``sanitize``; e o fallback tem histerese testada, porque a política é exercitada com séries "
     "de amostras construídas para violar e depois respeitar cada limiar. Nenhum teste toca a "
     "placa, o que é uma limitação e uma virtude: garante repetibilidade, mas não substitui a "
     "campanha elétrica."),
    ("h2", "6.2 Desempenho: referência publicada e projeção de orçamento"),
    ("p",
     "Os únicos números de desempenho disponíveis antes da campanha são os publicados no enunciado "
     "para o UNO Q de 4 GB sem dissipador: cerca de 11 tok/s de pré-preenchimento e 5,6 tok/s de "
     "geração para um modelo 0.8B em Q8_0 (ROVAI, 2026). Eles permitem uma projeção aritmética, não "
     "uma medição. Com prompt de 150 a 250 tokens, o prefill custa entre 14 e 23 s; com resposta "
     "JSON de 60 a 110 tokens, a geração custa entre 11 e 20 s. A decisão fim-a-fim ficaria, "
     "portanto, entre 25 e 43 s — dentro da cadência de 60 s, mas acima da meta de p95 de 30 s em "
     "boa parte dos casos. Essa projeção explica duas escolhas de projeto: o limite de 220 tokens "
     "na decisão e a nota de cultura truncada em 120 caracteres. Medições reais substituirão a "
     "projeção: ⟨MEDIR: latência p50 da decisão (ms)⟩, ⟨MEDIR: latência p95 da decisão (ms)⟩, "
     "⟨MEDIR: tokens/s de geração (tok/s)⟩ e ⟨MEDIR: RSS do processo Python (MB)⟩."),
    ("p",
     "A taxa de acerto do formato também é uma incógnita até a medição. A literatura sugere que a "
     "decodificação restrita praticamente elimina erro sintático (WILLARD; LOUF, 2023), mas a "
     "validação semântica ainda encontra violações: ⟨MEDIR: taxa de JSON válido sem reparo (%)⟩ e "
     "⟨MEDIR: taxa de fallback (%)⟩. Se a taxa de fallback ficar acima de 30 %, a leitura honesta é "
     "que o modelo não está agregando valor suficiente para o custo de energia e latência, e a "
     "resposta de engenharia é reduzir o escopo do modelo — não afrouxar a validação."),
    ("h2", "6.3 Discussão"),
    ("p",
     "Três resultados independem da campanha. O primeiro é arquitetural: separar julgamento "
     "(modelo) de autoridade (código) permitiu construir um controlador cujo pior caso é conhecido "
     "— a política de limiares — e cujo caso nominal é mais informativo. O segundo é metodológico: "
     "tratar o modelo como componente não confiável tornou o sistema testável sem ele, e essa "
     "propriedade é o que permite iterar no prompt sem medo de quebrar a segurança. O terceiro é "
     "econômico: o custo marginal de uma decisão é energia e latência, não uma chamada de API, e "
     "isso muda o desenho do produto — o sistema pode decidir com frequência, desde que a "
     "frequência caiba no orçamento térmico."),
    ("p",
     "As escolhas discutíveis são conhecidas. BM25 perde recall em paráfrases; o DHT22 foi "
     "desabilitado porque o core Zephyr não oferece ``pulseIn()`` e o bit-bang com ``micros()`` não "
     "é confiável em todas as revisões de firmware; a política local no MCU duplica constantes e "
     "exige disciplina de sincronização; e o CSV no sentido MPU→MCU é uma assimetria que um "
     "revisor pode estranhar, mas que troca uma biblioteca JSON no firmware por vinte linhas de "
     "parser. Nenhuma dessas escolhas é gratuita, e todas estão registradas no código e nas "
     "especificações técnicas."),
    ("h2", "6.4 Ameaças à validade"),
    ("p",
     "Quatro ameaças merecem registro. A primeira é a simulação dos atuadores: LEDs exercitam a "
     "lógica, não a hidráulica, e não há como afirmar nada sobre vazão ou inércia térmica. A "
     "segunda é a amostra: os cenários da Tabela 7 são poucos e escolhidos pelos autores. A "
     "terceira é a sensibilidade ao prompt: um modelo de 0,8 B muda de comportamento com variações "
     "pequenas de redação, e os resultados de uma campanha não se transferem automaticamente para "
     "outro texto de sistema. A quarta é térmica: sem dissipador, a placa reduz a frequência sob "
     "carga sustentada, e a latência medida em rajada pode ser melhor do que a latência em regime."),

    # ------------------------------------------------------------------
    # 7 FUTUROS E CONCLUSÕES
    # ------------------------------------------------------------------
    ("h1", "7 Trabalhos Futuros e Conclusões"),
    ("h2", "7.1 Trabalhos futuros"),
    ("p",
     "O trabalho deixa quatro frentes abertas. A primeira é a medição que este relatório "
     "deliberadamente não inventa: executar a campanha da Tabela 7, rodar o teste de 24 h e "
     "publicar os números com a mesma metodologia descrita na Seção 5. A segunda é a visão: o "
     "caminho multimodal está implementado e desligado; falta quantificar a qualidade das "
     "descrições na placa, comparar o custo de RAM de um segundo servidor e estudar a fusão entre "
     "visão e sensores na política — por exemplo, usar a detecção de murcha para encurtar a "
     "histerese de irrigação. Um desdobramento natural é um detector de pragas com RAG visual, em "
     "que a descrição da imagem consulta fichas ilustradas."),
    ("p",
     "A terceira frente é a recuperação: trocar BM25 por embeddings exige um segundo modelo, mas "
     "mediria o ganho real de recall em um corpus maior, com fichas escritas por terceiros. A "
     "quarta é o controle: atuadores reais, mais de uma zona de cultivo e um modelo de política "
     "destilado a partir dos registros de decisão — o que reduziria a dependência do SLM sem "
     "eliminar a interface em linguagem natural."),
    ("h2", "7.2 Conclusões"),
    ("p",
     "O Verdant mostra que um SLM de 0,8 B cabe em um controlador de estufa quando o sistema é "
     "projetado para desconfiar dele. A contribuição não é o modelo, e sim o arranjo: política "
     "local no microcontrolador, validação estrita com um reparo, saturação em ponto único, "
     "fallback determinístico e observabilidade de cada decisão. Esse arranjo permite que o modelo "
     "falhe, demore ou alucine sem consequência física, e é o que torna a proposta defensável em "
     "edge AI aplicada."),
    ("p",
     "O que falta é evidência quantitativa, e ela está identificada: latência, vazão, memória, "
     "temperatura, taxa de fallback e aderência agronômica. Os espaços ⟨MEDIR⟩ deste relatório não "
     "são lacunas de redação; são o mapa exato do que a bancada precisa responder. Se os números "
     "confirmarem a projeção da Seção 6.2, o sistema entrega decisões em menos de um minuto com "
     "custo de nuvem zero; se não confirmarem, o mesmo arranjo indica onde cortar — prompt, "
     "contexto ou escopo do modelo — sem tocar na segurança."),

    # ------------------------------------------------------------------
    # DECLARAÇÃO
    # ------------------------------------------------------------------
    ("h1", "Declaração de uso de ferramentas de IA"),
    ("p",
     "Conforme a exigência de integridade acadêmica da disciplina, declaramos que o código, os "
     "testes e a documentação deste projeto foram produzidos com o auxílio do agente de "
     "programação DeepSeek Harness, sob especificação, revisão e validação dos autores. O agente "
     "foi usado para redigir módulos, propor testes e revisar o texto; a definição do problema, as "
     "escolhas de arquitetura, a montagem elétrica e a análise dos resultados são de "
     "responsabilidade dos autores. Todo o código de domínio é coberto por testes automatizados "
     "executáveis por terceiros, e nenhum número de desempenho foi estimado ou inventado: os "
     "valores pendentes estão marcados com ⟨MEDIR⟩ e o procedimento de obtenção está descrito no "
     "Apêndice A."),

    # ------------------------------------------------------------------
    # REFERÊNCIAS
    # ------------------------------------------------------------------
    ("h1", "Referências"),
    ("refs", [
        "ALLEN, R. G.; PEREIRA, L. S.; RAES, D.; SMITH, M. **Crop evapotranspiration: guidelines "
        "for computing crop water requirements**. Rome: FAO, 1998. (FAO Irrigation and Drainage "
        "Paper, 56).",

        "ALDUCHOV, O. A.; ESKRIDGE, R. E. Improved Magnus form approximation of saturation vapor "
        "pressure. **Journal of Applied Meteorology**, v. 35, n. 4, p. 601–609, 1996.",

        "ÅSTRÖM, K. J.; MURRAY, R. M. **Feedback systems: an introduction for scientists and "
        "engineers**. Princeton: Princeton University Press, 2008.",

        "DETTMERS, T.; ZETTLEMOYER, L. The case for 4-bit precision: k-bit inference scaling laws. "
        "In: INTERNATIONAL CONFERENCE ON MACHINE LEARNING (ICML), 40., 2023, Honolulu. "
        "**Proceedings […]**. 2023. p. 4330–4353.",

        "GENG, S.; JOSIFOSKI, M.; PEYRARD, M.; WEST, R. Grammar-constrained decoding for structured "
        "NLP tasks without finetuning. In: CONFERENCE ON EMPIRICAL METHODS IN NATURAL LANGUAGE "
        "PROCESSING (EMNLP), 2023, Singapore. **Proceedings […]**. 2023. p. 10932–10952.",

        "GGML-ORG. **llama.cpp: LLM inference in C/C++**. GitHub, 2026. Disponível em: "
        "https://github.com/ggml-org/llama.cpp. Acesso em: 8 dez. 2026.",

        "LEWIS, P. et al. Retrieval-augmented generation for knowledge-intensive NLP tasks. In: "
        "ADVANCES IN NEURAL INFORMATION PROCESSING SYSTEMS (NeurIPS), 33., 2020. "
        "**Proceedings […]**. 2020. p. 9459–9474.",

        "LU, Z. et al. **Small language models: survey, measurements, and insights**. arXiv "
        "preprint 2409.15790, 2024.",

        "QWEN TEAM. **Qwen3 technical report**. arXiv preprint 2505.09388, 2025.",

        "ROBERTSON, S.; ZARAGOZA, H. The probabilistic relevance framework: BM25 and beyond. "
        "**Foundations and Trends in Information Retrieval**, v. 3, n. 4, p. 333–389, 2009.",

        "ROTHFUSZ, L. P. **The heat index equation (or, more than you ever wanted to know about "
        "heat index)**. Fort Worth: National Weather Service, Southern Region, 1990. (Technical "
        "Attachment SR/SSD 90-23).",

        "ROVAI, M. **Generative AI at the edge**: material didático e enunciado do projeto final. "
        "Itajubá: IESTI05 — Edge AI Engineering, UNIFEI, 2026.",

        "SATYANARAYANAN, M. The emergence of edge computing. **Computer**, v. 50, n. 1, p. 30–39, "
        "2017.",

        "SCHICK, T. et al. Toolformer: language models can teach themselves to use tools. In: "
        "ADVANCES IN NEURAL INFORMATION PROCESSING SYSTEMS (NeurIPS), 36., 2023. "
        "**Proceedings […]**. 2023.",

        "SHAMSHIRI, R. R. et al. Advances in greenhouse automation and controlled environment "
        "agriculture: a transition to plant factories and urban agriculture. **International "
        "Journal of Agricultural and Biological Engineering**, v. 11, n. 1, p. 1–22, 2018.",

        "SHI, W.; CAO, J.; ZHANG, Q.; LI, Y.; XU, L. Edge computing: vision and challenges. "
        "**IEEE Internet of Things Journal**, v. 3, n. 5, p. 637–646, 2016.",

        "WARDEN, P.; SITUNAYAKE, D. **TinyML**: machine learning with TensorFlow Lite on Arduino "
        "and ultra-low-power microcontrollers. Sebastopol: O'Reilly, 2019.",

        "WILLARD, B. T.; LOUF, R. **Efficient guided generation for large language models**. arXiv "
        "preprint 2307.09702, 2023.",

        "YAO, S. et al. ReAct: synergizing reasoning and acting in language models. In: "
        "INTERNATIONAL CONFERENCE ON LEARNING REPRESENTATIONS (ICLR), 11., 2023. "
        "**Proceedings […]**. 2023.",

        "ZHOU, Z. et al. Edge intelligence: paving the last mile of artificial intelligence with "
        "edge computing. **Proceedings of the IEEE**, v. 107, n. 8, p. 1738–1762, 2019.",
    ]),

    # ------------------------------------------------------------------
    # APÊNDICE A
    # ------------------------------------------------------------------
    ("h1", "Apêndice A — Como reproduzir"),
    ("p",
     "O repositório é autossuficiente: nenhum serviço externo é necessário além do modelo GGUF. A "
     "reprodução completa, do zero aos números deste relatório, segue oito passos."),
    ("numbered", [
        "Copiar o app para a placa com ``scp -r verdant_greenhouse "
        "arduino@<ip>:~/ArduinoApps/`` e abri-lo no App Lab; a raiz deve conter ``app.yaml``, "
        "``config.yaml``, ``python/`` e ``sketch/``.",
        "Compilar e gravar o sketch; o console serial a 115200 deve exibir "
        "``[verdant] AHT20=ok BMP280=ok``. Antes disso, ``i2cdetect -y 1`` deve mostrar 0x38 e "
        "0x76/0x77.",
        "Instalar o llama.cpp e o modelo com ``bash scripts/install_llama.sh``; o serviço systemd "
        "sobe com ``-c 2048 -t 3 -np 1 --reasoning off`` e escuta apenas em 127.0.0.1:8080.",
        "Verificar ``curl -s http://127.0.0.1:8080/health`` e uma inferência manual em "
        "``/v1/chat/completions`` antes de subir o app.",
        "Rodar os testes no PC ou na placa com ``python -m unittest discover -s tests``; o resumo "
        "deve terminar em ``OK`` com 190 testes.",
        "Subir o app com ``arduino-app-cli app start ~/ArduinoApps/verdant_greenhouse`` e conferir "
        "no log as linhas de inicialização, o RAG (``backend=bm25 chunks=22``) e a primeira decisão "
        "em ``data/decisions.jsonl``.",
        "Executar ``python3 scripts/benchmark.py --runs 3`` na placa, copiar "
        "``docs/benchmark_results.csv`` e preencher os ``⟨MEDIR⟩`` da Tabela 7 e da Seção 6 com os "
        "valores de ``p50_ms``, ``p95_ms``, ``gen_tok_s``, ``valid_json_rate`` e, em "
        "``data/metrics.jsonl``, ``rss_mb`` e ``cpu_temp_c``.",
        "Regenerar os documentos com ``python docs/build_report.py`` e converter para PDF; "
        "conferir que não sobrou nenhum ``⟨MEDIR⟩`` e que a página 1 abre com a acentuação "
        "correta.",
    ]),
    ("p",
     "Para a extensão multimodal, acrescente ao passo 3 um segundo serviço em 8081 com um GGUF que "
     "inclua o projetor ``mmproj``, instale ``fswebcam`` e mude ``vision.enabled`` para ``true``; a "
     "rota ``/api/look`` passa a responder descrições, e o restante do sistema não muda. O modo "
     "local pode ser verificado sem modelo: basta manter o botão D4 pressionado por mais de 1,5 s "
     "e observar ``mode: local`` na telemetria e a política do MCU assumindo o controle."),
]


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    upto = None
    out = DOCX_PATH
    if "--upto" in argv:
        upto = int(argv[argv.index("--upto") + 1])
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]

    sections = list(SECTIONS)
    if upto is not None:
        seen = 0
        cut = len(sections)
        for index, (kind, _value) in enumerate(sections):
            if kind == "h1":
                seen += 1
                if seen > upto:
                    cut = index
                    break
        sections = sections[:cut]

    path, words, placeholders, _ = build_report(sections, out)
    print(f"DOCX: {path}")
    print(f"Palavras (corpo + tabelas + referências): {words}")
    print(f"Placeholders ⟨MEDIR⟩: {placeholders}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
