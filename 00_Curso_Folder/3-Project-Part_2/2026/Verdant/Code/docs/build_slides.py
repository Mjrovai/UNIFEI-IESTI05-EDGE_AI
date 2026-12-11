"""Gera as cartelas (imagens) do vídeo a partir dos números reais medidos.

Sem rosto na câmera: o vídeo é montado com estas cartelas + trechos de tela
(terminal) + filmagem das mãos na bancada. As imagens saem em docs/slides/ com
1920x1080, prontas para arrastar no PowerPoint.
"""

from __future__ import annotations

import os

from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "slides")
os.makedirs(OUT, exist_ok=True)

W, H = 1920, 1080
BG = "#0f1412"
PANEL = "#171f1c"
INK = "#e8efe9"
MUTED = "#8fa79a"
GREEN = "#46d17d"
AMBER = "#f5b83d"
BLUE = "#5aa9f5"

FONT_DIR = r"C:\Windows\Fonts"


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    for candidate in (name, "segoeui.ttf", "arial.ttf"):
        path = os.path.join(FONT_DIR, candidate)
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def base_canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, W, 8], fill=GREEN)
    return img, draw


def footer(draw: ImageDraw.ImageDraw, text: str) -> None:
    draw.text((90, H - 70), text, font=font("segoeui.ttf", 26), fill=MUTED)


# --- 1. capa -----------------------------------------------------------------
def slide_title() -> None:
    img, draw = base_canvas()
    draw.text((90, 250), "VERDANT", font=font("segoeuib.ttf", 150), fill=GREEN)
    draw.text((96, 430), "Estufa inteligente com SLM local no Arduino UNO Q",
              font=font("segoeui.ttf", 52), fill=INK)
    draw.text((96, 520), "IESTI05 — Edge AI Engineering · UNIFEI · 2026",
              font=font("segoeui.ttf", 34), fill=MUTED)
    draw.text((96, 640), "Melissa Silvano Pereira — 2024005294",
              font=font("segoeui.ttf", 36), fill=INK)
    footer(draw, "Repositório do projeto · 235 testes automatizados · inferência local")
    img.save(os.path.join(OUT, "01_capa.png"))


# --- 2. o problema: por que VPD ---------------------------------------------
def slide_vpd() -> None:
    img, draw = base_canvas()
    draw.text((90, 90), "O problema: umidade sozinha não diz nada",
              font=font("segoeuib.ttf", 62), fill=INK)

    rows = [
        ("Meio-dia", "30 °C", "70 %", "VPD 1,27 kPa", "ar SECO", AMBER),
        ("Manhã", "20 °C", "70 %", "VPD 0,70 kPa", "confortável", GREEN),
    ]
    y = 280
    for label, temp, rh, vpd, verdict, colour in rows:
        draw.rounded_rectangle([90, y, W - 90, y + 150], 18, fill=PANEL)
        draw.text((130, y + 45), label, font=font("segoeui.ttf", 40), fill=MUTED)
        draw.text((420, y + 45), temp, font=font("segoeui.ttf", 40), fill=INK)
        draw.text((700, y + 45), rh, font=font("segoeui.ttf", 40), fill=INK)
        draw.text((960, y + 45), vpd, font=font("segoeui.ttf", 40), fill=colour)
        draw.text((1450, y + 45), verdict, font=font("segoeui.ttf", 40), fill=colour)
        y += 180

    draw.text((90, 700), "Mesma umidade, demandas opostas.", font=font("segoeuib.ttf", 44), fill=INK)
    draw.text((90, 780), "VPD = es(T) − es(T)·UR/100 ,  es = 0,6108·exp(17,27·T/(T+237,3))",
              font=font("segoeui.ttf", 34), fill=MUTED)
    draw.text((90, 850), "Bandas alvo: tomate 0,5–1,2 · manjericão 0,4–0,9 · alface 0,3–0,8 kPa",
              font=font("segoeui.ttf", 34), fill=GREEN)
    footer(draw, "FAO-56 (Allen et al., 1998) para a pressão de vapor de saturação")
    img.save(os.path.join(OUT, "02_vpd.png"))


# --- 3. arquitetura ----------------------------------------------------------
def slide_arch() -> None:
    img, draw = base_canvas()
    draw.text((90, 80), "Arquitetura: dois cérebros, um barramento",
              font=font("segoeuib.ttf", 58), fill=INK)

    boxes = [
        (90, 240, 520, 620, "MCU — STM32U585", [
            "AHT20 0x38 · BMP280 0x76",
            "SDA/SCL dedicados",
            "LEDs D5/D6/D9 + matriz 8×13",
            "política local (3 amostras)",
            "assume após 30 s sem MPU",
        ], GREEN),
        (700, 240, 1130, 620, "Bridge RPC", [
            "telemetria: 8 floats",
            "eventos: 1 inteiro",
            "comando: 7 inteiros",
            "sem string (MsgPack)",
        ], AMBER),
        (1310, 240, 1830, 620, "MPU — QRB2210", [
            "VPD, orvalho, validação cruzada",
            "prompt ~150 tokens → llama-server",
            "JSON Schema + validação + reparo",
            "sanitize: orçamento de água",
            "fallback determinístico",
        ], BLUE),
    ]
    for x1, y1, x2, y2, title, bullets, colour in boxes:
        draw.rounded_rectangle([x1, y1, x2, y2], 20, fill=PANEL, outline=colour, width=3)
        draw.text((x1 + 28, y1 + 26), title, font=font("segoeuib.ttf", 38), fill=colour)
        y = y1 + 100
        for bullet in bullets:
            draw.text((x1 + 28, y), "· " + bullet, font=font("segoeui.ttf", 27), fill=INK)
            y += 54

    draw.text((90, 720), "Modelo: Qwen3.5-0.8B Q8_0 (797 MB) em llama.cpp — 127.0.0.1:8080",
              font=font("segoeui.ttf", 34), fill=INK)
    draw.text((90, 780), "Cliente descobre o endpoint em 4 endereços (container ≠ host no App Lab)",
              font=font("segoeui.ttf", 34), fill=MUTED)
    footer(draw, "Figura completa no Technical_Specifications.pdf")
    img.save(os.path.join(OUT, "03_arquitetura.png"))


# --- 4. resultados medidos ---------------------------------------------------
def slide_results() -> None:
    img, draw = base_canvas()
    draw.text((90, 80), "Resultados medidos nesta placa", font=font("segoeuib.ttf", 58), fill=INK)

    rows = [
        ("Temperatura / umidade", "26,1 °C  ·  70,5 %", GREEN),
        ("Pressão absoluta", "922,96 hPa (Itajubá, ~850 m)", GREEN),
        ("Dispositivos I2C", "2 — AHT20 em 0x38, BMP280 em 0x76", GREEN),
        ("Decisão com o SLM", "35,2 s (10 campos JSON validados)", AMBER),
        ("Decisão em fallback", "1,6 s (política determinística)", GREEN),
        ("Testes automatizados", "231, sem hardware", GREEN),
        ("Código", "15 módulos · 3.969 linhas · firmware 666", MUTED),
    ]
    y = 210
    for label, value, colour in rows:
        draw.rounded_rectangle([90, y, W - 90, y + 88], 12, fill=PANEL)
        draw.text((130, y + 24), label, font=font("segoeui.ttf", 32), fill=MUTED)
        draw.text((820, y + 24), value, font=font("segoeuib.ttf", 32), fill=colour)
        y += 100

    footer(draw, "Latências medidas no UNO Q 4 GB · prefill ~8 tok/s · geração ~4,5 tok/s")
    img.save(os.path.join(OUT, "04_resultados.png"))


if __name__ == "__main__":
    slide_title()
    slide_vpd()
    slide_arch()
    slide_results()
    print("geradas em", OUT)
    for name in sorted(os.listdir(OUT)):
        print(" ", name)
