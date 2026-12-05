from apps.rendering.audio import get_audio_settings, save_audio_settings
from apps.media_library.services import list_project_assets, scene_visual_block_reasons
from apps.scenes.services import list_scenes
from apps.rendering.subtitle_generator import generate_srt
from apps.rendering.subtitles import (
    COLOR_OPTIONS,
    FONT_OPTIONS,
    POSITION_OPTIONS,
    get_subtitle_settings,
    save_subtitle_settings,
)
from pathlib import Path

from apps.rendering.renderer import (
    QUALITY_PRESETS,
    cancel_render,
    get_render_outputs,
    list_render_jobs,
    start_render,
)


def handle_post(request, project_id, kind):
    action = request.POST.get("action", "")
    if action == "save_audio_mix":
        save_audio_settings(
            project_id,
            kind,
            music_asset_id=request.POST.get("music_asset_id") or None,
            narration_volume=float(request.POST.get("narration_volume", "1")),
            music_volume=float(request.POST.get("music_volume", "0.12")),
            fade_in_seconds=float(request.POST.get("fade_in_seconds", "1")),
            fade_out_seconds=float(request.POST.get("fade_out_seconds", "2")),
        )
        return "Audio mix saved."
    if action == "start_render":
        job_id = start_render(
            project_id,
            kind,
            resolution=request.POST.get("resolution", "720p"),
            preset=request.POST.get("preset", "Balanced"),
            burn_subtitles=request.POST.get("burn_subtitles") == "on",
            require_visuals=request.POST.get("require_visuals") == "on",
        )
        return f"Render job started: {job_id[:8]}."
    if action == "cancel_render":
        cancel_render(request.POST.get("job_id", ""))
        return "Cancellation requested; FFmpeg will stop safely."
    if action == "save_subtitles":
        save_subtitle_settings(
            project_id,
            kind,
            request.POST.get("edited_srt", ""),
            font_name=request.POST.get("font_name", "Arial"),
            font_size=int(request.POST.get("font_size", "24")),
            font_color=request.POST.get("font_color", "White"),
            background_enabled=request.POST.get("background_enabled") == "on",
            position=request.POST.get("position", "Bottom"),
        )
        return "Subtitle settings saved."
    return None


def build_context(request, selected_project, kind, page):
    if not selected_project:
        return {}
    project_id = selected_project["id"]
    if page == "renderer":
        scenes = list_scenes(project_id, kind)
        jobs = list_render_jobs(project_id)
        visual_blockers = scene_visual_block_reasons(project_id)
        scene_visual_blockers = [
            {
                "scene_id": scene["id"],
                "scene_number": scene["scene_number"],
                "reasons": visual_blockers.get(scene["id"], {}).get("reasons", []),
            }
            for scene in scenes
            if visual_blockers.get(scene["id"], {}).get("reasons")
        ]
        return {
            "scenes": scenes,
            "scene_visual_blockers": scene_visual_blockers,
            "render_jobs": jobs,
            "active_job": next(
                (job for job in jobs if job["status"] in {"Pending", "Running"}), None
            ),
            "render_outputs": get_render_outputs(project_id),
            "audio_settings": get_audio_settings(project_id, kind),
            "music_assets": [
                item
                for item in list_project_assets(project_id)
                if item["asset_type"] == "audio"
            ],
            "quality_presets": QUALITY_PRESETS,
            "missing_visuals": [
                scene["scene_number"]
                for scene in scenes
                if not scene.get("media_asset_id")
                or not scene.get("media_file_path")
                or not Path(scene["media_file_path"]).is_file()
            ],
        }
    if page == "subtitles":
        scenes = list_scenes(project_id, kind)
        return {
            "scenes": scenes,
            "subtitle_settings": get_subtitle_settings(project_id, kind),
            "generated_srt": generate_srt(scenes) if scenes else "",
            "fonts": FONT_OPTIONS,
            "colors": COLOR_OPTIONS,
            "positions": POSITION_OPTIONS,
        }
    return {}
