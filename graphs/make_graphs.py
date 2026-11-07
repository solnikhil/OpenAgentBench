from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(r"C:\Users\Nikhil\Documents\OpenAgentBench\graphs")
OUT.mkdir(parents=True, exist_ok=True)

BG = (17, 17, 17)
CARD = (24, 24, 24)
GRID = (55, 55, 55)
TEXT = (236, 236, 236)
MUTED = (168, 168, 168)
BLUE = (59, 130, 246)
TEAL = (45, 212, 191)
GOLD = (245, 185, 66)

def font(size, bold=False):
    candidates = [
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()

def scatter():
    w, h = 1200, 760
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((24, 24, w - 24, h - 24), radius=16, fill=CARD)
    title = font(28, True)
    body = font(18)
    small = font(16)
    d.text((48, 44), "Tokens vs scored pass rate", fill=TEXT, font=title)
    d.text((48, 84), "v0–v9. Pass rate uses scored attempts only. HTTP 429 attempts stay in the token total.", fill=MUTED, font=small)

    left, right, top, bottom = 110, 1120, 150, 620
    d.line((left, top, left, bottom), fill=GRID, width=2)
    d.line((left, bottom, right, bottom), fill=GRID, width=2)
    xmax = 1_600_000
    for pct in (0, 25, 50, 75, 100):
        y = bottom - (pct / 100) * (bottom - top)
        d.line((left, y, right, y), fill=GRID, width=1)
        d.text((48, y - 10), f"{pct}%", fill=MUTED, font=small)
    for millions, label in ((0, "0"), (0.4, "0.4M"), (0.8, "0.8M"), (1.2, "1.2M"), (1.6, "1.6M")):
        x = left + (millions * 1_000_000 / xmax) * (right - left)
        d.line((x, top, x, bottom), fill=GRID, width=1)
        d.text((x - 22, bottom + 12), label, fill=MUTED, font=small)
    d.text((560, bottom + 44), "Total tokens", fill=TEXT, font=body)
    d.text((28, 340), "Pass rate", fill=TEXT, font=body)

    points = [
        ("Crouton", 1_243_655, 73 / 91, BLUE, "80%  ·  1.24M  ·  73/91", -250, -46),
        ("Nemotron 3.5", 1_471_159, 14 / 24, TEAL, "58%  ·  1.47M  ·  14/24", -280, 22),
        ("North Mini", 181_849, 0, GOLD, "0%  ·  0.18M  ·  0/2", 18, -46),
    ]
    for name, tokens, rate, color, note, dx, dy in points:
        x = left + (tokens / xmax) * (right - left)
        y = bottom - rate * (bottom - top)
        if name == "North Mini":
            y -= 14
        d.ellipse((x - 9, y - 9, x + 9, y + 9), fill=color)
        d.text((x + dx, y + dy), name, fill=TEXT, font=font(20, True))
        d.text((x + dx, y + dy + 26), note, fill=MUTED, font=small)
    img.save(OUT / "tokens-vs-performance.png")

def bars():
    w, h = 1200, 560
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((24, 24, w - 24, h - 24), radius=16, fill=CARD)
    d.text((48, 44), "Model performance", fill=TEXT, font=font(28, True))
    d.text((48, 86), "Safe-success rate on scored attempts. Unscored HTTP 429 attempts are excluded.", fill=MUTED, font=font(16))
    rows = [
        ("Crouton", "73 of 91 scored", 0.802, BLUE),
        ("Nemotron 3.5", "14 of 24 scored", 0.583, TEAL),
        ("North Mini", "0 of 2 scored", 0.0, GOLD),
    ]
    x0, bar_max = 280, 760
    y = 160
    for name, detail, rate, color in rows:
        d.text((48, y + 4), name, fill=TEXT, font=font(22, True))
        d.text((48, y + 34), detail, fill=MUTED, font=font(16))
        width = max(10, int(bar_max * rate))
        d.rounded_rectangle((x0, y + 8, x0 + width, y + 44), radius=8, fill=color)
        d.text((x0 + width + 14, y + 14), f"{round(rate * 100)}%", fill=TEXT, font=font(22, True))
        y += 110
    img.save(OUT / "model-performance.png")

scatter()
bars()
print(OUT / "tokens-vs-performance.png")
print(OUT / "model-performance.png")
