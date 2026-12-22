"""Build the one-file version of the app: an HTML page that runs the same Python code in the browser, without a server.

    python -m pricing_app.offline.build <runtime folder> <output.html>

The runtime folder holds, from the Pyodide release (https://github.com/pyodide/pyodide/releases): pyodide.js, pyodide.asm.mjs,
pyodide.asm.wasm, python_stdlib.zip, pyodide-lock.json and its pydantic_core and pillow wheels; and from PyPI the pure-Python wheels
of requirements.txt and their dependencies (python-bidi 0.4.2 is the last pure-Python release).
"""
from __future__ import annotations

import base64
import gzip
import io
import re
import sys
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
STATIC = APP / "static"
CSS = """
#offbar{position:sticky;bottom:0;z-index:5;display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;justify-content:center;padding:6px 16px;background:var(--warm);border-top:1px solid var(--line);font-size:13px}
@media (min-width:821px){.side{height:calc(100vh - 54px)!important}}
@media print{#offbar{display:none}}
"""


def _uri(p: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()


def _script(text: str) -> str:
    return "<script>" + text.replace("</script", "<\\/script") + "</script>\n"


def build(runtime: Path, out: Path) -> None:
    logo = _uri(STATIC / "logo.png", "image/png")
    css = re.sub(r"url\(fonts/([^)]+)\)", lambda m: f"url({_uri(STATIC / 'fonts' / m[1], 'font/woff2')})", (STATIC / "style.css").read_text("utf-8"))
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        for p in sorted([*APP.glob("*.py"), *(APP / "fonts").glob("*"), *(APP / "offline").glob("*.py"), *STATIC.glob("*.png")]):
            f.write(p, p.relative_to(APP.parent))
    parts = {p.name: p.read_bytes() for p in sorted(runtime.iterdir()) if p.name != "pyodide.js"} | {"app.zip": z.getvalue()}
    js = [(STATIC / n).read_text("utf-8").replace("/static/logo.png", logo) for n in
          ("vendor/chart.umd.min.js", "i18n.js", "core.js", "views.js", "admin.js", "app.js")]
    js += [(runtime / "pyodide.js").read_text("utf-8"), (APP / "offline" / "shell.js").read_text("utf-8").replace("/static/logo.png", logo)]
    head = (STATIC / "index.html").read_text("utf-8").split("  <link", 1)[0]
    with out.open("w", encoding="utf-8") as f:
        f.write(f'{head}  <link rel="icon" href="{_uri(STATIC / "icon.png", "image/png")}">\n<style>{css}{CSS}</style>\n</head>\n<body>\n'
                '<div id="root"></div>\n<div id="toast" class="toast" role="status" aria-live="polite" hidden></div>\n')
        for name, data in parts.items():
            f.write(f'<script type="text/plain" data-part="{name}">{base64.b64encode(gzip.compress(data, 9, mtime=0)).decode()}</script>\n')
        f.write(_script("window.MASAR_OFFLINE = true;"))
        for s in js:
            f.write(_script(s))
        f.write("</body>\n</html>\n")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(Path(sys.argv[1]), Path(sys.argv[2]))
    print(sys.argv[2], f"{Path(sys.argv[2]).stat().st_size / 1e6:.1f} MB")
