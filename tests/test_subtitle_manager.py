from pathlib import Path

import pytest

from apps.projects.services import create_project
from apps.rendering.subtitles import save_subtitle_settings, validate_srt


VALID_SRT = "1\n00:00:00,000 --> 00:00:02,000\nA clear subtitle.\n"


def test_save_subtitle_text_and_style(tmp_path: Path):
    project = create_project(
        "Subtitle case",
        "Unsolved Mysteries",
        "Subtitle styling",
        projects_dir=tmp_path / "projects",
    )
    settings = save_subtitle_settings(
        project["id"],
        "short",
        VALID_SRT,
        font_name="Verdana",
        font_size=36,
        font_color="Yellow",
        background_enabled=True,
        position="Top",
    )
    assert settings["font_name"] == "Verdana"
    assert settings["font_size"] == 36
    assert settings["position"] == "Top"


@pytest.mark.parametrize(
    "bad_srt",
    [
        "",
        "caption with no cue",
        "1\n00:00:03,000 --> 00:00:02,000\nWrong order",
        "1\nnot a time --> 00:00:02,000\nNo timing",
    ],
)
def test_invalid_srt_is_rejected(bad_srt):
    with pytest.raises(ValueError):
        validate_srt(bad_srt)


def test_rejects_unsupported_style_values(tmp_path: Path):
    project = create_project(
        "Unsupported style",
        "Unsolved Mysteries",
        "Input validation",
        projects_dir=tmp_path / "projects",
    )
    with pytest.raises(ValueError, match="font"):
        save_subtitle_settings(
            project["id"],
            "long",
            VALID_SRT,
            font_name="Comic Sans",
        )
