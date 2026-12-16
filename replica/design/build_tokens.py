"""Generate tokens.css and tailwind.theme.js from tokens.json (run after any token change)."""
import json, pathlib, sys

here = pathlib.Path(__file__).parent
t = json.loads((here / "tokens.json").read_text())
css = [":root {"]
for k, v in t["color"].items():
    css.append(f"  --color-{k}: {v};")
for k, v in t["font"].items():
    css.append(f"  --font-{k}: {v};")
for k, (fs, lh) in t["size"].items():
    css.append(f"  --text-{k}: {fs}px;\n  --leading-{k}: {lh}px;")
for k, v in t["weight"].items():
    css.append(f"  --weight-{k}: {v};")
for i, v in enumerate(t["space"]):
    css.append(f"  --space-{i}: {v}px;")
for k, v in t["radius"].items():
    css.append(f"  --radius-{k}: {v}px;")
for k, v in t["shadow"].items():
    css.append(f"  --shadow-{k}: {v};")
for k, v in t["gradient"].items():
    css.append(f"  --gradient-{k}: {v};")
for k, v in t["motion"].items():
    css.append(f"  --motion-{k}: {v};")
for k, v in t["layout"].items():
    if k != "breakpoints":
        css.append(f"  --layout-{k}: {v}px;")
css.append("}")
css_text = "/* Generated from replica/design/tokens.json by build_tokens.py. Do not edit by hand. */\n" + "\n".join(css) + "\n"
(here / "tokens.css").write_text(css_text)
# the app serves its own copy (its CSP allows only same-origin styles)
(here.parent.parent / "audit_app" / "static" / "tokens.css").write_text(css_text)
(here.parent.parent / "erp_app" / "static" / "tokens.css").write_text(css_text)

theme = {
    "colors": {k: f"var(--color-{k})" for k in t["color"]},
    "fontFamily": {k: [f"var(--font-{k})"] for k in t["font"]},
    "fontSize": {k: [f"var(--text-{k})", {"lineHeight": f"var(--leading-{k})"}] for k in t["size"]},
    "fontWeight": {k: str(v) for k, v in t["weight"].items()},
    "spacing": {str(v // 4) if v % 4 == 0 else str(v / 4): f"{v}px" for v in t["space"]},
    "borderRadius": {k: f"var(--radius-{k})" for k in t["radius"]},
    "boxShadow": {k: f"var(--shadow-{k})" for k in t["shadow"]},
    "backgroundImage": {k: f"var(--gradient-{k})" for k in t["gradient"]},
    "screens": {n: f"{bp}px" for n, bp in zip(["sm", "md", "lg", "xl"], t["layout"]["breakpoints"])},
    "extend": {"width": {"sidebar": "var(--layout-sidebar)"}, "height": {"header": "var(--layout-header)"},
               "maxWidth": {"content": "var(--layout-max-width)"}},
}
js = ("// Generated from tokens.json by build_tokens.py. Do not edit by hand.\n"
      "// Use in tailwind.config.js: theme: require('./replica/design/tailwind.theme.js')\n"
      "module.exports = " + json.dumps(theme, indent=2, ensure_ascii=False) + ";\n")
(here / "tailwind.theme.js").write_text(js)
print("wrote tokens.css, tailwind.theme.js")
