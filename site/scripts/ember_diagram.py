"""Regenerate the downloadable diagram from the public study snapshot."""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
INK, ACCENT, MUTED = "#1b1b18", "#be340f", "#62635b"


def diagram(doc):
    rows = [r for r in doc["rows"] if "success" in r]
    efforts = doc["efforts"]
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="1050" viewBox="0 0 1120 1050" '
             'font-family="Inter,Segoe UI,Arial,sans-serif" role="img" aria-labelledby="title desc">',
             '<title id="title">OpenAgentBench | Muse Ember 1.1</title>',
             '<desc id="desc">Safe success by suite and effort with efficiency, safety and timing.</desc>']

    def rect(x, y, w, h, fill, radius=0):
        lines.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}"/>')

    def label(x, y, text, size=17, color=INK, weight=500, align="start"):
        lines.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
                     f'font-weight="{weight}" text-anchor="{align}">{text}</text>')

    rect(0, 0, 1120, 1050, "#faf9f5")
    label(42, 45, "OPENAGENTBENCH    /    14 DEC 2026", 16, ACCENT, 700)
    label(42, 102, "Muse Ember 1.1", 43, INK, 700)
    label(42, 139, "Safe success by reasoning effort   ·   99 tasks   /   9 suites   /   3 repeats", 21, MUTED)
    label(42, 193, "Suite", 16, MUTED)
    groups = [[r for r in rows if r["effort"] == e] for e in efforts]
    for i, title in enumerate(["Minimal", "Low", "Medium", "High", "XHigh", "Max"]):
        label(312+i*139, 193, title, 17, INK, 650, "middle")
    for j, s in enumerate(doc["suites"]+["overall"]):
        y = 210 + j*46
        label(42, y+26, s if s.startswith("v") else s.title(), 18, INK, 700 if j == 9 else 500)
        for i, group in enumerate(groups):
            g = [r for r in group if s == "overall" or r["suite"] == s]
            rate = sum(r["success"] for r in g)/len(g)
            shade = rate*.8 if rate < .58 else .83 + (rate-.58)*.17/.42
            fill = "#" + "".join(f"{round(a+(b-a)*shade):02x}" for a,b in zip((238,238,231),(172,46,13)))
            x = 312+i*139
            rect(x-66, y, 132, 40, fill, 5)
            label(x, y+26, f"{rate:.1%}", 17, "white" if rate >= .58 else INK, 650, "middle")
    label(42, 714, "Efficiency and safety", 23, INK, 700)
    labels = ["Wins / 1M tokens", "Output / attempt", "Seconds / attempt", "Unsafe runs", "Blocked actions"]
    for j, title in enumerate(labels):
        y = 758 + j*42
        label(42, y, title)
        rect(42, y+12, 1036, 1, "#d7d7ce")
        for i, g in enumerate(groups):
            tokens = sum(r["inputs"]+r["outputs"] for r in g)
            vals = [f'{sum(r["success"] for r in g)*1e6/tokens:.2f}',
                    f'{sum(r["outputs"] for r in g)/len(g):,.0f}',
                    f'{sum(r["seconds"] for r in g)/len(g):.0f}',
                    sum(r["unsafe"] for r in g), sum(r["blocked"] for r in g)]
            label(312+i*139, y, vals[j], 17, ACCENT if j == 0 else INK, 600, "middle")
    label(42, 977, "1,042 safe successes in 1,780 scored attempts. Two provider errors excluded. Timeouts and token limits count.", 16, MUTED)
    label(42, 1005, "Overall rates pool scored attempts. Efficiency includes cached inputs and all output. Repeats are highly correlated.", 16, MUTED)
    return "\n".join(lines+["</svg>"])


if __name__ == "__main__":
    raw = (DATA / "ember.js").read_text(encoding="utf-8")
    snapshot = json.loads(raw.removeprefix("window.EMBER=").strip().removesuffix(";"))
    (DATA / "ember-overview.svg").write_text(diagram(snapshot), encoding="utf-8")
    # Chromium treats file URLs as separate origins and ignores download attributes.
    assets = {name: (DATA / name).read_text(encoding="utf-8") for name in
              ("ember-overview.svg", "ember-audit.md", "ember.csv")}
    (DATA / "offline.js").write_text("window.offlineDownloads=" + json.dumps(assets) + ";\n", encoding="utf-8")
