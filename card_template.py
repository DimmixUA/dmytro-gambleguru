"""Boss's Figma template (templates/bonus_bg.jpg) with the sheet data written on top.

Only facts from the sheet go on the image: bonus amount, free spins, match %, wagering,
min deposit, expiry. Nothing is drawn if the sheet doesn't have it.
"""
import os
import re
from PIL import Image, ImageDraw, ImageFont

import data

HERE = os.path.dirname(os.path.abspath(__file__))
BG = os.path.join(HERE, "templates", "bonus_bg.jpg")
S = 2  # background is rendered at 2x of the 1000x1000 Figma frame
LIME = (220, 255, 0)
WHITE = (255, 255, 255)
DARK = (19, 22, 0)


def f(weight, size):
    return ImageFont.truetype(os.path.join(HERE, "fonts", f"Inter-{weight}.otf"), int(size * S))


def fit_font(d, text, weight, size, max_w):
    while size > 10:
        fo = f(weight, size)
        if d.textlength(text, font=fo) <= max_w * S:
            return fo
        size -= 2
    return f(weight, 10)


def headline(row, facts):
    """Return (hero, sub, line3) from sheet data only."""
    offer = str(row.get("offer") or "")
    sym = data._symbol(row.get("bonus_amount")) or data.CURRENCY.get(facts["market"], "")
    amount = data._num(row.get("bonus_amount"))
    spins = data._num(row.get("free_spins")) or 0
    pct = re.search(r"(\d+)\s*%", offer)
    if amount:
        hero = f"{sym}{amount:,}" if isinstance(amount, int) else f"{sym}{amount}"
        sub = (f"{pct.group(1)}% up to" if pct else "up to")
        line3 = f"+{spins}" if spins else None
        return hero, sub, "welcome bonus", line3
    if row.get("bonus_amount") and not amount:  # e.g. "1 BTC"
        return str(row["bonus_amount"]), (f"{pct.group(1)}% up to" if pct else "up to"), "welcome bonus", (f"+{spins}" if spins else None)
    if spins:
        dep = facts["min_deposit"]
        sub = "no deposit needed" if dep == "No deposit needed" else (f"deposit {dep}" if dep != data.NOT_STATED else "")
        return str(spins), "", "FREE spins", sub
    return None, "", offer, None


def render(row, facts, path, rg_short):
    img = Image.open(BG).convert("RGB")
    d = ImageDraw.Draw(img)

    # operator name where the logo was (x 109..500, y 82..189)
    fo = fit_font(d, facts["operator"], "Black", 64, 400)
    d.text((82 * S, 100 * S), facts["operator"], font=fo, fill=WHITE)

    hero, small, sub, line3 = headline(row, facts)
    if small:
        d.text((82 * S, 182 * S), small, font=f("Bold", 34), fill=WHITE)
    if hero and sub != "FREE spins":
        fo = fit_font(d, hero, "Black", 170, 450)
        d.text((76 * S, 205 * S), hero, font=fo, fill=LIME)
        d.text((82 * S, 368 * S), sub, font=f("Bold", 50), fill=LIME)
        if line3:  # "+50" FREE spins
            big = f("Black", 150)
            d.text((10 * S, 440 * S), line3, font=big, fill=WHITE)
            x = 10 * S + d.textlength(line3, font=big) + 14 * S
            for dx, dy, col in ((6, 6, (0, 0, 0)), (0, 0, WHITE)):
                d.text((x + dx, 445 * S + dy), "FREE", font=f("Black", 76), fill=col)
                d.text((x + dx, 515 * S + dy), "spins", font=f("Black", 76), fill=col)
    elif hero:  # free-spins offer: "100" FREE spins
        fo = fit_font(d, hero, "Black", 200, 420)
        d.text((76 * S, 205 * S), hero, font=fo, fill=LIME)
        for dx, dy, col in ((6, 6, (0, 0, 0)), (0, 0, WHITE)):
            d.text((82 * S + dx, 420 * S + dy), "FREE spins", font=f("Black", 84), fill=col)
        if line3:
            d.text((82 * S, 530 * S), line3, font=f("Bold", 46), fill=LIME)
    else:
        fo = fit_font(d, sub, "Black", 90, 430)
        d.text((76 * S, 250 * S), sub, font=fo, fill=LIME)

    # key terms on the left, where the slot logos were
    y = 640
    for label, val in (("Wagering", facts["wagering"]), ("Min deposit", facts["min_deposit"]), ("Expires", facts["expiry"])):
        if val in (data.NOT_STATED,):
            val = "Not stated"
        d.text((82 * S, y * S), label.upper(), font=f("Bold", 20), fill=(170, 185, 190))
        d.text((82 * S, (y + 24) * S), val if label != "Expires" or val == "Not stated" else f"{val} after claim",
               font=f("Black", 34), fill=WHITE)
        y += 70

    # the tape: 18+ and responsible gambling, rotated like the Figma tape
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(layer)
    ox, oy = -72 * S, 911.555 * S  # tape origin in the Figma file, height 88.47
    txt = f"18+  |  {rg_short}"
    fo = fit_font(td, txt, "Black", 38, 820)
    th = fo.getbbox(txt)[3] - fo.getbbox(txt)[1]
    td.text((ox + 150 * S, oy + (88.47 * S - th) / 2 - fo.getbbox(txt)[1]), txt, font=fo, fill=(0, 0, 0, 255))
    layer = layer.rotate(5.30884, resample=Image.BICUBIC, center=(ox, oy))
    img.paste(layer, (0, 0), layer)

    img = img.resize((1080, 1080), Image.LANCZOS)
    img.save(path, "JPEG", quality=90)
    return path
