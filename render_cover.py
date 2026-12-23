"""Render a 1600 by 900 blueprint with DejaVu fonts."""

from PIL import Image, ImageDraw, ImageFont
import math

im = Image.new("RGB", (1600, 900), "#071423")
draw = ImageDraw.Draw(im)
cyan = "#64f2da"
gold = "#ffc778"
white = "#e7f3ff"
for i in range(0, 1601, 40):
    color = "#142c40" if i % 200 else "#1a394f"
    draw.line((i, 0, i, 900), color)
    draw.line((0, i, 1600, i), color)


def label(x, y, s, size, color=white, face="DejaVuSansMono"):
    draw.text((x, y), s, font=ImageFont.truetype(face + ".ttf", size), fill=color)


label(90, 92, "[SYSTEM ENGINEERING BUILD]", 26, cyan)
label(82, 287, "SignalWeave", 115, white, "DejaVuSans-Bold")
label(93, 453, "Correlating failed logins", 44, white, "DejaVuSans")
label(93, 516, "with the success that follows", 44, white, "DejaVuSans")
for i, s in enumerate(["Python 3.12", "FastAPI", "Typer", "SQLite", "Docker"]):
    x = [94, 310, 470, 603, 747][i]
    draw.rounded_rectangle(
        (x, 738, x + len(s) * 15 + 36, 793), 12, fill="#0d2839", outline="#387287"
    )
    label(x + 17, 750, s, 24, cyan)
for y in range(170, 731, 80):
    points = []
    for j in range(401):
        t = j / 400
        points.append((966 + j, 450 + (y - 450) * (1 + math.cos(math.pi * t)) / 2))
    draw.line(points, cyan, 4)
    draw.ellipse((955, y - 11, 977, y + 11), "#071423", cyan, 4)
for x in (1070, 1190, 1310):
    draw.rounded_rectangle((x - 15, 140, x + 15, 760), 12, outline="#467693", width=2)
draw.line((1366, 450, 1480, 450), gold, 6)
for r in (55, 32, 12):
    draw.ellipse(
        (1480 - r, 450 - r, 1480 + r, 450 + r), gold if r == 12 else "#071423", gold, 3
    )
im.save("cover_article.png")
