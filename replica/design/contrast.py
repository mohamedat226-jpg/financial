# replica/design/contrast.py
import json, sys

def lum(hex_):
    h = hex_.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = out
    return 0.2126 * r + 0.7152 * g + 0.0722 * b

def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)

t = json.load(open(sys.argv[1]))
colors = t["color"]
need = {"body": 4.5, "large": 3.0, "ui": 3.0}
fails = 0
for p in t["pairs"]:
    fg, bg, kind = p["fg"], p["bg"], p.get("kind", "body")
    r = ratio(colors[fg], colors[bg])
    ok = r >= need[kind]
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {fg:<14} on {bg:<12} {r:5.2f}:1  (needs {need[kind]}:1, {kind})")
print(f"\n{len(t['pairs']) - fails}/{len(t['pairs'])} pairs pass AA")
sys.exit(1 if fails else 0)
