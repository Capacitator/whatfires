"""Turn real `whatfires --color` output into docs/demo.svg (no dependencies).

    python3 tools/render_svg.py examples/fake-interview-repo docs/demo.svg
"""
import html
import re
import subprocess
import sys

COL = {"1;31": "#ff6b6b", "1;33": "#ffd166", "2": "#8b949e", "1": "#f0f6fc", "1;32": "#56d364"}
path, out = sys.argv[1], sys.argv[2]
cmd = f"$ whatfires {path}"
text = subprocess.run([sys.executable, "-m", "whatfires", path, "--color"], capture_output=True, text=True).stdout
lines = [("\033[2m" + cmd + "\033[0m")] + text.rstrip().split("\n")
# keep the picture a sensible size: drop the long absolute path line
lines = [re.sub(r"/\S*/(examples/)", r"\1", l) for l in lines]
W = max(len(re.sub(r"\033\[[0-9;]*m", "", l)) for l in lines)
cw, lh, pad = 8.4, 19, 20
rows = []
for i, l in enumerate(lines):
    x, spans, cur = 0, [], "#c9d1d9"
    for part in re.split(r"(\033\[[0-9;]*m)", l):
        m = re.fullmatch(r"\033\[([0-9;]*)m", part)
        if m:
            cur = "#c9d1d9" if m.group(1) in ("0", "") else COL.get(m.group(1), "#c9d1d9")
        elif part:
            spans.append(f'<tspan fill="{cur}">{html.escape(part)}</tspan>')
    rows.append(f'<text x="{pad}" y="{pad + 28 + i * lh}" xml:space="preserve">{"".join(spans)}</text>')
w, h = int(W * cw + pad * 2), int(len(lines) * lh + pad * 2 + 28)
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
       f'font-family="Menlo, Consolas, \'DejaVu Sans Mono\', monospace" font-size="14">'
       f'<rect width="{w}" height="{h}" rx="10" fill="#0d1117"/>'
       '<circle cx="22" cy="18" r="6" fill="#ff5f56"/><circle cx="42" cy="18" r="6" fill="#ffbd2e"/><circle cx="62" cy="18" r="6" fill="#27c93f"/>'
       + "\n".join(["", *rows, "</svg>\n"]))  # one row per line, for readable diffs
open(out, "w", newline="\n").write(svg)
print("wrote", out, w, "x", h)
