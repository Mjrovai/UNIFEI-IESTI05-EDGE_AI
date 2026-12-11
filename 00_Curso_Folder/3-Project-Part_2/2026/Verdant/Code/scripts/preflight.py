"""Final sanity check before packaging: encodings, links between files, tests."""

from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "python") not in sys.path:
    sys.path.insert(0, str(ROOT / "python"))
problems: list[str] = []

# 1. Every text fixture must be valid UTF-8 and free of double-encoding markers.
TEXT_SUFFIXES = {".md", ".yaml", ".yml", ".py", ".txt", ".json", ".jsonl", ".css", ".js", ".html", ".ino"}
CHECKED_DIRS = {"python", "assets", "tests", "sketch", "services", "data", "docs", "scripts"}
SELF = pathlib.Path(__file__).name

for path in sorted(ROOT.rglob("*")):
    if path.is_dir() or "__pycache__" in path.parts or path.suffix not in TEXT_SUFFIXES:
        continue
    if path.name in {SELF, "check_encoding.py", "repair_encoding.py"}:
        continue  # these files contain the marker strings on purpose
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        problems.append(f"{path.relative_to(ROOT)}: nao e UTF-8 valido ({exc})")
        continue
    if "\ufeff" in text:
        problems.append(f"{path.relative_to(ROOT)}: contem BOM")
    for marker in ("Ã£", "Ã©", "â”", "Ã§", "Ãµ"):
        if marker in text:
            problems.append(f"{path.relative_to(ROOT)}: possivel dupla codificacao ({marker!r})")
            break

# 2. Deliverable PDFs must exist and be non-trivial.
for name in ("Technical_Specifications.pdf", "Video_Script.pdf", "Team_1_Final_Report.pdf"):
    pdf = ROOT / "docs" / name
    if not pdf.exists():
        problems.append(f"docs/{name}: ausente")
        continue
    if pdf.stat().st_size < 200_000:
        problems.append(f"docs/{name}: so {pdf.stat().st_size} bytes")
    if not pdf.read_bytes()[:5] == b"%PDF-":
        problems.append(f"docs/{name}: nao comeca com %PDF-")

# 3. Config keys the code reads must exist (spot check of the riskiest ones).
from utils import config_get, load_config  # noqa: E402

config = load_config(str(ROOT / "config.yaml"))
for dotted in (
    "control.pressure_reference_s",
    "control.pressure_min_age_s",
    "control.guard.stale_sensor_s",
    "actuators.pump.max_on_minutes",
    "vision.enabled",
    "rag.backend",
):
    if config_get(config, dotted, "__missing__") == "__missing__":
        problems.append(f"config.yaml: chave ausente {dotted}")

# 4. Dashboard ids referenced by app.js must exist in index.html.
html = (ROOT / "assets" / "index.html").read_text(encoding="utf-8")
js = (ROOT / "assets" / "app.js").read_text(encoding="utf-8")
ids_html = set(re.findall(r'id="([^"]+)"', html))
ids_js = set(re.findall(r'\$\("([^"]+)"\)', js))
for missing in sorted(ids_js - ids_html):
    problems.append(f"assets: app.js referencia #{missing}, inexistente no index.html")

# 5. Sketch glyph rows must be 13 characters wide.
sketch = (ROOT / "sketch" / "sketch.ino").read_text(encoding="utf-8")
block = sketch.split("GLYPH_ART[GLYPH_COUNT][8] = {", 1)[1].split("};", 1)[0]
rows = re.findall(r'"([^"]*)"', block)
if len(rows) != 64:
    problems.append(f"sketch: {len(rows)} linhas de glifo (esperado 64)")
for index, row in enumerate(rows):
    if len(row) != 13:
        problems.append(f"sketch: linha {index} com {len(row)} colunas")

print("\n".join(problems) if problems else "OK: nenhum problema encontrado")
sys.exit(1 if problems else 0)
