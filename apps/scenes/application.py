from pathlib import Path

from apps.rendering.audio import narration_duration
from apps.media_library.services import list_project_assets, scene_visual_block_reasons
from apps.scenes.services import (
    TRANSITIONS,
    create_scene,
    generate_scenes_from_script,
    list_scenes,
    reorder_scenes,
    suggest_assets_for_scene,
    sync_scenes_to_narration,
    update_scene,
)
from core.image_prompts import describe, prompt_from_beat, style_from_env
from tools.beats_by_text import beats_for_texts


def _image_prompt_context(scenes: list[dict]) -> dict:
    """The prompts the build would send, so they can be read before rendering.

    Matches what tools/make_project.py does: pick a beat from each scene's
    narration, then add the shared style. A command-line --beats-file can still
    override both for that build; this page always shows the narration default.
    """
    if not scenes:
        return {"image_prompts": [], "image_prompt_style": None, "image_backend": ""}
    style = style_from_env()
    beats = beats_for_texts([scene["narration_text"] for scene in scenes])
    try:
        backend = describe()
    except ValueError:
        # A typo in IMAGE_BACKEND must not break the page; the build reports it.
        backend = "pillow"
    return {
        "image_prompts": [
            {
                "scene_number": scene["scene_number"],
                "kind": beat["kind"],
                "prompt": prompt_from_beat(beat, style),
            }
            for scene, beat in zip(scenes, beats)
        ],
        "image_prompt_style": style,
        "image_backend": backend,
        "image_backend_is_comfy": backend.startswith("comfy"),
    }


def handle_post(request, project_id, kind):
    action = request.POST.get("action", "")
    if action == "build_scenes":
        generate_scenes_from_script(
            project_id,
            kind,
            replace_existing=request.POST.get("replace_existing") == "on",
        )
        return "Scenes created from the approved script."
    if action == "create_scene":
        create_scene(
            project_id,
            kind,
            request.POST.get("narration_text", ""),
            duration_seconds=float(request.POST.get("duration_seconds", "5")),
        )
        return "Scene added."
    if action == "update_scene":
        update_scene(
            request.POST.get("scene_id", ""),
            narration_text=request.POST.get("narration_text", ""),
            subtitle_text=request.POST.get("subtitle_text", ""),
            duration_seconds=float(request.POST.get("duration_seconds", "5")),
            transition=request.POST.get("transition", "cut"),
            asset_id=request.POST.get("asset_id") or None,
            reviewed=request.POST.get("reviewed") == "on",
        )
        return "Scene saved."
    if action == "sync_scenes":
        sync_scenes_to_narration(project_id, kind)
        return "Scene timing synced to the generated narration."
    if action == "suggest_assets":
        scene_id = request.POST.get("scene_id", "")
        suggestions = request.session.get("scene_suggestions", {})
        suggestions[scene_id] = suggest_assets_for_scene(scene_id)
        request.session["scene_suggestions"] = suggestions
        return "Media suggestions generated."
    if action == "move_scene":
        scenes = list_scenes(project_id, kind)
        scene_ids = [scene["id"] for scene in scenes]
        scene_id = request.POST.get("scene_id", "")
        index = scene_ids.index(scene_id)
        direction = request.POST.get("direction")
        other_index = index - 1 if direction == "up" else index + 1
        if not 0 <= other_index < len(scene_ids):
            raise ValueError("Scene cannot be moved farther in that direction.")
        scene_ids[index], scene_ids[other_index] = scene_ids[other_index], scene_ids[index]
        reorder_scenes(project_id, kind, scene_ids)
        return "Scene order updated."
    return None


def build_context(request, selected_project, kind, page):
    if not selected_project:
        return {}
    project_id = selected_project["id"]
    scenes = list_scenes(project_id, kind)
    project_assets = list_project_assets(project_id)
    audio_path = Path(selected_project["project_dir"]) / "audio" / f"{kind}_narration.wav"
    voice_seconds = None
    if audio_path.is_file():
        try:
            voice_seconds = narration_duration(audio_path)
        except RuntimeError:
            voice_seconds = None
    scene_seconds = sum(float(scene["duration_seconds"]) for scene in scenes)
    suggestions = request.session.get("scene_suggestions", {})
    visual_blockers = scene_visual_block_reasons(project_id)
    return {
        "scenes": [
            {
                **scene,
                "suggestions": suggestions.get(scene["id"], []),
                "visual_blockers": visual_blockers.get(scene["id"], {}).get(
                    "reasons", []
                ),
            }
            for scene in scenes
        ],
        "scene_assets": [
            item
            for item in project_assets
            if item["asset_type"] in {"image", "video"}
        ],
        "voice_seconds": voice_seconds,
        "scene_seconds": scene_seconds,
        "timing_difference": abs(voice_seconds - scene_seconds)
        if voice_seconds is not None
        else None,
        "transitions": TRANSITIONS,
        "aspect_ratio": "9:16 vertical" if kind == "short" else "16:9 landscape",
        **_image_prompt_context(scenes),
    }
