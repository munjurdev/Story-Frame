from pathlib import Path

import pytest

from apps.rendering.audio import get_audio_settings, save_audio_settings
from apps.media_library.services import assign_asset_to_project, import_media_bytes
from apps.projects.services import create_project


def test_audio_mix_settings_require_project_assigned_music_asset(tmp_path: Path):
    project = create_project(
        "Music Case",
        "Historical Mysteries",
        "Licensed music workflow",
        projects_dir=tmp_path / "projects",
    )
    music = import_media_bytes(
        b"audio placeholder",
        "ambient.mp3",
        media_dir=tmp_path / "media",
    )
    settings = {
        "narration_volume": 1.0,
        "music_volume": 0.12,
        "fade_in_seconds": 1,
        "fade_out_seconds": 2,
    }
    with pytest.raises(ValueError, match="Assign"):
        save_audio_settings(
            project["id"],
            "long",
            music_asset_id=music["id"],
            **settings,
        )

    assign_asset_to_project(music["id"], project["id"])
    saved = save_audio_settings(
        project["id"],
        "long",
        music_asset_id=music["id"],
        **settings,
    )
    assert saved["music_asset_id"] == music["id"]
    assert get_audio_settings(project["id"], "short")["music_asset_id"] is None


def test_audio_mix_limits_are_enforced(tmp_path: Path):
    project = create_project(
        "Limits",
        "Historical Mysteries",
        "Audio limits",
        projects_dir=tmp_path / "projects",
    )
    with pytest.raises(ValueError, match="music volume"):
        save_audio_settings(
            project["id"],
            "short",
            music_asset_id=None,
            narration_volume=1,
            music_volume=0.8,
            fade_in_seconds=1,
            fade_out_seconds=2,
        )
