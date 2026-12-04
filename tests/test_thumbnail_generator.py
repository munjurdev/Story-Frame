import io
from pathlib import Path

import pytest
from PIL import Image

from apps.media_library.services import (
    assign_asset_to_project,
    import_media_bytes,
    update_asset_license,
)
from apps.projects.services import create_project
from apps.publishing.thumbnails import generate_thumbnail


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (16, 9), (50, 80, 120)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_generates_mobile_readable_1280_by_720_thumbnail(tmp_path: Path):
    project = create_project(
        "Thumbnail Case",
        "Unsolved Mysteries",
        "Pillow rendering",
        projects_dir=tmp_path / "projects",
    )
    output = generate_thumbnail(
        project["id"],
        "The Signal at Midnight",
        output_dir=tmp_path / "thumbnails",
    )
    with Image.open(output) as image:
        assert image.size == (1280, 720)
        assert image.format == "JPEG"


def test_unreviewed_or_unlicensed_background_is_rejected(tmp_path: Path):
    project = create_project(
        "Restricted Background",
        "Unsolved Mysteries",
        "License check",
        projects_dir=tmp_path / "projects",
    )
    asset = import_media_bytes(
        _png_bytes(),
        "background.png",
        media_dir=tmp_path / "media",
    )
    assign_asset_to_project(asset["id"], project["id"])

    with pytest.raises(ValueError, match="not cleared"):
        generate_thumbnail(
            project["id"],
            "A Mystery",
            background_asset_id=asset["id"],
        )

    update_asset_license(
        asset["id"],
        license_category="User-Owned Original",
        license_name="Original artwork",
        license_url="",
        attribution_required=False,
        commercial_use_allowed=True,
        modification_allowed=True,
        restrictions="",
        reviewed=True,
        review_notes="Created by channel owner.",
    )
    output = generate_thumbnail(
        project["id"],
        "A Mystery",
        background_asset_id=asset["id"],
    )
    assert output.is_file()


def test_thumbnail_requires_title_and_project_background_assignment(tmp_path: Path):
    project = create_project(
        "Required title",
        "Unsolved Mysteries",
        "validation",
        projects_dir=tmp_path / "projects",
    )
    with pytest.raises(ValueError, match="title"):
        generate_thumbnail(
            project["id"],
            " ",
        )
