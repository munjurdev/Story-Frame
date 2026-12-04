"""Manually supplied YouTube metadata persistence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from apps.publishing.models import VideoMetadata
from apps.projects.models import Project
from workspace.orm_utils import model_record, utc_now
from apps.scripts.services import SCRIPT_KINDS


YOUTUBE_CATEGORIES = (
    "Education",
    "Entertainment",
    "Film & Animation",
    "People & Blogs",
    "Travel & Events",
)


def get_metadata(project_id: str, kind: str) -> dict[str, Any] | None:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Metadata type must be 'long' or 'short'.")
    metadata = VideoMetadata.objects.filter(project_id=project_id, kind=kind).first()
    return model_record(metadata) if metadata else None


def save_metadata(
    project_id: str,
    kind: str,
    *,
    video_title: str,
    description: str,
    tags: str,
    hashtags: str,
    category: str,
    source_references: str,
    thumbnail_path: str = "",
) -> dict[str, Any]:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Metadata type must be 'long' or 'short'.")
    title = video_title.strip()
    if not title:
        raise ValueError("Video title is required.")
    if len(title) > 100 or len(description) > 5_000 or len(tags) > 1_000:
        raise ValueError("One or more metadata fields exceed the allowed length.")
    if category not in YOUTUBE_CATEGORIES:
        raise ValueError("Choose a supported YouTube category.")
    if len(hashtags) > 500 or len(source_references) > 10_000:
        raise ValueError("Hashtags or source references exceed the allowed length.")
    project = Project.objects.filter(pk=project_id).first()
    if project is None:
        raise LookupError("Project not found.")
    if thumbnail_path:
        thumbnail = Path(thumbnail_path).resolve()
        try:
            thumbnail.relative_to(Path(project.project_dir).resolve())
        except ValueError as exc:
            raise ValueError("Thumbnail path must be inside this project's folder.") from exc
        if thumbnail.suffix.casefold() not in {".jpg", ".jpeg", ".png"} or not thumbnail.is_file():
            raise ValueError("Thumbnail file must be an existing JPG or PNG.")
    VideoMetadata.objects.update_or_create(
        project_id=project_id,
        kind=kind,
        defaults={
            "video_title": title,
            "description": description.strip(),
            "tags": tags.strip(),
            "hashtags": hashtags.strip(),
            "category": category,
            "source_references": source_references.strip(),
            "thumbnail_path": thumbnail_path,
            "updated_at": utc_now(),
        },
    )
    metadata = get_metadata(project_id, kind)
    if metadata is None:
        raise RuntimeError("Metadata could not be retrieved after saving.")
    return metadata
