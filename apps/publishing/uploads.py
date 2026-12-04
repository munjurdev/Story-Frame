"""Manual upload preparation; network uploads are intentionally disabled."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.db import transaction
from django.db.models import F

from apps.publishing.models import UploadHistory
from apps.projects.models import Project
from apps.rendering.models import VideoOutput
from apps.media_library.services import project_asset_report
from apps.publishing.metadata import get_metadata
from workspace.orm_utils import normalize_record, utc_now
from apps.projects.services import get_project


PRIVACY_STATUSES = ("private", "unlisted", "public")
UPLOAD_API_ENABLED = False


def prepare_manual_upload(
    project_id: str,
    video_output_id: str,
    privacy_status: str,
    *,
    confirmed: bool,
) -> dict[str, Any]:
    if not confirmed:
        raise ValueError("Explicit manual upload approval is required.")
    if privacy_status not in PRIVACY_STATUSES:
        raise ValueError("Choose private, unlisted, or public visibility.")
    project = get_project(project_id)
    if project is None:
        raise LookupError("Project not found.")
    output = VideoOutput.objects.filter(
        pk=video_output_id,
        project_id=project_id,
    ).first()
    if output is None:
        raise LookupError("Rendered video output was not found for this project.")
    output_path = Path(output.file_path)
    if not output_path.is_file() or output_path.stat().st_size <= 0:
        raise FileNotFoundError("Rendered video output is missing or empty.")
    metadata = get_metadata(project_id, output.kind)
    if metadata is None or not metadata["video_title"].strip():
        raise ValueError("Save metadata for this video format before preparing upload.")
    report = project_asset_report(project_id)
    if not report["approved_render_allowed"]:
        raise ValueError("Resolve project license and attribution issues first.")

    with transaction.atomic():
        approval = UploadHistory.objects.create(
            project_id=project_id,
            video_output_id=video_output_id,
            privacy_status=privacy_status,
            status="Prepared - API Disabled",
            youtube_video_id="",
            created_at=utc_now(),
        )
        Project.objects.filter(pk=project_id).update(
            status="Approved for Upload",
            updated_at=utc_now(),
        )
    return {
        "id": str(approval.pk),
        "project_id": project_id,
        "video_output_id": video_output_id,
        "privacy_status": privacy_status,
        "status": "Prepared - API Disabled",
        "video_title": metadata["video_title"],
    }


def list_upload_history(
    project_id: str | None = None,
) -> list[dict[str, Any]]:
    query = UploadHistory.objects.select_related("project", "video_output")
    if project_id:
        query = query.filter(project_id=project_id)
    rows = query.values(
        "id",
        "project_id",
        "video_output_id",
        "privacy_status",
        "status",
        "youtube_video_id",
        "created_at",
        "completed_at",
        project_title=F("project__title"),
        kind=F("video_output__kind"),
        file_path=F("video_output__file_path"),
    ).order_by("-created_at")[:100]
    return [normalize_record(dict(row)) for row in rows]
