"""Create clearly labeled fictional-story thumbnails with Pillow."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from apps.media_library.services import get_asset, list_project_assets
from apps.projects.services import get_project


THUMBNAIL_SIZE = (1280, 720)
MAX_TITLE_LENGTH = 100


def _approved_background(
    project_id: str,
    asset_id: str,
) -> Path:
    project_assets = {asset["id"] for asset in list_project_assets(project_id)}
    if asset_id not in project_assets:
        raise ValueError("Background image must first be assigned to this project.")
    asset = get_asset(asset_id)
    if asset is None or asset["asset_type"] != "image":
        raise ValueError("Select an imported image asset.")
    if (
        asset["license_category"] in {"License Unknown", "Restricted"}
        or not asset["reviewed"]
        or not asset["commercial_use_allowed"]
        or not asset["modification_allowed"]
    ):
        raise ValueError("Background image is not cleared for commercial thumbnail use.")
    if asset["attribution_required"] and (
        not asset["creator_name"] or not asset["source_url"]
    ):
        raise ValueError("Complete the required creator and source attribution first.")
    if asset["license_category"] in {
        "Verified Public Domain",
        "Verified Creative Commons",
        "Pexels Licensed",
    } and (not asset["license_url"] or not asset["source_url"]):
        raise ValueError("Background image license evidence URLs are missing.")
    return Path(asset["file_path"])


def generate_thumbnail(
    project_id: str,
    title: str,
    *,
    background_asset_id: str | None = None,
    output_dir: Path | str | None = None,
) -> Path:
    project = get_project(project_id)
    if project is None:
        raise LookupError("Project not found.")
    clean_title = " ".join(title.split())
    if not clean_title:
        raise ValueError("Thumbnail title is required.")
    if len(clean_title) > MAX_TITLE_LENGTH:
        raise ValueError("Thumbnail title must be 100 characters or fewer.")

    if background_asset_id:
        background_path = _approved_background(project_id, background_asset_id)
        if not background_path.is_file():
            raise FileNotFoundError("Background image file is missing.")
        with Image.open(background_path) as source:
            image = ImageOps.fit(
                source.convert("RGB"),
                THUMBNAIL_SIZE,
                method=Image.Resampling.LANCZOS,
            )
    else:
        image = Image.new("RGB", THUMBNAIL_SIZE, (13, 20, 36))

    overlay = Image.new("RGBA", THUMBNAIL_SIZE, (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)
    overlay_draw.rectangle((0, 0, 900, 720), fill=(7, 12, 24, 200))
    overlay_draw.ellipse((870, 120, 1320, 570), fill=(67, 60, 128, 95))
    image = Image.alpha_composite(image.convert("RGBA"), overlay)
    draw = ImageDraw.Draw(image)
    draw.text((76, 80), "STORYFRAME ORIGINAL", fill=(188, 176, 255, 255))

    font_path = Path("C:/Windows/Fonts/arialbd.ttf")
    try:
        font = ImageFont.truetype(str(font_path), 76)
        small_font = ImageFont.truetype(str(font_path), 30)
    except OSError:
        font = ImageFont.load_default()
        small_font = font
    words = clean_title.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if draw.textbbox((0, 0), candidate, font=font)[2] > 820 and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    line_height = 100
    start_y = max(190, (720 - min(4, len(lines)) * line_height) // 2)
    for line in lines[:4]:
        draw.text(
            (76, start_y),
            line,
            font=font,
            fill=(255, 255, 255, 255),
            stroke_width=3,
            stroke_fill=(0, 0, 0, 220),
        )
        start_y += line_height
    draw.text(
        (76, 630),
        "A FICTIONAL MYSTERY STORY",
        font=small_font,
        fill=(202, 205, 217, 255),
    )

    root = Path(output_dir) if output_dir else Path(project["project_dir"]) / "thumbnails"
    root.mkdir(parents=True, exist_ok=True)
    safe_slug = re.sub(r"[^a-z0-9]+", "-", clean_title.casefold()).strip("-")[:40]
    output_path = root / f"{safe_slug or 'thumbnail'}_{uuid.uuid4().hex[:8]}.jpg"
    image.convert("RGB").save(output_path, format="JPEG", quality=92, optimize=True)
    return output_path
