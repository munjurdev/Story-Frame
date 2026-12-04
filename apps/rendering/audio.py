"""Per-format narration and licensed background music settings."""

from __future__ import annotations

import wave
from pathlib import Path
from typing import Any

from apps.media_library.models import MediaAsset, ProjectAsset
from apps.projects.models import Project
from apps.rendering.models import AudioSettings
from workspace.orm_utils import model_record, utc_now
from apps.scripts.services import SCRIPT_KINDS


def narration_duration(path: Path | str) -> float:
    try:
        with wave.open(str(path), "rb") as audio:
            return audio.getnframes() / audio.getframerate()
    except (OSError, wave.Error, ZeroDivisionError) as exc:
        raise RuntimeError("Narration WAV could not be read.") from exc


def get_audio_settings(project_id: str, kind: str) -> dict[str, Any]:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Audio setting type must be 'long' or 'short'.")
    settings = AudioSettings.objects.filter(project_id=project_id, kind=kind).first()
    if settings:
        return model_record(settings)
    return {
        "project_id": project_id,
        "kind": kind,
        "music_asset_id": None,
        "narration_volume": 1.0,
        "music_volume": 0.12,
        "fade_in_seconds": 1.0,
        "fade_out_seconds": 2.0,
    }


def save_audio_settings(
    project_id: str,
    kind: str,
    *,
    music_asset_id: str | None,
    narration_volume: float,
    music_volume: float,
    fade_in_seconds: float,
    fade_out_seconds: float,
) -> dict[str, Any]:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Audio setting type must be 'long' or 'short'.")
    if not 0 <= narration_volume <= 2:
        raise ValueError("Narration volume must be between 0 and 2.")
    if not 0 <= music_volume <= 0.5:
        raise ValueError("Background music volume must be between 0 and 0.5.")
    if not 0 <= fade_in_seconds <= 30 or not 0 <= fade_out_seconds <= 30:
        raise ValueError("Music fades must be between 0 and 30 seconds.")
    if not Project.objects.filter(pk=project_id).exists():
        raise LookupError("Project not found.")
    if music_asset_id:
        asset = MediaAsset.objects.filter(pk=music_asset_id).first()
        if asset is None or asset.asset_type != "audio":
            raise ValueError("Choose an imported audio asset for background music.")
        if not ProjectAsset.objects.filter(
            project_id=project_id,
            asset_id=music_asset_id,
        ).exists():
            raise ValueError("Assign the music asset to this project before using it.")
    AudioSettings.objects.update_or_create(
        project_id=project_id,
        kind=kind,
        defaults={
            "music_asset_id": music_asset_id,
            "narration_volume": narration_volume,
            "music_volume": music_volume,
            "fade_in_seconds": fade_in_seconds,
            "fade_out_seconds": fade_out_seconds,
            "updated_at": utc_now(),
        },
    )
    return get_audio_settings(project_id, kind)
