import io
import json
from pathlib import Path

import pytest
from PIL import Image

from apps.media_library.services import (
    assign_asset_to_project,
    delete_unused_asset,
    export_asset_manifest,
    import_media_bytes,
    import_media_file,
    project_asset_report,
    update_asset_license,
)
from apps.projects.services import create_project


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color=(20, 30, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_unknown_asset_is_blocked_then_requires_review_and_evidence(tmp_path: Path):
    media_dir = tmp_path / "media"
    project = create_project(
        "License Case",
        "Unsolved Mysteries",
        "License gating test",
        projects_dir=tmp_path / "projects",
    )
    asset = import_media_bytes(
        _png_bytes(),
        "..\\..\\mysterious.png",
        media_dir=media_dir,
    )
    assert Path(asset["file_path"]).parent == media_dir
    assert asset["file_name"] == "mysterious.png"
    assign_asset_to_project(asset["id"], project["id"])

    report = project_asset_report(project["id"])
    assert report["approved_render_allowed"] is False
    assert asset["id"] in report["blocked_asset_ids"]

    update_asset_license(
        asset["id"],
        license_category="Verified Creative Commons",
        license_name="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        attribution_required=True,
        commercial_use_allowed=True,
        modification_allowed=True,
        restrictions="Provide attribution.",
        reviewed=True,
        review_notes="Checked license and source page.",
    )
    missing_evidence = project_asset_report(project["id"])
    assert asset["id"] in missing_evidence["blocked_asset_ids"]
    assert asset["id"] in missing_evidence["missing_attribution_asset_ids"]

    update_asset_license(
        asset["id"],
        license_category="Verified Creative Commons",
        license_name="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        attribution_required=True,
        commercial_use_allowed=True,
        modification_allowed=True,
        restrictions="Provide attribution.",
        reviewed=True,
        source_provider="Creator website",
        source_url="https://example.test/original",
        creator_name="A. Creator",
        review_notes="Checked license and source page.",
    )
    final_report = project_asset_report(project["id"])
    assert final_report["approved_render_allowed"] is True
    assert json.loads(export_asset_manifest(project["id"]))[
        "assets"
    ][0]["license_name"] == "CC BY 4.0"
    assert "license_name" in export_asset_manifest(
        project["id"], format="csv"
    )


@pytest.mark.parametrize(
    ("missing_field", "expected_reason"),
    [
        ("creator", "Creator is not recorded."),
        ("license", "License is not recorded."),
        ("source", "Source URL or source review details are missing."),
    ],
)
def test_missing_asset_record_details_block_render(
    tmp_path: Path,
    missing_field: str,
    expected_reason: str,
):
    project = create_project(
        "Incomplete evidence",
        "Unsolved Mysteries",
        "Require complete asset records",
        projects_dir=tmp_path / "projects",
    )
    asset = import_media_bytes(
        _png_bytes(),
        "evidence.png",
        media_dir=tmp_path / "media",
    )
    assign_asset_to_project(asset["id"], project["id"])
    update_asset_license(
        asset["id"],
        license_category="User-Owned Original",
        license_name="" if missing_field == "license" else "Creator license",
        license_url="",
        attribution_required=False,
        commercial_use_allowed=True,
        modification_allowed=True,
        restrictions="",
        reviewed=True,
        source_provider="Original creator",
        source_url="" if missing_field == "source" else "https://example.test/source",
        creator_name="" if missing_field == "creator" else "A. Creator",
        review_notes="" if missing_field == "source" else "Created for this project.",
    )

    report = project_asset_report(project["id"])

    assert report["approved_render_allowed"] is False
    assert expected_reason in report["blocked_reasons"][asset["id"]]


def test_pexels_calls_are_disabled_without_explicit_opt_in(monkeypatch):
    from apps.media_library.services import download_pexels_video, search_pexels_videos

    monkeypatch.setenv("ENABLE_PEXELS_INTEGRATION", "false")
    monkeypatch.setenv("PEXELS_API_KEY", "test-key-not-a-real-credential")
    monkeypatch.setattr(
        "apps.media_library.services.requests.get",
        lambda *args, **kwargs: pytest.fail("Pexels request should remain disabled"),
    )

    with pytest.raises(RuntimeError, match="disabled"):
        search_pexels_videos("mystery")
    with pytest.raises(RuntimeError, match="disabled"):
        download_pexels_video({})


def test_invalid_media_and_unsupported_extension_are_rejected(tmp_path: Path):
    with pytest.raises(ValueError, match="invalid"):
        import_media_bytes(
            b"not an image",
            "broken.png",
            media_dir=tmp_path / "media",
        )
    with pytest.raises(ValueError, match="Supported types"):
        import_media_bytes(
            b"not media",
            "file.exe",
            media_dir=tmp_path / "media",
        )


def test_file_import_keeps_the_uploaded_filename(tmp_path: Path):
    source = tmp_path / "temporary-upload.png"
    source.write_bytes(_png_bytes())

    asset = import_media_file(
        source,
        original_filename="my original frame.png",
        media_dir=tmp_path / "media",
    )

    assert asset["file_name"] == "my_original_frame.png"


def test_import_local_file_records_file_metadata(tmp_path: Path):
    source = tmp_path / "source.png"
    source.write_bytes(_png_bytes())
    asset = import_media_file(
        source,
        media_dir=tmp_path / "media",
    )
    assert asset["file_size_bytes"] == len(_png_bytes())
    assert asset["downloaded_at"] == ""


def test_unused_assets_can_be_deleted_but_assigned_assets_are_protected(tmp_path: Path):
    media_dir = tmp_path / "media"
    project = create_project(
        "Asset retention",
        "Unsolved Mysteries",
        "Deletion guard",
        projects_dir=tmp_path / "projects",
    )
    unused = import_media_bytes(
        _png_bytes(),
        "unused.png",
        media_dir=media_dir,
    )
    delete_unused_asset(unused["id"], media_dir=media_dir)
    assert not Path(unused["file_path"]).exists()

    used = import_media_bytes(
        _png_bytes(),
        "assigned.png",
        media_dir=media_dir,
    )
    assign_asset_to_project(used["id"], project["id"])
    with pytest.raises(ValueError, match="assigned"):
        delete_unused_asset(used["id"], media_dir=media_dir)
    assert Path(used["file_path"]).is_file()

