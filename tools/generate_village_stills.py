"""
Cinematic "illustration" stills for "The Village That Disappeared".

Generates 14 moody 16:9 stills (1920x1080) sharing one visual world:
deep blacks, a strong single key light, clear silhouettes, thin horizon
haze, and film grain. Stylized illustration (not photoreal): figures are
silhouettes, no faces rendered. Scene-specific composition per VISUAL-BIBLE.
"""
from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

W, H = 1920, 1080
OUT = Path(__file__).resolve().parent.parent / "projects" / "the-village-that-disappeared-080649b5" / "visuals"
OUT.mkdir(parents=True, exist_ok=True)

# palette
SKY_TOP = (8, 12, 24)
SKY_HOR = (44, 58, 80)
FOG = (150, 172, 196)
AMBER = (240, 176, 96)
AMBER_DIM = (150, 104, 52)
WOOD = (38, 30, 30)
WOOD_LIGHT = (150, 112, 78)


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _vgrad(top, bottom, w=W, h=H):
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        c = _lerp(top, bottom, (y / max(1, h - 1)) ** 0.9)
        for x in range(w):
            px[x, y] = c
    return img


def _glow(cx, cy, radius, color, opacity=160):
    """Radial glow composited additively-ish onto a full-size RGBA canvas."""
    size = radius * 4
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i in range(16, 0, -1):
        r = radius * (i / 16)
        a = int(opacity * (1 - i / 16) ** 2.4)
        d.ellipse((size / 2 - r, size / 2 - r, size / 2 + r, size / 2 + r), fill=(*color, a))
    layer = layer.filter(ImageFilter.GaussianBlur(radius * 0.1))
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    canvas.paste(layer, (int(cx - size / 2), int(cy - size / 2)), layer)
    return canvas


def _haze(img, color, y, half_h, strength=0.5, blur=90):
    """Soft horizontal haze band, blended (screen-like) so it never replaces the scene."""
    band = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(band)
    d.ellipse((0, y - half_h, W, y + half_h), fill=int(255 * strength))
    band = band.filter(ImageFilter.GaussianBlur(blur))
    # lighten toward color by the band amount (screen blend), capped so it stays subtle
    overlay = Image.new("RGB", (W, H), color)
    tint = Image.blend(img, overlay, 0.35)
    return Image.composite(tint, img, band)
    """A soft horizontal haze band (used thinly at the horizon, not full screen)."""
    band = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(band)
    d.ellipse((0, y - half_h, W, y + half_h), fill=int(255 * strength))
    band = band.filter(ImageFilter.GaussianBlur(blur))
    overlay = Image.new("RGB", (W, H), color)
    return Image.composite(overlay, img, band)


def _grain(img, amount=10, seed=1):
    noise = Image.effect_noise((W, H), amount).convert("RGB")
    return ImageChops.blend(img, ImageChops.add(img, noise, scale=1.0, offset=-amount // 2), 0.6)


def _vignette(img, strength=0.6):
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse((-w * 0.18, -h * 0.3, w * 1.18, h * 1.3), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(200))
    dark = Image.new("RGB", (w, h), (0, 0, 0))
    return Image.composite(img, Image.blend(img, dark, strength), mask)


def _finish(img, grain_amt=9, vig=0.6, seed=1):
    img = _vignette(img, vig)
    img = ImageOps.autocontrast(img.convert("RGB"), cutoff=1)
    return _grain(img, grain_amt, seed)


def _tree(d, x, base, h, color, mirror=False):
    """Conifer silhouette. base = ground y, h = total height."""
    sign = -1 if mirror else 1
    tiers = 5
    for i in range(tiers, 0, -1):
        t = i / tiers
        wdt = h * 0.30 * t
        yy = base - h * (0.12 + 0.85 * t)
        d.polygon([(x, yy - h * 0.22), (x - wdt, yy), (x + wdt, yy)], fill=color)
    d.rectangle((x - h * 0.02, base - h * 0.15, x + h * 0.02, base), fill=tuple(int(c * 0.7) for c in color))


def _forest(img, base_y, color, n=70, hrange=(0.5, 1.05), seed=0, mirrors=True):
    rng = random.Random(seed)
    d = ImageDraw.Draw(img)
    for i in range(n):
        x = rng.uniform(-0.05 * W, 1.05 * W)
        h = H * rng.uniform(*hrange)
        _tree(d, x, base_y, h, color, mirror=(mirrors and rng.random() < 0.4))
    return img


def _village(img, base_y, scale, color, seed=0, amber_windows=True):
    rng = random.Random(seed)
    d = ImageDraw.Draw(img)
    for _ in range(11):
        x = rng.uniform(-0.05 * W, 1.05 * W)
        w = rng.uniform(0.045, 0.11) * W * scale
        h = rng.uniform(0.10, 0.30) * scale * H
        d.rectangle((x, base_y - h, x + w, base_y), fill=color)
        d.polygon([(x - w * 0.15, base_y - h), (x + w / 2, base_y - h - h * 0.5), (x + w * 1.15, base_y - h)], fill=tuple(int(c * 0.75) for c in color))
        if amber_windows:
            ww = w * 0.16
            wh = h * 0.15
            for wy in (0.32, 0.6, 0.85):
                for wx in (0.22, 0.58):
                    if rng.random() > 0.4:
                        d.rectangle((x + w * wx, base_y - h * wy - wh, x + w * wx + ww, base_y - h * wy + wh), fill=AMBER)
    return img


def _figure(d, x, y, h, color=(8, 10, 16), lean=0.0, hood=False, shoulders=1.0):
    cx = x + lean * h
    # legs
    d.rectangle((x - h * 0.035, y - h * 0.46, x - h * 0.005, y - h * 0.06), fill=color)
    d.rectangle((x + h * 0.005, y - h * 0.46, x + h * 0.04, y - h * 0.06), fill=color)
    # torso with lean
    d.polygon([(x - h * 0.05, y - h * 0.46), (x + h * 0.05, y - h * 0.46),
               (cx + h * 0.06 * shoulders, y - h * 0.86), (cx - h * 0.06 * shoulders, y - h * 0.86)], fill=color)
    # head
    d.ellipse((cx - h * 0.05, y - h * 0.95, cx + h * 0.05, y - h * 0.83), fill=color)
    if hood:
        d.polygon([(cx - h * 0.09, y - h * 0.9), (cx, y - h * 1.02), (cx + h * 0.09, y - h * 0.9)], fill=color)
    if shoulders > 1.0:
        d.ellipse((cx - h * 0.1, y - h * 0.9, cx + h * 0.1, y - h * 0.72), fill=color)


def _pond(img, y, seed=0):
    d = ImageDraw.Draw(img)
    d.rectangle((0, y, W, H), fill=(12, 18, 28))
    rng = random.Random(seed)
    for i in range(18):
        ry = y + (H - y) * rng.uniform(0.03, 0.9)
        ww = W * rng.uniform(0.12, 0.5)
        x0 = rng.uniform(0, W - ww)
        d.arc((x0, ry, x0 + ww, ry + rng.uniform(5, 16)), 200, 340, fill=(60, 76, 98), width=2)
    return img


# ---------------- scenes ----------------

def scene1():
    """Vanishing village at night, fog, one lit window."""
    img = _vgrad(SKY_TOP, SKY_HOR)
    img = _forest(img, H * 1.02, (8, 13, 24), n=80, hrange=(0.55, 1.1), seed=11)
    img = _haze(img, FOG, H * 0.6, 120, 0.45, 120)
    img = _village(img, H * 0.72, 1.0, (22, 30, 46), seed=11)
    img = Image.alpha_composite(img.convert("RGBA"), _glow(W * 0.36, H * 0.7, 300, AMBER_DIM, 120)).convert("RGB")
    img = _forest(img, H * 1.02, (6, 9, 18), n=30, hrange=(0.9, 1.3), seed=12)
    img = _finish(img, 11, 0.62, seed=11)
    return img


def scene2():
    """Newspaper photo on a journalist's desk, window reflection."""
    img = _vgrad((16, 20, 30), (6, 8, 14))
    d = ImageDraw.Draw(img)
    # desk
    d.rectangle((W * 0.06, H * 0.64, W * 0.94, H * 0.72), fill=(30, 28, 32))
    # newspaper (warm paper, high contrast)
    px, py, pw, ph = W * 0.3, H * 0.28, W * 0.44, H * 0.36
    d.rectangle((px, py, px + pw, py + ph), fill=(226, 218, 196))
    d.rectangle((px, py, px + pw, py + 30), fill=(140, 132, 116))
    # grainy photo on paper
    pg = Image.new("RGB", (int(pw * 0.6), int(ph * 0.42)), (30, 36, 50))
    pd = ImageDraw.Draw(pg)
    pd.rectangle((0, 0, pg.width, pg.height), fill=(52, 58, 76))
    pd.rectangle((int(pg.width * 0.18), int(pg.height * 0.22), int(pg.width * 0.82), int(pg.height * 0.92)), fill=(86, 92, 112))
    pd.ellipse((int(pg.width * 0.43), int(pg.height * 0.08), int(pg.width * 0.57), int(pg.height * 0.36)), fill=(126, 132, 150))
    rng = random.Random(21)
    for _ in range(60):
        x, y = rng.uniform(0, pg.width), rng.uniform(0, pg.height)
        pd.line((x, y, x + rng.uniform(-25, 25), y + rng.uniform(-18, 18)), fill=(44, 48, 64), width=1)
    img.paste(pg, (int(px + pw * 0.08), int(py + ph * 0.16)))
    d = ImageDraw.Draw(img)
    d.rectangle((px, py, px + pw, py + ph), outline=(120, 112, 96), width=3)
    # window reflection (cold light wedge)
    d.polygon([(W * 0.64, H * 0.04), (W * 1.0, H * 0.04), (W * 1.0, H * 0.6), (W * 0.64, H * 0.6)], fill=(110, 132, 160))
    img = Image.alpha_composite(img.convert("RGBA"), _glow(W * 0.5, H * 0.62, 380, AMBER_DIM, 80)).convert("RGB")
    img = _finish(img, 9, 0.52, seed=21)
    return img


def scene3():
    """Arif at his desk, documents, determined silhouette."""
    img = _vgrad((14, 18, 28), (5, 7, 12))
    d = ImageDraw.Draw(img)
    d.rectangle((0, H * 0.62, W, H * 0.7), fill=(26, 24, 28))
    d.rectangle((W * 0.08, H * 0.7, W * 0.92, H * 0.8), fill=(32, 29, 34))
    # papers
    for dx, dw in [(0.14, 0.2), (0.36, 0.14), (0.54, 0.22)]:
        d.rectangle((W * dx, H * 0.5, W * (dx + dw), H * 0.65), fill=(220, 214, 198))
        for ln in range(6):
            d.line((W * dx + 18, H * 0.52 + ln * 12, W * (dx + dw) - 18, H * 0.52 + ln * 12), fill=(160, 158, 150), width=2)
    # Arif silhouette, back/side at desk, dark jacket + backpack
    _figure(d, W * 0.6, H * 0.74, H * 0.52, color=(14, 18, 26), lean=-0.03, hood=False)
    d.rectangle((W * 0.62, H * 0.24, W * 0.67, H * 0.56), fill=(36, 30, 28))  # backpack
    # notebook
    d.rectangle((W * 0.4, H * 0.56, W * 0.5, H * 0.6), fill=(70, 60, 90))
    # cold window
    d.rectangle((W * 0.78, H * 0.14, W * 0.97, H * 0.5), fill=(120, 146, 178))
    d.line((W * 0.875, H * 0.14, W * 0.875, H * 0.5), fill=(40, 46, 60), width=5)
    d.line((W * 0.78, H * 0.32, W * 0.97, H * 0.32), fill=(40, 46, 60), width=5)
    img = _haze(img, FOG, H * 0.6, 130, 0.4, 100)
    img = _finish(img, 11, 0.6, seed=31)
    return img


def scene4():
    """Faded list of nine names, one circled twice, pencil."""
    img = _vgrad((22, 24, 28), (10, 11, 14))
    d = ImageDraw.Draw(img)
    px, py, pw, ph = W * 0.2, H * 0.2, W * 0.6, H * 0.62
    d.rectangle((px, py, px + pw, py + ph), fill=(200, 190, 164))
    rng = random.Random(41)
    for _ in range(40):
        sx, sy = rng.uniform(px, px + pw), rng.uniform(py, py + ph)
        d.ellipse((sx, sy, sx + rng.uniform(6, 36), sy + rng.uniform(3, 12)), fill=(168, 158, 136))
    for i in range(12):
        y = py + ph * (0.13 + i * 0.07)
        d.line((px + pw * 0.1, y, px + pw * (0.92 if i != 4 else 0.5), y), fill=(120, 116, 108), width=3)
    cx, cy = px + pw * 0.44, py + ph * 0.46
    r = pw * 0.14
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(160, 60, 60), width=9)
    d.ellipse((cx - r + 8, cy - r + 6, cx + r + 8, cy + r + 6), outline=(176, 72, 62), width=6)
    d.rectangle((px + pw * 0.74, py + ph * 0.8, px + pw * 0.8, py + ph * 0.99), fill=(210, 186, 96))
    d.polygon([(px + pw * 0.8, py + ph * 0.8), (px + pw * 0.86, py + ph * 0.9), (px + pw * 0.8, py + ph * 0.99)], fill=(235, 230, 220))
    img = _finish(img, 13, 0.42, seed=41)
    return img


def scene5():
    """Packing at dawn / rural train platform, mist."""
    img = _vgrad((18, 24, 38), (6, 9, 16))
    img = _forest(img, H * 0.72, (24, 32, 48), n=45, hrange=(0.25, 0.6), seed=13)
    d = ImageDraw.Draw(img)
    # platform
    d.rectangle((W * 0.62, H * 0.62, W * 0.99, H * 0.68), fill=(70, 66, 70))
    d.rectangle((W * 0.62, H * 0.68, W * 0.99, H * 0.75), fill=(44, 42, 46))
    # train
    d.rectangle((W * 0.72, H * 0.44, W * 0.92, H * 0.6), fill=(44, 48, 58))
    d.rectangle((W * 0.75, H * 0.47, W * 0.89, H * 0.54), fill=(150, 168, 196))
    # left: Arif packing a bag with letter
    _figure(d, W * 0.24, H * 0.74, H * 0.5, color=(14, 18, 26), lean=-0.01)
    d.rectangle((W * 0.18, H * 0.56, W * 0.3, H * 0.78), fill=(122, 86, 58))
    d.rectangle((W * 0.19, H * 0.6, W * 0.27, H * 0.67), fill=(210, 210, 220))
    img = _haze(img, FOG, H * 0.72, 180, 0.55, 140)
    img = _finish(img, 10, 0.62, seed=13)
    return img


def scene6():
    """Arif walking a mud road into fog forest, small figure."""
    img = _vgrad((8, 12, 24), (2, 4, 10))
    img = _forest(img, H * 1.02, (7, 12, 22), n=90, hrange=(0.5, 1.1), seed=17)
    d = ImageDraw.Draw(img)
    d.polygon([(W * 0.4, H), (W * 0.6, H), (W * 0.56, H * 0.5), (W * 0.44, H * 0.5)], fill=(56, 48, 40))
    d.polygon([(W * 0.43, H), (W * 0.57, H), (W * 0.545, H * 0.58), (W * 0.455, H * 0.58)], fill=(70, 60, 50))
    _figure(d, W * 0.5, H * 0.56, H * 0.18, color=(10, 14, 22))
    img = _haze(img, FOG, H * 0.6, 220, 0.65, 160)
    img = _finish(img, 12, 0.65, seed=17)
    return img


def scene7():
    """Paused on foggy path, listening; single bare footprint."""
    img = _vgrad((12, 18, 30), (3, 6, 14))
    img = _forest(img, H * 1.02, (9, 15, 26), n=70, hrange=(0.5, 1.05), seed=19)
    d = ImageDraw.Draw(img)
    d.ellipse((W * 0.32, H * 0.76, W * 0.39, H * 0.8), fill=(36, 30, 26))
    d.ellipse((W * 0.35, H * 0.745, W * 0.37, H * 0.775), fill=(40, 34, 30))
    _figure(d, W * 0.54, H * 0.8, H * 0.44, color=(16, 20, 28), lean=0.05)
    img = Image.alpha_composite(img.convert("RGBA"), _glow(W * 0.66, H * 0.6, 320, (160, 178, 200), 50)).convert("RGB")
    img = _haze(img, FOG, H * 0.62, 380, 0.8, 160)
    img = _finish(img, 11, 0.6, seed=19)
    return img


def scene8():
    """Old wooden house at dusk, door open, warm light, fog."""
    img = _vgrad((12, 18, 32), (3, 5, 11))
    img = _forest(img, H * 1.02, (8, 13, 24), n=70, hrange=(0.55, 1.1), seed=23)
    d = ImageDraw.Draw(img)
    hx, hy, hw, hh = W * 0.4, H * 0.32, W * 0.24, H * 0.34
    d.rectangle((hx, hy, hx + hw, hy + hh), fill=(44, 34, 32))
    d.polygon([(hx - 24, hy), (hx + hw / 2, hy - hh * 0.55), (hx + hw + 24, hy)], fill=(30, 24, 26))
    # door open + warm light
    d.rectangle((hx + hw * 0.3, hy + hh * 0.18, hx + hw * 0.64, hy + hh), fill=(24, 16, 12))
    d.rectangle((hx + hw * 0.34, hy + hh * 0.24, hx + hw * 0.6, hy + hh * 0.94), fill=(240, 176, 96))
    img = Image.alpha_composite(img.convert("RGBA"), _glow(hx + hw * 0.47, hy + hh * 0.55, 400, AMBER_DIM, 170)).convert("RGB")
    img = _haze(img, FOG, H * 0.68, 220, 0.7, 150)
    img = _finish(img, 12, 0.62, seed=23)
    return img


def scene9():
    """Old photos on a shelf, one of a young Arif; hand holding one."""
    img = _vgrad((20, 22, 30), (8, 9, 12))
    d = ImageDraw.Draw(img)
    d.rectangle((W * 0.16, H * 0.46, W * 0.84, H * 0.53), fill=(40, 34, 38))
    d.rectangle((W * 0.16, H * 0.53, W * 0.84, H * 0.58), fill=(26, 22, 26))
    rng = random.Random(29)
    for i in range(5):
        px = W * 0.2 + i * (W * 0.13)
        ph_ = H * rng.uniform(0.2, 0.3)
        pw_ = ph_ * rng.uniform(0.75, 0.95)
        py_ = H * 0.47 - ph_
        d.rectangle((px, py_, px + pw_, py_ + ph_), fill=(214, 206, 186))
        d.rectangle((px + 8, py_ + 8, px + pw_ - 8, py_ + ph_ * 0.55), fill=(96, 102, 122))
        d.ellipse((px + pw_ / 2 - 16, py_ + ph_ * 0.28, px + pw_ / 2 + 16, py_ + ph_ * 0.48), fill=(140, 146, 160))
    # foreground figure holding a bright photo
    _figure(d, W * 0.64, H * 0.82, H * 0.44, color=(18, 22, 30), lean=0.06)
    d.rectangle((W * 0.52, H * 0.44, W * 0.7, H * 0.64), fill=(228, 222, 206))
    d.rectangle((W * 0.54, H * 0.47, W * 0.68, H * 0.59), fill=(120, 128, 152))
    img = _haze(img, FOG, H * 0.5, 150, 0.3, 100)
    img = _finish(img, 10, 0.52, seed=29)
    return img


def scene10():
    """Sealed wardrobe door, Arif hand breaking it; hidden room wall map."""
    img = _vgrad((12, 16, 26), (3, 5, 12))
    d = ImageDraw.Draw(img)
    wx, wy, ww, wh = W * 0.4, H * 0.28, W * 0.22, H * 0.52
    d.rectangle((wx, wy, wx + ww, wy + wh), fill=(44, 36, 38))
    d.rectangle((wx + ww * 0.16, wy + wh * 0.08, wx + ww * 0.84, wy + wh * 0.96), fill=(58, 48, 50))
    # dark wax seal
    scx, scy = wx + ww * 0.5, wy + wh * 0.5
    d.ellipse((scx - 95, scy - 95, scx + 95, scy + 95), fill=(20, 14, 18))
    d.ellipse((scx - 68, scy - 68, scx + 68, scy + 68), fill=(46, 34, 40))
    _figure(d, W * 0.8, H * 0.84, H * 0.44, color=(14, 18, 26), lean=-0.18)
    # hidden-room hint: wall map inside the door reveal
    d.rectangle((wx + ww * 0.2, wy + wh * 0.22, wx + ww * 0.5, wy + wh * 0.92), fill=(70, 58, 44))
    d.rectangle((wx + ww * 0.24, wy + wh * 0.28, wx + ww * 0.46, wy + wh * 0.86), fill=(150, 138, 104))
    d.line((wx + ww * 0.28, wy + wh * 0.62, wx + ww * 0.44, wy + wh * 0.62), fill=(100, 88, 66), width=2)
    d.line((wx + ww * 0.34, wy + wh * 0.5, wx + ww * 0.34, wy + wh * 0.74), fill=(100, 88, 66), width=2)
    d.ellipse((wx + ww * 0.37, wy + wh * 0.36, wx + ww * 0.41, wy + wh * 0.46), fill=(190, 70, 70))
    img = _haze(img, FOG, H * 0.6, 200, 0.55, 140)
    img = _finish(img, 12, 0.6, seed=37)
    return img


def scene11():
    """Arif reading diary/letter by single light, dark room, tension."""
    img = _vgrad((8, 12, 24), (3, 5, 11))
    img = Image.alpha_composite(img.convert("RGBA"), _glow(W * 0.5, H * 0.66, 460, AMBER_DIM, 180)).convert("RGB")
    d = ImageDraw.Draw(img)
    _figure(d, W * 0.5, H * 0.78, H * 0.52, color=(10, 14, 22), lean=0.0)
    d.rectangle((W * 0.39, H * 0.63, W * 0.63, H * 0.76), fill=(220, 212, 194))
    d.line((W * 0.51, H * 0.63, W * 0.51, H * 0.76), fill=(160, 152, 140), width=3)
    for ln in range(7):
        d.line((W * 0.41, H * 0.66 + ln * 14, W * 0.49, H * 0.66 + ln * 14), fill=(120, 114, 104), width=2)
        d.line((W * 0.53, H * 0.66 + ln * 14, W * 0.61, H * 0.66 + ln * 14), fill=(120, 114, 104), width=2)
    d.line((W * 0.62, H * 0.76, W * 0.64, H * 0.79), fill=(120, 60, 60), width=4)
    # bookshelves
    for i in range(3):
        d.rectangle((W * 0.07, H * (0.16 + i * 0.18), W * 0.24, H * (0.19 + i * 0.18)), fill=(44, 36, 36))
        for b in range(6):
            d.rectangle((W * 0.085 + b * W * 0.025, H * (0.14 + i * 0.18) - H * 0.05, W * (0.085 + b * W * 0.025 + 0.013), H * (0.19 + i * 0.18)), fill=(64, 52, 46))
    img = _finish(img, 11, 0.58, seed=41)
    return img


def scene12():
    """Extreme close-up of torn, pressed-ink paper."""
    img = _vgrad((22, 24, 30), (10, 11, 14))
    d = ImageDraw.Draw(img)
    px, py, pw, ph = W * 0.1, H * 0.18, W * 0.8, H * 0.66
    d.rectangle((px, py, px + pw, py + ph), fill=(212, 202, 180))
    for i in range(16):
        y = py + ph * (0.16 + i * 0.052)
        d.line((px + pw * 0.08, y, px + pw * 0.92, y), fill=(126, 120, 110), width=6)
    # torn tear
    d.polygon([(px + pw * 0.42, py + ph * 0.5), (px + pw * 0.56, py + ph * 0.44), (px + pw * 0.52, py + ph * 0.58)], fill=(20, 16, 16))
    d.line((px + pw * 0.42, py + ph * 0.5, px + pw * 0.56, py + ph * 0.44), fill=(244, 238, 220), width=3)
    img = Image.alpha_composite(img.convert("RGBA"), _glow(W * 0.5, py + ph * 0.98, 420, (230, 232, 224), 70)).convert("RGB")
    img = _finish(img, 13, 0.38, seed=43)
    return img


def scene13():
    """Arif walking away toward the pond at night, phone light low."""
    img = _vgrad((6, 10, 22), (1, 2, 8))
    # house left
    d = ImageDraw.Draw(img)
    hx, hy, hw, hh = W * 0.14, H * 0.4, W * 0.17, H * 0.3
    d.rectangle((hx, hy, hx + hw, hy + hh), fill=(30, 24, 26))
    d.polygon([(hx - 18, hy), (hx + hw / 2, hy - hh * 0.55), (hx + hw + 18, hy)], fill=(20, 16, 20))
    # path
    d.polygon([(W * 0.3, H * 0.8), (W * 0.6, H * 0.8), (W * 0.88, H), (W * 0.08, H)], fill=(44, 38, 38))
    _figure(d, W * 0.46, H * 0.82, H * 0.26, color=(6, 8, 14))
    img = Image.alpha_composite(img.convert("RGBA"), _glow(W * 0.46, H * 0.82, 220, (210, 210, 200), 100)).convert("RGB")
    _pond(img, H * 0.84, seed=47)
    img = _haze(img, FOG, H * 0.8, 200, 0.6, 150)
    img = _finish(img, 12, 0.66, seed=47)
    return img


def scene14():
    """At the pond's edge; reflection in the water that is NOT his, watching back."""
    img = _vgrad((8, 12, 24), (1, 2, 9))
    _pond(img, H * 0.78, seed=53)
    d = ImageDraw.Draw(img)
    # reeds
    rng = random.Random(53)
    for i in range(46):
        x = rng.uniform(0, W)
        bh = rng.uniform(H * 0.08, H * 0.3)
        d.line((x, H * 0.82, x + rng.uniform(-10, 10), H * 0.82 - bh), fill=(34, 48, 56), width=3)
        d.ellipse((x - 5, H * 0.82 - bh - 6, x + 5, H * 0.82 - bh + 4), fill=(46, 60, 66))
    _figure(d, W * 0.48, H * 0.82, H * 0.32, color=(4, 6, 12))
    # long shadow
    d.polygon([(W * 0.42, H * 0.82), (W * 0.6, H * 0.82), (W * 1.0, H), (W * 0.38, H)], fill=(4, 6, 12))
    # the NOT-him reflection: face outline watching
    fx, fy = W * 0.54, H * 0.9
    d.ellipse((fx - 46, fy - 60, fx + 46, fy + 50), outline=(140, 152, 176), width=4)
    d.arc((fx - 34, fy - 14, fx + 34, fy + 46), 0, 180, fill=(120, 132, 156), width=4)
    d.ellipse((fx - 14, fy - 24, fx - 2, fy - 12), fill=(240, 176, 96))   # one amber eye
    img = Image.alpha_composite(img.convert("RGBA"), _glow(fx, fy - 10, 300, AMBER_DIM, 120)).convert("RGB")
    img = _haze(img, FOG, H * 0.8, 340, 0.8, 150)
    img = _finish(img, 13, 0.66, seed=53)
    return img


BUILDERS = [scene1, scene2, scene3, scene4, scene5, scene6, scene7, scene8,
            scene9, scene10, scene11, scene12, scene13, scene14]

if __name__ == "__main__":
    for i, fn in enumerate(BUILDERS, start=1):
        img = fn()
        img.save(OUT / f"scene_{i:02d}.png", "PNG", optimize=True)
        print("saved", i)
    print("done", len(BUILDERS), "images in", OUT)
