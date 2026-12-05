"""Project CRUD operations backed by Django's ORM."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from django.db import transaction
from django.db.models.functions import Lower

from core.runtime_config import BASE_DIR
from apps.media_library.models import ProjectAsset
from apps.narration.models import VoiceSettings
from apps.projects.models import Project
from apps.rendering.models import AudioSettings, SubtitleSettings
from apps.scenes.models import Scene
from apps.scripts.models import Script
from workspace.orm_utils import model_record, utc_now


PROJECTS_DIR = BASE_DIR / "projects"
MAX_BUILD_DETAIL_CHARS = 20_000
PROJECT_STATUSES = (
    "Draft",
    "Script Approved",
    "Voice Generated",
    "Assets Assigned",
    "Ready to Render",
    "Rendered",
    "Reviewed",
    "Approved for Upload",
    "Published",
)


def _project_directory_name(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-") or "project"
    return f"{slug[:48]}-{uuid.uuid4().hex[:8]}"


def create_project(
    title: str,
    category: str,
    topic: str,
    projects_dir: Path | str = PROJECTS_DIR,
) -> dict[str, Any]:
    """Create a project record and a unique project folder."""
    clean_title = title.strip()
    clean_category = category.strip()
    clean_topic = topic.strip()
    if not clean_title:
        raise ValueError("Project title is required.")
    if not clean_category:
        raise ValueError("Project category is required.")
    if not clean_topic:
        raise ValueError("Project topic is required.")
    if any("\x00" in value for value in (clean_title, clean_category, clean_topic)):
        raise ValueError("Project details contain an unsupported null character.")

    root = Path(projects_dir)
    root.mkdir(parents=True, exist_ok=True)
    project_dir = root / _project_directory_name(clean_title)
    project_dir.mkdir(exist_ok=False)
    timestamp = utc_now()
    try:
        project = Project.objects.create(
            title=clean_title,
            category=clean_category,
            topic=clean_topic,
            status="Draft",
            project_dir=str(project_dir.resolve()),
            created_at=timestamp,
            updated_at=timestamp,
        )
    except Exception:
        project_dir.rmdir()
        raise
    return model_record(project)


def build_detail_tail(job_id: str, line: str = "") -> None:
    """Append a log line to the job's bounded detail buffer."""
    from apps.projects.models import BuildJob

    job = BuildJob.objects.filter(pk=job_id).first()
    if job is None:
        return
    previous = str(job.detail or "")
    job.detail = (previous + "\n" + line)[-MAX_BUILD_DETAIL_CHARS:]
    job.save(update_fields=["detail", "updated_at"])



def list_projects() -> list[dict[str, Any]]:
    return [
        model_record(project)
        for project in Project.objects.order_by("-updated_at", Lower("title"))
    ]


def get_project(project_id: str) -> dict[str, Any] | None:
    project = Project.objects.filter(pk=project_id).first()
    return model_record(project) if project else None


def update_project(
    project_id: str,
    *,
    title: str,
    category: str,
    topic: str,
    status: str,
) -> dict[str, Any]:
    clean_title, clean_category, clean_topic = title.strip(), category.strip(), topic.strip()
    if not clean_title or not clean_category or not clean_topic:
        raise ValueError("Project title, category, and topic are required.")
    if any("\x00" in value for value in (clean_title, clean_category, clean_topic)):
        raise ValueError("Project details contain an unsupported null character.")
    if status not in PROJECT_STATUSES:
        raise ValueError("Invalid project status.")

    updated = Project.objects.filter(pk=project_id).update(
        title=clean_title,
        category=clean_category,
        topic=clean_topic,
        status=status,
        updated_at=utc_now(),
    )
    if not updated:
        raise LookupError("Project not found.")
    project = get_project(project_id)
    if project is None:
        raise RuntimeError("Updated project could not be retrieved.")
    return project


def delete_project(project_id: str) -> None:
    """Delete the project and related records while preserving project files."""
    deleted, _ = Project.objects.filter(pk=project_id).delete()
    if not deleted:
        raise LookupError("Project not found.")


def duplicate_project(
    project_id: str,
    projects_dir: Path | str = PROJECTS_DIR,
) -> dict[str, Any]:
    source = Project.objects.filter(pk=project_id).first()
    if source is None:
        raise LookupError("Project not found.")

    duplicate = None
    try:
        with transaction.atomic():
            duplicate = create_project(
                title=f"{source.title} (Copy)",
                category=source.category,
                topic=source.topic,
                projects_dir=projects_dir,
            )
            scripts = Script.objects.filter(project_id=project_id)
            Script.objects.bulk_create(
                [
                    Script(
                        project_id=duplicate["id"],
                        kind=script.kind,
                        original_text=script.original_text,
                        edited_text=script.edited_text,
                        approved=False,
                        created_at=utc_now(),
                        updated_at=utc_now(),
                    )
                    for script in scripts
                ]
            )
            ProjectAsset.objects.bulk_create(
                [
                    ProjectAsset(
                        project_id=duplicate["id"],
                        asset_id=asset.asset_id,
                        added_at=asset.added_at,
                    )
                    for asset in ProjectAsset.objects.filter(project_id=project_id)
                ]
            )
            Scene.objects.bulk_create(
                [
                    Scene(
                        project_id=duplicate["id"],
                        kind=scene.kind,
                        scene_number=scene.scene_number,
                        narration_text=scene.narration_text,
                        duration_seconds=scene.duration_seconds,
                        transition=scene.transition,
                        subtitle_text=scene.subtitle_text,
                        media_asset_id=scene.media_asset_id,
                        music_asset_id=scene.music_asset_id,
                        music_volume=scene.music_volume,
                        reviewed=False,
                        created_at=utc_now(),
                    )
                    for scene in Scene.objects.filter(project_id=project_id)
                ]
            )
            voice = VoiceSettings.objects.filter(project_id=project_id).first()
            if voice:
                VoiceSettings.objects.create(
                    project_id=duplicate["id"],
                    model_path=voice.model_path,
                    speaker_id=voice.speaker_id,
                    length_scale=voice.length_scale,
                    updated_at=utc_now(),
                )
            SubtitleSettings.objects.bulk_create(
                [
                    SubtitleSettings(
                        project_id=duplicate["id"],
                        kind=subtitle.kind,
                        edited_srt=subtitle.edited_srt,
                        font_name=subtitle.font_name,
                        font_size=subtitle.font_size,
                        font_color=subtitle.font_color,
                        background_enabled=subtitle.background_enabled,
                        position=subtitle.position,
                        updated_at=utc_now(),
                    )
                    for subtitle in SubtitleSettings.objects.filter(project_id=project_id)
                ]
            )
            AudioSettings.objects.bulk_create(
                [
                    AudioSettings(
                        project_id=duplicate["id"],
                        kind=audio.kind,
                        music_asset_id=audio.music_asset_id,
                        narration_volume=audio.narration_volume,
                        music_volume=audio.music_volume,
                        fade_in_seconds=audio.fade_in_seconds,
                        fade_out_seconds=audio.fade_out_seconds,
                        updated_at=utc_now(),
                    )
                    for audio in AudioSettings.objects.filter(project_id=project_id)
                ]
            )
    except Exception:
        if duplicate:
            Path(duplicate["project_dir"]).rmdir()
        raise

    result = get_project(duplicate["id"])
    if result is None:
        raise RuntimeError("Duplicated project could not be retrieved.")
    return result
