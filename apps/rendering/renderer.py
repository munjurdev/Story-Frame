"""CPU-only FFmpeg rendering and validated output publication."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from django.db import transaction
from PIL import Image, ImageDraw

from apps.media_library.models import MediaAsset
from apps.projects.models import Project
from apps.rendering.models import RenderJob, VideoOutput
from core.runtime_config import load_config
from apps.media_library.services import export_asset_manifest, scene_visual_block_reasons
from apps.rendering.audio import get_audio_settings, narration_duration
from workspace.orm_utils import model_record, utc_now
from apps.projects.services import get_project
from apps.scenes.services import list_scenes
from apps.scripts.services import SCRIPT_KINDS, get_script
from apps.rendering.subtitles import (
    COLOR_OPTIONS,
    FONT_OPTIONS,
    POSITION_OPTIONS,
    get_subtitle_settings,
    validate_srt,
)
from apps.rendering.subtitle_generator import write_srt


OUTPUT_PROFILES = {
    "long": {"width": 1280, "height": 720},
    "short": {"width": 720, "height": 1280},
}
OPTIONAL_1080P_PROFILES = {
    "long": {"width": 1920, "height": 1080},
    "short": {"width": 1080, "height": 1920},
}
QUALITY_PRESETS = {
    "Fast": ("ultrafast", "28"),
    "Balanced": ("veryfast", "23"),
    "High Quality": ("medium", "20"),
}
_RENDER_LOCK = threading.Lock()
_ACTIVE_RENDER: dict[str, tuple[threading.Thread, threading.Event]] = {}


def resolve_executable(name: str, configured_path: str = "") -> str:
    if configured_path:
        candidate = Path(configured_path).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
        raise FileNotFoundError(f"Configured {name} executable does not exist.")
    resolved = shutil.which(name)
    if not resolved:
        raise FileNotFoundError(
            f"{name} was not found. Install FFmpeg and add it to PATH or set its .env path."
        )
    return resolved


def validate_output(
    path: Path | str,
    *,
    expected_width: int,
    expected_height: int,
    expected_duration: float,
    ffprobe: str,
) -> dict[str, Any]:
    video_path = Path(path)
    if not video_path.is_file() or video_path.stat().st_size <= 0:
        raise RuntimeError("FFmpeg output file is missing or empty.")
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height,duration",
            "-of",
            "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"FFprobe output validation failed: {result.stderr.strip()}")
    try:
        payload = json.loads(result.stdout)
        streams = payload["streams"]
        duration = float(payload["format"]["duration"])
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("FFprobe returned incomplete output metadata.") from exc
    video_streams = [stream for stream in streams if stream.get("codec_type") == "video"]
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if not video_streams:
        raise RuntimeError("Rendered file contains no video stream.")
    if not audio_streams:
        raise RuntimeError("Rendered file contains no audio stream.")
    video = video_streams[0]
    if video.get("width") != expected_width or video.get("height") != expected_height:
        raise RuntimeError("Rendered resolution does not match the selected profile.")
    tolerance = max(3.0, expected_duration * 0.1)
    if duration <= 0 or abs(duration - expected_duration) > tolerance:
        raise RuntimeError(
            f"Rendered duration {duration:.1f}s differs from expected "
            f"{expected_duration:.1f}s by more than {tolerance:.1f}s."
        )
    try:
        audio_duration = float(audio_streams[0]["duration"])
        video_duration = float(video["duration"])
    except (KeyError, ValueError, TypeError) as exc:
        raise RuntimeError("FFprobe did not report audio/video stream durations.") from exc
    sync_tolerance = max(1.0, duration * 0.02)
    if (
        audio_duration <= 0
        or video_duration <= 0
        or abs(audio_duration - video_duration) > sync_tolerance
    ):
        raise RuntimeError("Rendered audio and video streams are not synchronized.")
    return {
        "duration_seconds": duration,
        "audio_duration_seconds": audio_duration,
        "width": video["width"],
        "height": video["height"],
        "size_bytes": video_path.stat().st_size,
    }


def _preflight(
    project_id: str,
    kind: str,
    *,
    require_visuals: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]], Path, float]:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Video kind must be 'long' or 'short'.")
    project = get_project(project_id)
    if project is None:
        raise LookupError("Project not found.")
    script = get_script(project_id, kind)
    if script is None or not script["approved"]:
        raise ValueError("Approve this script before rendering.")
    scenes = list_scenes(project_id, kind)
    if not scenes:
        raise ValueError("Create scenes before rendering.")
    if any(not scene["reviewed"] for scene in scenes):
        raise ValueError("Review every scene before rendering.")
    # The visual check is shared by cinematic and placeholder modes: a missing
    # visual or an uncleared asset is named per scene either way.
    visual_blockers = scene_visual_block_reasons(project_id)
    blocking_scenes = [
        scene
        for scene in scenes
        if visual_blockers.get(scene["id"], {}).get("reasons")
    ]
    if blocking_scenes:
        details = "; ".join(
            f"Scene {scene['scene_number']}: "
            + " ".join(visual_blockers[scene["id"]]["reasons"])
            for scene in blocking_scenes
        )
        raise ValueError("Scene visuals are not cleared for use: " + details)

    for scene in scenes:
        asset_path = scene.get("media_file_path")
        if scene.get("media_asset_id") and (not asset_path or not Path(asset_path).is_file()):
            raise FileNotFoundError(f"Scene {scene['scene_number']} media file is missing.")
    audio_path = Path(project["project_dir"]) / "audio" / f"{kind}_narration.wav"
    if not audio_path.is_file() or audio_path.stat().st_size <= 44:
        raise FileNotFoundError("Generate the approved script's narration before rendering.")
    expected_duration = sum(float(scene["duration_seconds"]) for scene in scenes)
    return project, scenes, audio_path, expected_duration


def _fallback_visual(path: Path, text: str, *, width: int, height: int) -> None:
    image = Image.new("RGB", (width, height), color=(12, 19, 34))
    draw = ImageDraw.Draw(image)
    for row in range(height):
        blend = row / max(1, height - 1)
        color = (
            int(8 + blend * 17),
            int(15 + blend * 24),
            int(31 + blend * 34),
        )
        draw.line((0, row, width, row), fill=color)

    stroke = max(3, width // 180)
    if "তালিকা" in text or "নিখোঁজ" in text:
        draw.rectangle((0, int(height * 0.62), width, int(height * 0.76)), fill=(18, 39, 61))
        for x, y in ((0.18, 0.57), (0.32, 0.53), (0.72, 0.55), (0.84, 0.59)):
            draw.ellipse(
                (width * x, height * y, width * x + stroke * 3, height * y + stroke * 3),
                fill=(255, 215, 132),
            )
        paper = (int(width * 0.2), int(height * 0.22), int(width * 0.8), int(height * 0.65))
        draw.rectangle(paper, fill=(218, 204, 169), outline=(244, 224, 180), width=stroke)
        for line in range(5):
            y = int(height * (0.32 + line * 0.055))
            draw.ellipse((width * 0.28, y, width * 0.28 + stroke, y + stroke), fill=(91, 82, 68))
            draw.line((width * 0.33, y, width * 0.7, y), fill=(91, 82, 68), width=max(2, stroke // 2))
    elif any(cue in text for cue in ("তালাবদ্ধ", "দরজায়", "দরজায়")):
        draw.polygon(
            ((width * 0.16, height * 0.42), (width * 0.5, height * 0.2), (width * 0.84, height * 0.42)),
            fill=(46, 42, 57),
        )
        draw.rectangle(
            (width * 0.24, height * 0.41, width * 0.76, height * 0.69),
            fill=(57, 48, 57),
            outline=(133, 111, 92),
            width=stroke,
        )
        for x in (0.32, 0.62):
            draw.rectangle(
                (width * x, height * 0.47, width * (x + 0.1), height * 0.55),
                fill=(255, 205, 112),
            )
        draw.rectangle((width * 0.45, height * 0.53, width * 0.56, height * 0.69), fill=(92, 63, 54))
        draw.ellipse(
            (width * 0.49, height * 0.57, width * 0.53, height * 0.61),
            outline=(227, 186, 105),
            width=stroke,
        )
        draw.polygon(
            ((width * 0.43, height * 0.7), (width * 0.57, height * 0.7), (width * 0.69, height * 0.82), (width * 0.31, height * 0.82)),
            fill=(81, 69, 64),
        )
    elif any(cue in text for cue in ("কুয়াশা", "কুয়াশা", "ঘাটে", "পথ")):
        draw.ellipse(
            (width * 0.69, height * 0.16, width * 0.83, height * 0.3),
            fill=(233, 220, 184),
        )
        draw.polygon(
            ((0, height * 0.48), (width * 0.28, height * 0.34), (width * 0.5, height * 0.48),
             (width * 0.73, height * 0.32), (width, height * 0.47), (width, height * 0.7), (0, height * 0.7)),
            fill=(28, 44, 64),
        )
        draw.rectangle((0, int(height * 0.62), width, int(height * 0.76)), fill=(23, 55, 75))
        draw.polygon(
            ((width * 0.44, height), (width * 0.62, height), (width * 0.54, height * 0.62), (width * 0.49, height * 0.62)),
            fill=(116, 105, 91),
        )
        for y in (0.48, 0.54, 0.6):
            draw.ellipse(
                (-width * 0.08, height * y, width * 0.72, height * (y + 0.06)),
                fill=(83, 99, 116),
            )
        draw.ellipse(
            (width * 0.2, height * 0.42, width * 0.27, height * 0.49),
            fill=(235, 193, 111),
        )
    elif "মানচিত্র" in text or "কম্পাস" in text:
        draw.rectangle(
            (width * 0.1, height * 0.22, width * 0.9, height * 0.68),
            fill=(185, 164, 125),
            outline=(231, 211, 165),
            width=stroke,
        )
        draw.line(
            ((width * 0.28, height * 0.24), (width * 0.4, height * 0.34),
             (width * 0.34, height * 0.43), (width * 0.55, height * 0.54),
             (width * 0.47, height * 0.67)),
            fill=(56, 105, 129),
            width=stroke * 3,
        )
        draw.ellipse(
            (width * 0.52, height * 0.37, width * 0.72, height * 0.57),
            outline=(164, 81, 65),
            width=stroke,
        )
        draw.ellipse(
            (width * 0.73, height * 0.47, width * 0.85, height * 0.59),
            outline=(246, 210, 135),
            width=stroke,
        )
        draw.polygon(
            ((width * 0.79, height * 0.48), (width * 0.82, height * 0.56), (width * 0.78, height * 0.54)),
            fill=(164, 81, 65),
        )
    else:
        draw.ellipse(
            (width * 0.52, height * 0.16, width * 1.12, height * 0.72),
            fill=(31, 42, 72),
        )
        draw.ellipse(
            (width * 0.61, height * 0.25, width * 1.02, height * 0.62),
            outline=(79, 74, 132),
            width=stroke,
        )

    draw.text((width * 0.07, height * 0.08), "STORYFRAME STUDIO", fill=(159, 147, 255))
    draw.text((width * 0.07, height * 0.88), "ILLUSTRATIVE BACKGROUND", fill=(180, 185, 204))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")


def _build_command(
    *,
    ffmpeg: str,
    scenes: list[dict[str, Any]],
    audio_path: Path,
    work_dir: Path,
    output_path: Path,
    kind: str,
    preset: str,
    burn_subtitles: bool,
    resolution: str = "720p",
    subtitle_settings: dict[str, Any] | None = None,
    audio_settings: dict[str, Any] | None = None,
    music_path: Path | None = None,
) -> tuple[list[str], float]:
    profile = _profile_for(kind, resolution)
    width, height = profile["width"], profile["height"]
    arguments = [ffmpeg, "-hide_banner", "-y", "-nostats", "-stats_period", "0.5"]
    filters: list[str] = []
    incoming_transitions: list[tuple[str | None, float]] = []
    duration_total = sum(float(scene["duration_seconds"]) for scene in scenes)
    all_cuts = len(scenes) > 1 and all(
        (scene.get("transition", "cut") or "cut") == "cut" for scene in scenes[1:]
    )

    for index, scene in enumerate(scenes):
        duration = float(scene["duration_seconds"])
        if duration <= 0:
            raise ValueError("Scene durations must be greater than zero.")
        if index == 0:
            transition_name = None
            transition_duration = 0.0
        else:
            transition = scene.get("transition", "cut")
            if transition not in {"cut", "fade", "dissolve"}:
                raise ValueError("Unsupported scene transition.")
            if transition == "cut":
                transition_name = "fade"
                transition_duration = 1 / 30
            else:
                transition_name = "fadeblack" if transition == "fade" else "fade"
                previous_duration = float(scenes[index - 1]["duration_seconds"])
                transition_duration = max(
                    1 / 30,
                    min(0.8, duration / 4, previous_duration / 4),
                )
        incoming_transitions.append((transition_name, transition_duration))
        # For a pure cut-only sequence we concat the exact scene durations; the
        # tiny 1/30 fade otherwise makes concat drift on long projects.
        segment_duration = duration if all_cuts else (duration + transition_duration)
        media_path = scene.get("media_file_path")
        if not media_path or not Path(media_path).is_file():
            media_path = str(work_dir / f"fallback_{index:04}.png")
            _fallback_visual(
                Path(media_path),
                scene["narration_text"],
                width=width,
                height=height,
            )
        is_image = Path(media_path).suffix.casefold() in {".jpg", ".jpeg", ".png", ".webp"}
        if is_image:
            arguments.extend(
                [
                    "-loop",
                    "1",
                    "-framerate",
                    "30",
                    "-t",
                    str(segment_duration),
                    "-i",
                    str(media_path),
                ]
            )
        else:
            arguments.extend(
                ["-stream_loop", "-1", "-t", str(segment_duration), "-i", str(media_path)]
            )
        base = (
            f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,fps=30,trim=duration={segment_duration},"
            "setpts=PTS-STARTPTS"
        )
        if is_image:
            frame_count = max(1, math.ceil(segment_duration * 30))
            zoom_step = 0.075 / frame_count
            zoom_expression = (
                f"min(zoom+{zoom_step:.8f},1.075)"
                if index % 2 == 0
                else f"if(eq(on,0),1.075,max(zoom-{zoom_step:.8f},1.0))"
            )
            horizontal_motion = (
                f"(iw-iw/zoom)*on/{frame_count}"
                if index % 2 == 0
                else f"(iw-iw/zoom)*(1-on/{frame_count})"
            )
            base += (
                f",zoompan=z='{zoom_expression}':"
                f"x='{horizontal_motion}':y='ih/2-(ih/zoom/2)':"
                f"d=1:s={width}x{height}:fps=30"
            )
        base += ",eq=contrast=1.05:saturation=1.08,fps=30,format=yuv420p"
        filters.append(f"{base}[v{index}]")

    if all_cuts:
        # Hard cuts: concat the exact per-scene streams. A chained xfade drops
        # trailing segments on some ffmpeg builds once there are many inputs.
        concat_inputs = "".join(f"[v{index}]" for index in range(len(scenes)))
        filters.append(
            f"{concat_inputs}concat=n={len(scenes)}:v=1:a=0[vbase]"
        )
    else:
        video_label = "v0"
        elapsed_duration = float(scenes[0]["duration_seconds"])
        for index in range(1, len(scenes)):
            transition_name, transition_duration = incoming_transitions[index]
            if transition_name is None:
                raise RuntimeError("A scene after the first has no transition.")
            offset = elapsed_duration - transition_duration
            output_label = f"vx{index}"
            filters.append(
                f"[{video_label}][v{index}]xfade=transition={transition_name}:"
                f"duration={transition_duration:.6f}:offset={offset:.6f}[{output_label}]"
            )
            video_label = output_label
            elapsed_duration += float(scenes[index]["duration_seconds"])
        edge_fade = min(0.8, duration_total / 4)
        filters.append(
            f"[{video_label}]fade=t=in:st=0:d={edge_fade:.6f},"
            f"fade=t=out:st={max(0.0, duration_total - edge_fade):.6f}:"
            f"d={edge_fade:.6f}[vbase]"
        )
    subtitle_path = work_dir / "captions.srt"
    if subtitle_settings and subtitle_settings.get("edited_srt"):
        validate_srt(subtitle_settings["edited_srt"])
        subtitle_path.write_text(subtitle_settings["edited_srt"], encoding="utf-8-sig")
    else:
        write_srt(scenes, subtitle_path)
    if burn_subtitles:
        relative_subtitle = (Path(work_dir.parent.name) / work_dir.name / subtitle_path.name).as_posix()
        settings = subtitle_settings or {}
        font = settings.get("font_name", "Arial")
        if font not in FONT_OPTIONS:
            raise ValueError("Unsupported subtitle font setting.")
        font_size = int(settings.get("font_size", 24))
        if not 16 <= font_size <= 64:
            raise ValueError("Subtitle font size must be between 16 and 64.")
        color = settings.get("font_color", "White")
        if color not in COLOR_OPTIONS:
            raise ValueError("Unsupported subtitle color setting.")
        position = settings.get("position", "Bottom")
        if position not in POSITION_OPTIONS:
            raise ValueError("Unsupported subtitle position setting.")
        color_ass = {
            "White": "&H00FFFFFF",
            "Yellow": "&H0000FFFF",
            "Cyan": "&H00FFFF00",
        }[color]
        alignment = {"Bottom": 2, "Center": 5, "Top": 8}[position]
        border_style = 3 if settings.get("background_enabled") else 1
        background_color = "&H80000000" if border_style == 3 else "&H00000000"
        # SRT uses libass's default 384x288 canvas; convert the UI pixel size.
        ass_font_size = max(
            1,
            round(font_size / math.sqrt((width * height) / (384 * 288))),
        )
        filters.append(
            f"[vbase]subtitles=filename={relative_subtitle}:"
            f"force_style='FontName={font},FontSize={ass_font_size},PrimaryColour={color_ass},"
            f"OutlineColour=&H00000000,BackColour={background_color},"
            f"BorderStyle={border_style},Outline=2,Shadow=1,Alignment={alignment},"
            "MarginV=40'[vout]"
        )
        video_map = "[vout]"
    else:
        video_map = "[vbase]"

    audio_index = len(scenes)
    arguments.extend(["-i", str(audio_path)])
    audio_config = audio_settings or {
        "narration_volume": 1.0,
        "music_volume": 0.12,
        "fade_in_seconds": 1.0,
        "fade_out_seconds": 2.0,
    }
    narration_volume = float(audio_config["narration_volume"])
    filters.append(
        f"[{audio_index}:a]volume={narration_volume},aresample=48000,"
        "dynaudnorm=f=150:g=15:p=0.95,alimiter=limit=0.95,"
        f"apad,atrim=duration={duration_total}[aout]"
    )
    if music_path:
        if not music_path.is_file():
            raise FileNotFoundError("Selected background music file is missing.")
        music_index = audio_index + 1
        arguments.extend(["-stream_loop", "-1", "-i", str(music_path)])
        fade_in = min(float(audio_config["fade_in_seconds"]), duration_total)
        fade_out = min(float(audio_config["fade_out_seconds"]), duration_total)
        fade_out_start = max(0.0, duration_total - fade_out)
        filters[-1] = (
            f"[{audio_index}:a]volume={narration_volume},aresample=48000,"
            "dynaudnorm=f=150:g=15:p=0.95,alimiter=limit=0.95,"
            f"apad,atrim=duration={duration_total}[narr]"
        )
        music_filters = [
            f"[{music_index}:a]volume={float(audio_config['music_volume'])}",
            "aresample=48000",
        ]
        if fade_in > 0:
            music_filters.append(f"afade=t=in:st=0:d={fade_in}")
        if fade_out > 0:
            music_filters.append(f"afade=t=out:st={fade_out_start}:d={fade_out}")
        music_filters.extend([f"apad,atrim=duration={duration_total}[music]"])
        filters.append(",".join(music_filters))
        filters.append(
            "[narr][music]amix=inputs=2:duration=first:dropout_transition=2,"
            "alimiter=limit=0.95[aout]"
        )
    arguments.extend(
        [
            "-filter_complex",
            ";".join(filters),
            "-map",
            video_map,
            "-map",
            "[aout]",
            "-t",
            str(duration_total),
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-preset",
            QUALITY_PRESETS[preset][0],
            "-crf",
            QUALITY_PRESETS[preset][1],
            "-threads",
            "2",
            "-filter_complex_threads",
            "1",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            "-progress",
            "pipe:1",
            str(output_path),
        ]
    )
    return arguments, duration_total


def start_render(
    project_id: str,
    kind: str,
    *,
    resolution: str = "720p",
    preset: str = "Balanced",
    burn_subtitles: bool = True,
    require_visuals: bool = False,
) -> str:
    if preset not in QUALITY_PRESETS:
        raise ValueError("Choose Fast, Balanced, or High Quality.")
    if resolution not in {"720p", "1080p"}:
        raise ValueError("Choose 720p or 1080p output.")
    project, scenes, audio_path, _ = _preflight(
        project_id,
        kind,
        require_visuals=require_visuals,
    )
    subtitle_settings = get_subtitle_settings(project_id, kind)
    audio_settings = get_audio_settings(project_id, kind)
    music_path = None
    if audio_settings["music_asset_id"]:
        asset = MediaAsset.objects.filter(
            pk=audio_settings["music_asset_id"]
        ).first()
        if asset is None:
            raise LookupError("Selected background music asset is no longer available.")
        music_path = Path(asset.file_path)
        if not music_path.is_file():
            raise FileNotFoundError("Selected background music file is missing.")
    config = load_config()
    ffmpeg = resolve_executable("ffmpeg", config.ffmpeg_executable)
    ffprobe = resolve_executable("ffprobe", config.ffprobe_executable)
    job_id = str(uuid.uuid4())
    output_dir = Path(project["project_dir"]) / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{kind}_{resolution}_{job_id[:8]}.mp4"
    subtitle_output = output_dir / f"{kind}_{resolution}_{job_id[:8]}.srt"
    manifest_output = output_dir / f"{kind}_{resolution}_{job_id[:8]}_asset-manifest.json"
    log_path = Path(project["project_dir"]) / "logs" / f"render_{job_id}.log"
    work_dir = Path(project["project_dir"]) / "render_work" / job_id
    work_dir.mkdir(parents=True, exist_ok=False)

    with _RENDER_LOCK:
        with transaction.atomic():
            active = RenderJob.objects.filter(
                status__in=("Pending", "Running")
            ).exists()
            if active:
                work_dir.rmdir()
                raise RuntimeError("Another render is already running. Render one video at a time.")
            RenderJob.objects.create(
                id=job_id,
                project_id=project_id,
                kind=kind,
                status="Pending",
                progress=0,
                current_scene=0,
                eta_seconds=None,
                log_path=str(log_path),
                error_message="",
                created_at=utc_now(),
                completed_at=None,
            )
        cancel_event = threading.Event()
        thread = threading.Thread(
            target=_render_worker,
            args=(
                job_id,
                project,
                scenes,
                audio_path,
                output_path,
                subtitle_output,
                manifest_output,
                log_path,
                work_dir,
                kind,
                resolution,
                preset,
                burn_subtitles,
                subtitle_settings,
                audio_settings,
                music_path,
                ffmpeg,
                ffprobe,
                cancel_event,
            ),
            name=f"storyframe-render-{job_id[:8]}",
            daemon=True,
        )
        _ACTIVE_RENDER[job_id] = (thread, cancel_event)
        thread.start()
    return job_id


def cancel_render(job_id: str) -> None:
    active = _ACTIVE_RENDER.get(job_id)
    if active is None:
        raise LookupError("Render is not active in this application session.")
    active[1].set()


def _update_job(
    job_id: str,
    *,
    status: str | None = None,
    progress: float | None = None,
    current_scene: int | None = None,
    eta_seconds: int | None = None,
    error_message: str | None = None,
    completed_at: datetime | None = None,
) -> None:
    fields = {
        "status": status,
        "progress": progress,
        "current_scene": current_scene,
        "eta_seconds": eta_seconds,
        "error_message": error_message,
        "completed_at": completed_at,
    }
    updates = [(key, value) for key, value in fields.items() if value is not None]
    if not updates:
        return
    RenderJob.objects.filter(pk=job_id).update(**dict(updates))


def _profile_for(kind: str, resolution: str) -> dict[str, int]:
    if kind not in OUTPUT_PROFILES:
        raise ValueError("Unknown render format.")
    if resolution == "720p":
        return OUTPUT_PROFILES[kind]
    if resolution == "1080p":
        return OPTIONAL_1080P_PROFILES[kind]
    raise ValueError("Choose 720p or 1080p output.")


def _render_worker(
    job_id: str,
    project: dict[str, Any],
    scenes: list[dict[str, Any]],
    audio_path: Path,
    output_path: Path,
    subtitle_output: Path,
    manifest_output: Path,
    log_path: Path,
    work_dir: Path,
    kind: str,
    resolution: str,
    preset: str,
    burn_subtitles: bool,
    subtitle_settings: dict[str, Any] | None,
    audio_settings: dict[str, Any],
    music_path: Path | None,
    ffmpeg: str,
    ffprobe: str,
    cancel_event: threading.Event,
) -> None:
    pending_output = work_dir / "output.pending.mp4"
    manifest_temp = work_dir / "asset-manifest.json"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        _update_job(job_id, status="Running")
        command, duration_total = _build_command(
            ffmpeg=ffmpeg,
            scenes=scenes,
            audio_path=audio_path,
            work_dir=work_dir,
            output_path=pending_output,
            kind=kind,
            resolution=resolution,
            preset=preset,
            burn_subtitles=burn_subtitles,
            subtitle_settings=subtitle_settings,
            audio_settings=audio_settings,
            music_path=music_path,
        )
        manifest_temp.write_text(
            export_asset_manifest(project["id"]),
            encoding="utf-8",
        )
        with log_path.open("w", encoding="utf-8") as log_file:
            process = subprocess.Popen(
                command,
                cwd=Path(project["project_dir"]),
                stdout=subprocess.PIPE,
                stderr=log_file,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            latest_seconds = 0.0
            while process.poll() is None:
                line = process.stdout.readline() if process.stdout else ""
                if cancel_event.is_set():
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    _update_job(
                        job_id,
                        status="Cancelled",
                        error_message="Render cancelled by user.",
                        completed_at=utc_now(),
                    )
                    return
                if line.startswith("out_time_ms="):
                    try:
                        latest_seconds = int(line.partition("=")[2]) / 1_000_000
                    except ValueError:
                        continue
                    progress = min(99.0, latest_seconds / duration_total * 100)
                    scene_index = 1
                    elapsed_scene = 0.0
                    for scene_index, scene in enumerate(scenes, start=1):
                        elapsed_scene += float(scene["duration_seconds"])
                        if latest_seconds <= elapsed_scene:
                            break
                    elapsed = time.monotonic() - started
                    eta = int(elapsed / max(progress / 100, 0.01) * (1 - progress / 100))
                    _update_job(
                        job_id,
                        progress=progress,
                        current_scene=scene_index,
                        eta_seconds=max(0, eta),
                    )
            return_code = process.wait()

        if cancel_event.is_set():
            _update_job(
                job_id,
                status="Cancelled",
                error_message="Render cancelled by user.",
                completed_at=utc_now(),
            )
            return
        if return_code != 0:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-4_000:]
            raise RuntimeError(f"FFmpeg exited with code {return_code}.\n{tail}")
        if not pending_output.is_file() or pending_output.stat().st_size == 0:
            raise RuntimeError("FFmpeg exited successfully but did not create an output file.")
        profile = _profile_for(kind, resolution)
        validation = validate_output(
            pending_output,
            expected_width=profile["width"],
            expected_height=profile["height"],
            expected_duration=duration_total,
            ffprobe=ffprobe,
        )
        subtitle_temp = work_dir / "captions.srt"
        if not subtitle_temp.is_file():
            raise RuntimeError("Subtitle output was not generated.")
        if not manifest_temp.is_file() or manifest_temp.stat().st_size == 0:
            raise RuntimeError("Asset license manifest was not generated.")
        os.replace(pending_output, output_path)
        os.replace(subtitle_temp, subtitle_output)
        os.replace(manifest_temp, manifest_output)
        with transaction.atomic():
            VideoOutput.objects.create(
                id=str(uuid.uuid4()),
                project_id=project["id"],
                render_job_id=job_id,
                kind=kind,
                file_path=str(output_path),
                duration_seconds=validation["duration_seconds"],
                width=validation["width"],
                height=validation["height"],
                created_at=utc_now(),
            )
            Project.objects.filter(pk=project["id"]).update(
                status="Rendered",
                updated_at=utc_now(),
            )
        _update_job(
            job_id,
            status="Completed",
            progress=100,
            current_scene=len(scenes),
            eta_seconds=0,
            completed_at=utc_now(),
        )
    except Exception as exc:
        _update_job(
            job_id,
            status="Failed",
            error_message=str(exc),
            completed_at=utc_now(),
        )
        if not log_path.exists():
            log_path.write_text(str(exc), encoding="utf-8")
    finally:
        try:
            shutil.rmtree(work_dir)
        except FileNotFoundError:
            pass
        except OSError as cleanup_error:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as log_file:
                log_file.write(f"\nTemporary render cleanup failed: {cleanup_error}\n")
        with _RENDER_LOCK:
            _ACTIVE_RENDER.pop(job_id, None)


def list_render_jobs(
    project_id: str | None = None,
) -> list[dict[str, Any]]:
    jobs = RenderJob.objects.all()
    if project_id:
        jobs = jobs.filter(project_id=project_id)
    return [model_record(job) for job in jobs.order_by("-created_at")[:50]]


def get_render_outputs(project_id: str) -> list[dict[str, Any]]:
    outputs = VideoOutput.objects.filter(project_id=project_id).order_by("-created_at")
    return [model_record(output) for output in outputs]
