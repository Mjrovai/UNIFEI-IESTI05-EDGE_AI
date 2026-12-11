import os
import sys
import markdown
import weasyprint

CSS = """
@page {
    size: A4;
    margin: 20mm 15mm 20mm 15mm;
    @bottom-right {
        content: "Página " counter(page) " de " counter(pages);
        font-size: 8pt;
        color: #718096;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    }
    @bottom-left {
        content: "IESTI05 • Edge Safety Co-Pilot";
        font-size: 8pt;
        color: #718096;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    }
}

body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 9.5pt;
    line-height: 1.43;
    color: #2d3748;
}

h1 {
    font-size: 16pt;
    color: #1a365d;
    border-bottom: 2px solid #3182ce;
    padding-bottom: 4px;
    margin-top: 0;
    margin-bottom: 12px;
}

h2 {
    font-size: 12pt;
    color: #2b6cb0;
    margin-top: 18px;
    margin-bottom: 8px;
    border-bottom: 1px solid #e2e8f0;
    padding-bottom: 3px;
}

h3 {
    font-size: 10.5pt;
    color: #2c5282;
    margin-top: 12px;
    margin-bottom: 4px;
}

h4 {
    font-size: 9.5pt;
    color: #4a5568;
    margin-top: 8px;
    margin-bottom: 2px;
}

p {
    margin-top: 4px;
    margin-bottom: 6px;
}

table {
    width: 100%;
    border-collapse: collapse;
    margin: 8px 0;
    font-size: 8.5pt;
}

th, td {
    overflow-wrap: anywhere;
    border: 1px solid #cbd5e0;
    padding: 4px 6px;
    text-align: left;
}

th {
    background-color: #ebf8ff;
    color: #2b6cb0;
    font-weight: 600;
}

tr { break-inside: avoid; }
thead { display: table-header-group; }
tr:nth-child(even) {
    background-color: #f7fafc;
}

code {
    font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, Courier, monospace;
    font-size: 8.5pt;
    background-color: #edf2f7;
    padding: 1px 4px;
    border-radius: 3px;
    color: #334155;
}

pre {
    background-color: #f7fafc;
    border: 1px solid #e2e8f0;
    border-left: 3px solid #3182ce;
    padding: 8px 10px;
    border-radius: 3px;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: 8pt;
    line-height: 1.4;
    margin: 8px 0;
}

pre code {
    background: none;
    padding: 0;
    color: #2d3748;
}

blockquote {
    border-left: 3px solid #4299e1;
    margin: 8px 0;
    padding: 6px 12px;
    background-color: #ebf8ff;
    color: #2c5282;
    font-style: italic;
    font-size: 9pt;
}

hr {
    border: none;
    border-top: 1px solid #e2e8f0;
    margin: 14px 0;
}

ul, ol {
    margin-top: 4px;
    margin-bottom: 6px;
    padding-left: 20px;
}

li {
    margin-bottom: 2px;
}

img {
    max-width: 90%;
    max-height: 220px;
    height: auto;
    display: block;
    margin: 8px auto;
    border: 1px solid #cbd5e0;
    border-radius: 4px;
}
"""

def md_to_pdf(md_path, pdf_path):
    with open(md_path, "r", encoding="utf-8") as f:
        text = f.read()
    
    html_body = markdown.markdown(text, extensions=["tables", "fenced_code"])
    full_html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>{CSS}</style>
</head>
<body>
{html_body}
</body>
</html>
"""
    base_dir = os.path.dirname(os.path.abspath(md_path))
    weasyprint.HTML(string=full_html, base_url=base_dir).write_pdf(pdf_path)
    print(f"Sucesso: {pdf_path}")

if __name__ == "__main__":
    md_to_pdf(sys.argv[1], sys.argv[2])
