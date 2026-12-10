#!/usr/bin/env python3
"""Herafi DZ promo films rendered frame-by-frame with Pillow.

Six vertical (1080x1920 @24fps) story-style ads, drawn entirely in code:
gradient/deco backgrounds in six different styles, a phone mockup with
stylised app screens, Arabic headlines shaped with arabic-reshaper +
python-bidi, and a brand endcard. Frames go to PNG, then ffmpeg encodes.

Run on the GitHub runner (fonts-noto provides the Arabic faces):
    pip install pillow arabic-reshaper python-bidi
    python render.py           # -> out/*.mp4 + out/qc_*.png
"""
import glob
import math
import os
import random
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

import arabic_reshaper
from bidi.algorithm import get_display

W, H, FPS = 1080, 1920, 24
OUT = "out"
os.makedirs(OUT, exist_ok=True)
os.makedirs("frames", exist_ok=True)

# ---------------------------------------------------------------- fonts ---

USE_RAQM = features.check("raqm")


def _loadable(path):
    try:
        if os.path.getsize(path) < 10000:
            return False
        ImageFont.truetype(path, 20)
        return True
    except Exception:
        return False


def _find_font(bold: bool):
    suffix = "Bold" if bold else "Regular"
    families = (["NotoKufiArabic", "NotoNaskhArabic", "NotoSansArabic", "Amiri"]
                if USE_RAQM else
                ["Amiri", "NotoKufiArabic", "NotoNaskhArabic", "NotoSansArabic"])
    paths = glob.glob("fonts/*.ttf") + glob.glob("/usr/share/fonts/**/*.ttf", recursive=True)
    for want_weight in (True, False):
        for fam in families:
            for path in paths:
                base = os.path.basename(path)
                if fam in base and (suffix in base or not want_weight) and _loadable(path):
                    return path
    raise SystemExit("no usable Arabic font found (fonts/ or /usr/share/fonts)")


FONT_BOLD = _find_font(True)
FONT_REG = _find_font(False)
print(f"raqm={USE_RAQM} bold={FONT_BOLD} reg={FONT_REG}", flush=True)
_font_cache = {}


def font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    key = (size, bold)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)
    return _font_cache[key]


def _has_ar(text) -> bool:
    return isinstance(text, str) and any("\u0600" <= ch <= "\u06ff" for ch in text)


class SmartDraw(ImageDraw.ImageDraw):
    """ImageDraw that hands Arabic to libraqm (RTL shaping) when present."""

    def text(self, xy, text, fill=None, font=None, anchor=None, **kw):
        if USE_RAQM and _has_ar(text):
            kw.setdefault("direction", "rtl")
            kw.setdefault("language", "ar")
        return super().text(xy, text, fill=fill, font=font, anchor=anchor, **kw)

    def textlength(self, text, font=None, direction=None, language=None, **kw):
        if USE_RAQM and _has_ar(text):
            direction = direction or "rtl"
            language = language or "ar"
        return super().textlength(text, font=font, direction=direction,
                                  language=language, **kw)


_measure = SmartDraw(Image.new("RGBA", (8, 8)))


def tlen(fnt, text) -> float:
    if USE_RAQM and _has_ar(text):
        return _measure.textlength(text, font=fnt, direction="rtl", language="ar")
    return fnt.getlength(text)


_REPLACEMENTS = {"•": "،", "—": "،", "–": "،", "…": "،",
                "(": "", ")": "", "/": " من ", ".": ""}


def ar(text: str) -> str:
    """Shape Arabic for Pillow. With libraqm the draw call shapes it, so
    text passes through raw; without raqm we pre-shape to presentation
    forms (which needs a font that carries them, e.g. Amiri).

    Noto Kufi Arabic lacks several punctuation glyphs (•, —, …, parens,
    slash, hyphen) which render as tofu boxes, so they are mapped to
    Arabic-safe equivalents first."""
    for k, v in _REPLACEMENTS.items():
        text = text.replace(k, v)
    text = text.replace(" - ", " ")
    if USE_RAQM:
        return text
    return get_display(arabic_reshaper.reshape(text))


def wrap(text: str, fnt, max_w: int):
    lines, cur = [], ""
    for word in text.split():
        trial = ar(f"{cur} {word}".strip())
        if cur and tlen(fnt, trial) > max_w:
            lines.append(ar(cur))
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    if cur:
        lines.append(ar(cur))
    return lines


def draw_centered(draw, text, y, size, color, bold=True, max_w=940, lh=1.28):
    fnt = font(size, bold)
    yy = y
    for line in wrap(text, fnt, max_w):
        w = tlen(fnt, line)
        draw.text(((W - w) / 2, yy), line, font=fnt, fill=color)
        yy += int(size * lh)
    return yy


def draw_right(draw, text, x_right, y, size, color, bold=False):
    fnt = font(size, bold)
    line = ar(text)
    draw.text((x_right - tlen(fnt, line), y), line, font=fnt, fill=color)

# ------------------------------------------------------------- primitives ---

def vgrad(w, h, top, bottom):
    strip = Image.linear_gradient("L").resize((1, h))
    solid = Image.new("RGB", (1, h))
    solid.putdata([tuple(int(top[i] + (bottom[i] - top[i]) * y / (h - 1))
                         for i in range(3)) for y in range(h)])
    return solid.resize((w, h))


def rrect(draw, box, r, fill=None, outline=None, width=1):
    draw.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)


def star(draw, cx, cy, r, fill):
    pts = []
    for i in range(10):
        rad = r if i % 2 == 0 else r * 0.48
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    draw.polygon(pts, fill=fill)


def stars_row(draw, x_right, y, n, size, color):
    for i in range(n):
        star(draw, x_right - i * (size * 2.3) - size, y + size, size, color)


def ease(t):
    return 1 - (1 - t) ** 3


def text_alpha_layer(draw_fn, alpha):
    """Draw with global alpha by rendering onto a transparent layer."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = SmartDraw(layer)
    draw_fn(d)
    if alpha < 1.0:
        a = layer.split()[3].point(lambda v: int(v * alpha))
        layer.putalpha(a)
    return layer

# ------------------------------------------------------------ backgrounds ---

_BG_CACHE = {}


def base_layer(style: str) -> Image.Image:
    if style in _BG_CACHE:
        return _BG_CACHE[style].copy()
    rng = random.Random(style)
    d = SmartDraw
    if style == "night":
        img = vgrad(W, H, (10, 14, 38), (27, 42, 74)).convert("RGBA")
        dr = d(img)
        dr.ellipse([884, 40, 1006, 162], fill=(240, 244, 255, 235))  # moon
        dr.ellipse([936, 22, 1030, 130], fill=(23, 34, 62, 255))
        for _ in range(90):  # rain streaks
            x, y = rng.uniform(0, W), rng.uniform(0, H)
            dr.line([x, y, x + 14, y + 52], fill=(180, 200, 255, 70), width=3)
        # skyline
        x = 0
        while x < W:
            bw = rng.uniform(70, 150)
            bh = rng.uniform(150, 420)
            dr.rectangle([x, H - bh, x + bw, H], fill=(8, 12, 30, 255))
            x += bw + 6
    elif style == "blueprint":
        img = vgrad(W, H, (18, 58, 95), (11, 39, 66)).convert("RGBA")
        # draw translucent deco on its own layer: ImageDraw replaces pixels
        # (incl. alpha) instead of blending, which would turn alpha-26
        # strokes into opaque white.
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dl = d(layer)
        for gx in range(0, W, 90):
            dl.line([gx, 0, gx, H], fill=(255, 255, 255, 30), width=2)
        for gy in range(0, H, 90):
            dl.line([0, gy, W, gy], fill=(255, 255, 255, 30), width=2)
        for _ in range(7):
            cx, cy, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(90, 260)
            dl.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 255, 255, 52), width=3)
        img.alpha_composite(layer)
        dr = d(img)
    elif style == "comic":
        img = Image.new("RGBA", (W, H), (247, 236, 210, 255))
        dr = d(img)
        for row in range(H // 46):
            for col in range(W // 46):
                cx, cy = col * 46 + (23 if row % 2 else 8), row * 46 + 10
                if rng.random() < 0.5:
                    dr.ellipse([cx, cy, cx + 9, cy + 9], fill=(240, 120, 40, 60))
        for i in range(-2, 14):  # bottom sunburst stripes
            dr.polygon([(i * 160, H), (i * 160 + 80, H), (i * 160 + 420, H - 430)],
                       fill=(245, 158, 11, 46))
    elif style == "stage":
        img = vgrad(W, H, (24, 18, 10), (4, 3, 2)).convert("RGBA")
        dr = d(img)
        cone = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cd = d(cone)
        cd.polygon([(W // 2 - 90, 0), (W // 2 + 90, 0), (W - 60, H - 240), (60, H - 240)],
                   fill=(255, 199, 84, 66))
        cone = cone.filter(ImageFilter.GaussianBlur(60))
        img = Image.alpha_composite(img, cone)
        pool = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        pd = d(pool)
        pd.ellipse([W // 2 - 420, H - 320, W // 2 + 420, H - 170], fill=(255, 199, 84, 80))
        img.alpha_composite(pool)
        dr = d(img)
    elif style == "keynote":
        img = vgrad(W, H, (248, 250, 252), (232, 238, 245)).convert("RGBA")
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dl = d(layer)
        for _ in range(10):
            cx, cy, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(120, 380)
            dl.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(249, 115, 22, 30))
        img.alpha_composite(layer)
        dr = d(img)
    elif style == "map":
        img = vgrad(W, H, (6, 46, 43), (4, 31, 29)).convert("RGBA")
        dr = d(img)
        pts = [(rng.uniform(40, W - 40), rng.uniform(40, H - 40)) for _ in range(36)]
        for i, (x1, y1) in enumerate(pts):
            for (x2, y2) in pts[i + 1:]:
                if math.hypot(x1 - x2, y1 - y2) < 330:
                    dr.line([x1, y1, x2, y2], fill=(94, 234, 212, 42), width=2)
        for (x, y) in pts:
            dr.ellipse([x - 9, y - 9, x + 9, y + 9], fill=(94, 234, 212, 220))
    else:
        img = vgrad(W, H, (15, 23, 42), (30, 41, 59)).convert("RGBA")
    _BG_CACHE[style] = img
    return img.copy()

# ------------------------------------------------------------- phone UI -----

NAVY = (15, 43, 70)
ORANGE = (249, 115, 22)
GREEN = (22, 163, 74)
BLUE = (37, 99, 235)
INK = (17, 24, 39)
GRAY = (107, 114, 128)
LIGHT = (243, 244, 246)
PW, PH = 620, 1240


def _screen_base():
    img = Image.new("RGBA", (PW, PH), (248, 250, 252, 255))
    return img, SmartDraw(img)


def _header(dr, subtitle="دليل الحرفيين"):
    dr.rectangle([0, 0, PW, 168], fill=NAVY + (255,))
    rrect(dr, [PW - 128, 34, PW - 36, 126], 20, fill=ORANGE + (255,))
    f = font(52, True)
    t = ar("ح")
    dr.text((PW - 82, 80), t, font=f, fill=(255, 255, 255, 255), anchor="mm")
    draw_right(dr, "حرفي الجزائر", PW - 150, 40, 44, (255, 255, 255, 255), bold=True)
    draw_right(dr, subtitle, PW - 150, 100, 26, (203, 213, 225, 255))


def _chip(dr, x_right, y, text, active=False, size=30):
    fnt = font(size, True)
    w = tlen(fnt, ar(text)) + 44
    fill = NAVY if active else (255, 255, 255, 255)
    fg = (255, 255, 255, 255) if active else INK + (255,)
    rrect(dr, [x_right - w, y, x_right, y + 58], 29, fill=fill + (255,) if len(fill) == 3 else fill,
          outline=None if active else (203, 213, 225, 255), width=2)
    draw_right(dr, text, x_right - 22, y + 10, size, fg, bold=True)
    return w


def _craftsman_card(dr, y, name, cat, wilaya, rating="٩٫٩", reviews="64", exp="15"):
    rrect(dr, [28, y, PW - 28, y + 300], 28, fill=(255, 255, 255, 255),
          outline=(226, 232, 240, 255), width=2)
    dr.ellipse([PW - 150, y + 28, PW - 52, y + 126], fill=(20, 184, 166, 255))
    f = font(44, True)
    t = ar(name.strip()[0])
    dr.text((PW - 101, y + 77), t, font=f, fill=(255, 255, 255, 255), anchor="mm")
    draw_right(dr, name, PW - 172, y + 24, 36, INK + (255,), bold=True)
    draw_right(dr, f"{cat}  •  {wilaya}", PW - 172, y + 78, 27, (234, 88, 12, 255), bold=True)
    draw_right(dr, f"({reviews} تقييم)  •  {exp} سنة خبرة", PW - 172, y + 122, 25, GRAY + (255,))
    # rating badge + stars on their own row (no overlap with the meta line)
    rrect(dr, [PW - 300, y + 162, PW - 172, y + 212], 12, fill=ORANGE + (255,))
    f2 = font(32, True)
    dr.text((PW - 236, y + 187), rating, font=f2, fill=(255, 255, 255, 255), anchor="mm")
    stars_row(dr, PW - 330, y + 170, 5, 17, (245, 158, 11, 255))
    # actions
    rrect(dr, [PW - 300, y + 228, PW - 52, y + 284], 14, fill=BLUE + (255,))
    draw_centered_on(dr, "اتصال مباشر", (PW - 176, y + 237), 30, (255, 255, 255, 255))
    rrect(dr, [48, y + 228, PW - 324, y + 284], 14, fill=GREEN + (255,))
    draw_centered_on(dr, "واتساب", (48 + (PW - 372) / 2, y + 237), 30, (255, 255, 255, 255))


def draw_centered_on(dr, text, xy, size, color, bold=True):
    fnt = font(size, bold)
    line = ar(text)
    dr.text((xy[0] - tlen(fnt, line) / 2, xy[1]), line, font=fnt, fill=color)


def screen_home():
    img, dr = _screen_base()
    _header(dr)
    rrect(dr, [28, 192, PW - 28, 266], 18, fill=(255, 255, 255, 255),
          outline=(203, 213, 225, 255), width=2)
    draw_right(dr, "ابحث عن اسم، حرفة، ولاية…", PW - 52, 214, 30, GRAY + (255,))
    x = PW - 28
    for label, active in [("الكل", True), ("بناء", False), ("صباغ", False), ("سباك", False)]:
        x -= _chip(dr, x, 292, label, active) + 14
    _craftsman_card(dr, 386, "سفيان تكنو كهرباء", "كهربائي", "16 - الجزائر العاصمة")
    _craftsman_card(dr, 714, "حمزة للديكور والصباغة", "صباغ", "16 - الجزائر العاصمة",
                    rating="٩٫٧", reviews="41", exp="8")
    return img


def screen_detail(ad_button=True):
    img, dr = _screen_base()
    dr.rectangle([0, 0, PW, 300], fill=NAVY + (255,))
    dr.ellipse([PW - 190, 60, PW - 50, 200], fill=ORANGE + (255,))
    f = font(64, True)
    t = ar("ح")
    dr.text((PW - 120, 130), t, font=f, fill=(255, 255, 255, 255), anchor="mm")
    draw_right(dr, "ورشة الإصلاح السريع", PW - 214, 84, 38, (255, 255, 255, 255), bold=True)
    draw_right(dr, "بناء • 16 - الجزائر العاصمة", PW - 214, 142, 30, (203, 213, 225, 255))
    rrect(dr, [PW - 330, 218, PW - 214, 272], 12, fill=ORANGE + (255,))
    f2 = font(32, True)
    dr.text((PW - 272, 245), "٩٫٩", font=f2, fill=(255, 255, 255, 255), anchor="mm")
    stars_row(dr, PW - 360, y=226, n=5, size=17, color=(245, 158, 11, 255))
    rrect(dr, [PW - 310, 330, PW - 30, 404], 16, fill=BLUE + (255,))
    draw_centered_on(dr, "اتصال مباشر", (PW - 170, 344), 34, (255, 255, 255, 255))
    rrect(dr, [30, 330, PW - 334, 404], 16, fill=GREEN + (255,))
    draw_centered_on(dr, "واتساب", (30 + (PW - 364) / 2, 344), 34, (255, 255, 255, 255))
    rrect(dr, [30, 428, PW - 30, 502], 16, fill=(255, 255, 255, 255),
          outline=ORANGE + (255,), width=3)
    draw_centered_on(dr, "طلب خدمة من هذا الحرفي", (PW / 2, 442), 32, INK + (255,))
    if ad_button:
        rrect(dr, [30, 526, PW - 30, 600], 16, fill=(255, 255, 255, 255),
              outline=ORANGE + (255,), width=3)
        draw_centered_on(dr, "اطلب إعلاناً لهذا المحل", (PW / 2, 540), 32, (234, 88, 12, 255))
    y = 640 if ad_button else 542
    draw_right(dr, "عن الحرفي والخدمات", PW - 30, y, 34, INK + (255,), bold=True)
    for i in range(4):
        rrect(dr, [30, y + 56 + i * 52, PW - 30 - (i % 2) * 140, y + 84 + i * 52], 14,
              fill=(226, 232, 240, 255))
    return img


def screen_tiers():
    img, dr = _screen_base()
    dr.rectangle([0, 0, PW, PH], fill=(15, 23, 42, 190))
    cw, ch = 520, 560
    x0, y0 = (PW - cw) // 2, (PH - ch) // 2 - 60
    rrect(dr, [x0, y0, x0 + cw, y0 + ch], 36, fill=(255, 255, 255, 255))
    f = font(42, True)
    line = ar("اختر نوع الإعلان")
    dr.text((PW / 2 - tlen(f, line) / 2, y0 + 48), line, font=f, fill=INK + (255,))
    rrect(dr, [x0 + 40, y0 + 150, x0 + cw - 40, y0 + 250], 20, fill=NAVY + (255,))
    draw_centered_on(dr, "إعلان وطني — 2 500 دج", (PW / 2, y0 + 182), 36, (255, 255, 255, 255))
    rrect(dr, [x0 + 40, y0 + 282, x0 + cw - 40, y0 + 382], 20, fill=(255, 255, 255, 255),
          outline=ORANGE + (255,), width=3)
    draw_centered_on(dr, "إعلان ولائي — 1 200 دج", (PW / 2, y0 + 314), 36, (234, 88, 12, 255))
    draw_centered_on(dr, "إلغاء", (PW / 2, y0 + 430), 34, GRAY + (255,), bold=False)
    return img


def screen_rating():
    img, dr = _screen_base()
    _header(dr, subtitle="تقييمات الزبائن")
    rrect(dr, [28, 200, PW - 28, 446], 28, fill=(255, 255, 255, 255),
          outline=(226, 232, 240, 255), width=2)
    f = font(96, True)
    dr.text((PW / 2, 262), "٩٫٩", font=f, fill=ORANGE + (255,), anchor="mm")
    draw_centered_on(dr, "ممتاز جداً", (PW / 2, 330), 36, INK + (255,))
    for i in range(5):
        star(dr, PW / 2 + (2 - i) * 74, 414, 27, (245, 158, 11, 255))
    reviews = [("أمين العاصمة", "خدمة ممتازة والتزام بالمواعيد، أنصح به."),
               ("يوسف من باب الزوار", "عمل نظيف وسعر واضح من البداية.")]
    y = 482
    for name, body in reviews:
        rrect(dr, [28, y, PW - 28, y + 210], 28, fill=(255, 255, 255, 255),
              outline=(226, 232, 240, 255), width=2)
        draw_right(dr, name, PW - 56, y + 24, 32, INK + (255,), bold=True)
        stars_row(dr, PW - 56, y + 70, 5, 15, (245, 158, 11, 255))
        yy = y + 112
        for line in wrap(body, font(30, False), PW - 140):
            fnt = font(30, False)
            dr.text((PW - 56 - tlen(fnt, line), yy), line,
                    font=fnt, fill=GRAY + (255,))
            yy += 42
        y += 242
    return img


def screen_join():
    img, dr = _screen_base()
    _header(dr, subtitle="انضم إلى الدليل")
    draw_right(dr, "محلك في جيب الزبائن", PW - 30, 196, 40, INK + (255,), bold=True)
    fields = [("الاسم الكامل", "محمد بن أحمد"), ("رقم الهاتف", "0550 00 00 00"),
              ("الولاية", "16 - الجزائر العاصمة"), ("الحرفة", "سباك")]
    y = 282
    for label, val in fields:
        draw_right(dr, label, PW - 30, y, 28, GRAY + (255,), bold=True)
        rrect(dr, [28, y + 44, PW - 28, y + 122], 16, fill=(255, 255, 255, 255),
              outline=(203, 213, 225, 255), width=2)
        draw_right(dr, val, PW - 52, y + 64, 32, INK + (255,))
        y += 168
    rrect(dr, [28, y + 16, PW - 28, y + 104], 18, fill=ORANGE + (255,))
    draw_centered_on(dr, "سجّل كحرفي مجاناً", (PW / 2, y + 33), 36, (255, 255, 255, 255))
    return img


def screen_sponsored():
    img, dr = _screen_base()
    _header(dr, subtitle="الحرفيون المميزون")
    draw_right(dr, "مميّزون", PW - 30, 192, 42, INK + (255,), bold=True)
    cards = [("ورشة النور للكهرباء", "كهربائي • 16"), ("ديكور الأندلس", "صباغ • 25"),
             ("سباكة الإصلاح السريع", "سباك • 31")]
    y = 268
    for name, sub in cards:
        rrect(dr, [28, y, PW - 28, y + 230], 28, fill=(255, 255, 255, 255),
              outline=(245, 158, 11, 255), width=3)
        rrect(dr, [PW - 190, y + 20, PW - 48, y + 70], 25, fill=(245, 158, 11, 255))
        draw_centered_on(dr, "مميّز", (PW - 119, y + 30), 28, (255, 255, 255, 255))
        dr.ellipse([PW - 150, y + 96, PW - 52, y + 194], fill=(20, 184, 166, 255))
        f = font(44, True)
        t = ar(name.strip()[0])
        dr.text((PW - 101, y + 145), t, font=f, fill=(255, 255, 255, 255), anchor="mm")
        draw_right(dr, name, PW - 172, y + 104, 36, INK + (255,), bold=True)
        draw_right(dr, sub, PW - 172, y + 158, 30, GRAY + (255,))
        stars_row(dr, PW - 172, y + 196, 5, 14, (245, 158, 11, 255))
        y += 262
    return img


def screen_search():
    img, dr = _screen_base()
    _header(dr)
    rrect(dr, [28, 192, PW - 28, 266], 18, fill=(254, 237, 224, 255),
          outline=ORANGE + (255,), width=3)
    draw_right(dr, "سبّاك", PW - 52, 214, 34, INK + (255,), bold=True)
    x = PW - 28
    for label, active in [("ولايتي", True), ("الكل", False), ("الأعلى تقييماً", False)]:
        x -= _chip(dr, x, 292, label, active, size=28) + 14
    _craftsman_card(dr, 386, "سباكة الإصلاح السريع", "سباك", "16 - الجزائر العاصمة",
                    rating="10", reviews="87", exp="12")
    _craftsman_card(dr, 714, "مياه الخضراء للسباكة", "سباك", "16 - درارية",
                    rating="٩٫٨", reviews="53", exp="9")
    return img


def screen_before_after(p):
    """Renovation before/after with an animated wipe across the room."""
    img, dr = _screen_base()
    # bright "after" room
    dr.rectangle([0, 0, PW, PH], fill=(255, 247, 237, 255))
    dr.rectangle([PW - 300, 110, PW - 50, 380], fill=(254, 215, 170, 255))
    dr.rectangle([PW - 270, 140, PW - 80, 350], fill=(255, 255, 255, 255))
    dr.ellipse([PW - 240, 170, PW - 160, 250], fill=(253, 186, 116, 255))
    rrect(dr, [PW - 280, 760, PW - 40, 1020], 36, fill=(249, 115, 22, 255))
    rrect(dr, [PW - 240, 800, PW - 160, 940], 20, fill=(255, 255, 255, 255))
    rrect(dr, [PW - 150, 800, PW - 70, 940], 20, fill=(255, 255, 255, 255))
    # plant
    dr.polygon([(PW - 150, 1060), (PW - 70, 1060), (PW - 85, 1180), (PW - 135, 1180)],
               fill=(194, 65, 12, 255))
    for dx, dy in [(-40, -70), (0, -110), (40, -70)]:
        dr.ellipse([PW - 110 + dx - 22, 1010 + dy, PW - 110 + dx + 22, 1010 + dy + 60],
                   fill=(34, 197, 94, 255))
    # dull "before" room, clipped to the left of the wipe
    wipe = int(PW * min(1.0, max(0.05, p)))
    dull = Image.new("RGBA", (PW, PH), (0, 0, 0, 0))
    dd = SmartDraw(dull)
    dd.rectangle([0, 0, wipe, PH], fill=(209, 213, 219, 255))
    for bx, by, bw, bh in [(40, 980, 180, 160), (240, 1040, 140, 110), (70, 700, 150, 120)]:
        if bx + bw <= wipe:
            dd.rectangle([bx, by, bx + bw, by + bh], fill=(156, 163, 175, 255), outline=(107, 114, 128, 255), width=3)
    for cx0, cy0 in [(90, 300), (300, 520), (140, 640)]:
        if cx0 < wipe:
            pts = [(cx0 + i * 18, cy0 + (i % 2) * 26 - 13) for i in range(6)]
            dd.line(pts, fill=(107, 114, 128, 255), width=4)
    img.alpha_composite(dull)
    # labels + wipe handle
    draw_centered_on(dr, "قبل", (150, 80), 44, (75, 85, 99, 255))
    draw_centered_on(dr, "بعد", (PW - 150, 80), 44, (234, 88, 12, 255))
    dr.line([wipe, 180, wipe, 950], fill=(255, 255, 255, 255), width=8)
    dr.ellipse([wipe - 46, 554, wipe + 46, 646], fill=(249, 115, 22, 255), outline=(255, 255, 255, 255), width=6)
    dr.polygon([(wipe - 26, 600), (wipe - 8, 582), (wipe - 8, 618)], fill=(255, 255, 255, 255))
    dr.polygon([(wipe + 26, 600), (wipe + 8, 582), (wipe + 8, 618)], fill=(255, 255, 255, 255))
    return img


def screen_rating_anim(local):
    img, dr = _screen_base()
    _header(dr, subtitle="تقييمات الزبائن")
    rrect(dr, [28, 200, PW - 28, 446], 28, fill=(255, 255, 255, 255),
          outline=(226, 232, 240, 255), width=2)
    f = font(96, True)
    dr.text((PW / 2, 262), "٩٫٩", font=f, fill=ORANGE + (255,), anchor="mm")
    draw_centered_on(dr, "ممتاز جداً", (PW / 2, 330), 36, INK + (255,))
    filled = min(5, local // 12 + 1)
    for i in range(5):
        dt = local - i * 12
        r = 34 if 0 <= dt < 5 else 27
        col = (245, 158, 11, 255) if i < filled else (226, 232, 240, 255)
        star(dr, PW / 2 + (2 - i) * 74, 414, r, col)
    reviews = [("أمين العاصمة", "خدمة ممتازة والتزام بالمواعيد، أنصح به"),
               ("يوسف من باب الزوار", "عمل نظيف وسعر واضح من البداية")]
    y = 482
    for idx, (name, body) in enumerate(reviews):
        card = Image.new("RGBA", (W, H), (0, 0, 0, 0)) if False else Image.new("RGBA", (PW, PH), (0, 0, 0, 0))
        cd = SmartDraw(card)
        rrect(cd, [28, y, PW - 28, y + 210], 28, fill=(255, 255, 255, 255),
              outline=(226, 232, 240, 255), width=2)
        draw_right(cd, name, PW - 56, y + 24, 32, INK + (255,), bold=True)
        stars_row(cd, PW - 56, y + 70, 5, 15, (245, 158, 11, 255))
        yy = y + 112
        for line in wrap(body, font(30, False), PW - 140):
            fnt = font(30, False)
            cd.text((PW - 56 - tlen(fnt, line), yy), line, font=fnt, fill=GRAY + (255,))
            yy += 42
        if idx == 0:
            img.alpha_composite(card)
        else:
            a = min(1.0, max(0.0, (local - 30) / 14))
            if a > 0:
                al = card.split()[3].point(lambda v: int(v * a))
                card.putalpha(al)
                img.alpha_composite(card)
        y += 242
    return img


SCREENS = {
    "home": screen_home,
    "detail": lambda: screen_detail(True),
    "detail_plain": lambda: screen_detail(False),
    "tiers": screen_tiers,
    "rating": screen_rating,
    "join": screen_join,
    "sponsored": screen_sponsored,
    "search": screen_search,
}
_screen_cache = {}


ANIMATED_SCREENS = ("before_after", "rating_anim")


def phone_layer(screen_name, alpha=1.0, dy=0, anim_t=None):
    animated = screen_name in ANIMATED_SCREENS
    key = f"{screen_name}:{(anim_t or 0) // 6 if animated else 's'}"
    if key not in _screen_cache:
        if screen_name == "before_after":
            _screen_cache[key] = screen_before_after((anim_t or 0) / 62)
        elif screen_name == "rating_anim":
            _screen_cache[key] = screen_rating_anim(anim_t or 0)
        else:
            _screen_cache[key] = SCREENS[screen_name]()
    screen = _screen_cache[key]
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = SmartDraw(layer)
    pw, ph = PW + 36, PH + 36
    x0, y0 = (W - pw) // 2, 330 + dy
    rrect(dr, [x0, y0, x0 + pw, y0 + ph], 64, fill=(17, 24, 39, 255))
    inner = Image.new("RGBA", (PW, PH), (0, 0, 0, 0))
    mask = Image.new("L", (PW, PH), 0)
    md = SmartDraw(mask)
    md.rounded_rectangle([0, 0, PW, PH], radius=48, fill=255)
    inner.paste(screen, (0, 0), screen.split()[3])
    inner.putalpha(mask)
    layer.alpha_composite(inner, (x0 + 18, y0 + 18))
    if alpha < 1.0:
        a = layer.split()[3].point(lambda v: int(v * alpha))
        layer.putalpha(a)
    return layer

# ---------------------------------------------------------------- scenes ----

def _caption(draw, text, color):
    draw_centered(draw, text, 1660, 48, color)


def _dots(draw, idx, total, color_active=(249, 115, 22, 255), color_idle=(255, 255, 255, 120)):
    spacing, r = 54, 13
    x0 = W // 2 - (total - 1) * spacing // 2
    for i in range(total):
        dr_fill = color_active if i == idx else color_idle
        draw.ellipse([x0 + i * spacing - r, 1836 - r, x0 + i * spacing + r, 1836 + r], fill=dr_fill)



def draw_anim(kind, local, frames):
    """Animated prop layer for hook scenes. local = frame in scene."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = SmartDraw(layer)
    tt = local / max(1, frames - 1)
    if kind == "sparks":
        rng = random.Random(1000 + local // 3)
        cx, cy = W // 2, 1180
        glow_a = int(120 + 70 * math.sin(local / 2.5))
        dr.ellipse([cx - 150, cy - 150, cx + 150, cy + 150], fill=(255, 180, 40, max(20, glow_a // 2)))
        dr.ellipse([cx - 52, cy - 52, cx + 52, cy + 52], fill=(255, 244, 214, 255))
        dr.ellipse([cx - 52, cy - 52, cx + 52, cy + 52], outline=(249, 115, 22, 255), width=8)
        dr.line([(cx, cy + 30), (cx - 14, cy + 8), (cx + 10, cy - 22)], fill=(249, 115, 22, 255), width=8)
        dr.rectangle([cx - 22, cy + 52, cx + 22, cy + 96], fill=(107, 114, 128, 255))
        for _ in range(4):
            ang = rng.uniform(0, 2 * math.pi)
            length = rng.uniform(130, 300)
            x, y = cx, cy
            pts = [(x, y)]
            for _s in range(5):
                step = length / 5
                x += step * math.cos(ang) + rng.uniform(-26, 26)
                y += step * math.sin(ang) + rng.uniform(-26, 26)
                pts.append((x, y))
            dr.line(pts, fill=(255, 214, 64, 90), width=13, joint="curve")
            dr.line(pts, fill=(255, 236, 150, 255), width=5, joint="curve")
    elif kind == "sunarc":
        for deg in range(0, 181, 9):
            a = math.radians(deg)
            x, y = W // 2 + 400 * math.cos(a), 1440 - 400 * math.sin(a)
            dr.ellipse([x - 6, y - 6, x + 6, y + 6], fill=(249, 115, 22, 150))
        x = 170 + 740 * tt
        y = 1440 - 400 * math.sin(math.pi * tt)
        for i in range(8):
            a = local / 6 + i * math.pi / 4
            dr.line([(x + 78 * math.cos(a), y + 78 * math.sin(a)),
                     (x + 112 * math.cos(a), y + 112 * math.sin(a))],
                    fill=(249, 115, 22, 220), width=8)
        dr.ellipse([x - 62, y - 62, x + 62, y + 62], fill=(249, 115, 22, 255))
        dr.ellipse([x - 62, y - 62, x + 62, y + 62], outline=(255, 220, 170, 255), width=6)
    elif kind == "pins":
        rng = random.Random(7)
        pts = [(rng.uniform(110, W - 110), rng.uniform(990, 1400)) for _ in range(5)]
        for i, (x, y) in enumerate(pts):
            d = min(1.0, max(0.0, (local - i * 11) / 18))
            drop = -280 * (1 - ease(d))
            bob = -abs(math.sin((local + i * 7) / 6)) * 14 if d >= 1 else 0
            yy = y + drop + bob
            phase = ((local + i * 8) % 36) / 36
            rr = 18 + phase * 66
            if d >= 1:
                dr.ellipse([x - rr, yy + 34 - rr * 0.42, x + rr, yy + 34 + rr * 0.42],
                           outline=(249, 115, 22, int(170 * (1 - phase))), width=5)
            dr.ellipse([x - 27, yy - 27, x + 27, yy + 27], fill=(249, 115, 22, 255))
            dr.polygon([(x - 20, yy + 16), (x + 20, yy + 16), (x, yy + 54)],
                       fill=(249, 115, 22, 255))
            dr.ellipse([x - 10, yy - 10, x + 10, yy + 10], fill=(255, 255, 255, 255))
    elif kind == "countdown":
        n = max(1, 3 - int(tt * 3.999))
        phase = (tt * 3) % 1
        size = 300 + int(90 * max(0.0, 1 - phase * 2.4))
        fnt = font(size, True)
        dr.text((W // 2, 1150), str(n), font=fnt, fill=(234, 88, 12, 255), anchor="mm")
        rng = random.Random(31)
        cols = [(249, 115, 22, 220), (255, 255, 255, 220), (245, 158, 11, 220)]
        for i in range(26):
            x = rng.uniform(30, W - 30)
            y = 920 + ((rng.uniform(0, 520) + local * 3.2) % 540)
            r = rng.uniform(5, 11)
            dr.ellipse([x - r, y - r, x + r, y + r], fill=cols[i % 3])
    elif kind == "stars":
        cx, cy = W // 2, 1180
        r = 150 + int(14 * math.sin(local / 7))
        star(dr, cx, cy, r, (245, 158, 11, 255))
        star(dr, cx, cy, int(r * 0.62), (255, 255, 255, 90))
        for i in range(6):
            a = local / 15 + i * math.pi / 3
            x, y = cx + 255 * math.cos(a), cy + 255 * math.sin(a) * 0.62
            star(dr, x, y, 20, (255, 214, 120, 255))
            dr.ellipse([x - 5, y - 5, x + 5, y + 5], fill=(255, 255, 255, 180))
    elif kind == "van":
        x = -460 + (W + 920) * tt
        y0 = 1490
        dr.line([(x - 130, y0 + 60), (x - 30, y0 + 60)], fill=(255, 255, 255, 120), width=7)
        dr.line([(x - 170, y0 + 100), (x - 40, y0 + 100)], fill=(255, 255, 255, 90), width=7)
        rrect(dr, [x, y0, x + 340, y0 + 160], 24, fill=(255, 255, 255, 255), outline=(13, 148, 136, 255), width=5)
        rrect(dr, [x + 340, y0 + 44, x + 458, y0 + 160], 24, fill=(13, 148, 136, 255))
        dr.rectangle([x + 366, y0 + 64, x + 430, y0 + 116], fill=(204, 251, 241, 255))
        for j, (bw, bh) in enumerate([(86, 62), (70, 50)]):
            bounce = int(5 * abs(math.sin(local / 5 + j * 2)))
            bx = x + 46 + j * 104
            dr.rectangle([bx, y0 - bh - bounce, bx + bw, y0 - bounce], fill=(245, 158, 11, 255),
                         outline=(180, 83, 9, 255), width=4)
            dr.line([(bx, y0 - bh - bounce), (bx + bw, y0 - bounce)], fill=(180, 83, 9, 255), width=4)
        for wx in (x + 82, x + 368):
            dr.ellipse([wx - 36, y0 + 132, wx + 36, y0 + 204], fill=(17, 24, 39, 255))
            a = local / 3
            dr.line([(wx, y0 + 168), (wx + 26 * math.cos(a), y0 + 168 + 26 * math.sin(a))],
                    fill=(255, 255, 255, 255), width=7)
            dr.ellipse([wx - 9, y0 + 159, wx + 9, y0 + 177], fill=(249, 115, 22, 255))
    return layer


def make_scene(style, kind, data, idx, total):
    """Return a render function local_frame,total_frames -> RGB frame."""
    base = base_layer(style)
    dark_text = style == "keynote" or style == "comic"
    head_col = (17, 24, 39, 255) if dark_text else (255, 255, 255, 255)
    cap_col = (71, 85, 105, 255) if dark_text else (226, 232, 240, 255)
    dot_idle = (100, 116, 139, 140) if dark_text else (255, 255, 255, 110)

    def render(local, frames):
        p = ease(min(1.0, local / 16))
        img = base.copy()
        if kind == "hook":
            layer = text_alpha_layer(
                lambda dr: (
                    draw_centered(dr, data["head"], 430, 104, head_col),
                    draw_centered(dr, data.get("sub", ""), 760, 50, cap_col, bold=False),
                ), p)
            img.alpha_composite(layer)
            if data.get("anim"):
                img.alpha_composite(draw_anim(data["anim"], local, frames))
            else:
                # animated motif: rising dots / ring pulse by style
                motif = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                md = SmartDraw(motif)
                for i in range(3):
                    r = 60 + i * 70 + int(18 * math.sin((local + i * 9) / 7))
                    y = 1180
                    md.ellipse([W // 2 - r, y - r // 2, W // 2 + r, y + r // 2],
                               outline=(249, 115, 22, 150 - i * 40), width=6)
                md.ellipse([W // 2 - 34, 1146, W // 2 + 34, 1214], fill=(249, 115, 22, 255))
                img.alpha_composite(motif)
        elif kind == "phone":
            layer = text_alpha_layer(
                lambda dr: draw_centered(dr, data["head"], 150, 76, head_col), p)
            img.alpha_composite(layer)
            bob = int(7 * math.sin(local / 8)) if p >= 1 else 0
            img.alpha_composite(phone_layer(data["screen"], alpha=p,
                                            dy=int((1 - p) * 90) + bob, anim_t=local))
            cap = text_alpha_layer(lambda dr: _caption(dr, data["cap"], cap_col),
                                   ease(min(1.0, max(0.0, (local - 8) / 14))))
            img.alpha_composite(cap)
        elif kind == "benefit":
            img.alpha_composite(text_alpha_layer(
                lambda dr: draw_centered(dr, data["head"], 240, 84, head_col), p))
            dr = SmartDraw(img)
            for j, row in enumerate(data["rows"]):
                delay = min(1.0, max(0.0, (local - 10 - j * 12) / 12))
                if delay <= 0:
                    continue
                y = 560 + j * 300
                card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                cd = SmartDraw(card)
                fill = (255, 255, 255, 242) if dark_text else (255, 255, 255, 30)
                rrect(cd, [110, y, W - 110, y + 220], 36, fill=fill,
                      outline=None if dark_text else (255, 255, 255, 90), width=2)
                cd.ellipse([W - 270, y + 55, W - 160, y + 165], fill=(249, 115, 22, 255))
                # check mark drawn as strokes (glyph coverage varies by font)
                cd.line([W - 248, y + 112, W - 222, y + 140, W - 178, y + 84],
                        fill=(255, 255, 255, 255), width=12, joint="curve")
                draw_right(cd, row[0], W - 310, y + 42, 46, head_col if not dark_text else (17, 24, 39, 255), bold=True)
                yy = y + 108
                for line in wrap(row[1], font(36, False), 620):
                    fnt = font(36, False)
                    cd.text((W - 310 - tlen(fnt, line), yy), line, font=fnt,
                            fill=cap_col if dark_text else (226, 232, 240, 255))
                    yy += 48
                if delay < 1:
                    a = card.split()[3].point(lambda v: int(v * delay))
                    card.putalpha(a)
                img.alpha_composite(card)
        elif kind == "endcard":
            pass  # endcards use endcard_scene() directly
        dr = SmartDraw(img)
        _dots(dr, idx, total, color_idle=dot_idle)
        return img.convert("RGB")
    return render


def endcard_scene(style, idx, total):
    base = base_layer(style)
    dark_text = style == "keynote" or style == "comic"
    head_col = (17, 24, 39, 255) if dark_text else (255, 255, 255, 255)
    cap_col = (71, 85, 105, 255) if dark_text else (226, 232, 240, 255)
    dot_idle = (100, 116, 139, 140) if dark_text else (255, 255, 255, 110)

    def render(local, frames):
        p = ease(min(1.0, local / 16))
        img = base.copy()

        def draw_all(dr):
            cx = W // 2
            rrect(dr, [cx - 130, 420, cx + 130, 680], 52, fill=ORANGE + (255,))
            f = font(150, True)
            t = ar("ح")
            dr.text((cx, 550), t, font=f, fill=(255, 255, 255, 255), anchor="mm")
            draw_centered(dr, "حرفي الجزائر", 750, 112, head_col)
            draw_centered(dr, "دليل العمال والحرفيين في جميع ولايات الجزائر", 910, 46, cap_col, bold=False)
            cta = "حمّله الآن مجانًا"
            fnt = font(54, True)
            w = tlen(fnt, ar(cta)) + 110
            rrect(dr, [cx - w / 2, 1040, cx + w / 2, 1160], 60, fill=ORANGE + (255,))
            draw_centered_on(dr, cta, (cx, 1072), 54, (255, 255, 255, 255))

        img.alpha_composite(text_alpha_layer(draw_all, p))
        dr = SmartDraw(img)
        _dots(dr, idx, total, color_idle=dot_idle)
        return img.convert("RGB")
    return render

# ------------------------------------------------------------------ films ---

SCENE_FRAMES = 62
END_FRAMES = 74
FADE = 7


def film_scenes(style, hook_head, hook_sub, screen, phone_head, phone_cap, ben_head, rows):
    scenes = [
        (SCENE_FRAMES, make_scene(style, "hook",
                                  {"head": hook_head, "sub": hook_sub}, 0, 4)),
        (SCENE_FRAMES, make_scene(style, "phone",
                                  {"head": phone_head, "screen": screen, "cap": phone_cap}, 1, 4)),
        (SCENE_FRAMES, make_scene(style, "benefit",
                                  {"head": ben_head, "rows": rows}, 2, 4)),
        (END_FRAMES, endcard_scene(style, 3, 4)),
    ]
    return scenes


FILMS = {
    "herafi-leak-night": film_scenes(
        "night",
        "الماء يتسرّب في الليل؟", "لا تنتظر الصباح… الحرفي قريب منك",
        "home", "ابحث في ولايتك", "دليل حرفيين موثّقين بكل التخصصات",
        "ثلاث خطوات فقط",
        [("ابحث بالحرفة أو الولاية", "سبّاك، كهربائي، صباغ… في 69 ولاية"),
         ("قارن التقييمات", "آراء زبائن حقيقيين وخبرة كل حرفي"),
         ("اتصل مباشرة", "الرقم ظاهر في البطاقة، بلا وسطاء")]),
    "herafi-join-shop": film_scenes(
        "blueprint",
        "أنت حرفي؟", "محلك يستحق أن يُرى",
        "join", "سجّل مجانًا", "بطاقتك تظهر فورًا في دليل الحرفيين",
        "لماذا حرفي الجزائر؟",
        [("زبائن يبحثون عنك", "من يطلب خدمة في ولايتك يجدك أولًا"),
         ("رقمك ظاهر للجميع", "اتصال وواتساب مباشر من بطاقتك"),
         ("بلا عمولات خفية", "التسجيل والظهور في الدليل مجانًا")]),
    "herafi-ratings": film_scenes(
        "comic",
        "تقييم حقيقي 10/10", "الزبائن يقولون الحقيقة",
        "rating", "آراء من تجربة فعلية", "كل بطاقة تحمل تقييمات زبائنها",
        "اختر بثقة",
        [("خبرة بالأرقام", "عدد سنوات الخبرة ظاهر في كل بطاقة"),
         ("تقييمات موثقة", "لا تقييمات وهمية — من زبائن طلبوا الخدمة"),
         ("قرار واضح", "قارن واختر الأنسب لمشروعك")]),
    "herafi-boost": film_scenes(
        "stage",
        "إعلانك… في المقدمة", "ميّز محلك عن الجميع",
        "tiers", "اطلب إعلانك بضغطة", "ولائي أو وطني — يراجعه المشرف ويُفعَّل 7 أيام",
        "كيف يعمل؟",
        [("اضغط من بطاقتك", "زر طلب الإعلان ظاهر لصاحب المحل فقط"),
         ("اختر النطاق", "ولائي لزبائن منطقتك أو وطني لكل الجزائر"),
         ("يظهر للمميزين", "حرفيون مميّزون في أعلى نتائج البحث")]),
    "herafi-call-direct": film_scenes(
        "keynote",
        "بلا وسطاء", "رقم الحرفي… بضغطة واحدة",
        "detail", "اتصال أو واتساب", "تواصل مباشرة من بطاقة الحرفي",
        "مباشر وواضح",
        [("اتصال مباشر", "رقم الهاتف ظاهر في كل بطاقة حرفي"),
         ("واتساب فوري", "راسل الحرفي واشرح حاجتك بالصور"),
         ("طلب خدمة مكتوب", "أرسل طلبك ويصلك الرد منظمًا")]),
    "herafi-69-wilayas": film_scenes(
        "map",
        "69 ولاية", "حرفي قريب منك… أينما كنت",
        "search", "ابحث وصفِّي", "بالاسم، الحرفة، الولاية أو البلدية",
        "كل الجزائر في جيبك",
        [("بحث ذكي", "اكتب الحرفة أو الاسم وتصل للنتيجة فورًا"),
         ("تصفية بالولاية", "ركّز على محيطك لخدمة أسرع"),
         ("المميزون أولًا", "الحرفيون المميّزون يتصدرون النتائج")]),
}



def film_scenes2(style, anim, hook_head, hook_sub, screen_a, head_a, cap_a,
                 ben_head, rows, screen_b, head_b, cap_b):
    return [
        (76, make_scene(style, "hook",
                        {"head": hook_head, "sub": hook_sub, "anim": anim}, 0, 5)),
        (62, make_scene(style, "phone",
                        {"head": head_a, "screen": screen_a, "cap": cap_a}, 1, 5)),
        (76, make_scene(style, "benefit",
                        {"head": ben_head, "rows": rows}, 2, 5)),
        (62, make_scene(style, "phone",
                        {"head": head_b, "screen": screen_b, "cap": cap_b}, 3, 5)),
        (END_FRAMES, endcard_scene(style, 4, 5)),
    ]


FILMS2 = {
    "herafi-sparks": film_scenes2(
        "night", "sparks",
        "شرارة في الليل؟", "الكهرباء تعطلت فجأة",
        "detail", "كهربائي قريب منك", "اتصل مباشرة واشرح العطل",
        "أربع خطوات للنجاة",
        [("ابحث عن كهربائي", "دليل موثق بتقييمات حقيقية في ولايتك"),
         ("قارن التقييمات", "اختر الأعلى تقييماً والأقرب إليك"),
         ("اتصل فوراً", "رقم الحرفي ظاهر في بطاقته"),
         ("واتساب بالصور", "أرسل صورة العطل قبل الوصول")],
        "search", "ابحث في ولايتك", "دليل موثق بكل التخصصات"),
    "herafi-barber-day": film_scenes2(
        "keynote", "sunarc",
        "يومك يبدأ بحلاقة؟", "حلاق قريب منك في كل حي",
        "home", "اختر حلاقك", "تقييمات حقيقية من زبائن حيّك",
        "حلاقك على بعد خطوة",
        [("ابحث عن حلاق", "تصفح الحلاقين القريبين منك"),
         ("قارن التقييمات", "اختر الأعلى تقييماً من الزبائن"),
         ("احجز باتصال", "اتصل مباشرة واتفق على الموعد"),
         ("واتساب للاستفسار", "أرسل صورة القصة التي تريدها")],
        "sponsored", "الحلاقون المميزون", "يظهرون أولاً في نتائج البحث"),
    "herafi-renovation": film_scenes2(
        "blueprint", "pins",
        "غرفة تريد حياة جديدة؟", "صباغ ونقاش بضغطة واحدة",
        "before_after", "شاهد الفرق", "من قبل إلى بعد… بلمسة حرفي",
        "تجديد بلا صداع",
        [("صف الحرفة والولاية", "صباغ ديكور قريب منك"),
         ("شاهد التقييمات", "آراء موثقة من أعمال سابقة"),
         ("اتفق مباشرة", "اتصال أو واتساب بلا وسطاء"),
         ("تابع التنفيذ", "طلب خدمة مكتوب ومنظم")],
        "detail_plain", "بطاقة الحرفي", "كل التفاصيل قبل أن تبدأ"),
    "herafi-moving-van": film_scenes2(
        "map", "van",
        "يوم النقل اقترب؟", "نقّالون ومحملون في ولايتك",
        "search", "ابحث عن نقّال", "خدمة نقل قريبة وموثقة",
        "نقل بلا فوضى",
        [("حدد الولاية", "النقّالون القريبون منك أولاً"),
         ("قارن التقييمات", "اختر من جرّبه الزبائن قبلك"),
         ("اتصل واتفق", "السعر والموعد مباشرة مع النقّال"),
         ("واتساب للصور", "أرسل صور الأثاث لتسعيرة أدق")],
        "home", "كل الحرف في مكان واحد", "من النقّال إلى السباك"),
    "herafi-review-stars": film_scenes2(
        "stage", "stars",
        "رأيك يصنع الفرق", "تقييمك يساعد ألف زبون بعدك",
        "rating_anim", "قيّم تجربتك", "خمس نجوم… أو شارك رأيك الحقيقي",
        "لماذا التقييم مهم؟",
        [("للزّبون التالي", "يختار بثقة من تجربتك"),
         ("للحرفي الجيد", "يُكافأ على عمله النظيف"),
         ("للسوق كله", "يرتفع مستوى الخدمة للجميع")],
        "detail", "بطاقة موثقة", "تقييمات موثقة في كل بطاقة"),
    "herafi-wedding-countdown": film_scenes2(
        "comic", "countdown",
        "الفرح اقترب؟", "ثلاثة أيام فقط على يومك الكبير",
        "detail", "خبيرة تجميل لعرسك", "اعثر عليها في ولايتك",
        "استعدي بلا توتر",
        [("ابحثي عن خبيرة", "تصفحي التقييمات والخبرة"),
         ("تواصلي مباشرة", "اتصال أو واتساب للاتفاق"),
         ("احجزي موعدك", "طلب خدمة مكتوب وواضح"),
         ("يومك يكتمل", "إطلالة كاملة بلا مفاجآت")],
        "sponsored", "المميزون لعرسك", "محترفون يظهرون أولاً"),
}

FILMS.update(FILMS2)


def render_film(name, scenes):
    total = sum(f for f, _ in scenes)
    plan = []  # (start, frames, render_fn)
    at = 0
    for frames, fn in scenes:
        plan.append((at, frames, fn))
        at += frames
    frame_dir = os.path.join("frames", name)
    os.makedirs(frame_dir, exist_ok=True)

    def frame_at(g):
        for start, frames, fn in plan:
            if start <= g < start + frames:
                local = g - start
                cur = fn(local, frames)
                # crossfade into next scene over the last FADE frames
                nxt = None
                for s2, f2, fn2 in plan:
                    if s2 == start + frames:
                        nxt = (s2, f2, fn2)
                if nxt and local >= frames - FADE:
                    a = (local - (frames - FADE) + 1) / (FADE + 1)
                    nxt_img = nxt[2](0, nxt[1])
                    return Image.blend(cur, nxt_img, a)
                return cur
        raise AssertionError(g)

    for g in range(total):
        frame_at(g).save(os.path.join(frame_dir, f"{g:05d}.png"))
        if g % 48 == 0:
            print(f"[{name}] {g}/{total}", flush=True)
    # QC stills: middle of each scene
    for i, (start, frames, fn) in enumerate(plan):
        mid = start + frames // 2
        frame_at(mid).save(os.path.join(OUT, f"qc_{name}_s{i + 1}.png"))
    out_mp4 = os.path.join(OUT, f"{name}.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-framerate", str(FPS),
         "-i", os.path.join(frame_dir, "%05d.png"),
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
         "-movflags", "+faststart", out_mp4],
        check=True)
    subprocess.run(["rm", "-rf", frame_dir], check=False)
    print(f"done {out_mp4}", flush=True)


def main():
    only = sys.argv[1:] or list(FILMS)
    for name in only:
        if name not in FILMS:
            print(f"unknown film {name}; known: {sorted(FILMS)}")
            sys.exit(2)
        render_film(name, FILMS[name])


if __name__ == "__main__":
    main()
