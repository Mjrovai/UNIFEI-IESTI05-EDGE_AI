"""Throwaway consistency check: dashboard DOM ids vs the ids app.js uses."""

import pathlib
import re

root = pathlib.Path(__file__).resolve().parents[1]
html = (root / "assets" / "index.html").read_text(encoding="utf-8")
js = (root / "assets" / "app.js").read_text(encoding="utf-8")

ids_html = set(re.findall(r'id="([^"]+)"', html))
ids_js = set(re.findall(r'\$\("([^"]+)"\)', js)) | set(re.findall(r'getElementById\("([^"]+)"\)', js))

missing = sorted(ids_js - ids_html)
unused = sorted(ids_html - ids_js)

print(f"ids no HTML: {len(ids_html)} | usados no JS: {len(ids_js)}")
print("FALTANDO no HTML:", missing or "nenhum")
print("nao usados no JS:", unused or "nenhum")
