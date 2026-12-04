"""Scene generation, editing, asset assignment, and ordering."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from django.db import transaction

from apps.media_library.models import MediaAsset, ProjectAsset
from apps.scenes.models import Scene
from apps.rendering.audio import narration_duration
from workspace.orm_utils import model_record, utc_now
from apps.projects.services import get_project
from apps.scripts.services import SCRIPT_KINDS, get_script


TRANSITIONS = ("cut", "fade", "dissolve")
_STOP_WORDS = {
    "about",
    "after",
    "again",
    "also",
    "and",
    "are",
    "been",
    "before",
    "but",
    "for",
    "from",
    "had",
    "has",
    "have",
    "into",
    "its",
    "just",
    "like",
    "more",
    "not",
    "now",
    "of",
    "that",
    "the",
    "their",
    "then",
    "there",
    "these",
    "they",
    "this",
    "through",
    "was",
    "were",
    "what",
    "when",
    "where",
    "which",
    "with",
    "would",
}


def _scene_record(scene: Scene) -> dict[str, Any]:
    record = model_record(scene)
    if scene.media_asset_id:
        record.update(
            media_file_name=scene.media_asset.file_name,
            media_file_path=scene.media_asset.file_path,
            media_asset_type=scene.media_asset.asset_type,
        )
    else:
        record.update(
            media_file_name=None,
            media_file_path=None,
            media_asset_type=None,
        )
    return record


def list_scenes(project_id: str, kind: str) -> list[dict[str, Any]]:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Scene type must be 'long' or 'short'.")
    scenes = (
        Scene.objects.filter(project_id=project_id, kind=kind)
        .select_related("media_asset")
        .order_by("scene_number")
    )
    return [_scene_record(scene) for scene in scenes]


def segment_script(text: str, *, max_words: int = 100) -> list[str]:
    paragraphs = [line.strip() for line in text.splitlines() if line.strip()]
    segments: list[str] = []
    for paragraph in paragraphs:
        words = paragraph.split()
        if len(words) <= max_words:
            segments.append(paragraph)
            continue
        sentences = re.split(r"(?<=[.!?])\s+", paragraph)
        current: list[str] = []
        current_words = 0
        for sentence in sentences:
            sentence_words = len(sentence.split())
            if current and current_words + sentence_words > max_words:
                segments.append(" ".join(current))
                current = []
                current_words = 0
            if sentence_words > max_words:
                if current:
                    segments.append(" ".join(current))
                    current = []
                    current_words = 0
                sentence_parts = sentence.split()
                for start in range(0, len(sentence_parts), max_words):
                    segments.append(" ".join(sentence_parts[start : start + max_words]))
                continue
            current.append(sentence)
            current_words += sentence_words
        if current:
            segments.append(" ".join(current))
    return segments


def _allocate_scene_durations(segments: list[str], total_seconds: float) -> list[float]:
    minimum_duration = 0.1
    if total_seconds < len(segments) * minimum_duration:
        raise ValueError("Narration is too short to assign a duration to every scene.")

    weights = [max(1, len("".join(segment.split()))) for segment in segments]
    remaining = set(range(len(segments)))
    durations = [0.0] * len(segments)
    remaining_seconds = total_seconds
    remaining_weight = sum(weights)

    while remaining:
        undersized = [
            index
            for index in remaining
            if remaining_seconds * weights[index] / remaining_weight < minimum_duration
        ]
        if not undersized:
            for index in remaining:
                durations[index] = remaining_seconds * weights[index] / remaining_weight
            break
        for index in undersized:
            durations[index] = minimum_duration
            remaining_seconds -= minimum_duration
            remaining_weight -= weights[index]
            remaining.remove(index)

    durations[-1] = total_seconds - sum(durations[:-1])
    return durations


def _allocate_scenes_from_narration(
    narration_path: Path,
    segments: list[str],
) -> list[float]:
    """Split one narration file into scene lengths that match its actual timing."""
    duration = narration_duration(narration_path)
    if duration <= 0:
        raise ValueError("The narration file is empty.")
    if duration < len(segments) * 0.1:
        raise ValueError("Narration is too short to assign a duration to every scene.")

    weights = [max(1, len(" ".join(segment.split()))) for segment in segments]
    remaining = set(range(len(segments)))
    durations = [0.0] * len(segments)
    remaining_seconds = duration
    remaining_weight = sum(weights)
    minimum_duration = 0.1

    while remaining:
        undersized = [
            index
            for index in remaining
            if remaining_seconds * weights[index] / remaining_weight < minimum_duration
        ]
        if not undersized:
            for index in remaining:
                durations[index] = remaining_seconds * weights[index] / remaining_weight
            break
        for index in undersized:
            durations[index] = minimum_duration
            remaining_seconds -= minimum_duration
            remaining_weight -= weights[index]
            remaining.remove(index)

    durations[-1] = duration - sum(durations[:-1])
    return durations


def generate_scenes_from_narration(
    project_id: str,
    kind: str,
    *,
    replace_existing: bool = False,
) -> list[dict[str, Any]]:
    """Build scenes from the finished narration file's actual timing.

    Narration is generated from one script, so the approved script is the source
    of the scene text; its word count maps onto the real audio length. Used after
    narration exists (i.e. by the one-command pipeline), because the cut points
    then come from the produced audio rather than a word-count estimate.
    """
    if kind not in SCRIPT_KINDS:
        raise ValueError("Scene type must be 'long' or 'short'.")
    project = get_project(project_id)
    if project is None:
        raise LookupError("Project not found.")
    narration_path = Path(project["project_dir"]) / "audio" / f"{kind}_narration.wav"
    if not narration_path.is_file():
        raise FileNotFoundError("Generate narration before creating scenes.")
    script = get_script(project_id, kind)
    if script is None or not script["edited_text"].strip():
        raise ValueError("The approved script is missing narration text.")
    segments = [segment.strip() for segment in segment_script(script["edited_text"]) if segment.strip()]
    if not segments:
        raise ValueError("The approved script has no narration text.")
    return _create_scenes(project_id, kind, segments, replace_existing=replace_existing)


def _create_scenes(
    project_id: str,
    kind: str,
    segments: list[str],
    *,
    replace_existing: bool,
) -> list[dict[str, Any]]:
    segments = [segment.strip() for segment in segments if segment.strip()]
    if not segments:
        raise ValueError("The approved script has no narration text.")
    project = get_project(project_id)
    if project is None:
        raise LookupError("Project not found.")
    narration_path = Path(project["project_dir"]) / "audio" / f"{kind}_narration.wav"
    if narration_path.is_file():
        durations = _allocate_scenes_from_narration(narration_path, segments)
    else:
        words_per_minute = 145 if kind == "long" else 155
        durations = [
            max(3.0, round(len(segment.split()) / words_per_minute * 60, 2))
            for segment in segments
        ]

    with transaction.atomic():
        if replace_existing or list_scenes(project_id, kind):
            Scene.objects.filter(project_id=project_id, kind=kind).delete()
        Scene.objects.bulk_create(
            [
                Scene(
                    id=str(uuid.uuid4()),
                    project_id=project_id,
                    kind=kind,
                    scene_number=number,
                    narration_text=narration,
                    duration_seconds=durations[number - 1],
                    transition="cut",
                    subtitle_text=narration,
                    reviewed=False,
                    created_at=utc_now(),
                )
                for number, narration in enumerate(segments, start=1)
            ]
        )
    return list_scenes(project_id, kind)


def generate_scenes_from_script(
    project_id: str,
    kind: str,
    *,
    replace_existing: bool = False,
) -> list[dict[str, Any]]:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Scene type must be 'long' or 'short'.")
    script = get_script(project_id, kind)
    if script is None or not script["approved"]:
        raise ValueError("Approve this script before creating scenes.")
    existing = list_scenes(project_id, kind)
    if existing and not replace_existing:
        raise FileExistsError("Scenes already exist. Confirm replacement to rebuild them.")
    segments = segment_script(script["edited_text"])
    return _create_scenes(project_id, kind, segments, replace_existing=replace_existing)


def sync_scenes_to_narration(
    project_id: str,
    kind: str,
) -> list[dict[str, Any]]:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Scene type must be 'long' or 'short'.")
    project = get_project(project_id)
    if project is None:
        raise LookupError("Project not found.")
    scenes = list_scenes(project_id, kind)
    if not scenes:
        raise ValueError("Create scenes before syncing them to narration.")

    narration_path = Path(project["project_dir"]) / "audio" / f"{kind}_narration.wav"
    if not narration_path.is_file():
        raise FileNotFoundError("Generate narration before syncing scene timings.")

    durations = _allocate_scene_durations(
        [scene["narration_text"] for scene in scenes],
        narration_duration(narration_path),
    )
    records = list(
        Scene.objects.filter(project_id=project_id, kind=kind).order_by("scene_number")
    )
    for scene, duration in zip(records, durations):
        scene.duration_seconds = duration
    Scene.objects.bulk_update(records, ("duration_seconds",))
    return list_scenes(project_id, kind)


def create_scene(
    project_id: str,
    kind: str,
    narration_text: str,
    *,
    duration_seconds: float,
) -> dict[str, Any]:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Scene type must be 'long' or 'short'.")
    if not narration_text.strip():
        raise ValueError("Scene narration is required.")
    if not 0.1 <= duration_seconds <= 3_600:
        raise ValueError("Scene duration must be between 0.1 and 3600 seconds.")
    if get_project(project_id) is None:
        raise LookupError("Project not found.")
    existing = list_scenes(project_id, kind)
    number = max((scene["scene_number"] for scene in existing), default=0) + 1
    scene_id = str(uuid.uuid4())
    Scene.objects.create(
        id=scene_id,
        project_id=project_id,
        kind=kind,
        scene_number=number,
        narration_text=narration_text.strip(),
        duration_seconds=duration_seconds,
        transition="cut",
        subtitle_text=narration_text.strip(),
        reviewed=False,
        created_at=utc_now(),
    )
    scene = _get_scene(scene_id)
    if scene is None:
        raise RuntimeError("Scene could not be retrieved after creation.")
    return scene


def _get_scene(scene_id: str) -> dict[str, Any] | None:
    scene = Scene.objects.filter(pk=scene_id).first()
    return model_record(scene) if scene else None


def update_scene(
    scene_id: str,
    *,
    narration_text: str,
    subtitle_text: str,
    duration_seconds: float,
    transition: str,
    asset_id: str | None,
    reviewed: bool,
) -> dict[str, Any]:
    if not narration_text.strip():
        raise ValueError("Scene narration is required.")
    if not 0.1 <= duration_seconds <= 3_600:
        raise ValueError("Scene duration must be between 0.1 and 3600 seconds.")
    if transition not in TRANSITIONS:
        raise ValueError("Unsupported transition type.")
    scene = Scene.objects.filter(pk=scene_id).first()
    if scene is None:
        raise LookupError("Scene not found.")
    if asset_id:
        asset = MediaAsset.objects.filter(pk=asset_id).first()
        if asset is None:
            raise LookupError("Media asset not found.")
        if asset.asset_type not in {"image", "video"}:
            raise ValueError("Scenes can only use image or video assets.")
        assigned = ProjectAsset.objects.filter(
            project_id=scene.project_id,
            asset_id=asset_id,
        ).exists()
        if not assigned:
            raise ValueError("Assign the asset to this project before using it in a scene.")
    scene.narration_text = narration_text.strip()
    scene.subtitle_text = subtitle_text.strip()
    scene.duration_seconds = duration_seconds
    scene.transition = transition
    scene.media_asset_id = asset_id
    scene.reviewed = reviewed
    scene.save(
        update_fields=(
            "narration_text",
            "subtitle_text",
            "duration_seconds",
            "transition",
            "media_asset",
            "reviewed",
        )
    )
    updated = _get_scene(scene_id)
    if updated is None:
        raise RuntimeError("Updated scene could not be retrieved.")
    return updated


def reorder_scenes(
    project_id: str,
    kind: str,
    ordered_scene_ids: list[str],
) -> list[dict[str, Any]]:
    scenes = list_scenes(project_id, kind)
    current_ids = {scene["id"] for scene in scenes}
    if len(ordered_scene_ids) != len(current_ids) or set(ordered_scene_ids) != current_ids:
        raise ValueError("Reorder must contain each existing scene exactly once.")
    records = list(
        Scene.objects.filter(project_id=project_id, kind=kind).order_by("scene_number")
    )
    offset = max((scene.scene_number for scene in records), default=0) + len(records) + 1
    by_id = {scene.id: scene for scene in records}
    with transaction.atomic():
        for index, scene_id in enumerate(ordered_scene_ids, start=1):
            by_id[scene_id].scene_number = offset + index
        Scene.objects.bulk_update(records, ("scene_number",))
        for index, scene_id in enumerate(ordered_scene_ids, start=1):
            by_id[scene_id].scene_number = index
        Scene.objects.bulk_update(records, ("scene_number",))
    return list_scenes(project_id, kind)


def suggest_assets_for_scene(
    scene_id: str,
) -> list[dict[str, Any]]:
    """Suggest project assets by text/filename overlap; user must review them."""
    scene = _get_scene(scene_id)
    if scene is None:
        raise LookupError("Scene not found.")
    words = {
        word.casefold()
        for word in re.findall(r"[A-Za-z0-9]{3,}", scene["narration_text"])
        if word.casefold() not in _STOP_WORDS
    }
    assets = MediaAsset.objects.filter(project_links__project_id=scene["project_id"])
    scored = []
    for asset in assets:
        asset_record = model_record(asset)
        file_words = {
            word.casefold()
            for word in re.findall(r"[A-Za-z0-9]{3,}", asset.file_name)
        }
        score = len(words & file_words)
        if score:
            asset_record["suggestion_score"] = score
            scored.append(asset_record)
    return sorted(scored, key=lambda item: (-item["suggestion_score"], item["file_name"]))
