"""Generate timed SRT subtitles from reviewed scene narration."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def _timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, milliseconds = divmod(remainder, 1_000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02},{milliseconds:03}"


def generate_srt(scenes: list[dict[str, Any]]) -> str:
    entries = []
    cursor = 0.0
    for index, scene in enumerate(scenes, start=1):
        duration = float(scene["duration_seconds"])
        if duration <= 0:
            raise ValueError(f"Scene {index} duration must be positive.")
        text = (scene.get("subtitle_text") or scene.get("narration_text") or "").strip()
        if text:
            entries.append(
                f"{index}\n{_timestamp(cursor)} --> {_timestamp(cursor + duration)}\n{text}"
            )
        cursor += duration
    return "\n\n".join(entries) + ("\n" if entries else "")


def write_srt(scenes: list[dict[str, Any]], destination: Path | str) -> Path:
    output = Path(destination)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(generate_srt(scenes), encoding="utf-8-sig")
    return output
