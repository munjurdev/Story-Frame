"""Manual subtitle text and style settings."""

from __future__ import annotations

import re
from typing import Any

from apps.projects.models import Project
from apps.rendering.models import SubtitleSettings
from workspace.orm_utils import model_record, utc_now
from apps.scripts.services import SCRIPT_KINDS


FONT_OPTIONS = ("Arial", "Georgia", "Verdana", "Tahoma", "Nirmala UI")
COLOR_OPTIONS = ("White", "Yellow", "Cyan")
POSITION_OPTIONS = ("Bottom", "Center", "Top")
_TIMING = re.compile(
    r"^(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})$"
)


def validate_srt(text: str) -> None:
    if not text.strip():
        raise ValueError("Subtitle text cannot be empty.")
    if len(text) > 500_000:
        raise ValueError("Subtitle file exceeds the 500,000 character limit.")
    blocks = [block.strip() for block in text.replace("\r\n", "\n").split("\n\n") if block.strip()]
    if not blocks:
        raise ValueError("Subtitle text must contain valid SRT cue numbers, timings, and text.")
    if len(blocks) > 10_000:
        raise ValueError("Subtitle file contains too many cues.")
    for block in blocks:
        lines = block.splitlines()
        if len(lines) < 3 or not lines[0].isdigit():
            raise ValueError("Each subtitle cue needs a number, timing, and text.")
        timing = _TIMING.fullmatch(lines[1].strip())
        if timing is None:
            raise ValueError("Subtitle cue timing must use HH:MM:SS,mmm --> HH:MM:SS,mmm.")
        if timing.group(1) >= timing.group(2):
            raise ValueError("Each subtitle cue must end after it starts.")


def get_subtitle_settings(project_id: str, kind: str) -> dict[str, Any] | None:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Subtitle type must be 'long' or 'short'.")
    settings = SubtitleSettings.objects.filter(project_id=project_id, kind=kind).first()
    return model_record(settings) if settings else None


def save_subtitle_settings(
    project_id: str,
    kind: str,
    edited_srt: str,
    *,
    font_name: str = "Arial",
    font_size: int = 24,
    font_color: str = "White",
    background_enabled: bool = False,
    position: str = "Bottom",
) -> dict[str, Any]:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Subtitle type must be 'long' or 'short'.")
    if font_name not in FONT_OPTIONS:
        raise ValueError("Choose a supported subtitle font.")
    if not 16 <= font_size <= 64:
        raise ValueError("Subtitle font size must be between 16 and 64.")
    if font_color not in COLOR_OPTIONS or position not in POSITION_OPTIONS:
        raise ValueError("Choose a supported subtitle color and position.")
    validate_srt(edited_srt)
    if not Project.objects.filter(pk=project_id).exists():
        raise LookupError("Project not found.")
    SubtitleSettings.objects.update_or_create(
        project_id=project_id,
        kind=kind,
        defaults={
            "edited_srt": edited_srt,
            "font_name": font_name,
            "font_size": font_size,
            "font_color": font_color,
            "background_enabled": background_enabled,
            "position": position,
            "updated_at": utc_now(),
        },
    )
    saved = get_subtitle_settings(project_id, kind)
    if saved is None:
        raise RuntimeError("Subtitle settings could not be retrieved after saving.")
    return saved
