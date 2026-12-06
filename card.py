"""Branded image cards. Every number on the card comes straight from the sheet."""
import os
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")

W, H = 1080, 1350
BG = (11, 18, 32)
PANEL = (22, 32, 52)
LINE = (40, 54, 82)
WHITE = (240, 244, 250)
GREY = (140, 152, 175)
GOLD = (245, 197, 66)
GREEN = (72, 214, 128)
RED = (240, 92, 92)
BLUE = (110, 160, 255)
M = 72  # margin


def font(weight, size):
    return ImageFont.truetype(os.path.join(FONTS, f"Inter-{weight}.otf"), size)


def text_w(d, s, f):
    return d.textlength(s, font=f)


def wrap(d, s, f, max_w):
    words, lines, cur = str(s).split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if text_w(d, t, f) <= max_w:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit(d, s, weight, size, max_w, max_lines, min_size=34):
    while size > min_size:
        f = font(weight, size)
        lines = wrap(d, s, f, max_w)
        if len(lines) <= max_lines and all(text_w(d, l, f) <= max_w for l in lines):
            return f, lines
        size -= 4
    f = font(weight, min_size)
    return f, wrap(d, s, f, max_w)[:max_lines]


def header(d, market, right_text, right_color):
    d.text((M, 64), "GAMBLE", font=font("Black", 40), fill=WHITE)
    x = M + text_w(d, "GAMBLE", font("Black", 40))
    d.text((x, 64), "GURU", font=font("Black", 40), fill=GOLD)
    f = font("Bold", 26)
    pill = f"{market}  ·  {right_text}"
    pw = text_w(d, pill, f) + 48
    d.rounded_rectangle((W - M - pw, 58, W - M, 112), radius=27, outline=right_color, width=3)
    d.text((W - M - pw + 24, 71), pill, font=f, fill=right_color)
    d.line((M, 150, W - M, 150), fill=LINE, width=2)


def footer(d, rg_short):
    y = H - 150
    d.line((M, y - 30, W - M, y - 30), fill=LINE, width=2)
    d.ellipse((M, y, M + 84, y + 84), outline=RED, width=5)
    f = font("Black", 32)
    d.text((M + 42 - text_w(d, "18+", f) / 2, y + 23), "18+", font=f, fill=WHITE)
    d.text((M + 112, y + 6), rg_short, font=font("SemiBold", 30), fill=WHITE)
    d.text((M + 112, y + 46), "Full terms on the operator's site.", font=font("Regular", 26), fill=GREY)


def operator_card(f, path, rg_short):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    lic = f["licence"]
    header(d, f["market"], f"{lic} LICENCE CHECKED" if lic != "Not stated" else "NO LICENCE", GREEN if lic != "Not stated" else RED)

    y = 200
    d.text((M, y), "WELCOME OFFER", font=font("Bold", 28), fill=GREY)
    y += 50
    fo, lines = fit(d, f["operator"], "Bold", 64, W - 2 * M, 1)
    d.text((M, y), lines[0], font=fo, fill=WHITE)
    y += fo.size + 40

    fo, lines = fit(d, f["offer"], "Black", 96, W - 2 * M, 3)
    for l in lines:
        d.text((M, y), l, font=fo, fill=GOLD)
        y += int(fo.size * 1.12)
    y = max(y + 50, 720)

    stats = [("WAGERING", f["wagering"]), ("MIN DEPOSIT", f["min_deposit"]), ("EXPIRES", f["expiry"])]
    gap = 24
    bw = (W - 2 * M - 2 * gap) // 3
    bh = 230
    for i, (label, val) in enumerate(stats):
        x0 = M + i * (bw + gap)
        missing = val == "Not stated"
        d.rounded_rectangle((x0, y, x0 + bw, y + bh), radius=22, fill=PANEL, outline=LINE, width=2)
        d.text((x0 + 26, y + 26), label, font=font("Bold", 24), fill=GREY)
        fv, vl = fit(d, val, "Bold", 46, bw - 52, 3, min_size=26)
        yy = y + 76
        for l in vl:
            d.text((x0 + 26, yy), l, font=fv, fill=GREY if missing else WHITE)
            yy += int(fv.size * 1.15)
    footer(d, rg_short)
    img.save(path, "PNG")
    return path


def movers_card(moves, market, path, rg_short):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    header(d, market, "WEEKLY RANKING", GOLD)
    d.text((M, 200), "WHO CLIMBED,", font=font("Black", 76), fill=WHITE)
    d.text((M, 285), "WHO DROPPED", font=font("Black", 76), fill=GOLD)
    y = 430
    rh = 130
    for m in moves[:6]:
        d.rounded_rectangle((M, y, W - M, y + rh - 18), radius=22, fill=PANEL)
        d.text((M + 30, y + 26), f"#{m['now']}", font=font("Black", 52), fill=WHITE)
        fo, nl = fit(d, m["operator"], "Bold", 40, 470, 1, min_size=28)
        d.text((M + 180, y + 34), nl[0], font=fo, fill=WHITE)
        cx, cy = W - M - 250, y + 56
        st = m["status"]
        if st == "up":
            d.polygon([(cx, cy - 20), (cx - 20, cy + 16), (cx + 20, cy + 16)], fill=GREEN)
            label, col = f"from #{m['last']}", GREEN
        elif st == "down":
            d.polygon([(cx, cy + 20), (cx - 20, cy - 16), (cx + 20, cy - 16)], fill=RED)
            label, col = f"from #{m['last']}", RED
        elif st == "new":
            d.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), fill=BLUE)
            label, col = "new entry", BLUE
        else:
            d.rectangle((cx - 18, cy - 5, cx + 18, cy + 5), fill=GREY)
            label, col = "no change", GREY
        d.text((cx + 40, cy - 20), label, font=font("Bold", 34), fill=col)
        y += rh
    d.text((M, y + 10), "Only licensed operators are ranked.", font=font("Regular", 28), fill=GREY)
    footer(d, rg_short)
    img.save(path, "PNG")
    return path
