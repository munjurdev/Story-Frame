from pathlib import Path

import pytest

from django.utils import timezone
from apps.rendering.models import RenderJob, VideoOutput
from apps.publishing.metadata import save_metadata
from apps.projects.services import create_project
from apps.publishing.uploads import prepare_manual_upload


def _create_output(project_id: str, output_path: Path) -> str:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(b"validated render")
    output_id = "output-test"
    created_at = timezone.now()
    RenderJob.objects.create(
        id="job-test",
        project_id=project_id,
        kind="short",
        status="Completed",
        created_at=created_at,
    )
    VideoOutput.objects.create(
        id=output_id,
        project_id=project_id,
        render_job_id="job-test",
        kind="short",
        file_path=str(output_path),
        duration_seconds=50,
        width=720,
        height=1280,
        created_at=created_at,
    )
    return output_id


def test_upload_preparation_requires_explicit_approval(tmp_path: Path):
    project = create_project(
        "Upload Case",
        "Unsolved Mysteries",
        "Manual upload preview",
        projects_dir=tmp_path / "projects",
    )
    output_id = _create_output(
        project["id"],
        Path(project["project_dir"]) / "output" / "short.mp4",
    )
    save_metadata(
        project["id"],
        "short",
        video_title="Manually reviewed title",
        description="Review before uploading.",
        tags="mystery",
        hashtags="#mystery",
        category="Education",
        source_references="",
    )

    with pytest.raises(ValueError, match="Explicit"):
        prepare_manual_upload(
            project["id"],
            output_id,
            "private",
            confirmed=False,
        )

    prepared = prepare_manual_upload(
        project["id"],
        output_id,
        "unlisted",
        confirmed=True,
    )
    assert prepared["status"] == "Prepared - API Disabled"
    assert prepared["privacy_status"] == "unlisted"


def test_upload_preparation_requires_metadata_and_valid_privacy(tmp_path: Path):
    project = create_project(
        "Missing metadata",
        "Unsolved Mysteries",
        "No upload",
        projects_dir=tmp_path / "projects",
    )
    output_id = _create_output(
        project["id"],
        Path(project["project_dir"]) / "output" / "short.mp4",
    )
    with pytest.raises(ValueError, match="metadata"):
        prepare_manual_upload(
            project["id"],
            output_id,
            "public",
            confirmed=True,
        )
    with pytest.raises(ValueError, match="visibility"):
        prepare_manual_upload(
            project["id"],
            output_id,
            "friends-only",
            confirmed=True,
        )
