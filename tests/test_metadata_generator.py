from pathlib import Path

import pytest

from apps.publishing.metadata import get_metadata, save_metadata
from apps.projects.services import create_project


def test_long_and_short_metadata_are_stored_separately(tmp_path: Path):
    project = create_project(
        "Metadata subject",
        "Historical Mysteries",
        "Manual references",
        projects_dir=tmp_path / "projects",
    )
    common = {
        "description": "A manually written description.",
        "tags": "history, mystery",
        "hashtags": "#history #mystery",
        "category": "Education",
        "source_references": "https://example.test/source",
    }
    long = save_metadata(
        project["id"],
        "long",
        video_title="Long video title",
        **common,
    )
    short = save_metadata(
        project["id"],
        "short",
        video_title="Short video title",
        **common,
    )
    assert long["video_title"] != short["video_title"]
    assert get_metadata(project["id"], "short")["kind"] == "short"


def test_metadata_requires_title_and_project_local_thumbnail(tmp_path: Path):
    project = create_project(
        "Metadata validation",
        "Unsolved Mysteries",
        "Validate paths",
        projects_dir=tmp_path / "projects",
    )
    fields = {
        "description": "",
        "tags": "",
        "hashtags": "",
        "category": "Education",
        "source_references": "",
    }
    with pytest.raises(ValueError, match="title"):
        save_metadata(
            project["id"],
            "long",
            video_title="",
            **fields,
        )
    with pytest.raises(ValueError, match="inside"):
        save_metadata(
            project["id"],
            "long",
            video_title="Title",
            thumbnail_path=str(tmp_path / "outside.png"),
            **fields,
        )
