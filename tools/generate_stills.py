"""
Parametric cinematic still generator for StoryFrame Studio.

Writes one 1920x1080 still per narration beat. Every input (subject, framing,
lighting, environment, palette, mood) is a data value, so the same code produces
a new film's visuals from a beat list; no prompt text or scene code is stored
per film.

Style is fixed by the visual bible: cold desaturated base, one warm key light,
thin horizon haze, vignette, fine grain. Figures are drawn as silhouettes with
a single warm rim light so a person reads consistently across beats and shots.

Run:  venv/Scripts/python tools/generate_stills.py --beats beats.json --out DIR
"""
from __future__ import annotations

import argparse
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

W, H = 1920, 1080


# ---------------------------------------------------------------- palette


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _shade(color, factor):
    return tuple(max(0, min(255, int(c * factor))) for c in color)


@dataclass
class Palette:
    sky_top: tuple
    sky_horizon: tuple
    haze: tuple
    warm: tuple
    warm_dim: tuple
    rock: tuple
    foliage: tuple
    ground: tuple
    figure: tuple = (8, 11, 18)


def _palette(scene_type: str, temperature: float, contrast: float) -> Palette:
    """Cold default with a warm key whose strength follows `temperature`."""
    cold = (7, 11, 24)
    mid = (34, 46, 66)
    far = (86, 104, 132)
    warm = (242, 178, 98) if temperature >= 0.6 else _mix((206, 176, 150), (242, 178, 98), temperature)
    warm_dim = _shade(warm, 0.62)
    if scene_type == "interior":
        return Palette(
            sky_top=_mix(cold, (26, 34, 44), 0.7),
            sky_horizon=_mix(mid, (58, 46, 44), 0.35),
            haze=_mix(far, warm_dim, 0.35),
            warm=warm,
            warm_dim=warm_dim,
            rock=_mix((46, 40, 40), (58, 54, 52), 0.4 * contrast),
            foliage=_mix((16, 22, 30), (44, 50, 44), 0.3),
            ground=_mix((22, 20, 22), (38, 34, 34), 0.4),
        )
    if scene_type == "water":
        return Palette(
            sky_top=cold,
            sky_horizon=mid,
            haze=_mix(far, warm_dim, 0.25),
            warm=warm,
            warm_dim=warm_dim,
            rock=_mix((30, 40, 52), (52, 62, 76), 0.4 * contrast),
            foliage=_mix((10, 18, 26), (30, 44, 54), 0.35),
            ground=_mix((14, 20, 28), (30, 38, 48), 0.4),
        )
    if scene_type == "light":
        return Palette(
            sky_top=_mix((40, 44, 58), (196, 192, 190), 0.55),
            sky_horizon=_mix((140, 148, 164), (238, 214, 176), 0.65),
            haze=_mix((214, 216, 214), warm, 0.4),
            warm=warm,
            warm_dim=warm_dim,
            rock=_mix((150, 148, 142), (196, 192, 186), 0.35 * contrast),
            foliage=_mix((96, 108, 104), (150, 150, 136), 0.35),
            ground=_mix((120, 118, 112), (170, 164, 152), 0.35),
        )
    return Palette(
        sky_top=cold,
        sky_horizon=mid,
        haze=_mix(far, warm_dim, 0.2),
        warm=warm,
        warm_dim=warm_dim,
        rock=_mix((40, 46, 58), (74, 82, 96), 0.4 * contrast),
        foliage=_mix((12, 18, 28), (34, 44, 58), 0.3),
        ground=_mix((18, 22, 30), (38, 44, 56), 0.4),
    )


# ---------------------------------------------------------------- primitives


def _vgrad(top, bottom, w=W, h=H, power=0.9):
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        color = _mix(top, bottom, (y / max(1, h - 1)) ** power)
        for x in range(w):
            px[x, y] = color
    return img


def _radial(size, color, opacity, power=2.4, blur=None):
    """A soft radial mask: white center -> transparent edge, blurred."""
    layer = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(layer)
    for i in range(24, 0, -1):
        radius = size * (i / 24)
        alpha = int(255 * (1 - i / 24) ** power)
        draw.ellipse((size / 2 - radius, size / 2 - radius, size / 2 + radius, size / 2 + radius), fill=alpha)
    if blur:
        layer = layer.filter(ImageFilter.GaussianBlur(blur))
    color_layer = Image.new("RGBA", (size, size), (*color, 255))
    return Image.composite(color_layer, Image.new("RGBA", (size, size), (0, 0, 0, 0)), layer)


def _light(
    img: Image.Image,
    size: int,
    color,
    opacity: int,
    center: tuple[float, float] | None = None,
) -> Image.Image:
    """Add a soft, localized warm light.

    The glow is composited onto the actual canvas at `center` and never resized
    to full-frame, so it reads as a lamp/light source instead of a global halo.
    """
    cx, cy = center if center is not None else (W / 2, H / 2)
    radius = size / 2
    left, top = int(cx - radius), int(cy - radius)
    right, bottom = int(cx + radius), int(cy + radius)
    # clamp the source into the canvas so it stays anchored, never stretched
    src_left, src_top = max(0, -left), max(0, -top)
    src_right, src_bottom = min(size, W - left), min(size, H - top)
    if src_right <= src_left or src_bottom <= src_top:
        return img
    glow = _radial(size, color, opacity).crop(
        (src_left, src_top, src_right, src_bottom)
    ).convert("RGBA")
    canvas = img.convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.paste(glow, (left, top), glow)
    # lighten (screen) so it never flattens shadows into a flat wash
    return Image.composite(
        ImageChops.screen(canvas, layer).convert("RGB"),
        img,
        layer.getchannel("A").point(lambda v: int(v * 0.55)),
    )


def _screen(base: Image.Image, overlay: Image.Image, amount=1.0):
    inverted = Image.eval(base, lambda v: 255 - v)
    mixed = ImageChops.screen(base, overlay)
    return Image.blend(base, mixed, amount)


def _haze(img, color, y, half_height, strength=0.5, blur=120):
    """Thin horizontal horizon haze.

    A flat band (not a full-width ellipse) that is blurred vertically, so it
    lifts the horizon like mist instead of drawing a visible ring.
    """
    band = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(band)
    draw.rectangle((0, y - half_height, W, y + half_height), fill=int(255 * strength))
    # blur horizontally a lot, vertically a little: mist is wide and shallow
    band = band.filter(ImageFilter.GaussianBlur((blur, max(1, blur // 12))))
    overlay = Image.new("RGB", (W, H), color)
    return Image.composite(Image.blend(img, overlay, 0.45), img, band)


def _grain(img, amount=9, seed=1):
    noise = Image.effect_noise((W, H), amount).convert("RGB")
    blended = ImageChops.add(img, noise, scale=1.0, offset=-amount // 2)
    return ImageChops.blend(img, blended, 0.6)


def _vignette(img, strength=0.6):
    mask = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((-W * 0.18, -H * 0.3, W * 1.18, H * 1.3), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(200))
    dark = Image.new("RGB", (W, H), (0, 0, 0))
    return Image.composite(img, Image.blend(img, dark, strength), mask)


def _tone_map(img: Image.Image, black: int, white: int) -> Image.Image:
    """Linear stretch within fixed black/white points, clipped at the ends."""
    span = max(1, white - black)

    def apply(channel):
        return channel.point(lambda v: max(0, min(255, int((v - black) * 255 / span))))

    return Image.merge("RGB", [apply(c) for c in img.split()])


def _finish(img, grain=10, vignette=0.6, seed=1, contrast=1.04):
    """Vignette -> one controlled contrast stretch -> grain.

    A single autocontrast pass with a high cutoff keeps dark scenes readable
    without lifting the whole frame to white (the previous double pass did that).
    """
    img = _vignette(img, vignette)
    # Clip-based tone map: scale the histogram between fixed black/white points so
    # a single bright window can't lift the whole frame. No full autocontrast.
    img = _tone_map(img.convert("RGB"), black=6, white=238)
    if contrast != 1.0:
        img = Image.eval(img, lambda v: int(128 + (v - 128) * contrast))
    return _grain(img, grain, seed)


# ---------------------------------------------------------------- set pieces


def _tree(draw, x, base_y, height, color, tier_count=5, spread=0.30):
    for tier in range(tier_count, 0, -1):
        t = tier / tier_count
        half = height * spread * t
        y = base_y - height * (0.10 + 0.86 * t)
        draw.polygon([(x, y - height * 0.20), (x - half, y), (x + half, y)], fill=color)
    draw.rectangle((x - height * 0.018, base_y - height * 0.16, x + height * 0.018, base_y), fill=_shade(color, 0.72))


def _silhouette_trees(img, base_y, color, count, seed, height_range=(0.45, 1.1), spread=0.30):
    rng = random.Random(seed)
    draw = ImageDraw.Draw(img)
    for _ in range(count):
        x = rng.uniform(-0.06 * W, 1.06 * W)
        height = H * rng.uniform(*height_range)
        _tree(draw, x, base_y, height, color, spread=spread)
    return img


def _house(draw, x, y, width, height, wall, roof, door_color=None, window_color=None):
    """Simple two-storey house silhouette with an open/closed roof."""
    draw.rectangle((x, y + height * 0.16, x + width, y + height), fill=wall)
    draw.rectangle((x, y + height * 0.05, x + width, y + height * 0.16), fill=_shade(wall, 1.12))
    draw.polygon(
        [(x - width * 0.08, y + height * 0.18), (x + width / 2, y - height * 0.30), (x + width * 1.08, y + height * 0.18)],
        fill=roof,
    )
    if door_color is not None:
        door_w = width * 0.16
        draw.rectangle((x + width * 0.40, y + height * 0.52, x + width * 0.40 + door_w, y + height), fill=door_color)
        if window_color is not None:
            draw.rectangle((x + width * 0.44, y + height * 0.58, x + width * 0.44 + door_w * 0.6, y + height * 0.80), fill=window_color)


def _windows(draw, x, y, width, height, color, columns=2, rows=2, seed=0):
    rng = random.Random(seed)
    for row in range(rows):
        for column in range(columns):
            if rng.random() < 0.22:
                continue
            cell_w = width / columns
            cell_h = height / rows
            draw.rectangle(
                (
                    x + column * cell_w + width * 0.05,
                    y + row * cell_h + height * 0.08,
                    x + column * cell_w + width * 0.05 + cell_w * 0.55,
                    y + row * cell_h + height * 0.08 + cell_h * 0.50,
                ),
                fill=color,
            )


def _figure(draw, x, ground_y, height, color, lean=0.0, hood=False, shoulders=1.0, rim=None, rim_width=4):
    """One consistent character: short black hair, dark jacket, backpack, warm rim."""
    head_cx = x + lean * height
    head_top = ground_y - height
    # legs
    draw.rectangle((x - height * 0.040, ground_y - height * 0.48, x - height * 0.008, ground_y - height * 0.10), fill=color)
    draw.rectangle((x + height * 0.008, ground_y - height * 0.48, x + height * 0.040, ground_y - height * 0.10), fill=color)
    # torso (jacket) with lean
    draw.polygon(
        [
            (x - height * 0.055, ground_y - height * 0.48),
            (x + height * 0.055, ground_y - height * 0.48),
            (head_cx + height * 0.060 * shoulders, head_top + height * 0.12),
            (head_cx - height * 0.060 * shoulders, head_top + height * 0.12),
        ],
        fill=color,
    )
    # backpack visible as a dark mass behind the torso
    draw.rectangle((x + height * 0.052, head_top + height * 0.22, x + height * 0.098, ground_y - height * 0.42), fill=_shade(color, 0.82))
    # head (short black hair, no face detail)
    draw.ellipse((head_cx - height * 0.052, head_top - height * 0.10, head_cx + height * 0.052, head_top + height * 0.02), fill=color)
    if hood:
        draw.polygon(
            [(head_cx - height * 0.10, head_top + height * 0.02), (head_cx, head_top - height * 0.20), (head_cx + height * 0.10, head_top + height * 0.02)],
            fill=color,
        )
    # warm rim light on one side so the figure separates from fog
    if rim is not None:
        draw.arc(
            (head_cx - height * 0.052, head_top - height * 0.10, head_cx + height * 0.052, head_top + height * 0.02),
            250, 300, fill=rim, width=rim_width,
        )
        draw.line(
            (x - height * 0.052, ground_y - height * 0.46, x - height * 0.062, ground_y - height * 0.52),
            fill=rim, width=rim_width,
        )
    return head_cx, head_top


def _path(draw, top_half_width, bottom_half_width, top_y, bottom_y, color, edge_color=None):
    """A road/path that narrows with distance: top is the near edge, bottom the vanishing point."""
    draw.polygon(
        [
            (W / 2 - bottom_half_width, top_y),
            (W / 2 + bottom_half_width, top_y),
            (W / 2 + top_half_width, bottom_y),
            (W / 2 - top_half_width, bottom_y),
        ],
        fill=color,
    )
    if edge_color is not None:
        draw.line((W / 2 - bottom_half_width, top_y, W / 2 - top_half_width, bottom_y), fill=edge_color, width=4)
        draw.line((W / 2 + bottom_half_width, top_y, W / 2 + top_half_width, bottom_y), fill=edge_color, width=4)


def _water(img, horizon_y, color, ripple_color, seed=0, moon=None, ripples=26):
    """Still or moonlit water: flat tone, sparse horizontal ripples, optional reflection."""
    draw = ImageDraw.Draw(img, "RGBA")
    rng = random.Random(seed)
    draw.rectangle((0, horizon_y, W, H), fill=color)
    if moon is not None:
        mx, my, mr = moon
        for i in range(3, 0, -1):
            radius = mr * (1 + i * 2.6)
            alpha = int(70 * (1 - i / 4) ** 2)
            draw.ellipse((mx - radius, horizon_y + radius * 0.55 - radius * 0.16, mx + radius, horizon_y + radius * 0.55 + radius * 0.16), fill=(*moon[3], alpha))
    for _ in range(ripples):
        y = horizon_y + rng.uniform(4, H - horizon_y - 4)
        length = rng.uniform(60, 340)
        x0 = rng.uniform(-0.2 * W, W + 0.2 * W - length)
        alpha = rng.randint(14, 70)
        draw.line((x0, y, x0 + length, y + rng.uniform(-2, 2)), fill=(*ripple_color, alpha), width=rng.choice((1, 1, 2)))
    return img


def _light_beam(img, start, end, color, opacity=26, width=140, blur=120):
    """A soft shaft of light (volumetric-ish). Additive screen blend, not a wash."""
    mask = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(mask)
    draw.polygon([start, (start[0] + width, start[1]), (end[0] + width * 2.2, end[1]), (end[0], end[1])], fill=int(255 * opacity))
    mask = mask.filter(ImageFilter.GaussianBlur(blur))
    layer = Image.new("RGB", (W, H), color)
    blended = Image.composite(Image.blend(img, layer, 0.5), img, mask)
    return Image.blend(img, blended, 0.9)


def _paper(img, box, fill=(216, 206, 184), seed=0, lines=10, line_color=(140, 132, 118), ruled=True):
    """Near-empty page: slight roughness, a few faint ruled lines. No legible glyphs."""
    draw = ImageDraw.Draw(img, "RGBA")
    x, y, w, h = box
    draw.rectangle((x, y, x + w, y + h), fill=fill)
    rng = random.Random(seed)
    for _ in range(40):
        sx, sy = rng.uniform(x, x + w), rng.uniform(y, y + h)
        draw.ellipse((sx, sy, sx + rng.uniform(4, 26), sy + rng.uniform(2, 8)), fill=(198, 188, 166, 140))
    if ruled:
        for index in range(lines):
            ly = y + h * (0.16 + index * (0.72 / max(1, lines - 1)))
            draw.line((x + w * 0.08, ly, x + w * 0.92, ly), fill=line_color + (60,), width=2)


# ---------------------------------------------------------------- scene builders


def _night_forest(width, height, scene_type, temperature, contrast, seed, base_y=None):
    palette = _palette(scene_type, temperature, contrast)
    img = _vgrad(palette.sky_top, palette.sky_horizon)
    img = _silhouette_trees(img, base_y or H * 1.03, _shade(palette.foliage, 0.85), 90, seed + 1, (0.45, 1.15))
    img = _haze(img, palette.haze, H * 0.62, 190, 0.6, 170)
    return img, palette


def beat_village_fog(seed, temperature, contrast):
    """Wide fog bank, a few rooftops with one or two lit windows, no people."""
    img, palette = _night_forest(0, 0, "exterior", temperature, contrast, seed, base_y=H * 1.02)
    draw = ImageDraw.Draw(img, "RGBA")
    rng = random.Random(seed + 7)
    for _ in range(9):
        x = rng.uniform(-0.05 * W, 0.95 * W)
        width = rng.uniform(70, 190)
        height = rng.uniform(120, 320)
        base = H * rng.uniform(0.70, 0.78)
        draw.rectangle((x, base - height, x + width, base), fill=_shade(palette.ground, 0.9))
        draw.polygon([(x - 12, base - height), (x + width / 2, base - height - height * 0.55), (x + width + 12, base - height)], fill=_shade(palette.foliage, 0.8))
        if rng.random() < 0.8:
            _windows(draw, x + width * 0.28, base - height * 0.72, width * 0.44, height * 0.26, palette.warm, seed=seed + rng.randint(0, 99))
    img = _light(img, 900, palette.warm_dim, 110, center=(W * 0.36, H * 0.70))
    img = _haze(img, palette.haze, H * 0.66, 260, 0.75, 200)
    img = _finish(img, 11, 0.66, seed)
    return img


def beat_desk(seed, temperature, contrast, window_cold=True):
    """Journalist's worktable: papers, notebook, lamp glow, window light."""
    img, palette = _night_forest(0, 0, "interior", temperature, contrast, seed, base_y=H * 1.0)
    draw = ImageDraw.Draw(img, "RGBA")
    # window on the left (cold exterior light)
    if window_cold:
        draw.rectangle((W * 0.06, H * 0.10, W * 0.30, H * 0.62), fill=_mix((120, 148, 180), (60, 74, 96), 0.25))
        for fx, fy, fw, fh in ((0.075, 0.16, 0.20, 0.18), (0.075, 0.40, 0.20, 0.16)):
            draw.rectangle((W * fx, H * fy, W * (fx + fw), H * (fy + fh)), fill=(150, 172, 198))
        draw.rectangle((W * 0.18, H * 0.10, W * 0.187, H * 0.62), fill=(40, 44, 58))
        draw.rectangle((W * 0.06, H * 0.36, W * 0.30, H * 0.367), fill=(40, 44, 58))
    # desk
    draw.rectangle((0, H * 0.66, W, H * 0.72), fill=_shade(palette.ground, 0.95))
    draw.rectangle((W * 0.04, H * 0.72, W * 0.96, H * 0.80), fill=_shade(palette.ground, 1.15))
    # papers
    _paper(img, (W * 0.40, H * 0.40, W * 0.30, H * 0.22), seed=seed, lines=8)
    _paper(img, (W * 0.72, H * 0.44, W * 0.18, H * 0.16), fill=(206, 196, 176), seed=seed + 3, lines=5)
    # notebook + lamp
    draw.rectangle((W * 0.30, H * 0.52, W * 0.38, H * 0.58), fill=(58, 48, 84))
    _glow_size = 520
    img = _light(img, 520, palette.warm_dim, 200, center=(W * 0.34, H * 0.55))
    img = _light_beam(img, (W * 0.44, H * 0.56), (W * 0.72, H * 0.80), palette.warm, opacity=22, width=150, blur=140)
    _finish_seed = _finish(img, 10, 0.56, seed, contrast)
    return _finish_seed


def beat_document(seed, temperature, contrast):
    """Close-up of a ruled list on paper with one heavy mark."""
    img, palette = _night_forest(0, 0, "interior", temperature, contrast, seed, base_y=H * 1.0)
    draw = ImageDraw.Draw(img, "RGBA")
    x, y, w, h = W * 0.22, H * 0.18, W * 0.56, H * 0.64
    _paper(img, (x, y, w, h), fill=(214, 204, 180), seed=seed, lines=11)
    # one entry is marked twice: a heavy circle and a short underline
    cx, cy = x + w * 0.46, y + h * 0.46
    radius = w * 0.13
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=(158, 62, 58, 235), width=max(6, int(w * 0.014)))
    draw.ellipse((cx - radius + 14, cy - radius + 12, cx + radius + 14, cy + radius + 12), outline=(176, 80, 68, 190), width=max(4, int(w * 0.010)))
    draw.line((x + w * 0.24, y + h * 0.74, x + w * 0.72, y + h * 0.74), fill=(168, 120, 70, 220), width=max(4, int(w * 0.012)))
    # pencil
    draw.rectangle((x + w * 0.80, y + h * 0.80, x + w * 0.86, y + h * 0.99), fill=(214, 186, 96))
    draw.polygon([(x + w * 0.86, y + h * 0.80), (x + w * 0.92, y + h * 0.89), (x + w * 0.86, y + h * 0.99)], fill=(236, 230, 216))
    img = _light(img, 700, (226, 222, 206), 90, center=(W * 0.50, H * 0.50))
    return _finish(img, 12, 0.44, seed, contrast * 0.95)


def beat_road(seed, temperature, contrast, scale=1.0, figure_height=0.22, facing="away"):
    """A figure on a narrow road receding into fog forest."""
    img, palette = _night_forest(0, 0, "exterior", temperature, contrast, seed, base_y=H * 1.02)
    draw = ImageDraw.Draw(img, "RGBA")
    top_y = H * 0.52
    _path(draw, W * 0.46, W * 0.05, top_y, H, _shade(palette.ground, 1.25), _shade(palette.foliage, 1.1))
    height = H * figure_height
    figure_x = W * 0.5
    if facing == "toward":
        # front-facing is a flat silhouette: hood + shoulders only
        draw.ellipse((figure_x - height * 0.16, top_y - height * 0.42, figure_x + height * 0.16, top_y - height * 0.10), fill=palette.figure)
        draw.rectangle((figure_x - height * 0.22, top_y - height * 0.10, figure_x + height * 0.22, top_y + height * 0.40), fill=palette.figure)
        _figure(draw, figure_x - height * 0.02, top_y + height * 0.42, height * 0.92, palette.figure, rim=palette.warm_dim, rim_width=max(2, int(height * 0.02)))
    else:
        _figure(draw, figure_x, top_y + height * 0.46, height, palette.figure, lean=-0.02, rim=palette.warm_dim, rim_width=max(2, int(height * 0.022)))
    img = _haze(img, palette.haze, H * 0.62, 240, 0.8, 190)
    img = _finish(img, 12, 0.66, seed, contrast)
    return img


def beat_house_dusk(seed, temperature, contrast, open_door=True):
    """Old house at dusk, one warm lit window/door, fog, pines."""
    img, palette = _night_forest(0, 0, "exterior", temperature, contrast, seed, base_y=H * 1.03)
    draw = ImageDraw.Draw(img, "RGBA")
    hx, hy, hw, hh = W * 0.40, H * 0.34, W * 0.24, H * 0.30
    _house(
        draw, hx, hy, hw, hh, _shade(palette.rock, 1.1), _shade(palette.foliage, 0.85),
        door_color=_shade(palette.warm_dim, 0.5) if open_door else None,
        window_color=palette.warm if open_door else _shade(palette.rock, 1.4),
    )
    if open_door:
        _windows(draw, hx + hw * 0.10, hy + hh * 0.12, hw * 0.30, hh * 0.30, palette.warm, columns=1, rows=1, seed=seed + 2)
        draw.rectangle((hx + hw * 0.36, hy + hh * 0.20, hx + hw * 0.62, hy + hh * 1.02), fill=(24, 16, 12))
        draw.rectangle((hx + hw * 0.40, hy + hh * 0.26, hx + hw * 0.58, hy + hh * 0.96), fill=palette.warm)
        img = _light(img, 900, palette.warm_dim, 220, center=(hx + hw * 0.48, hy + hh * 0.55))
    else:
        _windows(draw, hx + hw * 0.14, hy + hh * 0.16, hw * 0.22, hh * 0.26, palette.warm, columns=1, rows=1, seed=seed + 3)
    img = _haze(img, palette.haze, H * 0.70, 230, 0.75, 180)
    return _finish(img, 12, 0.64, seed, contrast)


def beat_photographs(seed, temperature, contrast):
    """Shelf of small frames, one face-out and brightly lit, a figure partly in the foreground."""
    img, palette = _night_forest(0, 0, "interior", temperature, contrast, seed, base_y=H * 1.0)
    draw = ImageDraw.Draw(img, "RGBA")
    # shelf
    draw.rectangle((W * 0.14, H * 0.50, W * 0.86, H * 0.53), fill=_shade(palette.rock, 1.2))
    draw.rectangle((W * 0.14, H * 0.58, W * 0.86, H * 0.615), fill=_shade(palette.rock, 0.9))
    rng = random.Random(seed + 11)
    for index in range(6):
        width = rng.uniform(70, 130)
        height = width * rng.uniform(0.95, 1.15)
        x = W * 0.18 + index * (W * 0.105) + rng.uniform(-18, 18)
        y = H * 0.50 - height
        lit = index in (2, 4)
        draw.rectangle((x, y, x + width, y + height), fill=(222, 214, 192))
        draw.rectangle((x + 8, y + 8, x + width - 8, y + height * 0.52), fill=(104, 112, 132) if lit else (64, 72, 90))
        if lit:
            draw.ellipse((x + width / 2 - 14, y + height * 0.24, x + width / 2 + 14, y + height * 0.46), fill=(176, 182, 198))
    # figure behind the shelf, holding one frame toward the light
    _figure(draw, W * 0.66, H * 0.86, H * 0.40, palette.figure, lean=0.06, rim=palette.warm_dim, rim_width=4)
    draw.rectangle((W * 0.50, H * 0.30, W * 0.66, H * 0.47), fill=(228, 222, 206))
    draw.rectangle((W * 0.52, H * 0.33, W * 0.64, H * 0.43), fill=(122, 130, 156))
    img = _haze(img, palette.haze, H * 0.46, 120, 0.28, 120)
    return _finish(img, 10, 0.54, seed, contrast)


def beat_doorway(seed, temperature, contrast):
    """Sealed door in a dark room, a hand/shoulder at the frame, hidden-room hint."""
    img, palette = _night_forest(0, 0, "interior", temperature, contrast, seed, base_y=H * 1.0)
    draw = ImageDraw.Draw(img, "RGBA")
    dx, dy, dw, dh = W * 0.40, H * 0.24, W * 0.22, H * 0.56
    draw.rectangle((dx - 26, dy - 26, dx + dw + 26, dy + dh + 26), fill=_shade(palette.rock, 0.85))
    draw.rectangle((dx, dy, dx + dw, dy + dh), fill=_shade(palette.rock, 1.15))
    draw.rectangle((dx + dw * 0.16, dy + dh * 0.08, dx + dw * 0.84, dy + dh * 0.96), fill=_shade(palette.foliage, 0.7))
    # sealed wax seal
    cx, cy = dx + dw * 0.5, dy + dh * 0.46
    draw.ellipse((cx - 88, cy - 88, cx + 88, cy + 88), fill=(24, 16, 22))
    draw.ellipse((cx - 66, cy - 66, cx + 66, cy + 66), fill=(48, 36, 42))
    # hidden-room hint: faint map lines inside the door reveal
    draw.rectangle((dx + dw * 0.22, dy + dh * 0.24, dx + dw * 0.52, dy + dh * 0.94), fill=(92, 76, 54))
    draw.rectangle((dx + dw * 0.26, dy + dh * 0.30, dx + dw * 0.48, dy + dh * 0.90), fill=(158, 142, 108))
    draw.line((dx + dw * 0.30, dy + dh * 0.66, dx + dw * 0.44, dy + dh * 0.66), fill=(104, 90, 68), width=4)
    draw.line((dx + dw * 0.36, dy + dh * 0.52, dx + dw * 0.36, dy + dh * 0.76), fill=(104, 90, 68), width=4)
    draw.ellipse((dx + dw * 0.355, dy + dh * 0.38, dx + dw * 0.415, dy + dh * 0.44), fill=(196, 76, 74))
    # figure at the left edge, leaning toward the door
    _figure(draw, W * 0.80, H * 0.90, H * 0.46, palette.figure, lean=-0.16, rim=palette.warm_dim, rim_width=4)
    img = _haze(img, palette.haze, H * 0.62, 200, 0.55, 160)
    return _finish(img, 12, 0.60, seed, contrast)


def beat_diary(seed, temperature, contrast):
    """Single figure reading by one lamp in a dark room, bookshelves behind."""
    img, palette = _night_forest(0, 0, "interior", temperature, contrast, seed, base_y=H * 1.0)
    img = _light(img, 1100, palette.warm_dim, 220, center=(W * 0.50, H * 0.72))
    draw = ImageDraw.Draw(img, "RGBA")
    _figure(draw, W * 0.50, H * 0.84, H * 0.50, palette.figure, lean=0.0, rim=palette.warm_dim, rim_width=5)
    draw.rectangle((W * 0.38, H * 0.66, W * 0.62, H * 0.79), fill=(222, 214, 194))
    draw.line((W * 0.50, H * 0.66, W * 0.50, H * 0.79), fill=(164, 156, 142), width=4)
    for line in range(7):
        draw.line((W * 0.40, H * 0.69 + line * 14, W * 0.48, H * 0.69 + line * 14), fill=(124, 118, 106), width=3)
        draw.line((W * 0.52, H * 0.69 + line * 14, W * 0.60, H * 0.69 + line * 14), fill=(124, 118, 106), width=3)
    for index in range(3):
        top = H * (0.14 + index * 0.19)
        draw.rectangle((W * 0.06, top, W * 0.24, top + H * 0.035), fill=_shade(palette.rock, 1.15))
        for book in range(7):
            color = _shade(palette.foliage, rng_value(seed, index, book) * 1.6 + 1.1)
            draw.rectangle((W * 0.075 + book * W * 0.022, top - H * 0.055, W * 0.075 + book * W * 0.022 + W * 0.012, top), fill=color)
    return _finish(img, 11, 0.58, seed, contrast)


def rng_value(seed, a, b):
    return random.Random(f"{seed}-{a}-{b}").random()


def beat_torn_page(seed, temperature, contrast):
    """Extreme close-up of paper with a torn edge and pressed-in lines."""
    img, palette = _night_forest(0, 0, "interior", temperature, contrast, seed, base_y=H * 1.0)
    draw = ImageDraw.Draw(img, "RGBA")
    x, y, w, h = W * 0.10, H * 0.16, W * 0.80, H * 0.68
    draw.rectangle((x, y, x + w, y + h), fill=(214, 204, 182))
    for line in range(16):
        ly = y + h * (0.14 + line * 0.052)
        draw.line((x + w * 0.08, ly, x + w * 0.92, ly), fill=(132, 126, 114), width=max(4, int(h * 0.006)))
    # torn tear
    draw.polygon(
        [(x + w * 0.44, y + h * 0.50), (x + w * 0.58, y + h * 0.43), (x + w * 0.52, y + h * 0.60)],
        fill=(22, 18, 20),
    )
    draw.line((x + w * 0.44, y + h * 0.50, x + w * 0.58, y + h * 0.43), fill=(246, 240, 224), width=max(3, int(w * 0.006)))
    draw.line((x + w * 0.52, y + h * 0.43, x + w * 0.52, y + h * 0.60), fill=(190, 178, 160), width=max(2, int(w * 0.004)))
    img = _light(img, 900, (232, 234, 228), 110, center=(W * 0.50, H * 0.50))
    return _finish(img, 13, 0.40, seed, contrast * 0.95)


def beat_pond(seed, temperature, contrast, reflection=True, figure_x=0.48, figure_height=0.32):
    """Pond at night. Optionally a second reflection that does not belong to the figure."""
    img, palette = _night_forest(0, 0, "water", temperature, contrast, seed, base_y=H * 1.0)
    horizon = H * 0.76
    img = _water(img, horizon, _mix(palette.ground, (8, 12, 20), 0.35), (150, 170, 200), seed=seed)
    draw = ImageDraw.Draw(img, "RGBA")
    # reeds at the near edge
    rng = random.Random(seed + 5)
    for _ in range(60):
        x = rng.uniform(0, W)
        height = rng.uniform(H * 0.06, H * 0.26)
        draw.line((x, horizon + 4, x + rng.uniform(-12, 12), horizon + 4 - height), fill=(36, 52, 62), width=4)
        draw.ellipse((x - 6, horizon + 4 - height - 8, x + 6, horizon + 4 - height + 4), fill=(50, 68, 76))
    # figure standing at the water's edge
    _figure(draw, W * figure_x, horizon + 6, H * figure_height, palette.figure, lean=-0.02, rim=palette.warm_dim, rim_width=4)
    draw.polygon(
        [
            (W * (figure_x - 0.07), horizon + 6),
            (W * (figure_x + 0.07), horizon + 6),
            (W * 1.0, H),
            (W * 0.30, H),
        ],
        fill=(5, 8, 14),
    )
    if reflection:
        # the second reflection: a head-and-shoulders outline that does not match the figure
        fx = W * (figure_x + 0.09)
        fy = horizon + 70
        draw.ellipse((fx - 46, fy - 92, fx + 46, fy - 4), outline=(150, 162, 188), width=5)
        draw.polygon([(fx - 52, fy + 40), (fx + 52, fy + 40), (fx + 30, horizon + 4), (fx - 30, horizon + 4)], outline=(150, 162, 188), width=5)
        draw.arc((fx - 36, fy - 30, fx + 36, fy + 18), 0, 180, fill=(150, 162, 188), width=5)
        draw.ellipse((fx - 16, fy - 46, fx - 4, fy - 34), fill=(240, 178, 98))
        img = _light(img, 700, palette.warm_dim, 150, center=(W * (figure_x + 0.09), H * 0.82))
    img = _haze(img, palette.haze, horizon, 300, 0.8, 170)
    return _finish(img, 13, 0.66, seed, contrast)


def beat_departure(seed, temperature, contrast):
    """Figure walking away along a lit path toward a dark pond beyond a house."""
    img, palette = _night_forest(0, 0, "exterior", temperature, contrast, seed, base_y=H * 1.03)
    draw = ImageDraw.Draw(img, "RGBA")
    hx, hy, hw, hh = W * 0.14, H * 0.36, W * 0.17, H * 0.28
    _house(draw, hx, hy, hw, hh, _shade(palette.rock, 1.0), _shade(palette.foliage, 0.85),
           door_color=(26, 18, 16), window_color=palette.warm_dim)
    # path leading to the water
    _path(draw, W * 0.42, W * 0.04, H * 0.72, H, _shade(palette.ground, 1.35), _shade(palette.foliage, 1.05))
    _figure(draw, W * 0.46, H * 0.84, H * 0.24, palette.figure, lean=-0.03, rim=palette.warm_dim, rim_width=4)
    img = _haze(img, palette.haze, H * 0.74, 220, 0.75, 190)
    img = _water(img, H * 0.90, _mix(palette.ground, (8, 12, 20), 0.2), (150, 170, 200), seed=seed + 3, ripples=14)
    return _finish(img, 12, 0.68, seed, contrast)


# ---------------------------------------------------------------- registry


# kind -> builder; the request (story beats) picks the kind, everything else is a number.
BUILDERS = {
    "village_fog": beat_village_fog,
    "desk": beat_desk,
    "document": beat_document,
    "road": beat_road,
    "house_dusk": beat_house_dusk,
    "photographs": beat_photographs,
    "doorway": beat_doorway,
    "diary": beat_diary,
    "torn_page": beat_torn_page,
    "pond": beat_pond,
    "departure": beat_departure,
}

# Narration beats for a ~3 minute Bengali mystery-thriller. Each beat becomes one
# still; the generator only ever sees this table, never a per-scene prompt file.
BEATS = [
    {"kind": "village_fog", "note": "far mist, silent rooftops, night, one warm window"},
    {"kind": "desk", "note": "journalist at worktable, cold window, lamp"},
    {"kind": "document", "note": "list of names, one marked twice"},
    {"kind": "road", "note": "small figure on a mud road into fog"},
    {"kind": "house_dusk", "note": "old house, open door, warm light"},
    {"kind": "photographs", "note": "shelf of old frames, one face-out"},
    {"kind": "doorway", "note": "sealed door, wax seal, hidden map hint"},
    {"kind": "diary", "note": "reading by one lamp, dark room"},
    {"kind": "torn_page", "note": "close-up of torn paper"},
    {"kind": "road", "note": "figure paused, listening, fog thick"},
    {"kind": "departure", "note": "walking away toward the pond"},
    {"kind": "pond", "note": "water edge, a reflection that is not his"},
]


def _beat_float(beat: dict, key: str, index: int, default: float) -> float:
    try:
        return float(beat.get(key, default))
    except (TypeError, ValueError):
        return default


def generate(beats: list[dict], out_dir: Path) -> list[Path]:
    """Render every beat with the shared palette/style so a film stays visually one world."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for index, beat in enumerate(beats, start=1):
        kind = beat["kind"]
        builder = BUILDERS[kind]
        # Per-beat variation: warm/cool and contrast shift while the film keeps one night palette.
        temperature = _beat_float(beat, "temperature", index, 0.55 if index % 2 else 0.35)
        contrast = _beat_float(beat, "contrast", index, 1.0)
        kwargs: dict = {"seed": 1000 + index * 37, "temperature": temperature, "contrast": contrast}
        if kind in {"road", "pond"}:
            kwargs["figure_height"] = float(beat.get("figure_height", 0.22 if kind == "road" else 0.32))
        if kind == "road":
            kwargs["facing"] = beat.get("facing", "away")
        image = builder(**kwargs)
        if image.size != (W, H):
            image = image.resize((W, H))
        path = out_dir / f"scene_{index:02d}.png"
        image.save(path, "PNG", optimize=True)
        written.append(path)
        print(f"  scene {index:02d} <- {kind:<14} {str(beat.get('note', ''))[:48]}")
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate cinematic stills from narration beats.")





    parser.add_argument("--beats", type=Path, required=True, help="JSON list of beat objects")
    parser.add_argument("--out", type=Path, required=True, help="Output folder for scene_XX.png")
    parser.add_argument("--count", type=int, default=None, help="Generate only the first N beats")
    args = parser.parse_args()
    beats = json.loads(args.beats.read_text(encoding="utf-8"))
    if not isinstance(beats, list) or not beats:
        print("Beats file must be a non-empty JSON array.")
        return 1
    if args.count:
        beats = beats[: args.count]
    unknown = {beat["kind"] for beat in beats} - set(BUILDERS)
    if unknown:
        print(f"Unknown beat kinds: {sorted(unknown)}. Known: {sorted(BUILDERS)}")
        return 1
    generate(beats, args.out)
    print(f"done {len(beats)} stills in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
